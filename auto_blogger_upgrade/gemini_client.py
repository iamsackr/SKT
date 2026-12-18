"""Shared LLM helper: Gemini first, then free Groq / NVIDIA / OpenRouter fallback.

Fixes from the 18-Dec-2026 log:
- Dead models (404) and quota-exhausted models (429) are remembered for the
  whole run, so they are not retried on every single call.
- No 5-second sleep on 429: daily quota does not refill in 5 seconds.
- Max 3 Gemini models per call, then it moves to the free fallback providers
  instead of trying 10+ Gemini models again and again.
"""

import json
import os
import re
import time

import requests

from .config import GEMINI_TEXT_FALLBACKS, GEMINI_TEXT_MODEL

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_DISCOVERED_MODEL: str | None = None
_DISCOVERED_MODELS_CACHE: list[str] | None = None
_DEAD_MODELS: set[str] = set()
_EXHAUSTED_MODELS: set[str] = set()
_DEAD_PROVIDER_MODELS: set[tuple[str, str]] = set()
_PROVIDER_COOLDOWN: dict[tuple[str, str], float] = {}
_WARNED_NO_FALLBACK = False

# Free OpenAI-compatible fallback providers, tried in this order.
# Model names can be changed from GitHub Secrets / env without code change:
# GROQ_MODEL, NVIDIA_MODEL, OPENROUTER_MODEL
_FALLBACK_PROVIDERS = [
    (
        "Groq",
        "GROQ_API_KEY",
        "https://api.groq.com/openai/v1/chat/completions",
        "GROQ_MODEL",
        ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.6-27b"],
    ),
    (
        "NVIDIA",
        "NVIDIA_API_KEY",
        "https://integrate.api.nvidia.com/v1/chat/completions",
        "NVIDIA_MODEL",
        ["z-ai/glm-5.3", "google/gemma-4-31b-it"],
    ),
    (
        "OpenRouter",
        "OPENROUTER_API_KEY",
        "https://openrouter.ai/api/v1/chat/completions",
        "OPENROUTER_MODEL",
        ["openrouter/free", "z-ai/glm-5.3:free", "nvidia/nemotron-3-ultra-550b-a55b:free"],
    ),
]


def get_api_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY environment variable is not set. "
            "Add it to GitHub Secrets or your local environment."
        )
    return key


def _discover_text_models(api_key: str) -> list[str]:
    """Query ListModels once per run to find available generateContent models."""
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


def _try_fallback_providers(prompt, system_instruction, temperature, response_mime_type):
    """Try Groq, then NVIDIA, then OpenRouter. Return text or None."""
    global _WARNED_NO_FALLBACK
    any_key = False
    messages = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({"role": "user", "content": prompt})

    for provider, env_key, url, model_env, default_models in _FALLBACK_PROVIDERS:
        api_key = (os.environ.get(env_key) or "").strip()
        if not api_key:
            continue
        any_key = True
        models = []
        env_model = (os.environ.get(model_env) or "").strip()
        if env_model:
            models.append(env_model)
        for m in default_models:
            if m not in models:
                models.append(m)

        for model in models:
            tag = (provider, model)
            if tag in _DEAD_PROVIDER_MODELS:
                continue
            if _PROVIDER_COOLDOWN.get(tag, 0) > time.time():
                continue
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
            if provider == "OpenRouter":
                headers["HTTP-Referer"] = "https://www.socialkittools.com"
                headers["X-Title"] = "Social Kit Tools"
            payload = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": 8192,
            }
            if response_mime_type == "application/json":
                payload["response_format"] = {"type": "json_object"}
            try:
                resp = requests.post(url, json=payload, headers=headers, timeout=(15, 120))
                if resp.status_code == 400 and "response_format" in payload:
                    payload.pop("response_format")
                    resp = requests.post(url, json=payload, headers=headers, timeout=(15, 120))
                if resp.status_code == 429:
                    print(f"[llm] {provider} {model} hit 429, cooldown 90s, trying next provider...")
                    _PROVIDER_COOLDOWN[tag] = time.time() + 90
                    continue
                if resp.status_code in (401, 403, 404, 410):
                    print(f"[llm] {provider} {model} returned {resp.status_code}, skipping this model for this run.")
                    _DEAD_PROVIDER_MODELS.add(tag)
                    continue
                if resp.status_code != 200:
                    print(f"[llm] {provider} {model} returned {resp.status_code}: {resp.text[:160]}")
                    continue
                choices = resp.json().get("choices") or []
                text = ""
                if choices:
                    msg = choices[0].get("message") or {}
                    text = (msg.get("content") or "").strip()
                    if not text and response_mime_type != "application/json":
                        text = (msg.get("reasoning_content") or "").strip()
                if text:
                    print(f"[llm] Generated via {provider} ({model})")
                    return text
            except requests.RequestException as exc:
                print(f"[llm] {provider} {model} warning: {exc}")
                continue

    if not any_key and not _WARNED_NO_FALLBACK:
        _WARNED_NO_FALLBACK = True
        print("[llm] WARNING: GROQ_API_KEY / NVIDIA_API_KEY / OPENROUTER_API_KEY not set. "
              "Add at least one free key in GitHub Secrets, otherwise only Gemini quota is available.")
    return None


