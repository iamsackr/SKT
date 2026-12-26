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
            if resp.status_code in (429, 500, 503) and attempt == 0:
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
    (r"\bon x\b|\bx\s+(app|update|feature|post|account|premium)\b|x\.com|twitter", "X", "X_(social_network)", (0, 0, 0)),
]


def _detect_brands(text: str, limit: int = 2) -> list[dict]:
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
    if any(b["display"] in ("Google Cloud", "Chrome", "Pixel", "Gemini") for b in brands):
        brands = [b for b in brands if b["display"] != "Google"]
    return brands[:limit]


def _detect_brand_theme(text: str):
    brands = _detect_brands(text, limit=1)
    if brands:
        return brands[0]["wiki_page"], ((15, 23, 42), brands[0]["colour"], (56, 189, 248))
    return None, ((15, 23, 42), (139, 92, 246), (56, 189, 248))


def _fetch_brand_logo(wiki_page: str):
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "prop": "pageimages", "format": "json", "pithumbsize": 400, "titles": wiki_page},
            headers={"User-Agent": "SocialKitTools/1.0 (editorial thumbnail)"},
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        pages = (resp.json().get("query") or {}).get("pages") or {}
        thumb = ""
        for page in pages.values():
            thumb = ((page.get("thumbnail") or {}).get("source") or "")
            if thumb:
                break
        if not thumb:
            return None
        img_resp = requests.get(thumb, headers={"User-Agent": "SocialKitTools/1.0"}, timeout=15)
        if img_resp.status_code != 200 or len(img_resp.content) < 500:
            return None
        logo = Image.open(io.BytesIO(img_resp.content)).convert("RGBA")
        bbox = logo.getbbox()
        if bbox:
            logo = logo.crop(bbox)
        return logo
    except Exception:
        return None


