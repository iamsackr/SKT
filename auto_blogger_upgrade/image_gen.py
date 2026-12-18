"""Generate & format topic-relevant 1920x1080 (16:9) Google Discover featured images.

Tier order:
    1. Gemini image model (stops whole tier on first 429, quota is shared by key)
    2. Free FLUX.1-schnell Hugging Face Space (no token first, that worked in logs)
    3. Pollinations free image
    4. Free FLUX.1-merged Hugging Face Space
    5. Local branded title card made with PIL (always works, publish never
     fails only because every free image service is down)

Removed dead tiers from old code:
    - Hugging Face InferenceClient (402 Payment Required in logs)
    - Hugging Face router models (410 deprecated in logs)
    - Dead Gemini image models gemini-2.0-flash-exp-image-generation and
    imagen-3.0-generate-002 (404 in logs)
"""

import base64
import hashlib
import io
import os
import re
import textwrap
import time
import urllib.parse
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont, ImageStat

from .config import DISCOVER_IMAGE_HEIGHT, DISCOVER_IMAGE_WIDTH, GEMINI_IMAGE_MODELS
from .gemini_client import get_api_key

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

def slugify(text: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "post").lower()).strip("-")
    return (slug[:max_len].strip("-")) or "trending-post"

def _fit_discover_image(img: Image.Image) -> Image.Image:
    """Center-crop and resize any image to exact Discover size from config."""
    img = img.convert("RGB")
    target_ratio = DISCOVER_IMAGE_WIDTH / DISCOVER_IMAGE_HEIGHT
    w, h = img.size
    current_ratio = w / max(1, h)

    if current_ratio > target_ratio:
        new_w = int(h * target_ratio)
        left = (w - new_w) // 2
        img = img.crop((left, 0, left + new_w, h))
    elif current_ratio < target_ratio:
        new_h = int(w / target_ratio)
        top = (h - new_h) // 2
        img = img.crop((0, top, w, top + new_h))

    return img.resize((DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), Image.Resampling.LANCZOS)

def _is_valid_image_bytes(data: bytes | None) -> bool:
    """True only if bytes are a real, reasonably large image."""
    if not data or len(data) < 15000:
        return False
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.width >= 640 and img.height >= 360
    except Exception:
        return False

def _discover_gemini_image_models(api_key: str) -> list[str]:
    """Find live image-capable Gemini models. Max 3, config model first."""
    found = list(GEMINI_IMAGE_MODELS)
    discovered = []
    try:
        resp = requests.get(f"{_BASE_URL}/models?key={api_key}", timeout=15)
        if resp.status_code == 200:
            for m in resp.json().get("models") or []:
                name = (m.get("name") or "").replace("models/", "")
                low = name.lower()
                methods = m.get("supportedGenerationMethods") or []
                if "image" not in low:
                    continue
                if any(t in low for t in ("imagen", "tts", "audio", "embedding")):
                    continue
                if methods and "generateContent" not in methods:
                    continue
                if name not in found and name not in discovered:
                    discovered.append(name)
    except Exception:
        pass
    # Prefer non-preview flash image models first
    discovered.sort(key=lambda n: ("preview" in n.lower(), "flash" not in n.lower()))
    for name in discovered:
        if len(found) >= 3:
            break
        found.append(name)
    return found

