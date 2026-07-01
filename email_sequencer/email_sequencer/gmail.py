# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt
"""Thin Gmail API client built on raw `requests`.

Every call obtains its bearer token via GmailAccount.get_valid_access_token(),
which transparently refreshes expired tokens. Tokens are never logged.
"""

import base64
from email.mime.text import MIMEText
from email.utils import formataddr

import frappe
import requests
from frappe.utils import get_url

GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
UNSUBSCRIBE_METHOD = "email_sequencer.api.unsubscribe"


def _auth_headers(account):
    token = account.get_valid_access_token()
    return {"Authorization": f"Bearer {token}"}


def _unsubscribe_url(token):
    return f"{get_url()}/api/method/{UNSUBSCRIBE_METHOD}?token={token}"


def _b64url(raw_bytes):
    return base64.urlsafe_b64encode(raw_bytes).decode("utf-8")


# ------------------------------------------------------------------ sending
def send_email(
    account,
    to,
    subject,
    body,
    thread_id=None,
    in_reply_to=None,
    references=None,
    unsubscribe_token=None,
):
    """Send a plain-text email through the Gmail API.

    Returns {gmail_message_id, thread_id, message_id_header}.
    """
    plain_body = body or ""
    unsubscribe_url = None
    if unsubscribe_token:
        unsubscribe_url = _unsubscribe_url(unsubscribe_token)
        # In-body unsubscribe link, as required for cold outreach compliance.
        plain_body = (
            f"{plain_body}\n\n---\n"
            f"If you'd prefer not to receive these emails, unsubscribe here: "
            f"{unsubscribe_url}"
        )

    message = MIMEText(plain_body, "plain", "utf-8")
    message["To"] = to
    message["From"] = formataddr((None, account.email_address))
    message["Subject"] = subject or ""

    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
        # References should chain; include the prior message id at minimum.
        message["References"] = references or in_reply_to

    if unsubscribe_token:
        mailto = f"mailto:{account.email_address}?subject=unsubscribe"
        message["List-Unsubscribe"] = f"<{mailto}>, <{unsubscribe_url}>"
        message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"

    payload = {"raw": _b64url(message.as_bytes())}
    if thread_id:
        payload["threadId"] = thread_id

    resp = requests.post(
        f"{GMAIL_BASE}/messages/send",
        headers={**_auth_headers(account), "Content-Type": "application/json"},
        json=payload,
        timeout=60,
    )
    if resp.status_code not in (200, 201):
        detail = _error_detail(resp)
        raise RuntimeError(f"Gmail send failed (HTTP {resp.status_code}): {detail}")

    sent = resp.json()
    message_id = sent.get("id")
    result_thread_id = sent.get("threadId")

    # Read back the RFC Message-ID header so follow-ups can thread correctly.
    message_id_header = None
    try:
        meta = get_message_meta(account, message_id, headers=("Message-ID",))
        message_id_header = meta.get("headers", {}).get("message-id")
    except Exception:
        # Non-fatal: threading degrades gracefully without the header.
        frappe.log_error(
            title="Gmail Message-ID read failed",
            message=f"message_id={message_id}",
        )

    return {
        "gmail_message_id": message_id,
        "thread_id": result_thread_id,
        "message_id_header": message_id_header,
    }


# ------------------------------------------------------------- history/poll
def list_history(account, start_history_id, history_types="messageAdded"):
    """Call users.history.list since start_history_id.

    Returns (added_messages, latest_history_id) where added_messages is a list
    of {"id", "threadId"} dicts.
    """
    added = []
    latest_history_id = start_history_id
    page_token = None

    while True:
        params = {
            "startHistoryId": start_history_id,
            "historyTypes": history_types,
        }
        if page_token:
            params["pageToken"] = page_token

        resp = requests.get(
            f"{GMAIL_BASE}/history",
            headers=_auth_headers(account),
            params=params,
            timeout=60,
        )
        if resp.status_code == 404:
            # historyId too old / expired; caller should reseed.
            return added, None
        if resp.status_code != 200:
            raise RuntimeError(
                f"Gmail history.list failed (HTTP {resp.status_code}): {_error_detail(resp)}"
            )

        data = resp.json()
        if data.get("historyId"):
            latest_history_id = data["historyId"]

        for record in data.get("history", []):
            for m in record.get("messagesAdded", []):
                msg = m.get("message") or {}
                if msg.get("id"):
                    added.append({"id": msg["id"], "threadId": msg.get("threadId")})

        page_token = data.get("nextPageToken")
        if not page_token:
            break

    return added, latest_history_id


def get_message_meta(account, message_id, headers=("From", "Subject")):
    """Fetch selected headers + threadId + labelIds for a message.

    Returns {"thread_id", "label_ids", "headers": {lowercased_name: value}}.
    """
    params = [("format", "metadata")]
    for h in headers:
        params.append(("metadataHeaders", h))

    resp = requests.get(
        f"{GMAIL_BASE}/messages/{message_id}",
        headers=_auth_headers(account),
        params=params,
        timeout=60,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Gmail get message failed (HTTP {resp.status_code}): {_error_detail(resp)}"
        )

    data = resp.json()
    header_map = {}
    for h in (data.get("payload", {}) or {}).get("headers", []):
        header_map[h.get("name", "").lower()] = h.get("value")

    return {
        "thread_id": data.get("threadId"),
        "label_ids": data.get("labelIds") or [],
        "headers": header_map,
    }


def get_profile_history_id(account):
    """Return the current mailbox historyId (users.getProfile)."""
    resp = requests.get(
        f"{GMAIL_BASE}/profile",
        headers=_auth_headers(account),
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Gmail getProfile failed (HTTP {resp.status_code}): {_error_detail(resp)}"
        )
    return resp.json().get("historyId")


def _error_detail(resp):
    try:
        return resp.json().get("error", {}).get("message", "")
    except Exception:
        return (resp.text or "")[:300]
