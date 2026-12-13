"""Shared Google Gemini REST API helper."""

import json
import os
import re
import time
import requests

from .config import GEMINI_TEXT_MODEL

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def get_api_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY environment variable is not set. "
            "Add it to GitHub Secrets or your local environment."
        )
    return key


def generate_text(
    prompt: str,
    *,
    system_instruction: str = "",
    temperature: float = 0.8,
    response_mime_type: str = "text/plain",
    model: str = GEMINI_TEXT_MODEL,
    max_retries: int = 3,
) -> str:
    """Call Gemini generateContent and return the text response."""
    api_key = get_api_key()
    url = f"{_BASE_URL}/models/{model}:generateContent?key={api_key}"

    payload: dict = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": response_mime_type,
        },
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(url, json=payload, timeout=90)
            if resp.status_code in (429, 500, 502, 503, 504):
                wait_s = min(30, 3 * attempt)
                time.sleep(wait_s)
                last_err = RuntimeError(f"Gemini HTTP {resp.status_code}: {resp.text[:300]}")
                continue
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini returned no candidates: {data}")
            parts = candidates[0].get("content", {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts).strip()
            if not text:
                raise RuntimeError(f"Gemini returned empty text: {data}")
            return text
        except requests.RequestException as exc:
            last_err = exc
            time.sleep(2 * attempt)

    raise RuntimeError(f"Gemini text generation failed after {max_retries} attempts: {last_err}")


def extract_json(raw_text: str) -> dict:
    """Parse JSON from model output, stripping optional markdown fences."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    return json.loads(cleaned)