def _overlay_brand_badges(img: Image.Image, brands: list[dict]) -> Image.Image:
    """Composite exact official PNG brand logos (or exact-spelled badges) bottom-left."""
    if not brands:
        return img
    base = img.convert("RGBA")
    pad, gap, badge_h = 28, 18, 118
    x = pad
    y = base.height - pad - badge_h
    for brand in brands:
        logo = _fetch_brand_logo(brand["wiki_page"])
        if logo is not None:
            scale = min(84 / logo.height, 300 / logo.width)
            logo = logo.resize(
                (max(1, int(logo.width * scale)), max(1, int(logo.height * scale))),
                Image.Resampling.LANCZOS,
            )
            badge_w = logo.width + 44
        else:
            logo = None
            font = _load_font(46, bold=True)
            badge_w = max(int(ImageDraw.Draw(base).textlength(brand["display"], font=font)) + 52, len(brand["display"]) * 34 + 52)
        overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle([x + 4, y + 6, x + badge_w + 4, y + badge_h + 6], radius=24, fill=(0, 0, 0, 90))
        draw.rounded_rectangle([x, y, x + badge_w, y + badge_h], radius=24, fill=(255, 255, 255, 238))
        base = Image.alpha_composite(base, overlay)
        if logo is not None:
            base.alpha_composite(logo, (x + (badge_w - logo.width) // 2, y + (badge_h - logo.height) // 2))
        else:
            draw = ImageDraw.Draw(base)
            font = _load_font(46, bold=True)
            draw.text((x + badge_w / 2, y + badge_h / 2), brand["display"], font=font, fill=brand["colour"] + (255,), anchor="mm")
        print(f"[image_gen] Exact brand badge added: {brand['display']}")
        x += badge_w + gap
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
    wiki_page, _palette = _detect_brand_theme((clean_title + " " + clean_prompt))
    brand_line = ""
    brands = _detect_brands(clean_title + " " + clean_prompt)
    if brands:
        names = " and ".join(b["display"] for b in brands)
        brand_line = (
            f" Theme the studio hardware, lighting, and accent colors around {names}, "
            f"leaving the bottom-left corner clean for an official logo badge. Do NOT draw or spell any letters or text."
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
        "strictly NO text, NO letters, NO words, NO numbers, NO typography, NO watermarks anywhere in the image."
    )


def _verify_image_vision(img: Image.Image, title: str = "", person_name: str = "") -> dict:
    fallback = {"no_text_or_logo": True, "person_match": True, "single_image_enough": None}
    try:
        from .gemini_client import _discover_text_models, get_api_key, extract_json
        api_key = get_api_key()
        models = [m for m in _discover_text_models(api_key) if "flash" in m.lower()][:2]
        if not models:
            return fallback
        thumb = img.convert("RGB").copy()
        thumb.thumbnail((640, 360), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, format="JPEG", quality=80)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        p_note = f'Must clearly show the real person "{person_name}" (correct identity, face uncropped).' if person_name else "No specific person check required."
        v_prompt = (
            f'Inspect this news thumbnail candidate for headline: "{(title or "")[:140]}".\n'
            f'1. "no_text_or_logo": true ONLY if there is NO overlaid text, NO headline banner, NO quote text, NO captions, and NO media/company logos pasted on the image.\n'
            f'2. "person_match": {p_note} Return true if satisfied or if no person check required, false if wrong person or face cut off.\n'
            f'3. "single_image_enough": true if this single clean photo already represents the headline well on its own; false if it needs a 50/50 companion photo.\n'
            'Return ONLY valid JSON: {"no_text_or_logo": true, "person_match": true, "single_image_enough": true}'
        )
        for model in models:
            url = f"{_BASE_URL}/models/{model}:generateContent?key={api_key}"
            payload = {
                "contents": [{"parts": [{"text": v_prompt}, {"inlineData": {"mimeType": "image/jpeg", "data": b64}}]}],
                "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json", "maxOutputTokens": 120},
            }
            resp = requests.post(url, json=payload, timeout=20)
            if resp.status_code == 200:
                cands = resp.json().get("candidates") or []
                parts = cands[0].get("content", {}).get("parts") or [] if cands else []
                txt = "".join(p.get("text", "") for p in parts).strip()
                if txt:
                    parsed = extract_json(txt)
                    return {
                        "no_text_or_logo": bool(parsed.get("no_text_or_logo", True)),
                        "person_match": bool(parsed.get("person_match", True)),
                        "single_image_enough": parsed.get("single_image_enough"),
                    }
    except Exception:
        pass
    return fallback

def _is_meaningful_image(img: Image.Image) -> bool:
    """Reject blank, solid-color, or white-background brand logo/wordmark banners."""
    from PIL import ImageStat
    small = img.convert("RGB").resize((64, 36))
    stat = ImageStat.Stat(small)
    if max(stat.stddev) < 12.0:
        return False
    px = list(small.getdata())
    near_white = sum(1 for r, g, b in px if min(r, g, b) >= 232)
    if near_white / len(px) > 0.68:
        return False
    return True


_NON_PERSON_CAPS = {
    "google", "gemini", "openai", "chatgpt", "claude", "anthropic", "meta", "llama", "apple",
    "microsoft", "copilot", "nvidia", "perplexity", "youtube", "shorts", "tiktok", "instagram",
    "reels", "facebook", "twitter", "pinterest", "snapchat", "threads", "capcut", "android",
    "iphone", "ios", "macos", "windows", "chrome", "safari", "github", "vercel", "cloudflare",
    "amazon", "aws", "netflix", "spotify", "reddit", "discord", "whatsapp", "telegram",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "ai", "tech", "latest", "breaking", "update", "report",
    "tools", "creator", "creators", "social", "media", "video", "model", "models", "agent",
    "agents", "api", "app", "apps", "new", "how", "why", "what", "when", "where", "who",
    "the", "and", "for", "with", "from", "into", "over", "after", "before", "amid", "near",
    "india", "united", "states", "uk", "us", "eu", "china", "japan",
}


def _detect_real_person_candidates(text: str) -> list[str]:
    """Detect likely real person names (2-3 capitalized words) in English tech/creator titles."""
    found: list[str] = []
    for m in re.finditer(r"\b([A-Z][a-z]{1,18}(?:\s+[A-Z][a-z]{1,18}){1,2})\b", text or ""):
        cand = m.group(1).strip()
        words = cand.split()
        if any(w.lower() in _NON_PERSON_CAPS for w in words):
            continue
        if cand not in found:
            found.append(cand)
        if len(found) >= 4:
            break
    return found


def _fetch_bing_photo(query: str, min_w: int = 500, min_h: int = 300, exclude_domains: list[str] | None = None) -> Image.Image | None:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    }
    try:
        q = urllib.parse.quote_plus(f"{query} photo")
        url = f"https://www.bing.com/images/search?q={q}&qft=+filterui:imagesize-large&form=IRFLTR"
        resp = requests.get(url, headers=headers, timeout=15)
        if resp.status_code != 200:
            return None
        murls = re.findall(r'murl&quot;:&quot;(https?://[^&]+)&quot;', resp.text)
        if not murls:
            murls = re.findall(r'"murl":"(https?://[^"]+)"', resp.text)
        for img_u in murls[:10]:
            low = img_u.lower()
            if any(b in low for b in ("logo", "favicon", "avatar", ".svg", "poster", "banner", "template", "watermark", "shutterstock", "gettyimages", "alamy", "istockphoto")):
                continue
            if exclude_domains and any(d in low for d in exclude_domains):
                continue
            try:
                r = requests.get(img_u, headers=headers, timeout=12)
                if r.status_code == 200 and len(r.content) > 15000:
                    pil = Image.open(io.BytesIO(r.content)).convert("RGB")
                    if pil.width >= min_w and pil.height >= min_h and _is_meaningful_image(pil):
                        return pil
            except Exception:
                continue
    except Exception:
        pass
    return None


