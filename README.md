# Gmail Sequencer (`email_sequencer`)

An automated, LLM-personalized **cold-email sequencer** for Frappe v15/v16. It
sends through **Gmail via the Gmail API** (OAuth2 — not SMTP), personalizes each
message with **Google Gemini**, threads follow-ups, and automatically stops on
replies and bounces.

> **Naming:** the project/repo is `gmail_sequencer`, but the installable Frappe
> app package is **`email_sequencer`** (all import paths and the `bench` app name
> use `email_sequencer`). Install with `bench get-app` pointed at this repo and
> `bench install-app email_sequencer`.

---

## What it does

- **Sequences** with ordered steps, per-step delays, and per-step LLM prompts.
- **Per-lead enrollment** (`Sequenced Email`) carrying personalization fields.
- **LLM generation** per step via Gemini `generateContent` (strict-JSON output).
- **Gmail API sending** with correct RFC threading (`In-Reply-To`/`References`,
  `threadId`), `List-Unsubscribe` header + one-click endpoint.
- **Reply / bounce detection** via `users.history.list` polling.
- **Sending guardrails**: daily limits, sending windows, weekend skip,
  randomized gaps, and idempotent claim locks so a job never double-sends.

---

## Architecture

| Piece | Path |
| --- | --- |
| Hooks / scheduler | `email_sequencer/hooks.py` |
| Scheduler jobs | `email_sequencer/tasks.py` |
| Unsubscribe endpoint | `email_sequencer/api.py` |
| Gemini client | `email_sequencer/email_sequencer/gemini.py` |
| Gmail client | `email_sequencer/email_sequencer/gmail.py` |
| DocTypes | `email_sequencer/email_sequencer/doctype/*` |

DocTypes (module **Email Sequencer**): `LLM Settings` (single),
`Gmail Account`, `Email Sequence` + `Email Sequence Step` (child),
`Sequenced Email`, `Sequenced Email Log`.

### Scheduler
- `*/15 * * * *` → `email_sequencer.tasks.send_due_emails`
- `*/20 * * * *` → `email_sequencer.tasks.poll_replies_and_bounces`
- `daily` → `email_sequencer.tasks.reset_daily_counters`

---

## Install

```bash
cd frappe-bench
bench get-app email_sequencer /path/to/gmail_sequencer   # this repo
bench --site your.site install-app email_sequencer
bench --site your.site migrate
```

Only dependency is `requests` (already shipped with Frappe). `google-auth` is
**not** required — all OAuth/token flows use raw `requests`.

---

## Setup

### 1. Create the Google Cloud OAuth client

1. In <https://console.cloud.google.com/> create (or pick) a project.
2. **APIs & Services → Library →** enable the **Gmail API**.
3. **APIs & Services → OAuth consent screen**: configure an app, add the scopes
   `https://www.googleapis.com/auth/gmail.send` and
   `https://www.googleapis.com/auth/gmail.readonly`, and add your sending
   Gmail address(es) as **test users** (while the app is in Testing).
4. **APIs & Services → Credentials → Create Credentials → OAuth client ID →
   Web application**.
5. Under **Authorized redirect URIs** add **exactly**:

   ```
   https://YOUR-FRAPPE-DOMAIN/api/method/email_sequencer.email_sequencer.doctype.gmail_account.gmail_account.oauth_callback
   ```

   This must byte-for-byte match `get_url()` on your site (scheme + host, no
   trailing slash). For local dev that is typically
   `http://localhost:8000/api/method/...`.
6. Copy the **Client ID** and **Client Secret**.

### 2. Authorize a Gmail Account

1. **Gmail Account → New**: set `email_address`, paste `client_id` and
   `client_secret`, keep **Enabled** checked.
