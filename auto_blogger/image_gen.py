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
        return None
    preds = resp.json().get("predictions") or []
    if preds and preds[0].get("bytesBase64Encoded"):
        return base64.b64decode(preds[0]["bytesBase64Encoded"])
    return None


def _try_gemini_flash_image(prompt: str, model: str, api_key: str) -> bytes | None:
    url = f"{_BASE_URL}/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": f"Create a wide 16:9 editorial photograph, no text or words: {prompt}"}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    resp = requests.post(url, json=payload, timeout=60)
    if resp.status_code != 200:
        return None
    candidates = resp.json().get("candidates") or []
    for cand in candidates:
        for part in cand.get("content", {}).get("parts") or []:
            inline = part.get("inlineData") or {}
            if inline.get("data"):
                return base64.b64decode(inline["data"])
    return None


def _try_pollinations_image(prompt: str, seed_key: str) -> bytes | None:
    """Free topic-specific 1200x675 AI editorial image (no API key required)."""
    seed = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)
    encoded = urllib.parse.quote(
        f"{prompt}, Wired magazine editorial cover photography, bold focal subject, dramatic studio lighting, vivid colors, crisp 8k detail, 16:9, strictly no text, no watermark, no logo"
    )
    url = (
        f"https://image.pollinations.ai/prompt/{encoded}"
        f"?width={DISCOVER_IMAGE_WIDTH}&height={DISCOVER_IMAGE_HEIGHT + 40}&model=flux&enhance=true&nologo=true&seed={seed}"
    )
    try:
        resp = requests.get(url, timeout=(10, 60))
        if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image/") and len(resp.content) > 15000:
            # Crop bottom 40px strip to ensure zero corner badges/watermarks
            raw_img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            if raw_img.height > 400:
                raw_img = raw_img.crop((0, 0, raw_img.width, raw_img.height - 40))
            buf = io.BytesIO()
            raw_img.save(buf, format="JPEG", quality=92)
            return buf.getvalue()
    except Exception as exc:
        print(f"[image_gen] Pollinations fallback warning: {exc}")
    return None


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


def _fallback_editorial_cover(title: str, platform: str) -> Image.Image:
    """Create a crisp 1200x675 editorial title card if all AI image APIs fail."""
    palettes = {
        "youtube": ((18, 12, 30), (220, 38, 38), (139, 92, 246)),
        "tiktok": ((10, 16, 28), (0, 210, 211), (255, 45, 85)),
        "instagram": ((28, 12, 36), (236, 72, 153), (245, 158, 11)),
        "twitter": ((10, 18, 34), (56, 189, 248), (99, 102, 241)),
    }
    bg, c1, c2 = palettes.get((platform or "").lower(), ((15, 23, 42), (139, 92, 246), (56, 189, 248)))
    img = Image.new("RGB", (DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), bg)
    overlay = Image.new("RGBA", (DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.ellipse((-120, -140, 580, 560), fill=(*c1, 115))
    draw.ellipse((680, 180, 1360, 860), fill=(*c2, 115))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=45))
    img = Image.alpha_composite(img.convert("RGBA"), overlay)

    card_draw = ImageDraw.Draw(img)
    card_draw.rounded_rectangle((70, 70, 1130, 605), radius=28, fill=(15, 18, 32, 205), outline=(255, 255, 255, 55), width=2)

    badge_font = _load_font(26, bold=True)
    title_font = _load_font(54, bold=True)
    footer_font = _load_font(24, bold=False)

    badge_label = f"  {(platform or 'CREATOR').upper()} UPDATE  "
    card_draw.rounded_rectangle((115, 120, 380, 170), radius=14, fill=(*c1, 235))
    card_draw.text((130, 130), badge_label, font=badge_font, fill=(255, 255, 255, 255))

    wrapped = textwrap.wrap(title or "Social Media Creator Update", width=34)[:3]
    y = 215
    for line in wrapped:
        card_draw.text((115, y), line, font=title_font, fill=(248, 250, 252, 255))
        y += 72

    card_draw.text((115, 525), "Social Kit Tools  •  socialkittools.com", font=footer_font, fill=(186, 196, 214, 230))
    return img.convert("RGB")


def generate_discover_image(prompt: str, slug: str, platform: str, out_dir: Path, title: str = "") -> Path:
    """Generate and save a 1200x675 JPEG image, returning its local file path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}.jpg"

    img_bytes = None
    full_prompt = (
        f"{prompt}. High-resolution editorial photography, crisp lighting, "
        "16:9 widescreen composition, strictly no text, no watermarks, no logos."
    )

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

    # Tier 2: Free topic-specific Pollinations 1200x675 editorial image
    if not img_bytes:
        combined_prompt = f"{title}: {prompt}" if title and title.lower() not in (prompt or "").lower() else (prompt or title)
        img_bytes = _try_pollinations_image(combined_prompt, slug)
        if img_bytes:
            print("[image_gen] Generated topic-specific 1200x675 image via Pollinations.")

    if img_bytes:
        try:
            img = Image.open(io.BytesIO(img_bytes))
            img = _fit_discover_1200x675(img)
        except Exception:
            img = _fallback_editorial_cover(title or prompt, platform)
    else:
        print("[image_gen] Using Pillow editorial title card fallback.")
        img = _fallback_editorial_cover(title or prompt, platform)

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