def _try_gemini_flash_image(prompt: str, model: str, api_key: str) -> tuple[bytes | None, int]:
    """Try one Gemini image model. Returns (image_bytes, http_status).

    No retry on 429. Caller stops the whole Gemini tier on 429 because
    every Gemini image model shares the same API key quota.
    """
    url = f"{_BASE_URL}/models/{model}:generateContent?key={api_key}"
    configs = [
        {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": "16:9"}},
        {"responseModalities": ["TEXT", "IMAGE"]},
    ]
    last_status = 0
    for gen_cfg in configs:
        payload = {
            "contents": [{"parts": [{"text": f"Create a wide 16:9 high-resolution editorial photograph: {prompt}"}]}],
            "generationConfig": gen_cfg,
        }
        try:
            resp = requests.post(url, json=payload, timeout=60)
        except requests.RequestException as exc:
            print(f"[image_gen] {model} request failed: {exc}")
            return None, 0
        last_status = resp.status_code
        if resp.status_code == 200:
            candidates = resp.json().get("candidates") or []
            for cand in candidates:
                for part in cand.get("content", {}).get("parts") or []:
                    inline = part.get("inlineData") or {}
                    if inline.get("data"):
                        return base64.b64decode(inline["data"]), 200
            print(f"[image_gen] {model} returned 200 but no image data")
            return None, 200
        print(f"[image_gen] {model} returned {resp.status_code}: {resp.text[:160]}")
        if resp.status_code == 400:
            continue
        return None, resp.status_code
    return None, last_status

def _call_gradio_image_space(space_base: str, data_payload: list, hf_token: str = "") -> bytes | None:
    """Invoke a Gradio 5 /gradio_api/call/infer Space and download the generated image."""
    import json as _json

    headers = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"}
    if hf_token:
        headers["Authorization"] = f"Bearer {hf_token}"
    try:
        call_resp = requests.post(
            f"{space_base}/gradio_api/call/infer",
            headers=headers,
            json={"data": data_payload},
            timeout=20,
        )
        if call_resp.status_code != 200:
            print(f"[image_gen] {space_base} call returned {call_resp.status_code}: {call_resp.text[:140]}")
            return None
        event_id = (call_resp.json() or {}).get("event_id")
        if not event_id:
            return None
        sse_headers = {"User-Agent": "Mozilla/5.0"}
        if hf_token:
            sse_headers["Authorization"] = f"Bearer {hf_token}"
        sse_resp = requests.get(
            f"{space_base}/gradio_api/call/infer/{event_id}",
            headers=sse_headers,
            timeout=90,
        )
        if sse_resp.status_code != 200:
            print(f"[image_gen] {space_base} SSE returned {sse_resp.status_code}")
            return None
        for line in sse_resp.text.splitlines():
            if line.startswith("data: "):
                try:
                    payload = _json.loads(line[6:])
                except Exception:
                    continue
                if isinstance(payload, list) and payload and isinstance(payload[0], dict):
                    file_url = payload[0].get("url")
                    if file_url:
                        img_resp = requests.get(file_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25)
                        if img_resp.status_code == 200 and len(img_resp.content) > 4000:
                            return img_resp.content
        print(f"[image_gen] {space_base} returned no image: {sse_resp.text[:200]}")
    except Exception as exc:
        print(f"[image_gen] {space_base} skipped: {exc}")
    return None

def _tokens_no_token_first() -> list[str]:
    """No-token first. In logs the Space failed with HF token and worked without."""
    hf_token = (os.environ.get("HF_TOKEN") or "").strip()
    return ["", hf_token] if hf_token else [""]

def _try_flux_schnell_space(prompt: str, seed_key: str) -> bytes | None:
    """Free original FLUX.1-schnell AI image via Hugging Face Gradio Space."""
    seed = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16) % 2147483647
    for tok in _tokens_no_token_first():
        img = _call_gradio_image_space(
            "https://black-forest-labs-flux-1-schnell.hf.space",
            [prompt[:450], seed, False, 1280, 720, 4],
            hf_token=tok,
        )
        if _is_valid_image_bytes(img):
            return img
    return None

def _try_flux_merged_space(prompt: str, seed_key: str) -> bytes | None:
    """Backup free FLUX.1-merged AI image via Hugging Face Gradio Space."""
    seed = int(hashlib.sha256((seed_key + "-m").encode("utf-8")).hexdigest()[:8], 16) % 2147483647
    for tok in _tokens_no_token_first():
        img = _call_gradio_image_space(
            "https://multimodalart-flux-1-merged.hf.space",
            [prompt[:450], seed, False, 1280, 720, 3.5, 8],
            hf_token=tok,
        )
        if _is_valid_image_bytes(img):
            return img
    return None

def _try_pollinations_image(prompt: str, seed_key: str) -> bytes | None:
    """Free original topic-specific 16:9 AI editorial image."""
    seed = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)
    short_prompt = re.sub(r"\s+", " ", (prompt or "")).strip()[:300]
    encoded = urllib.parse.quote(short_prompt)
    for model in ("flux", "turbo"):
        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?width=1280&height=760&model={model}&nologo=true&seed={seed}"
        )
        for attempt in range(2):
            try:
                resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(10, 45))
                if (
                    resp.status_code == 200
                    and resp.headers.get("content-type", "").startswith("image/")
                    and _is_valid_image_bytes(resp.content)
                ):
                    raw_img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                    if raw_img.height > 400:
                        raw_img = raw_img.crop((0, 0, raw_img.width, raw_img.height - 40))
                    buf = io.BytesIO()
                    raw_img.save(buf, format="JPEG", quality=92)
                    return buf.getvalue()
                print(f"[image_gen] Pollinations ({model}) returned {resp.status_code} ({len(resp.content)} bytes)")
                if resp.status_code in (429, 502, 503, 504) and attempt == 0:
                    time.sleep(3)
                    continue
                break
            except Exception as exc:
                print(f"[image_gen] Pollinations ({model}) fallback warning: {exc}")
                if attempt == 0:
                    time.sleep(2)
                    continue
                break
    return None