2. Save, then click **Authorize with Google**. Complete the consent screen in
   the new tab (you'll be asked for offline access — approve it).
3. On success the callback stores the `refresh_token`, `access_token`, and
   `token_expiry`. All later Gmail calls auto-refresh the access token.
4. Click **Send Test Email** to confirm sending works end-to-end.

Tune `daily_send_limit`, `window_start`/`window_end`, `send_on_weekends`, and
`min_gap_seconds`/`max_gap_seconds` per account.

### 3. Set the Gemini key

1. Get a key from <https://aistudio.google.com/apikey>.
2. **LLM Settings**: paste `gemini_api_key`, set `model`
   (default `gemini-2.5-flash`), `temperature`, `max_output_tokens`, and a
   global `system_instruction` (persona/guardrails prepended to every prompt).
3. Click **Test Connection**.

### 4. Build a sequence

1. **Email Sequence → New**: name it, write `base_context` (shared background
   about your offer), set `stop_on_reply` / `stop_on_bounce`.
2. Add **Steps** (ordered by row):
   - `delay_days` — days after the previous step (or enrollment for step 1).
   - `subject` — used for step 1 threading; leave blank + check
     **Generate Subject** to let the LLM write it.
   - `prompt` — the per-step instruction to the LLM.
3. Set **Status = Active**.

### 5. Enroll + activate leads

1. **Sequenced Email → New**: fill `lead_email` + personalization fields
   (`first_name`, `company`, `job_title`, `persona`, `custom_notes`, …), pick
   the `email_sequence` and `gmail_account`. Save.
2. Use **Preview Next Message** to see what the LLM will generate, or
   **Send Test To Me** to mail yourself the current step.
3. Click **Activate**. The row becomes `Active`, `next_send_at` is scheduled
   from step 1's delay, and the scheduler takes over.

Buttons: **Activate**, **Pause**, **Resume**, **Preview Next Message**,
**Send Test To Me**. State (`current_step`, `next_send_at`, `thread_id`, …) is
read-only and managed by the jobs. Every generation/send is recorded in
**Sequenced Email Log** (visible under *Connections* on the enrollment).

### Dashboard
- **Report:** *Sequence Status Summary* (counts by status, filterable by
  sequence/account).
- **Number Card:** *Active Sequenced Emails* — add it to any workspace.

---

## Deliverability: SPF / DKIM / DMARC + warm-up ⚠️

Sending through the Gmail API authenticates as your Google account, but cold
outreach at volume still needs domain hygiene or you **will** land in spam or
get the account throttled/suspended:

- **SPF** — publish an SPF record authorizing Google
  (`v=spf1 include:_spf.google.com ~all`) for the sending domain.
- **DKIM** — enable DKIM in Google Workspace (Admin → Apps → Gmail →
  Authenticate email) and publish the generated key.
- **DMARC** — publish a DMARC record (start at `p=none` to monitor, then tighten).
- **Domain / IP warm-up** — ramp volume slowly (start well under
  `daily_send_limit`, e.g. 10–20/day, increasing over weeks). Keep bounce and
  spam rates low. Prefer a **separate domain** for cold outreach so a
  reputation hit never touches your primary domain.
- **Compliance** — cold email is regulated (CAN-SPAM / GDPR / CASL). The app
  adds a `List-Unsubscribe` header and an in-body unsubscribe link that stops
  the sequence immediately; honor opt-outs and identify yourself. Only email
  people you're permitted to contact.

Google's own per-account send caps still apply on top of this app's
`daily_send_limit`; keep the app limit comfortably below them.

---

## Security notes

- All secrets (`gemini_api_key`, `client_secret`, `refresh_token`,
  `access_token`) use the **Password** fieldtype and are stored encrypted in
  Frappe's `__Auth` table — never in plaintext.
- Tokens and keys are **never logged** and never returned to the browser.
- The OAuth callback and unsubscribe endpoint run as guest and reveal no
  lead data or secrets.

## Permissions

- **System Manager** — full access.
- **Sequence Manager** (shipped as a fixture role) — manage accounts,
  sequences, and enrollments; read-only on logs.
