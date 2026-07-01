# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_to_date, now_datetime


class SequencedEmail(Document):
    # ---------------------------------------------------------------- hooks
    def validate(self):
        self._prevent_duplicate_enrollment()
        if not self.unsubscribe_token:
            self.unsubscribe_token = frappe.generate_hash(length=32)

    def _prevent_duplicate_enrollment(self):
        existing = frappe.db.exists(
            "Sequenced Email",
            {
                "lead_email": self.lead_email,
                "email_sequence": self.email_sequence,
                "name": ("!=", self.name or ""),
            },
        )
        if existing:
            frappe.throw(
                _("{0} is already enrolled in sequence {1}.").format(
                    self.lead_email, self.email_sequence
                )
            )

    # -------------------------------------------------------------- helpers
    def _sequence(self):
        return frappe.get_doc("Email Sequence", self.email_sequence)

    def _step(self, index, sequence=None):
        sequence = sequence or self._sequence()
        steps = sequence.steps or []
        if index < 0 or index >= len(steps):
            frappe.throw(_("Step {0} does not exist on this sequence.").format(index + 1))
        return steps[index]

    def _next_send_from_step(self, index, sequence=None):
        step = self._step(index, sequence)
        return add_to_date(now_datetime(), days=(step.delay_days or 0))

    # ----------------------------------------------------- button methods
    @frappe.whitelist()
    def activate(self):
        if self.status not in ("Draft", "Paused"):
            frappe.throw(_("Only Draft or Paused enrollments can be activated."))

        sequence = self._sequence()
        if not sequence.steps:
            frappe.throw(_("The selected sequence has no steps."))

        self.status = "Active"
        self.enrolled_on = now_datetime()
        self.current_step = 0
        self.failure_count = 0
        self.next_send_at = self._next_send_from_step(0, sequence)
        self.save()
        return {"ok": True, "next_send_at": str(self.next_send_at)}

    @frappe.whitelist()
    def pause(self):
        if self.status != "Active":
            frappe.throw(_("Only Active enrollments can be paused."))
        self.status = "Paused"
        self.save()
        return {"ok": True}

    @frappe.whitelist()
    def resume(self):
        if self.status != "Paused":
            frappe.throw(_("Only Paused enrollments can be resumed."))
        self.status = "Active"
        # Recompute the next send based on the current (not-yet-sent) step.
        self.next_send_at = self._next_send_from_step(self.current_step or 0)
        self.save()
        return {"ok": True, "next_send_at": str(self.next_send_at)}

    @frappe.whitelist()
    def preview_next_message(self):
        """Generate (but do not send) the current step's message."""
        from email_sequencer.email_sequencer.gemini import generate_message

        sequence = self._sequence()
        step = self._step(self.current_step or 0, sequence)
        subject, body = generate_message(step, self, sequence)
        return {"subject": subject, "body": body}

    @frappe.whitelist()
    def send_test_to_me(self, to):
        """Generate the current step and send it to `to` (not to the lead)."""
        from email_sequencer.email_sequencer.gemini import generate_message
        from email_sequencer.email_sequencer.gmail import send_email

        if not to:
            frappe.throw(_("Provide a recipient address."))

        sequence = self._sequence()
        step = self._step(self.current_step or 0, sequence)
        subject, body = generate_message(step, self, sequence)

        account = frappe.get_doc("Gmail Account", self.gmail_account)
        result = send_email(
            account,
            to=to,
            subject=subject or step.subject or _("(no subject)"),
            body=body,
            unsubscribe_token=self.unsubscribe_token,
        )
        return {
            "ok": True,
            "message": _("Test sent to {0} (message id {1}).").format(
                to, result.get("gmail_message_id")
            ),
        }
