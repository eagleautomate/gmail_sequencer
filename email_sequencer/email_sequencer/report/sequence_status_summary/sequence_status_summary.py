# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt

import frappe

STATUSES = [
    "Draft",
    "Active",
    "Paused",
    "Replied",
    "Bounced",
    "Completed",
    "Stopped",
    "Failed",
]


def execute(filters=None):
    filters = filters or {}
    columns = [
        {"label": "Status", "fieldname": "status", "fieldtype": "Data", "width": 180},
        {"label": "Count", "fieldname": "count", "fieldtype": "Int", "width": 120},
    ]

    where = []
    values = {}
    if filters.get("email_sequence"):
        where.append("email_sequence = %(email_sequence)s")
        values["email_sequence"] = filters["email_sequence"]
    if filters.get("gmail_account"):
        where.append("gmail_account = %(gmail_account)s")
        values["gmail_account"] = filters["gmail_account"]
    where_clause = ("where " + " and ".join(where)) if where else ""

    rows = frappe.db.sql(
        f"""
        select status, count(name) as count
        from `tabSequenced Email`
        {where_clause}
        group by status
        """,
        values,
        as_dict=True,
    )
    counts = {r["status"]: r["count"] for r in rows}

    data = [{"status": s, "count": counts.get(s, 0)} for s in STATUSES]
    return columns, data
