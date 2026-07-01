# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt
"""Public (guest) endpoints for the email sequencer."""

import frappe
from frappe import _


@frappe.whitelist(allow_guest=True)
def unsubscribe(token=None):
    """One-click / link unsubscribe.

    Reachable at /api/method/email_sequencer.api.unsubscribe?token=...
    Sets the matching Sequenced Email to "Stopped" and shows a confirmation.
    Runs as guest: never reveal lead data or secrets.
    """
    if not token:
        return _page(
            _("Invalid link"),
            _("This unsubscribe link is missing its token."),
            "red",
        )

    name = frappe.db.get_value(
        "Sequenced Email", {"unsubscribe_token": token}, "name"
    )
    if not name:
        # Do not distinguish "already removed" from "invalid" to avoid probing.
        return _page(
            _("You're unsubscribed"),
            _("You will not receive further emails from this sequence."),
            "green",
        )

    # Unsubscribe is compliance-critical and must always succeed. Set the status
    # directly rather than loading + save()ing the whole doc, so an unrelated
    # validation issue (e.g. a since-deleted linked Gmail Account) can never
    # block an opt-out.
    current = frappe.db.get_value("Sequenced Email", name, "status")
    if current != "Stopped":
        frappe.db.set_value("Sequenced Email", name, "status", "Stopped")
        frappe.db.commit()

    return _page(
        _("You're unsubscribed"),
        _("You will not receive further emails from this sequence."),
        "green",
    )


def _page(title, message, indicator):
    frappe.respond_as_web_page(
        title,
        frappe.utils.escape_html(message),
        indicator_color=indicator,
    )
