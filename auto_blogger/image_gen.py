"""Generate & format topic-relevant 1200x675 (16:9) Google Discover featured images."""

import base64
import hashlib
import io
import os
import re
import textwrap
import urllib.parse
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .config import DISCOVER_IMAGE_HEIGHT, DISCOVER_IMAGE_WIDTH, GEMINI_IMAGE_MODELS
from .gemini_client import get_api_key

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def slugify(text: str, max_len: int = 60) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "post").lower()).strip("-")
    return (slug[:max_len].strip("-")) or "trending-post"


def _fit_discover_1200x675(img: Image.Image) -> Image.Image:
    """Center-crop and resize any image to exact 1200x675 RGB."""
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


def _discover_gemini_image_models(api_key: str) -> list[str]:
    """Find image-capable models on the user's Gemini API key."""
    found = list(GEMINI_IMAGE_MODELS)
    try:
        resp = requests.get(f"{_BASE_URL}/models?key={api_key}", timeout=15)
        if resp.status_code == 200:
            for m in resp.json().get("models") or []:
                name = (m.get("name") or "").replace("models/", "")
                low = name.lower()
                if ("imagen" in low or "image" in low) and name not in found:
                    found.append(name)
    except Exception:
        pass
    return found


def _try_imagen_predict(prompt: str, model: str, api_key: str) -> bytes | None:
    url = f"{_BASE_URL}/models/{model}:predict?key={api_key}"
    payload = {
        "instances": [{"prompt": prompt}],
        "parameters": {"sampleCount": 1, "aspectRatio": "16:9"},
    }
    resp = requests.post(url, json=payload, timeout=60)
    if resp.status_code != 200:
        print(f"[image_gen] {model} returned {resp.status_code}")
        return None
    preds = resp.json().get("predictions") or []
    if preds and preds[0].get("bytesBase64Encoded"):
        return base64.b64decode(preds[0]["bytesBase64Encoded"])
    return None


def _try_gemini_flash_image(prompt: str, model: str, api_key: str) -> bytes | None:
    url = f"{_BASE_URL}/models/{model}:generateContent?key={api_key}"
    configs = [
        {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": "16:9"}},
        {"responseModalities": ["TEXT", "IMAGE"]},
        {"responseModalities": ["IMAGE"]},
    ]
    for gen_cfg in configs:
        payload = {
            "contents": [{"parts": [{"text": f"Create a wide 16:9 high-resolution editorial photograph: {prompt}"}]}],
            "generationConfig": gen_cfg,
        }
        resp = requests.post(url, json=payload, timeout=60)
        if resp.status_code == 200:
            candidates = resp.json().get("candidates") or []
            for cand in candidates:
                for part in cand.get("content", {}).get("parts") or []:
                    inline = part.get("inlineData") or {}
                    if inline.get("data"):
                        return base64.b64decode(inline["data"])
            return None
        if resp.status_code != 400:
            print(f"[image_gen] {model} returned {resp.status_code}")
            return None
    return None


def _try_huggingface_image(prompt: str) -> bytes | None:
    """Optional Tier: Hugging Face InferenceClient (auto provider) + router fallback."""
    token = (os.environ.get("HF_TOKEN") or "").strip()
    if not token:
        return None
    hf_models = (
        "black-forest-labs/FLUX.1-schnell",
        "stabilityai/stable-diffusion-xl-base-1.0",
        "black-forest-labs/FLUX.1-dev",
    )
    # 1. Official InferenceClient with provider="auto" (routes to active Inference Provider)
    try:
        from huggingface_hub import InferenceClient

        client = InferenceClient(provider="auto", api_key=token)
        for model in hf_models:
            try:
                pil_img = client.text_to_image(
                    prompt[:500],
                    model=model,
                    width=1280,
                    height=720,
                )
                if pil_img is not None:
                    buf = io.BytesIO()
                    pil_img.convert("RGB").save(buf, format="JPEG", quality=92)
                    data = buf.getvalue()
                    if len(data) > 15000:
                        print(f"[image_gen] Generated via HF InferenceClient ({model})")
                        return data
            except Exception as exc:
                print(f"[image_gen] HF InferenceClient {model} skipped: {str(exc)[:140]}")
    except ImportError:
        pass

    # 2. Direct hf-inference router fallback
    for model in hf_models:
        url = f"https://router.huggingface.co/hf-inference/models/{model}"
        for payload in (
            {"inputs": prompt[:500], "parameters": {"width": 1280, "height": 720}},
            {"inputs": prompt[:500]},
        ):
            try:
                resp = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    json=payload,
                    timeout=60,
                )
                if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image/") and len(resp.content) > 15000:
                    return resp.content
                print(f"[image_gen] HuggingFace {model} returned {resp.status_code}: {resp.text[:140]}")
                if resp.status_code in (401, 403):
                    return None
                if resp.status_code != 400:
                    break
            except Exception as exc:
                print(f"[image_gen] HuggingFace {model} skipped: {exc}")
                break
    return None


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
            timeout=65,
        )
        if sse_resp.status_code != 200:
            print(f"[image_gen] {space_base} SSE returned {sse_resp.status_code}")
            return None
        for line in sse_resp.text.splitlines():
            if line.startswith("data: "):
                payload = _json.loads(line[6:])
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


