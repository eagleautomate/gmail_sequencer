# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt
"""Scheduler jobs for the email sequencer.

Wired in hooks.py:
  */15 * * * *  -> send_due_emails
  */20 * * * *  -> poll_replies_and_bounces
  daily         -> reset_daily_counters
"""

import random
import time

import frappe
from frappe.utils import add_to_date, now_datetime, today

from email_sequencer.email_sequencer import gmail
from email_sequencer.email_sequencer.gemini import generate_message

# How many due enrollments to consider per run.
BATCH_LIMIT = 25
# Hard cap on wall-clock time so a */15 cron never overlaps itself.
MAX_RUN_SECONDS = 8 * 60
# Extra jitter (minutes) added on top of a step's delay_days.
MAX_JITTER_MINUTES = 90


# ============================================================ SENDING =========
def send_due_emails():
    """Send any Active enrollments whose next_send_at has passed."""
    start = time.monotonic()
    names = frappe.get_all(
        "Sequenced Email",
        filters={
            "status": "Active",
            "is_processing": 0,
            "next_send_at": ("<=", now_datetime()),
        },
        order_by="next_send_at asc",
        limit=BATCH_LIMIT,
        pluck="name",
    )

    account_cache = {}
    for i, name in enumerate(names):
        if time.monotonic() - start > MAX_RUN_SECONDS:
            break

        account = _process_one(name, account_cache)

        # Optional inter-send pacing, budget-permitting, and not after the last.
        if account and i < len(names) - 1:
            low = max(0, account.min_gap_seconds or 0)
            high = max(low, account.max_gap_seconds or 0)
            gap = random.randint(low, high) if high else 0
            if gap and (time.monotonic() - start + gap) < MAX_RUN_SECONDS:
                time.sleep(gap)


def _get_account(cache, name):
    if name not in cache:
        cache[name] = frappe.get_doc("Gmail Account", name)
    return cache[name]


def _process_one(name, account_cache):
    """Claim, send, and always release the is_processing lock.

    Returns the Gmail Account doc if an email was actually sent, else None.
    """
    se = frappe.get_doc("Sequenced Email", name)
    if se.status != "Active" or se.is_processing:
        return None

    account = _get_account(account_cache, se.gmail_account)
    if not account.within_sending_window() or not account.under_daily_limit():
        return None

    # Claim it for idempotency: set the lock and commit before doing work.
    frappe.db.set_value("Sequenced Email", name, "is_processing", 1, update_modified=False)
    frappe.db.commit()

    sent = False
    try:
        se.reload()
        sent = _send_current_step(se, account)
    except Exception:
        frappe.log_error(
            title="send_due_emails: unexpected error",
            message=frappe.get_traceback(),
        )
    finally:
        frappe.db.set_value(
            "Sequenced Email", name, "is_processing", 0, update_modified=False
        )
        frappe.db.commit()

    return account if sent else None


def _first_step_subject(se):
    """Subject used for step 1, reused (as Re: ...) for threaded follow-ups."""
    return frappe.db.get_value(
        "Sequenced Email Log",
        {"sequenced_email": se.name, "step_no": 0},
        "subject",
        order_by="creation asc",
    )


def _send_current_step(se, account):
    """Generate + send the current step. Returns True on a successful send."""
    sequence = frappe.get_doc("Email Sequence", se.email_sequence)
    steps = sequence.steps or []
    idx = se.current_step or 0

    if idx >= len(steps):
        se.status = "Completed"
        se.save(ignore_permissions=True)
        frappe.db.commit()
        return False

    step = steps[idx]

    # Threading parameters.
    if idx == 0:
        thread_id = in_reply_to = references = None
    else:
        thread_id = se.thread_id
        in_reply_to = references = se.last_message_id_header

    # Pre-create a log row (populated then inserted as "Generated" before send).
    log = frappe.new_doc("Sequenced Email Log")
    log.sequenced_email = se.name
    log.email_sequence = se.email_sequence
    log.gmail_account = se.gmail_account
    log.step_no = idx
    log.step_label = step.step_label

    try:
        subject, body = generate_message(step, se, sequence)

        if idx == 0:
            send_subject = subject or step.subject or ""
        else:
            base = _first_step_subject(se) or step.subject or subject or ""
            send_subject = base if base.lower().startswith("re:") else f"Re: {base}"

        log.subject = send_subject
        log.body = body
        log.generated_by_llm = 1
        log.status = "Generated"
        log.insert(ignore_permissions=True)
        frappe.db.commit()  # cache the generation before attempting the send

        result = gmail.send_email(
            account,
            to=se.lead_email,
            subject=send_subject,
            body=body,
            thread_id=thread_id,
            in_reply_to=in_reply_to,
            references=references,
            unsubscribe_token=se.unsubscribe_token,
        )
    except Exception as e:
        _record_failure(se, log, e)
        return False

    # ---- Success path -----------------------------------------------------
    log.status = "Sent"
    log.gmail_message_id = result.get("gmail_message_id")
    log.gmail_thread_id = result.get("thread_id")
    log.message_id_header = result.get("message_id_header")
    log.sent_at = now_datetime()
    log.save(ignore_permissions=True)

    if result.get("thread_id"):
        se.thread_id = result["thread_id"]
    if result.get("message_id_header"):
        se.last_message_id_header = result["message_id_header"]
    se.last_sent_at = now_datetime()
    se.failure_count = 0

    if idx + 1 < len(steps):
        next_step = steps[idx + 1]
        se.current_step = idx + 1
        se.next_send_at = add_to_date(
            now_datetime(),
            days=(next_step.delay_days or 0),
            minutes=random.randint(0, MAX_JITTER_MINUTES),
        )
    else:
        se.status = "Completed"

    se.save(ignore_permissions=True)
    account.increment_sent()
    frappe.db.commit()
    return True


