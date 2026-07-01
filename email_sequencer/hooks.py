app_name = "email_sequencer"
app_title = "Email Sequencer"
app_publisher = "Anyway Labs"
app_description = (
    "Automated, LLM-personalized cold-email sequencer sending through "
    "Gmail via the Gmail API (OAuth2)."
)
app_email = "mn@anywaylabs.ai"
app_license = "MIT"

# Note on naming: the project/repo is named `gmail_sequencer`, but the Frappe
# app package (and therefore every import path) is `email_sequencer`. All module
# references below use `email_sequencer.*`.

# ------------------------------------------------------------------------------
# Includes in <head>
# ------------------------------------------------------------------------------
# app_include_js = "/assets/email_sequencer/js/email_sequencer.js"

# ------------------------------------------------------------------------------
# Scheduler
# ------------------------------------------------------------------------------
scheduler_events = {
    "cron": {
        # Send any emails that are due, every 15 minutes.
        "*/15 * * * *": [
            "email_sequencer.tasks.send_due_emails",
        ],
        # Poll Gmail history for replies and bounces, every 20 minutes.
        "*/20 * * * *": [
            "email_sequencer.tasks.poll_replies_and_bounces",
        ],
    },
    "daily": [
        "email_sequencer.tasks.reset_daily_counters",
    ],
}

# ------------------------------------------------------------------------------
# Document dashboards (connections)
# ------------------------------------------------------------------------------
# Sequenced Email Log is surfaced on Sequenced Email via its own doctype JSON
# `links` section; see sequenced_email_log fixtures / sequenced_email.json.

# ------------------------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------------------------
fixtures = [
    {
        "dt": "Role",
        "filters": [["role_name", "in", ["Sequence Manager"]]],
    },
]

# ------------------------------------------------------------------------------
# Website route rules (unsubscribe landing handled by whitelisted API method)
# ------------------------------------------------------------------------------
# The unsubscribe endpoint is exposed via `email_sequencer.api.unsubscribe`
# (allow_guest) and reachable at /api/method/email_sequencer.api.unsubscribe
