"""Shared text generation helper.

Order: Gemini first, then 【entity-NVIDIA¦canonical_name=NVIDIA】 NIM, Groq, and OpenRouter fallback.
All other modules keep calling generate_text() exactly as before.
"""

import json
import os
import re
import time
import requests

from .config import GEMINI_TEXT_FALLBACKS, GEMINI_TEXT_MODEL

try:
    from .config import GROQ_TEXT_MODELS, NVIDIA_TEXT_MODELS, OPENROUTER_TEXT_MODELS
except ImportError:
    NVIDIA_TEXT_MODELS = ["meta/llama-3.3-70b-instruct", "deepseek-ai/deepseek-v4-flash"]
    GROQ_TEXT_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
    OPENROUTER_TEXT_MODELS = ["openrouter/free"]

try:
    from .config import SITE_URL
except ImportError:
    SITE_URL = "https://www.socialkittools.com"

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_DISCOVERED_MODEL: str | None = None
_DISCOVERED_MODELS_CACHE: list[str] | None = None

def get_api_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY environment variable is not set. "
            "Add it to 【entity-GitHub¦canonical_name=GitHub】 Secrets or your local environment."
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

def _generate_with_gemini(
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

def _clean_fallback_text(text: str) -> str:
    """Remove one outer markdown fence if a fallback model adds it."""
    cleaned = (text or "").strip()
    fence = re.fullmatch(r"```(?:html|json|text)?\s*([\s\S]*?)```", cleaned, flags=re.I)
    if fence:
        return fence.group(1).strip()
    return cleaned

def _generate_openai_compatible(
    *,
    provider_name: str,
    env_name: str,
    base_url: str,
    models: list[str],
    prompt: str,
    system_instruction: str,
    temperature: float,
    response_mime_type: str,
    max_tokens: int,
    extra_headers: dict | None = None,
) -> str:
    """Call one OpenAI-compatible provider: NVIDIA, Groq, or OpenRouter."""
    api_key = (os.environ.get(env_name) or "").strip()
    if not api_key:
        raise RuntimeError(f"{env_name} is not set, skipping {provider_name}")

    system_text = system_instruction.strip()
    if response_mime_type == "application/json":
        json_rule = "Return only valid JSON. No markdown fence, no explanation before or after the JSON."
        system_text = f"{system_text}\n{json_rule}".strip()

    messages = []
    if system_text:
        messages.append({"role": "system", "content": system_text})
    messages.append({"role": "user", "content": prompt})

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)

    errors = []
    for model in models:
        for attempt in range(1, 3):
            try:
                print(f"[{provider_name}] Trying model {model}...")
                resp = requests.post(
                    f"{base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": model,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                    },
                    timeout=(15, 180),
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("error"):
                        errors.append(f"{model}: {str(data['error'])[:200]}")
                        print(f"[{provider_name}] Model {model} returned error: {str(data['error'])[:200]}")
                        break
                    choices = data.get("choices") or []
                    message = (choices[0].get("message") or {}) if choices else {}
                    content = message.get("content") or ""
                    if isinstance(content, list):
                        content = "".join(
                            part.get("text", "") if isinstance(part, dict) else str(part)
                            for part in content
                        )
                    text = _clean_fallback_text(content)
                    if text:
                        print(f"[{provider_name}] Success with model {model}")
                        return text
                    errors.append(f"{model}: empty response")
                    print(f"[{provider_name}] Model {model} returned empty text, trying next...")
                    break

                print(f"[{provider_name}] Model {model} returned {resp.status_code}: {resp.text[:200]}")
                errors.append(f"{model}: HTTP {resp.status_code}")
                if resp.status_code in (401, 403):
                    raise RuntimeError(
                        f"{provider_name} key rejected with HTTP {resp.status_code}. "
                        f"Check {env_name} secret value."
                    )
                if resp.status_code in (500, 502, 503, 504) and attempt == 1:
                    time.sleep(3)
                    continue
                break
            except requests.RequestException as exc:
                errors.append(f"{model}: {exc}")
                print(f"[{provider_name}] Model {model} request failed: {exc}")
                if attempt == 1:
                    time.sleep(3)
                    continue
                break

    raise RuntimeError(f"{provider_name} failed: {'; '.join(errors)}")

def generate_text(
    prompt: str,
    *,
    system_instruction: str = "",
    temperature: float = 0.8,
    response_mime_type: str = "text/plain",
    model: str = GEMINI_TEXT_MODEL,
    max_retries: int = 2,
) -> str:
    """Generate text: Gemini first, then NVIDIA, Groq, OpenRouter fallback."""
    errors = []

    try:
        return _generate_with_gemini(
            prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            response_mime_type=response_mime_type,
            model=model,
            max_retries=max_retries,
        )
    except Exception as exc:
        print(f"[fallback] Gemini failed, trying NVIDIA / Groq / OpenRouter: {exc}")
        errors.append(f"gemini: {exc}")

    providers = [
        {
            "provider_name": "nvidia",
            "env_name": "NVIDIA_API_KEY",
            "base_url": "https://integrate.api.nvidia.com/v1",
            "models": NVIDIA_TEXT_MODELS,
            "max_tokens": 8192,
        },
        {
            "provider_name": "groq",
            "env_name": "GROQ_API_KEY",
            "base_url": "https://api.groq.com/openai/v1",
            "models": GROQ_TEXT_MODELS,
            "max_tokens": 4096,
        },
        {
            "provider_name": "openrouter",
            "env_name": "OPENROUTER_API_KEY",
            "base_url": "https://openrouter.ai/api/v1",
            "models": OPENROUTER_TEXT_MODELS,
            "max_tokens": 8192,
            "extra_headers": {
                "HTTP-Referer": SITE_URL,
                "X-Title": "Social Kit Tools Auto Blogger",
            },
        },
    ]

    for provider in providers:
        try:
            return _generate_openai_compatible(
                prompt=prompt,
                system_instruction=system_instruction,
                temperature=temperature,
                response_mime_type=response_mime_type,
                **provider,
            )
        except Exception as exc:
            print(f"[fallback] {provider['provider_name']} failed: {exc}")
            errors.append(str(exc))

    raise RuntimeError("All text providers failed: " + " | ".join(errors))

def extract_json(raw_text: str) -> dict:
    """Parse JSON from model output, stripping optional markdown fences."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    return json.loads(cleaned)