def _try_flux_schnell_space(prompt: str, seed_key: str) -> bytes | None:
    """Free original FLUX.1-schnell AI image via Hugging Face Gradio Space."""
    seed = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16) % 2147483647
    hf_token = (os.environ.get("HF_TOKEN") or "").strip()
    tokens_to_try = [hf_token, ""] if hf_token else [""]
    for tok in tokens_to_try:
        img = _call_gradio_image_space(
            "https://black-forest-labs-flux-1-schnell.hf.space",
            [prompt[:450], seed, False, 1280, 720, 4],
            hf_token=tok,
        )
        if img:
            return img
    return None


def _try_flux_merged_space(prompt: str, seed_key: str) -> bytes | None:
    """Backup free FLUX.1-merged AI image via Hugging Face Gradio Space."""
    seed = int(hashlib.sha256((seed_key + "-m").encode("utf-8")).hexdigest()[:8], 16) % 2147483647
    hf_token = (os.environ.get("HF_TOKEN") or "").strip()
    tokens_to_try = [hf_token, ""] if hf_token else [""]
    for tok in tokens_to_try:
        img = _call_gradio_image_space(
            "https://multimodalart-flux-1-merged.hf.space",
            [prompt[:450], seed, False, 1280, 720, 3.5, 8],
            hf_token=tok,
        )
        if img:
            return img
    return None


def _try_pollinations_image(prompt: str, seed_key: str) -> bytes | None:
    """Free original topic-specific 16:9 AI editorial image (1280x720 -> 1920x1080)."""
    import time as _time
    seed = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)
    # Keep URL-safe prompt concise (<= 300 chars) so Pollinations does not reject long URLs
    short_prompt = re.sub(r"\s+", " ", (prompt or "")).strip()[:300]
    encoded = urllib.parse.quote(short_prompt)
    for model in ("flux", "flux-realism", "turbo"):
        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?width=1280&height=760&model={model}&nologo=true&seed={seed}"
        )
        for attempt in range(3):
            try:
                resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(10, 45))
                if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image/") and len(resp.content) > 15000:
                    raw_img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                    if raw_img.height > 400:
                        raw_img = raw_img.crop((0, 0, raw_img.width, raw_img.height - 40))
                    buf = io.BytesIO()
                    raw_img.save(buf, format="JPEG", quality=92)
                    return buf.getvalue()
                print(f"[image_gen] Pollinations ({model}) returned {resp.status_code} ({len(resp.content)} bytes)")
                if resp.status_code in (429, 502, 503, 504) and attempt < 2:
                    _time.sleep(2 * (attempt + 1))
                    continue
                break
            except Exception as exc:
                print(f"[image_gen] Pollinations ({model}) fallback warning: {exc}")
                if attempt < 2:
                    _time.sleep(2)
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
    ("discord", "Discord", ((18, 18, 42), (88, 101, 242), (139, 92, 246))),
    ("twitter", "Twitter", ((12, 16, 24), (56, 189, 248), (148, 163, 184))),
]


def _detect_brand_theme(text: str):
    low = f" {(text or '').lower()} "
    for key, wiki_page, palette in _BRAND_CONFIG:
        if key in low:
            return wiki_page, palette
    return None, ((15, 23, 42), (139, 92, 246), (56, 189, 248))


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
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