def _fetch_real_person_photo(person_name: str) -> Image.Image | None:
    """Fetch a real portrait photo via Wikipedia/Wikimedia first, then Bing Images."""
    headers = {"User-Agent": "SocialKitToolsBot/1.0 (https://www.socialkittools.com)"}
    try:
        api = "https://en.wikipedia.org/w/api.php"
        r = requests.get(
            api,
            params={"action": "query", "titles": person_name, "prop": "pageimages", "pithumbsize": 1000, "format": "json", "redirects": 1},
            headers=headers,
            timeout=12,
        )
        if r.status_code == 200:
            pages = r.json().get("query", {}).get("pages", {})
            for p in pages.values():
                thumb = (p.get("thumbnail") or {}).get("source")
                if thumb:
                    ir = requests.get(thumb, headers=headers, timeout=15)
                    if ir.status_code == 200 and len(ir.content) > 10000:
                        pil = Image.open(io.BytesIO(ir.content)).convert("RGB")
                        if pil.width >= 350 and pil.height >= 350 and _is_meaningful_image(pil):
                            return pil
    except Exception:
        pass
    return _fetch_bing_photo(f"{person_name} portrait", min_w=420, min_h=300)


def _fetch_source_article_image(source_url: str) -> Image.Image | None:
    """Extract the real event/news photograph (og:image / twitter:image) from the source article."""
    url = (source_url or "").strip()
    if not url or "trends.google.com" in url or "news.google.com" in url:
        return None
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    }
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        if resp.status_code != 200:
            return None
        html_txt = resp.text[:250000]
        patterns = [
            r'<meta[^>]+property=["\x27]og:image(?::secure_url)?["\x27][^>]+content=["\x27]([^"\x27]+)["\x27]',
            r'<meta[^>]+content=["\x27]([^"\x27]+)["\x27][^>]+property=["\x27]og:image(?::secure_url)?["\x27]',
            r'<meta[^>]+name=["\x27]twitter:image(?::src)?["\x27][^>]+content=["\x27]([^"\x27]+)["\x27]',
            r'<meta[^>]+content=["\x27]([^"\x27]+)["\x27][^>]+name=["\x27]twitter:image(?::src)?["\x27]',
        ]
        cand_urls: list[str] = []
        for pat in patterns:
            for m in re.finditer(pat, html_txt, re.IGNORECASE):
                u = m.group(1).strip().replace("&amp;", "&")
                if u.startswith("//"):
                    u = "https:" + u
                if u.startswith("http") and u not in cand_urls:
                    cand_urls.append(u)
        for img_u in cand_urls:
            low = img_u.lower()
            if any(bad in low for bad in ("logo", "favicon", "default", "placeholder", "avatar", ".svg", "brand", "masthead", "wordmark", "no-image", "site-image", "share-img", "poster", "banner", "template")):
                continue
            r = requests.get(img_u, headers=headers, timeout=15)
            if r.status_code == 200 and len(r.content) > 15000:
                pil = Image.open(io.BytesIO(r.content)).convert("RGB")
                if pil.width >= 500 and pil.height >= 280 and _is_meaningful_image(pil):
                    print(f"[image_gen] Fetched real source photo ({pil.width}x{pil.height}): {img_u[:80]}")
                    return pil
    except Exception as exc:
        print(f"[image_gen] Source article image fetch skipped: {exc}")
    return None


