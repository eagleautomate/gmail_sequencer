# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class EmailSequence(Document):
    def validate(self):
        if not self.steps:
            return
        # Keep idx contiguous / ordered as displayed.
        for i, step in enumerate(self.steps):
            step.idx = i + 1
        if self.status == "Active" and not self.steps:
            frappe.throw(_("An active sequence needs at least one step."))