def _fallback_editorial_cover(title: str, platform: str, slug: str = "") -> Image.Image:
    """Create a unique 1920x1080 procedural abstract editorial artwork (no copied assets)."""
    import random as _random
    bg, c1, c2 = _detect_brand_theme(f"{title} {platform}")[1]
    rng = _random.Random(hashlib.sha256((slug or title or platform).encode("utf-8")).hexdigest())

    img = Image.new("RGB", (DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), bg)
    overlay = Image.new("RGBA", (DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for _ in range(5):
        cx = rng.randint(100, DISCOVER_IMAGE_WIDTH - 100)
        cy = rng.randint(80, DISCOVER_IMAGE_HEIGHT - 80)
        rx = rng.randint(220, 560)
        ry = rng.randint(180, 460)
        col = c1 if rng.random() < 0.5 else c2
        draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(*col, rng.randint(60, 125)))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=110))
    img = Image.alpha_composite(img.convert("RGBA"), overlay)

    # Soft diagonal light streaks (no dotted circles)
    streaks = Image.new("RGBA", (DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(streaks)
    for _ in range(4):
        x0 = rng.randint(-200, DISCOVER_IMAGE_WIDTH - 200)
        y0 = rng.randint(0, DISCOVER_IMAGE_HEIGHT)
        sdraw.polygon(
            [(x0, y0), (x0 + 480, y0 - 260), (x0 + 620, y0 - 180), (x0 + 140, y0 + 80)],
            fill=(*c1, rng.randint(25, 55)),
        )
    streaks = streaks.filter(ImageFilter.GaussianBlur(radius=35))
    img = Image.alpha_composite(img, streaks)

    return img.convert("RGB")


def _build_rich_visual_prompt(prompt: str, title: str, platform: str) -> str:
    """Ensure the image generator always receives a detailed, title-matched 16:9 editorial prompt."""
    clean_prompt = re.sub(r"\s+", " ", (prompt or "")).strip()
    clean_title = re.sub(r"\s+", " ", (title or "")).strip()
    if clean_prompt and len(clean_prompt) >= 60:
        base = clean_prompt
        if clean_title and clean_title.lower().split()[0] not in clean_prompt.lower():
            base = f"Editorial visual concept for '{clean_title}': {clean_prompt}"
    else:
        _, palette = _detect_brand_theme(f"{clean_title} {platform}")
        base = (
            f"Striking editorial cover scene representing '{clean_title or clean_prompt}', "
            f"featuring sleek modern technology hardware, dramatic rim lighting, rich atmospheric glow, "
            f"and a bold foreground focal object on a clean dark studio surface"
        )
    return (
        f"{base}. Shot on 50mm f/1.8 lens, shallow depth of field, crisp detail, "
        "high-contrast Wired and The Verge magazine cover photography, 16:9 widescreen, "
        "strictly no readable text, no letters, no watermarks."
    )


def generate_discover_image(prompt: str, slug: str, platform: str, out_dir: Path, title: str = "") -> Path:
    """Generate and save a 1200x675 JPEG image, returning its local file path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}.jpg"

    img_bytes = None
    full_prompt = _build_rich_visual_prompt(prompt, title, platform)

    # Tier 1: Gemini Imagen / Image models on user's API key
    try:
        api_key = get_api_key()
        for model in _discover_gemini_image_models(api_key):
            if "imagen" in model.lower():
                img_bytes = _try_imagen_predict(full_prompt, model, api_key)
            else:
                img_bytes = _try_gemini_flash_image(full_prompt, model, api_key)
            if img_bytes:
                print(f"[image_gen] Generated via Gemini model: {model}")
                break
    except Exception as exc:
        print(f"[image_gen] Gemini image generation skipped: {exc}")

    # Tier 2: Hugging Face Inference API FLUX.1-schnell (if HF_TOKEN is set — dedicated quota)
    if not img_bytes:
        img_bytes = _try_huggingface_image(full_prompt)
        if img_bytes:
            print("[image_gen] Generated original AI image via Hugging Face FLUX.")

    # Tier 3: Free FLUX.1-schnell AI editorial image (1280x720 -> upscaled to 1920x1080)
    if not img_bytes:
        img_bytes = _try_flux_schnell_space(full_prompt, slug)
        if img_bytes:
            print("[image_gen] Generated original AI image via FLUX.1-schnell Space.")

    # Tier 4: Backup FLUX.1-merged Space
    if not img_bytes:
        img_bytes = _try_flux_merged_space(full_prompt, slug)
        if img_bytes:
            print("[image_gen] Generated original AI image via FLUX.1-merged Space.")

    # Tier 5: Free topic-specific Pollinations Full HD 1920x1080 AI image
    if not img_bytes:
        img_bytes = _try_pollinations_image(full_prompt, slug)
        if img_bytes:
            print("[image_gen] Generated original Full HD 1920x1080 image via Pollinations.")

    if img_bytes:
        try:
            img = Image.open(io.BytesIO(img_bytes))
            img = _fit_discover_1200x675(img)
        except Exception:
            img = _fallback_editorial_cover(title or prompt, platform, slug)
    else:
        print("[image_gen] Using procedural Full HD abstract editorial fallback.")
        img = _fallback_editorial_cover(title or prompt, platform, slug)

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
