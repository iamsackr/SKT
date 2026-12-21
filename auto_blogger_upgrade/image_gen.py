"""Generate & format topic-relevant 1200x675 (16:9) Google Discover featured images."""

from __future__ import annotations

import base64
import hashlib
import io
import os
import re
import textwrap
import urllib.parse
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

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

    out = img.resize((DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), Image.Resampling.LANCZOS)
    out = ImageEnhance.Contrast(out).enhance(1.03)
    out = ImageEnhance.Color(out).enhance(1.04)
    return out.filter(ImageFilter.UnsharpMask(radius=1.35, percent=65, threshold=2))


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
    return found[:2]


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
    import time as _time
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
        for attempt in range(2):
            resp = requests.post(url, json=payload, timeout=60)
            if resp.status_code == 200:
                candidates = resp.json().get("candidates") or []
                for cand in candidates:
                    for part in cand.get("content", {}).get("parts") or []:
                        inline = part.get("inlineData") or {}
                        if inline.get("data"):
                            return base64.b64decode(inline["data"])
                return None
            if resp.status_code in (500, 503) and attempt == 0:
                _time.sleep(3)
                continue
            if resp.status_code != 400:
                print(f"[image_gen] {model} returned {resp.status_code}: {resp.text[:160]}")
                return None
            break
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
                    pil_img.convert("RGB").save(buf, format="JPEG", quality=96, subsampling=0)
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
            f"?width=1920&height=1120&model={model}&nologo=true&enhance=true&seed={seed}"
        )
        for attempt in range(3):
            try:
                resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=(10, 45))
                if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image/") and len(resp.content) > 15000:
                    raw_img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                    if raw_img.height > 400:
                        raw_img = raw_img.crop((0, 0, raw_img.width, raw_img.height - 40))
                    buf = io.BytesIO()
                    raw_img.save(buf, format="JPEG", quality=96, subsampling=0)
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


# (regex, display name, Wikipedia page for logo, brand colour)
_BRANDS = [
    (r"google cloud", "Google Cloud", "Google_Cloud", (66, 133, 244)),
    (r"chatgpt|gpt-\d", "ChatGPT", "ChatGPT", (16, 163, 127)),
    (r"openai", "OpenAI", "OpenAI", (0, 0, 0)),
    (r"gemini", "Gemini", "Gemini_(chatbot)", (66, 133, 244)),
    (r"tiktok", "TikTok", "TikTok", (0, 0, 0)),
    (r"youtube", "YouTube", "YouTube", (255, 0, 0)),
    (r"instagram", "Instagram", "Instagram", (225, 48, 108)),
    (r"facebook", "Facebook", "Facebook", (24, 119, 242)),
    (r"threads", "Threads", "Threads_(social_network)", (0, 0, 0)),
    (r"whatsapp", "WhatsApp", "WhatsApp", (37, 211, 102)),
    (r"snapchat", "Snapchat", "Snapchat", (200, 180, 0)),
    (r"pinterest", "Pinterest", "Pinterest", (230, 0, 35)),
    (r"reddit", "Reddit", "Reddit", (255, 69, 0)),
    (r"telegram", "Telegram", "Telegram_(software)", (38, 165, 228)),
    (r"discord", "Discord", "Discord", (88, 101, 242)),
    (r"spotify", "Spotify", "Spotify", (30, 185, 84)),
    (r"netflix", "Netflix", "Netflix", (229, 9, 20)),
    (r"twitch", "Twitch", "Twitch_(service)", (145, 70, 255)),
    (r"linkedin", "LinkedIn", "LinkedIn", (10, 102, 194)),
    (r"capcut", "CapCut", "CapCut", (0, 0, 0)),
    (r"claude", "Claude", "Claude_(language_model)", (217, 119, 87)),
    (r"anthropic", "Anthropic", "Anthropic", (217, 119, 87)),
    (r"perplexity", "Perplexity", "Perplexity_AI", (32, 184, 205)),
    (r"deepseek", "DeepSeek", "DeepSeek", (77, 107, 254)),
    (r"grok|xai|x\.ai", "Grok", "Grok_(chatbot)", (0, 0, 0)),
    (r"copilot", "Copilot", "Microsoft_Copilot", (0, 164, 239)),
    (r"microsoft|windows", "Microsoft", "Microsoft", (0, 164, 239)),
    (r"nvidia", "NVIDIA", "Nvidia", (118, 185, 0)),
    (r"apple|iphone|ipad|macbook", "Apple", "Apple_Inc.", (0, 0, 0)),
    (r"samsung|galaxy", "Samsung", "Samsung", (20, 40, 160)),
    (r"android", "Android", "Android_(operating_system)", (61, 220, 132)),
    (r"chrome", "Chrome", "Google_Chrome", (66, 133, 244)),
    (r"pixel", "Pixel", "Google_Pixel", (66, 133, 244)),
    (r"google", "Google", "Google", (66, 133, 244)),
    (r"\bmeta\b", "Meta", "Meta_Platforms", (0, 129, 251)),
    (r"amazon", "Amazon", "Amazon_(company)", (255, 153, 0)),
    (r"tesla", "Tesla", "Tesla,_Inc.", (204, 0, 0)),
    (r"adobe", "Adobe", "Adobe_Inc.", (237, 28, 36)),
    (r"canva", "Canva", "Canva", (0, 196, 204)),
    (r"github", "GitHub", "GitHub", (0, 0, 0)),
    (r"cloudflare", "Cloudflare", "Cloudflare", (243, 128, 32)),
    (r"xiaomi|redmi", "Xiaomi", "Xiaomi", (255, 105, 0)),
    (r"oneplus", "OnePlus", "OnePlus", (235, 0, 40)),
    (r"\bon x\b|\bx\s+(app|update|feature|post|account|premium)\b|x\.com|twitter", "X", "X_(social_network)", (0, 0, 0)),
]