def _detect_face_x_ratio(src: Image.Image) -> float | None:
    sw = 120
    sh = max(40, int(src.height * sw / max(1, src.width)))
    small = src.resize((sw, sh), Image.Resampling.BILINEAR)
    px = small.load()
    y_limit = max(1, int(sh * 0.55))
    xs = 0
    cnt = 0
    for y in range(y_limit):
        for x in range(sw):
            r, g, b = px[x, y]
            if r > 95 and g > 40 and b > 20 and r > g and r > b and (r - min(g, b)) > 15:
                xs += x
                cnt += 1
    if cnt < 18:
        return None
    return max(0.15, min(0.85, (xs / cnt) / sw))


def _crop_panel_upper_center(img: Image.Image, panel_w: int, panel_h: int) -> Image.Image:
    src = img.convert("RGB")
    w, h = src.size
    target_ratio = panel_w / max(1, panel_h)
    cur_ratio = w / max(1, h)
    if cur_ratio > target_ratio:
        new_w = max(1, int(h * target_ratio))
        fx = _detect_face_x_ratio(src)
        if fx is not None:
            left = max(0, min(w - new_w, int(fx * w - new_w / 2)))
        else:
            left = max(0, (w - new_w) // 2)
        cropped = src.crop((left, 0, left + new_w, h))
    else:
        new_h = max(1, int(w / target_ratio))
        cropped = src.crop((0, 0, w, min(h, new_h)))
    return cropped.resize((panel_w, panel_h), Image.Resampling.LANCZOS)


def _compose_split_discover_1200x675(left_img: Image.Image, right_img: Image.Image) -> Image.Image:
    """Create a 1200x675 50/50 split with a smooth blurred merge border (no hard straight line, no cut faces)."""
    target_w, target_h = DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT
    half_w = target_w // 2
    blend_w = 36
    overlap = blend_w // 2

    left_panel = _crop_panel_upper_center(left_img, half_w + overlap, target_h)
    right_panel = _crop_panel_upper_center(right_img, (target_w - half_w) + overlap, target_h).convert("RGBA")

    alpha = Image.new("L", right_panel.size, 255)
    alpha_px = alpha.load()
    for x in range(blend_w):
        t = x / max(1, blend_w - 1)
        val = int(255 * (t * t * (3.0 - 2.0 * t)))
        for y in range(target_h):
            alpha_px[x, y] = val
    right_panel.putalpha(alpha)

    canvas = Image.new("RGBA", (target_w, target_h))
    canvas.paste(left_panel.convert("RGBA"), (0, 0))
    canvas.alpha_composite(right_panel, (half_w - overlap, 0))
    merged = canvas.convert("RGB")

    seam_box = (half_w - overlap, 0, half_w + overlap, target_h)
    seam_blur = merged.crop(seam_box).filter(ImageFilter.GaussianBlur(radius=2.5))
    merged.paste(seam_blur, seam_box)

    merged = ImageEnhance.Contrast(merged).enhance(1.04)
    merged = ImageEnhance.Color(merged).enhance(1.05)
    return merged.filter(ImageFilter.UnsharpMask(radius=1.1, percent=35, threshold=2))


def generate_discover_image(prompt: str, slug: str, platform: str, out_dir: Path, title: str = "", source_url: str = "", category: str = "") -> Path:
    """Generate and save a 1200x675 JPEG image, returning its local file path.

    Fails closed: raises RuntimeError if no real story-specific AI image can be
    generated, so a random or abstract fallback image is never published.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}.jpg"

    person_candidates = _detect_real_person_candidates(title)
    if not person_candidates:
        person_candidates = _detect_real_person_candidates(prompt)

    if person_candidates:
        src_event_pil = _fetch_source_article_image(source_url) if source_url else None
        if len(person_candidates) >= 2:
            people_imgs = []
            for pname in person_candidates[:4]:
                p_pil = _fetch_real_person_photo(pname)
                if p_pil is not None:
                    people_imgs.append(p_pil)
                if len(people_imgs) == 2:
                    break
            if len(people_imgs) == 2:
                img = _compose_split_discover_1200x675(people_imgs[0], people_imgs[1])
                img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
                print(f"[image_gen] Saved real 50/50 split for {person_candidates[0]} + {person_candidates[1]}: {out_path.name}")
                return out_path
        if src_event_pil is not None:
            sv = _verify_image_vision(src_event_pil, title=title, person_name=person_candidates[0])
            if not sv["no_text_or_logo"]:
                src_event_pil = None
            elif sv["person_match"] and sv["single_image_enough"] is True:
                img = _fit_discover_1200x675(src_event_pil)
                img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
                print(f"[image_gen] Saved single clean source photo for {person_candidates[0]}: {out_path.name}")
                return out_path
        person_pil = _fetch_real_person_photo(person_candidates[0])
        if person_pil is not None and not _verify_image_vision(person_pil, title=person_candidates[0], person_name=person_candidates[0])["person_match"]:
            person_pil = None
        if person_pil is not None and src_event_pil is not None:
            img = _compose_split_discover_1200x675(person_pil, src_event_pil)
            img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
            print(f"[image_gen] Saved real 50/50 person+source split for {person_candidates[0]}: {out_path.name}")
            return out_path
        if src_event_pil is not None:
            img = _fit_discover_1200x675(src_event_pil)
            img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
            print(f"[image_gen] Saved real source event photo for {person_candidates[0]}: {out_path.name}")
            return out_path
        if person_pil is not None:
            alt_event = _fetch_bing_photo(title or person_candidates[0])
            if alt_event is not None:
                img = _compose_split_discover_1200x675(person_pil, alt_event)
            else:
                img = _fit_discover_1200x675(person_pil)
            img.save(out_path, format="JPEG", quality=95, subsampling=0, optimize=True)
            print(f"[image_gen] Saved real person photo for {person_candidates[0]}: {out_path.name}")
            return out_path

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

    if not img_bytes:
        raise RuntimeError(
            "All AI image generation tiers failed; refusing to publish a random or abstract fallback image."
        )

    img = Image.open(io.BytesIO(img_bytes))
    img = _fit_discover_1200x675(img)
    brands = _detect_brands(f"{title} {prompt}")
    if brands:
        img = _overlay_brand_badges(img, brands)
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