_BRAND_CONFIG = [
    ("whatsapp", "WhatsApp", ((8, 28, 22), (37, 211, 102), (18, 140, 126))),
    ("chatgpt", "ChatGPT", ((12, 24, 24), (16, 163, 127), (52, 211, 153))),
    ("openai", "OpenAI", ((12, 20, 30), (16, 163, 127), (56, 189, 248))),
    ("gpt-", "ChatGPT", ((12, 24, 24), (16, 163, 127), (52, 211, 153))),
    ("gemini", "Gemini_(chatbot)", ((15, 18, 42), (66, 133, 244), (168, 85, 247))),
    ("youtube", "YouTube", ((24, 12, 18), (255, 0, 0), (220, 38, 38))),
    ("instagram", "Instagram", ((32, 12, 34), (236, 72, 153), (245, 158, 11))),
    ("tiktok", "TikTok", ((10, 16, 28), (0, 242, 234), (255, 0, 80))),
    ("facebook", "Facebook", ((12, 22, 44), (24, 119, 242), (59, 130, 246))),
    ("snapchat", "Snapchat", ((28, 26, 10), (255, 252, 0), (245, 158, 11))),
    ("claude", "Claude_(language_model)", ((28, 20, 14), (217, 119, 87), (245, 158, 11))),
    ("anthropic", "Anthropic", ((28, 20, 14), (217, 119, 87), (245, 158, 11))),
    ("nvidia", "Nvidia", ((12, 24, 14), (118, 185, 0), (34, 197, 94))),
    ("apple", "Apple_Inc.", ((18, 20, 26), (148, 163, 184), (56, 189, 248))),
    ("microsoft", "Microsoft", ((14, 22, 36), (0, 164, 239), (127, 186, 0))),
    ("google", "Google", ((16, 22, 38), (66, 133, 244), (52, 168, 83))),
    ("meta ", "Meta_Platforms", ((12, 22, 44), (0, 129, 251), (56, 189, 248))),
    ("reddit", "Reddit", ((30, 14, 12), (255, 69, 0), (251, 146, 60))),
    ("telegram", "Telegram_(software)", ((10, 22, 36), (38, 165, 228), (56, 189, 248))),
    ("【entity-discord¦canonical_name=Discord】", "【entity-Discord¦canonical_name=Discord】", ((18, 18, 42), (88, 101, 242), (139, 92, 246))),
    ("twitter", "Twitter", ((12, 16, 24), (56, 189, 248), (148, 163, 184))),
]

def _detect_brand_theme(text: str):
    low = f" {(text or '').lower()} "
    for key, wiki_page, palette in _BRAND_CONFIG:
        if key in low:
            return wiki_page, palette
    return None, ((15, 23, 42), (139, 92, 246), (56, 189, 248))

