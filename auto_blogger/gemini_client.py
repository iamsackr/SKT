"""Shared Google Gemini REST API helper with automatic model fallback."""

import json
import os
import re
import time
import requests

from .config import GEMINI_TEXT_FALLBACKS, GEMINI_TEXT_MODEL

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_DISCOVERED_MODEL: str | None = None
_DISCOVERED_MODELS_CACHE: list[str] | None = None


def get_api_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY environment variable is not set. "
            "Add it to GitHub Secrets or your local environment."
        )
    return key


def _discover_text_models(api_key: str) -> list[str]:
    """Query ListModels once per run to find all available generateContent Gemini models."""
    global _DISCOVERED_MODELS_CACHE
    if _DISCOVERED_MODELS_CACHE is not None:
        return _DISCOVERED_MODELS_CACHE
    try:
        resp = requests.get(f"{_BASE_URL}/models?key={api_key}", timeout=20)
        if resp.status_code != 200:
            return []
        models = resp.json().get("models") or []
        flash_candidates = []
        other_candidates = []
        skip_terms = ("vision", "image", "tts", "audio", "embedding", "deep-research", "robotics", "computer-use")
        for m in models:
            name = (m.get("name") or "").replace("models/", "")
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods or "gemini" not in name.lower():
                continue
            if any(t in name.lower() for t in skip_terms):
                continue
            if "flash" in name.lower():
                flash_candidates.append(name)
            else:
                other_candidates.append(name)
        ordered = list(reversed(flash_candidates)) + other_candidates
        if ordered:
            print(f"[gemini] Discovered available models: {ordered[:4]}")
        _DISCOVERED_MODELS_CACHE = ordered
        return ordered
    except Exception:
        return []


def generate_text(
    prompt: str,
    *,
    system_instruction: str = "",
    temperature: float = 0.8,
    response_mime_type: str = "text/plain",
    model: str = GEMINI_TEXT_MODEL,
    max_retries: int = 2,
) -> str:
    """Call Gemini generateContent with automatic model fallback & 429 backoff."""
    global _DISCOVERED_MODEL
    api_key = get_api_key()

    candidates_to_try = []
    for m in [_DISCOVERED_MODEL, model, *GEMINI_TEXT_FALLBACKS]:
        if m and m not in candidates_to_try:
            candidates_to_try.append(m)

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
    discovered_added = False
    idx = 0
    while idx < len(candidates_to_try):
        active_model = candidates_to_try[idx]
        url = f"{_BASE_URL}/models/{active_model}:generateContent?key={api_key}"

        for attempt in range(1, max_retries + 1):
            try:
                resp = requests.post(url, json=payload, timeout=(15, 120))
                if resp.status_code == 404:
                    last_err = RuntimeError(f"Model {active_model} returned 404")
                    print(f"[gemini] Model {active_model} returned 404, trying next model...")
                    if not discovered_added:
                        discovered_added = True
                        for dm in _discover_text_models(api_key):
                            if dm not in candidates_to_try:
                                candidates_to_try.append(dm)
                    break
                if resp.status_code == 429:
                    last_err = RuntimeError(f"Model {active_model} returned 429: {resp.text[:200]}")
                    if not discovered_added:
                        discovered_added = True
                        for dm in _discover_text_models(api_key):
                            if dm not in candidates_to_try:
                                candidates_to_try.append(dm)
                    if attempt == 1:
                        print(f"[gemini] Model {active_model} hit 429, waiting 5s before next attempt...")
                        time.sleep(5)
                        continue
                    print(f"[gemini] Model {active_model} still 429, switching model...")
                    break
                if resp.status_code in (500, 502, 503, 504):
                    time.sleep(2 * attempt)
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
                _DISCOVERED_MODEL = active_model
                return text
            except requests.RequestException as exc:
                last_err = exc
                time.sleep(2 * attempt)
        idx += 1

    raise RuntimeError(f"Gemini text generation failed: {last_err}")


def extract_json(raw_text: str) -> dict:
    """Parse JSON from model output, stripping optional markdown fences."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    return json.loads(cleaned)
