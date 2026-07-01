# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt

import datetime
from urllib.parse import urlencode

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, get_datetime, get_url, now_datetime, today

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
OAUTH_SCOPES = (
    "https://www.googleapis.com/auth/gmail.send "
    "https://www.googleapis.com/auth/gmail.readonly"
)
# Refresh a little before actual expiry to avoid mid-request 401s.
TOKEN_REFRESH_SKEW_SECONDS = 120

CALLBACK_METHOD = (
    "email_sequencer.email_sequencer.doctype.gmail_account.gmail_account.oauth_callback"
)


def _redirect_uri():
    """Exact redirect URI that must be registered on the Google OAuth client."""
    return f"{get_url()}/api/method/{CALLBACK_METHOD}"


class GmailAccount(Document):
    # -------------------------------------------------------------- OAuth flow
    @frappe.whitelist()
    def get_authorization_url(self):
        """Build the Google consent-screen URL for this account.

        `state` carries the account name so the callback can match it back.
        """
        if not self.client_id:
            frappe.throw(_("Set the Client ID before authorizing."))

        params = {
            "client_id": self.client_id,
            "redirect_uri": _redirect_uri(),
            "response_type": "code",
            "scope": OAUTH_SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": self.name,
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    def _client_secret(self):
        return self.get_password("client_secret", raise_exception=False)

    def _store_tokens(self, token_response):
        """Persist tokens from a Google token endpoint response.

        A refresh grant may omit refresh_token; only overwrite when present.
        """
        access_token = token_response.get("access_token")
        if access_token:
            self.access_token = access_token

        refresh_token = token_response.get("refresh_token")
        if refresh_token:
            self.refresh_token = refresh_token

        expires_in = int(token_response.get("expires_in") or 3600)
        self.token_expiry = add_to_date(now_datetime(), seconds=expires_in)

    # -------------------------------------------------------- access tokens
    def get_valid_access_token(self):
        """Return a valid access token, refreshing via refresh_token if needed.

        ALL Gmail API calls must obtain their token through this method.
        """
        expiry = get_datetime(self.token_expiry) if self.token_expiry else None
        needs_refresh = (
            not self.access_token
            or not expiry
            or expiry <= add_to_date(now_datetime(), seconds=TOKEN_REFRESH_SKEW_SECONDS)
        )

        if not needs_refresh:
            return self.get_password("access_token", raise_exception=False)

        refresh_token = self.get_password("refresh_token", raise_exception=False)
        if not refresh_token:
            frappe.throw(
                _("Gmail account {0} is not authorized. Run the OAuth flow first.").format(
                    self.name
                )
            )

        data = {
            "client_id": self.client_id,
            "client_secret": self._client_secret(),
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
        resp = requests.post(GOOGLE_TOKEN_URL, data=data, timeout=30)
        if resp.status_code != 200:
            # Do not include tokens/secrets in the surfaced error.
            frappe.throw(
                _("Token refresh failed (HTTP {0}). Re-authorize the account.").format(
                    resp.status_code
                )
            )

        token_response = resp.json()
        self._store_tokens(token_response)
        # Password fields must go through save() so Frappe encrypts them into
        # the __Auth table; db_set() would bypass that. ignore_permissions
        # because this may run from a scheduler/system context.
        self.save(ignore_permissions=True)
        frappe.db.commit()
        return token_response.get("access_token")

    # ------------------------------------------------------- sending gates
    def within_sending_window(self):
        """True if now is inside the account's allowed sending window."""
        if not self.enabled:
            return False

        now = now_datetime()
        if not self.send_on_weekends and now.weekday() >= 5:  # 5=Sat, 6=Sun
            return False

        start = _as_time(self.window_start) or datetime.time(9, 0, 0)
        end = _as_time(self.window_end) or datetime.time(18, 0, 0)
        current = now.time()

        if start <= end:
            return start <= current <= end
        # Window spans midnight.
        return current >= start or current <= end

    def under_daily_limit(self):
        """True if the account has remaining quota for today (with reset)."""
        self._maybe_reset_counter()
        return (self.sent_today or 0) < (self.daily_send_limit or 0)

    def _maybe_reset_counter(self):
        """Reset sent_today when counter_reset_on is not today."""
        if str(self.counter_reset_on) != str(today()):
            self.db_set("sent_today", 0, update_modified=False)
            self.db_set("counter_reset_on", today(), update_modified=False)
            self.sent_today = 0
            self.counter_reset_on = today()

    def increment_sent(self, by=1):
        """Increment today's counter atomically, resetting on day change."""
        self._maybe_reset_counter()
        new_value = (self.sent_today or 0) + by
        self.db_set("sent_today", new_value, update_modified=False)
        self.sent_today = new_value
        return new_value

    # ------------------------------------------------------------- testing
    @frappe.whitelist()
    def send_test_email(self, to):
        """Send a one-off plain test email through this account."""
        from email_sequencer.email_sequencer.gmail import send_email

        if not to:
            frappe.throw(_("Provide a recipient address."))

        result = send_email(
            self,
            to=to,
            subject=_("Gmail Sequencer test email"),
            body=_(
                "This is a test message sent via the Gmail API from {0}."
            ).format(self.email_address),
        )
        return {
            "ok": True,
            "message": _("Test email sent (message id {0}).").format(
                result.get("gmail_message_id")
            ),
        }


def _as_time(value):
    """Coerce a stored Time value (str/timedelta/time) to datetime.time."""
    if value is None:
        return None
    if isinstance(value, datetime.time):
        return value
    if isinstance(value, datetime.timedelta):
        total = int(value.total_seconds())
        return datetime.time(total // 3600 % 24, total // 60 % 60, total % 60)
    # String "HH:MM:SS"
    try:
        parts = [int(p) for p in str(value).split(":")]
        while len(parts) < 3:
            parts.append(0)
        return datetime.time(parts[0], parts[1], parts[2])
    except Exception:
        return None


@frappe.whitelist(allow_guest=True)
def oauth_callback(code=None, state=None, error=None, **kwargs):
    """Google redirects here with ?code&state. Exchange code for tokens.

    `state` is the Gmail Account name. This runs as guest, so it must not leak
    any secret in its response.
    """
    if error:
        frappe.respond_as_web_page(
            _("Authorization failed"),
            _("Google returned an error: {0}").format(frappe.utils.escape_html(error)),
            indicator_color="red",
        )
        return

    if not code or not state:
        frappe.respond_as_web_page(
            _("Authorization failed"),
            _("Missing authorization code or state."),
            indicator_color="red",
        )
        return

    if not frappe.db.exists("Gmail Account", state):
        frappe.respond_as_web_page(
            _("Authorization failed"),
            _("Unknown account."),
            indicator_color="red",
        )
        return

    account = frappe.get_doc("Gmail Account", state)
    data = {
        "code": code,
        "client_id": account.client_id,
        "client_secret": account._client_secret(),
        "redirect_uri": _redirect_uri(),
        "grant_type": "authorization_code",
    }
    resp = requests.post(GOOGLE_TOKEN_URL, data=data, timeout=30)
    if resp.status_code != 200:
        frappe.log_error(
            title="Gmail OAuth exchange failed",
            message=f"Account {state}: HTTP {resp.status_code}",
        )
        frappe.respond_as_web_page(
            _("Authorization failed"),
            _("Token exchange failed (HTTP {0}).").format(resp.status_code),
            indicator_color="red",
        )
        return

    account._store_tokens(resp.json())
    # save() so Password fields are encrypted into __Auth; ignore_permissions
    # because this callback runs as guest.
    account.save(ignore_permissions=True)
    frappe.db.commit()

    frappe.respond_as_web_page(
        _("Gmail account authorized"),
        _("{0} is now connected. You can close this window.").format(
            frappe.utils.escape_html(account.email_address)
        ),
        indicator_color="green",
    )