def generate_text(
    prompt: str,
    *,
    system_instruction: str = "",
    temperature: float = 0.8,
    response_mime_type: str = "text/plain",
    model: str = GEMINI_TEXT_MODEL,
    max_retries: int = 2,
) -> str:
    """Call Gemini with smart fallback, then free Groq/NVIDIA/OpenRouter."""
    global _DISCOVERED_MODEL
    api_key = get_api_key()

    candidates = []
    for m in [_DISCOVERED_MODEL, model, *GEMINI_TEXT_FALLBACKS]:
        if m and m not in candidates and m not in _DEAD_MODELS and m not in _EXHAUSTED_MODELS:
            candidates.append(m)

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
    tried = 0
    for active_model in candidates:
        if tried >= 3:
            break
        tried += 1
        url = f"{_BASE_URL}/models/{active_model}:generateContent?key={api_key}"
        for attempt in range(1, max_retries + 1):
            try:
                resp = requests.post(url, json=payload, timeout=(15, 120))
                if resp.status_code == 404:
                    print(f"[gemini] Model {active_model} returned 404, removing it for this run.")
                    _DEAD_MODELS.add(active_model)
                    last_err = RuntimeError(f"Model {active_model} returned 404")
                    break
                if resp.status_code == 429:
                    print(f"[gemini] Model {active_model} quota exhausted (429), removing it for this run.")
                    _EXHAUSTED_MODELS.add(active_model)
                    last_err = RuntimeError(f"Model {active_model} returned 429")
                    break
                if resp.status_code in (500, 502, 503, 504):
                    last_err = RuntimeError(f"Gemini HTTP {resp.status_code}: {resp.text[:300]}")
                    if attempt < max_retries:
                        time.sleep(2 * attempt)
                        continue
                    break
                resp.raise_for_status()
                data = resp.json()
                cand = data.get("candidates") or []
                if not cand:
                    raise RuntimeError(f"Gemini returned no candidates: {data}")
                parts = cand[0].get("content", {}).get("parts") or []
                text = "".join(p.get("text", "") for p in parts).strip()
                if not text:
                    raise RuntimeError(f"Gemini returned empty text: {data}")
                _DISCOVERED_MODEL = active_model
                return text
            except requests.RequestException as exc:
                last_err = exc
                if attempt < max_retries:
                    time.sleep(2 * attempt)

    # Gemini quota finished / models dead: use free fallback providers.
    text = _try_fallback_providers(prompt, system_instruction, temperature, response_mime_type)
    if text:
        return text

    # Last chance only if no fallback key worked: try up to 2 discovered models.
    discovered = [m for m in _discover_text_models(api_key)
                  if m not in _DEAD_MODELS and m not in _EXHAUSTED_MODELS][:2]
    for active_model in discovered:
        url = f"{_BASE_URL}/models/{active_model}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=(15, 120))
            if resp.status_code == 404:
                _DEAD_MODELS.add(active_model)
                continue
            if resp.status_code == 429:
                _EXHAUSTED_MODELS.add(active_model)
                continue
            resp.raise_for_status()
            cand = resp.json().get("candidates") or []
            parts = cand[0].get("content", {}).get("parts") or [] if cand else []
            text = "".join(p.get("text", "") for p in parts).strip()
            if text:
                _DISCOVERED_MODEL = active_model
                return text
        except Exception as exc:
            last_err = exc

    raise RuntimeError(
        f"All LLM providers failed. Gemini: {last_err}. "
        "Check GROQ_API_KEY / NVIDIA_API_KEY / OPENROUTER_API_KEY in GitHub Secrets."
    )


def extract_json(raw_text: str) -> dict:
    """Parse JSON from model output, stripping optional markdown fences."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    return json.loads(cleaned)