def _detect_brands(text: str, limit: int = 2) -> list[dict]:
    """Detect named companies in title/prompt order (max 2 logos per thumbnail)."""
    low = (text or "").lower()
    hits = []
    for pattern, display, wiki_page, colour in _BRANDS:
        m = re.search(pattern, low)
        if m:
            hits.append((m.start(), -len(m.group(0)), display, wiki_page, colour))
    hits.sort()
    brands, seen = [], set()
    for _pos, _neg, display, wiki_page, colour in hits:
        if display in seen:
            continue
        seen.add(display)
        brands.append({"display": display, "wiki_page": wiki_page, "colour": colour})
    # Google Cloud / Chrome / Pixel already implies Google; avoid double badge.
    if any(b["display"] in ("Google Cloud", "Chrome", "Pixel", "Gemini") for b in brands):
        brands = [b for b in brands if b["display"] != "Google"]
    return brands[:limit]


def _detect_brand_theme(text: str):
    brands = _detect_brands(text, limit=1)
    if brands:
        return brands[0]["wiki_page"], ((15, 23, 42), brands[0]["colour"], (56, 189, 248))
    return None, ((15, 23, 42), (139, 92, 246), (56, 189, 248))


_BRAND_DOMAINS = {
    "Google Cloud": "cloud.google.com",
    "ChatGPT": "chatgpt.com",
    "OpenAI": "openai.com",
    "Gemini": "gemini.google.com",
    "TikTok": "tiktok.com",
    "YouTube": "youtube.com",
    "Instagram": "instagram.com",
    "Facebook": "facebook.com",
    "Threads": "threads.net",
    "WhatsApp": "whatsapp.com",
    "Snapchat": "snapchat.com",
    "Pinterest": "pinterest.com",
    "Reddit": "reddit.com",
    "Telegram": "telegram.org",
    "Discord": "discord.com",
    "Spotify": "spotify.com",
    "Netflix": "netflix.com",
    "Twitch": "twitch.tv",
    "LinkedIn": "linkedin.com",
    "CapCut": "capcut.com",
    "Claude": "claude.ai",
    "Anthropic": "anthropic.com",
    "Perplexity": "perplexity.ai",
    "DeepSeek": "deepseek.com",
    "Grok": "x.ai",
    "Copilot": "copilot.microsoft.com",
    "Microsoft": "microsoft.com",
    "NVIDIA": "nvidia.com",
    "Apple": "apple.com",
    "Samsung": "samsung.com",
    "Android": "android.com",
    "Chrome": "google.com/chrome",
    "Pixel": "store.google.com",
    "Google": "google.com",
    "Meta": "meta.com",
    "Amazon": "amazon.com",
    "Tesla": "tesla.com",
    "Adobe": "adobe.com",
    "Canva": "canva.com",
    "GitHub": "github.com",
    "Cloudflare": "cloudflare.com",
    "Xiaomi": "mi.com",
    "OnePlus": "oneplus.com",
    "X": "x.com",
}


def _fetch_brand_logo(display: str, wiki_page: str = ""):
    """Fetch the real official brand icon via Google Favicons (sz=256). None on failure."""
    domain = _BRAND_DOMAINS.get(display)
    if not domain:
        return None
    try:
        img_resp = requests.get(
            "https://www.google.com/s2/favicons",
            params={"domain": domain, "sz": 256},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=12,
        )
        if img_resp.status_code != 200 or len(img_resp.content) < 300:
            return None
        logo = Image.open(io.BytesIO(img_resp.content)).convert("RGBA")
        if logo.width < 32 or logo.height < 32:
            return None
        bbox = logo.getbbox()
        if bbox:
            logo = logo.crop(bbox)
        return logo
    except Exception as exc:
        print(f"[image_gen] Logo fetch skipped for {display}: {exc}")
        return None


