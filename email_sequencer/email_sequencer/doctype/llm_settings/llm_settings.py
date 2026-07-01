# Copyright (c) 2026, Anyway Labs and contributors
# For license information, please see license.txt

import frappe
import requests
from frappe import _
from frappe.model.document import Document

GENERATE_CONTENT_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)


class LLMSettings(Document):
    def get_api_key(self):
        """Return the decrypted Gemini API key. Never log this value."""
        return self.get_password("gemini_api_key", raise_exception=False)

    @frappe.whitelist()
    def test_connection(self):
        """Trivial generateContent call to validate provider/model/key.

        Returns {"ok": bool, "message": str}. Secrets are never returned/logged.
        """
        api_key = self.get_api_key()
        if not api_key:
            return {"ok": False, "message": _("No Gemini API key configured.")}

        model = self.model or "gemini-2.5-flash"
        payload = {
            "contents": [
                {"role": "user", "parts": [{"text": "Reply with the single word: ok"}]}
            ],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 16},
        }
        try:
            resp = requests.post(
                GENERATE_CONTENT_URL.format(model=model),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key,
                },
                json=payload,
                timeout=30,
            )
        except requests.RequestException as e:
            return {"ok": False, "message": _("Network error: {0}").format(str(e))}

        if resp.status_code == 200:
            return {
                "ok": True,
                "message": _("Connection successful ({0}).").format(model),
            }

        detail = ""
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except Exception:
            detail = (resp.text or "")[:300]
        return {
            "ok": False,
            "message": _("HTTP {0}: {1}").format(resp.status_code, detail),
        }
