# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt
"""Gemini text generation for personalized sequence messages.

All HTTP is done with raw `requests`; no heavy SDK dependency. Secrets (the API
key) are never logged.
"""

import json
import re

import frappe
import requests
from frappe import _

GENERATE_CONTENT_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

# Personalization fields copied from a Sequenced Email into the prompt's JSON block.
PERSONALIZATION_FIELDS = (
    "first_name",
    "last_name",
    "company",
    "job_title",
    "linkedin_url",
    "persona",
    "custom_notes",
    "lead_email",
)

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def _lead_context(sequenced_email):
    data = {}
    for field in PERSONALIZATION_FIELDS:
        value = sequenced_email.get(field)
        if value:
            data[field] = value
    return data


def _needs_subject(step, sequenced_email, sequence):
    """First email always needs a subject; later steps only if flagged."""
    if step.get("generate_subject"):
        return True
    # `step_no == 1` in the spec == the first (0-based current_step 0) step.
    if (sequenced_email.get("current_step") or 0) == 0:
        return True
    # Fallback: is this literally the first step of the sequence?
    steps = sequence.steps or []
    return bool(steps) and steps[0].name == step.name


def _build_prompt(step, sequenced_email, sequence, settings, need_subject):
    lead_json = json.dumps(_lead_context(sequenced_email), indent=2, ensure_ascii=False)

    parts = []
    if settings.system_instruction:
        parts.append(settings.system_instruction.strip())
    if sequence.base_context:
        parts.append("BASE CONTEXT:\n" + sequence.base_context.strip())
    parts.append("STEP INSTRUCTIONS:\n" + (step.prompt or "").strip())
    parts.append("LEAD DETAILS (JSON):\n" + lead_json)

    if need_subject:
        parts.append(
            "Return STRICT JSON only, no markdown fences, of the exact shape:\n"
            '{"subject": "...", "body": "..."}\n'
            "The body must be plain text (no HTML). Do not include a signature "
            "block unless asked."
        )
    else:
        parts.append(
            "Return STRICT JSON only, no markdown fences, of the exact shape:\n"
            '{"body": "..."}\n'
            "The body must be plain text (no HTML)."
        )
    return "\n\n".join(parts)


def _extract_text(response_json):
    """Pull the model text out of a generateContent response, defensively."""
    candidates = response_json.get("candidates") or []
    if not candidates:
        feedback = response_json.get("promptFeedback") or {}
        reason = feedback.get("blockReason") or "no candidates returned"
        raise ValueError(f"Gemini returned no content ({reason}).")

    content = candidates[0].get("content") or {}
    parts = content.get("parts") or []
    text = "".join(p.get("text", "") for p in parts).strip()
    if not text:
        finish = candidates[0].get("finishReason") or "empty"
        raise ValueError(f"Gemini returned empty text (finishReason={finish}).")
    return text


def _parse_json_message(text, need_subject):
    """Strip fences, json.loads, and fall back gracefully to raw body."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        # Remove leading/trailing code fences if the model added them anyway.
        cleaned = _FENCE_RE.sub("", cleaned).strip()

    subject = None
    body = None
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            subject = data.get("subject")
            body = data.get("body")
    except (ValueError, TypeError):
        # Not JSON: treat the whole payload as the body.
        body = cleaned

    if not body:
        body = cleaned

    if need_subject and not subject:
        # Derive a minimal subject from the first line if the model omitted it.
        subject = (body.splitlines() or [""])[0][:120].strip() or None

    return subject, body


def generate_message(step, sequenced_email, sequence):
    """Generate (subject, body) for `step`. Raises on hard failure.

    `subject` is None when the step does not need one (threaded follow-ups).
    """
    settings = frappe.get_cached_doc("LLM Settings")
    api_key = settings.get_password("gemini_api_key", raise_exception=False)
    if not api_key:
        frappe.throw(_("No Gemini API key configured in LLM Settings."))

    need_subject = _needs_subject(step, sequenced_email, sequence)
    prompt = _build_prompt(step, sequenced_email, sequence, settings, need_subject)
    model = settings.model or "gemini-2.5-flash"

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": settings.temperature if settings.temperature is not None else 0.7,
            "maxOutputTokens": settings.max_output_tokens or 1024,
            "responseMimeType": "application/json",
        },
    }

    try:
        resp = requests.post(
            GENERATE_CONTENT_URL.format(model=model),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            json=payload,
            timeout=60,
        )
    except requests.RequestException as e:
        raise RuntimeError(f"Gemini request failed: {e}")

    if resp.status_code != 200:
        detail = ""
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except Exception:
            detail = (resp.text or "")[:300]
        raise RuntimeError(f"Gemini HTTP {resp.status_code}: {detail}")

    text = _extract_text(resp.json())
    return _parse_json_message(text, need_subject)