def _load_font(size: int, bold: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()

def _build_rich_visual_prompt(prompt: str, title: str, platform: str) -> str:
    """Ensure the image generator always receives a detailed, title-matched 16:9 editorial prompt."""
    clean_prompt = re.sub(r"\s+", " ", (prompt or "")).strip()
    clean_title = re.sub(r"\s+", " ", (title or "")).strip()
    wiki_page, _palette = _detect_brand_theme((clean_title + " " + clean_prompt))
    brand_line = ""
    if wiki_page:
        brand_line = (
            f" Include the official {wiki_page.replace('_', ' ')} logo clearly and recognizably "
            f"somewhere in the thumbnail (on a device screen, sign, badge, or product) so the "
            f"brand is instantly identifiable, as part of the scene rather than a watermark."
        )
    if clean_prompt and len(clean_prompt) >= 60:
        base = clean_prompt
        if clean_title and clean_title.lower().split()[0] not in clean_prompt.lower():
            base = f"Editorial visual concept for '{clean_title}': {clean_prompt}"
    else:
        base = (
            f"Striking editorial cover scene representing '{clean_title or clean_prompt}', "
            f"featuring sleek modern technology hardware, dramatic rim lighting, rich atmospheric glow, "
            f"and a bold foreground focal object on a clean dark studio surface"
        )
    return (
        f"{base}{brand_line}. Shot on 50mm f/1.8 lens, shallow depth of field, crisp detail, "
        "high-contrast Wired and The Verge magazine cover photography, 16:9 widescreen, "
        "strictly no readable body text, no watermarks."
    )

def _is_meaningful_image(img: Image.Image) -> bool:
    """Reject blank, solid-color, or nearly featureless images."""
    small = img.convert("RGB").resize((64, 36))
    stat = ImageStat.Stat(small)
    return max(stat.stddev) >= 12.0

def _make_local_title_card(title: str, prompt: str, platform: str) -> bytes:
    """Last-resort branded title card. Always works, no API needed."""
    width, height = DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT
    _wiki, palette = _detect_brand_theme(f"{title} {prompt}")
    dark = (8, 12, 26)
    end = tuple(int(v * 0.5) for v in palette[1])

    img = Image.new("RGB", (width, height), dark)
    draw = ImageDraw.Draw(img)
    for x in range(width):
        t = x / max(1, width - 1)
        color = tuple(int(dark[i] + (end[i] - dark[i]) * t) for i in range(3))
        draw.line([(x, 0), (x, height)], fill=color)

    # Decorative circles on the right side
    draw.ellipse([width - 620, -220, width + 220, 620], outline=palette[2], width=8)
    draw.ellipse([width - 460, -60, width + 60, 460], outline=palette[1], width=5)
    draw.ellipse([width - 300, height - 320, width + 140, height + 120], outline=palette[2], width=6)

    label = (platform or "Latest Tech").strip().upper()[:40]
    draw.text((120, 170), label, font=_load_font(44, bold=True), fill=palette[2])
    draw.rectangle([120, 245, 320, 263], fill=palette[2])

    title_text = re.sub(r"\s+", " ", (title or prompt or "Latest Tech Update")).strip()
    lines = textwrap.wrap(title_text, width=26)[:5]
    font_size, line_height = 92, 112
    if len(lines) > 4:
        lines = textwrap.wrap(title_text, width=32)[:6]
        font_size, line_height = 74, 92
    title_font = _load_font(font_size, bold=True)
    y = 320
    for line in lines:
        draw.text((120, y), line, font=title_font, fill=(255, 255, 255))
        y += line_height

    draw.text((120, height - 115), "Social Kit Tools", font=_load_font(48, bold=True), fill=(226, 232, 240))

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()

def generate_discover_image(prompt: str, slug: str, platform: str, out_dir: Path, title: str = "") -> Path:
    """Generate and save a 1920x1080 JPEG image, returning its local file path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}.jpg"

    img_bytes = None
    full_prompt = _build_rich_visual_prompt(prompt, title, platform)

    # Tier 1: Gemini image models. Stop whole tier on first 429.
    try:
        api_key = get_api_key()
        for model in _discover_gemini_image_models(api_key):
            candidate, status = _try_gemini_flash_image(full_prompt, model, api_key)
            if _is_valid_image_bytes(candidate):
                img_bytes = candidate
                print(f"[image_gen] Generated via Gemini model: {model}")
                break
            if status == 429:
                print("[image_gen] Gemini image quota finished (429), skipping other Gemini image models")
                break
    except Exception as exc:
        print(f"[image_gen] Gemini image generation skipped: {exc}")

    # Tier 2: Free FLUX.1-schnell Space (worked in logs)
    if not img_bytes:
        img_bytes = _try_flux_schnell_space(full_prompt, slug)
        if img_bytes:
            print("[image_gen] Generated original AI image via FLUX.1-schnell Space.")

    # Tier 3: Pollinations free image
    if not img_bytes:
        img_bytes = _try_pollinations_image(full_prompt, slug)
        if img_bytes:
            print("[image_gen] Generated original Full HD 1920x1080 image via Pollinations.")

    # Tier 4: Backup FLUX.1-merged Space
    if not img_bytes:
        img_bytes = _try_flux_merged_space(full_prompt, slug)
        if img_bytes:
            print("[image_gen] Generated original AI image via FLUX.1-merged Space.")

    # Tier 5: Local branded title card, always works
    if not img_bytes:
        print("[image_gen] All AI image tiers failed, using local branded title card")
        img_bytes = _make_local_title_card(title, prompt, platform)

    img = Image.open(io.BytesIO(img_bytes))
    img = _fit_discover_image(img)
    if not _is_meaningful_image(img):
        print("[image_gen] Image looked blank, replacing with local branded title card")
        img = _fit_discover_image(Image.open(io.BytesIO(_make_local_title_card(title, prompt, platform))))

    img.save(out_path, format="JPEG", quality=90, optimize=True)
    return out_path

def build_public_image_url(rel_repo_path: str) -> str:
    """Build a public CDN/raw URL for an image committed to the GitHub repository."""
    repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    branch = (os.environ.get("GITHUB_REF_NAME") or "main").strip()
    clean_rel = rel_repo_path.replace("\\", "/").lstrip("/")
    if repo:
        return f"https://cdn.jsdelivr.net/gh/{repo}@{branch}/{clean_rel}"
    return clean_rel