def _record_failure(se, log, error):
    """Flip the log to Failed, bump failure_count, auto-pause at 3."""
    message = str(error)[:1000]
    log.status = "Failed"
    log.error_log = message
    try:
        if log.name:
            log.save(ignore_permissions=True)
        else:
            log.insert(ignore_permissions=True)
    except Exception:
        frappe.log_error(title="Failed writing failure log", message=frappe.get_traceback())

    se.failure_count = (se.failure_count or 0) + 1
    if se.failure_count >= 3:
        se.status = "Failed"  # auto-pause; do NOT advance the step
    se.save(ignore_permissions=True)

    frappe.log_error(
        title=f"Sequenced email send failed: {se.name}",
        message=frappe.get_traceback(),
    )
    frappe.db.commit()


# ========================================================= POLLING ============
BOUNCE_FROM_HINTS = ("mailer-daemon", "postmaster")
BOUNCE_SUBJECT_HINTS = (
    "delivery status notification",
    "undelivered mail",
    "returned mail",
    "mail delivery failed",
    "failure notice",
)


def poll_replies_and_bounces():
    """Scan each enabled account's Gmail history for replies and bounces."""
    account_names = frappe.get_all(
        "Gmail Account", filters={"enabled": 1}, pluck="name"
    )
    for name in account_names:
        try:
            _poll_account(name)
        except Exception:
            frappe.log_error(
                title=f"poll_replies_and_bounces failed: {name}",
                message=frappe.get_traceback(),
            )


def _poll_account(name):
    account = frappe.get_doc("Gmail Account", name)

    # Seed history id on first run.
    if not account.last_history_id:
        hid = gmail.get_profile_history_id(account)
        if hid:
            account.db_set("last_history_id", str(hid), update_modified=False)
            frappe.db.commit()
        return

    messages, latest_history_id = gmail.list_history(account, account.last_history_id)

    if latest_history_id is None:
        # History id expired; reseed from the current mailbox state.
        hid = gmail.get_profile_history_id(account)
        if hid:
            account.db_set("last_history_id", str(hid), update_modified=False)
            frappe.db.commit()
        return

    for msg in messages:
        try:
            _handle_incoming(account, msg)
        except Exception:
            frappe.log_error(
                title="poll: message handling failed",
                message=frappe.get_traceback(),
            )

    if latest_history_id and str(latest_history_id) != str(account.last_history_id):
        account.db_set("last_history_id", str(latest_history_id), update_modified=False)
        frappe.db.commit()


def _handle_incoming(account, msg):
    thread_id = msg.get("threadId")
    if not thread_id:
        return

    se_name = frappe.db.get_value(
        "Sequenced Email",
        {"thread_id": thread_id, "status": "Active"},
        "name",
    )
    if not se_name:
        return

    meta = gmail.get_message_meta(account, msg["id"], headers=("From", "Subject"))
    label_ids = meta.get("label_ids") or []
    # Ignore our own outbound copies.
    if "SENT" in label_ids or "DRAFT" in label_ids:
        return

    from_header = (meta["headers"].get("from") or "").lower()
    subject = (meta["headers"].get("subject") or "").lower()

    if account.email_address.lower() in from_header:
        return

    se = frappe.get_doc("Sequenced Email", se_name)
    sequence = frappe.get_doc("Email Sequence", se.email_sequence)

    is_bounce = any(h in from_header for h in BOUNCE_FROM_HINTS) or any(
        h in subject for h in BOUNCE_SUBJECT_HINTS
    )

    if is_bounce:
        if sequence.stop_on_bounce:
            se.status = "Bounced"
            se.save(ignore_permissions=True)
            frappe.db.commit()
        return

    # A genuine human reply.
    if sequence.stop_on_reply:
        se.status = "Replied"
        se.reply_detected_on = now_datetime()
        se.save(ignore_permissions=True)
        frappe.db.commit()


# ==================================================== DAILY RESET =============
def reset_daily_counters():
    """Zero every account's sent_today and stamp counter_reset_on = today."""
    for name in frappe.get_all("Gmail Account", pluck="name"):
        frappe.db.set_value(
            "Gmail Account",
            name,
            {"sent_today": 0, "counter_reset_on": today()},
            update_modified=False,
        )
    frappe.db.commit()