def _overlay_brand_badges(img: Image.Image, brands: list[dict]) -> Image.Image:
    """Composite the real official brand icon in a subtle corner emblem (no text, no fake AI logos)."""
    if not brands:
        return img
    from PIL import ImageEnhance

    base = img.convert("RGBA")
    pad, box_size, icon_target = 26, 86, 56
    x = pad
    y = base.height - pad - box_size
    for brand in brands[:1]:
        logo = _fetch_brand_logo(brand["display"], brand.get("wiki_page", ""))
        if logo is None:
            continue
        scale = min(icon_target / logo.height, icon_target / logo.width)
        logo = logo.resize(
            (max(1, int(logo.width * scale)), max(1, int(logo.height * scale))),
            Image.Resampling.LANCZOS,
        )
        # Subtle contrast polish + rounded corner emblem for clean editorial originality
        rgb_part = ImageEnhance.Contrast(logo.convert("RGB")).enhance(1.06)
        logo = Image.merge("RGBA", (*rgb_part.split(), logo.getchannel("A")))

        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle(
            [x + 3, y + 5, x + box_size + 3, y + box_size + 5],
            radius=22, fill=(0, 0, 0, 85),
        )
        draw.rounded_rectangle(
            [x, y, x + box_size, y + box_size],
            radius=22, fill=(255, 255, 255, 228), outline=(226, 232, 240, 220), width=2,
        )
        base = Image.alpha_composite(base, overlay)
        base.alpha_composite(
            logo, (x + (box_size - logo.width) // 2, y + (box_size - logo.height) // 2)
        )
        print(f"[image_gen] Official brand icon emblem added: {brand['display']}")
    return base.convert("RGB")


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


def _build_rich_visual_prompt(prompt: str, title: str, platform: str) -> str:
    """Ensure the image generator always receives a detailed, title-matched 16:9 editorial prompt."""
    clean_prompt = re.sub(r"\s+", " ", (prompt or "")).strip()
    clean_title = re.sub(r"\s+", " ", (title or "")).strip()
    brands = _detect_brands(f"{clean_title} {clean_prompt}", limit=2)
    if brands:
        names = " and ".join(b["display"] for b in brands)
        brand_line = (
            f" Include the exact, accurate official {names} logo naturally inside the scene "
            "(for example on a sleek monitor, tablet, or smartphone screen) with true brand colors "
            "and clean geometry, integrated into the photograph rather than a corner badge."
        )
    else:
        brand_line = " Pure visual scene with no text, no words, no letters, no logos."
    if clean_prompt and len(clean_prompt) >= 60:
        base = clean_prompt
    else:
        base = (
            f"Striking editorial photograph representing '{clean_title or clean_prompt}', "
            "featuring modern studio lighting, rich atmospheric depth, and a clear foreground subject"
        )
    return (
        f"{base}.{brand_line} Shot on 50mm f/1.8 lens, shallow depth of field, crisp detail, "
        "high-contrast Wired and The Verge magazine cover photography, 16:9 widescreen, "
        "strictly no corner watermarks, no gibberish text, no UI clutter."
    )


def _is_meaningful_image(img: Image.Image) -> bool:
    """Reject blank, solid-color, or nearly featureless images."""
    from PIL import ImageStat
    small = img.convert("RGB").resize((64, 36))
    stat = ImageStat.Stat(small)
    # Require noticeable pixel variance across RGB channels
    return max(stat.stddev) >= 12.0


def generate_discover_image(prompt: str, slug: str, platform: str, out_dir: Path, title: str = "") -> Path:
    """Generate and save a 1200x675 JPEG image, returning its local file path.

    Fails closed: raises RuntimeError if no real story-specific AI image can be
    generated, so a random or abstract fallback image is never published.
    """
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

    # Tier 2 removed: HF InferenceClient gives 402 Payment Required and
    # hf-inference models give 410 deprecated. Free FLUX Space below works.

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

    if not img_bytes:
        raise RuntimeError(
            "All AI image generation tiers failed; refusing to publish a random or abstract fallback image."
        )

    img = Image.open(io.BytesIO(img_bytes))
    img = _fit_discover_1200x675(img)
    if not _is_meaningful_image(img):
        raise RuntimeError(
            "Generated image was blank or low-detail; refusing to publish."
        )

    img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
    return out_path


def build_public_image_url(rel_repo_path: str) -> str:
    """Build a public CDN/raw URL for an image committed to the GitHub repository."""
    repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
    branch = (os.environ.get("GITHUB_REF_NAME") or "main").strip()
    clean_rel = rel_repo_path.replace("\\", "/").lstrip("/")
    if repo:
        return f"https://cdn.jsdelivr.net/gh/{repo}@{branch}/{clean_rel}"
    return clean_rel
