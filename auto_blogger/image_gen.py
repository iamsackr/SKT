"""Generate & format 1200x675 (16:9) Google Discover featured images."""

import base64
import io
import os
import re
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFilter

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


def _try_imagen_predict(prompt: str, model: str, api_key: str) -> bytes | None:
    url = f"{_BASE_URL}/models/{model}:predict?key={api_key}"
    payload = {
        "instances": [{"prompt": prompt}],
        "parameters": {"sampleCount": 1, "aspectRatio": "16:9"},
    }
    resp = requests.post(url, json=payload, timeout=90)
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
    resp = requests.post(url, json=payload, timeout=90)
    if resp.status_code != 200:
        return None
    candidates = resp.json().get("candidates") or []
    for cand in candidates:
        for part in cand.get("content", {}).get("parts") or []:
            inline = part.get("inlineData") or {}
            if inline.get("data"):
                return base64.b64decode(inline["data"])
    return None


def _fallback_editorial_cover(platform: str) -> Image.Image:
    """Create a clean 1200x675 editorial visual if AI image API is unavailable."""
    palettes = {
        "youtube": ((20, 12, 34), (220, 38, 38), (139, 92, 246)),
        "tiktok": ((12, 16, 30), (0, 242, 234), (255, 0, 80)),
        "instagram": ((28, 12, 36), (236, 72, 153), (245, 158, 11)),
        "twitter": ((10, 18, 32), (56, 189, 248), (99, 102, 241)),
    }
    bg, c1, c2 = palettes.get((platform or "").lower(), ((15, 23, 42), (139, 92, 246), (56, 189, 248)))
    img = Image.new("RGB", (DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), bg)
    overlay = Image.new("RGBA", (DISCOVER_IMAGE_WIDTH, DISCOVER_IMAGE_HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.ellipse((-120, -120, 560, 560), fill=(*c1, 130))
    draw.ellipse((680, 160, 1340, 820), fill=(*c2, 130))
    draw.rounded_rectangle((110, 95, 1090, 580), radius=36, outline=(255, 255, 255, 45), width=3)
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=38))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    return img


def generate_discover_image(prompt: str, slug: str, platform: str, out_dir: Path) -> Path:
    """Generate and save a 1200x675 JPEG image, returning its local file path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}.jpg"

    img_bytes = None
    try:
        api_key = get_api_key()
        full_prompt = (
            f"{prompt}. High-resolution editorial photography, crisp lighting, "
            "16:9 widescreen composition, strictly no text, no watermarks, no logos."
        )
        for model in GEMINI_IMAGE_MODELS:
            if "imagen" in model:
                img_bytes = _try_imagen_predict(full_prompt, model, api_key)
            else:
                img_bytes = _try_gemini_flash_image(full_prompt, model, api_key)
            if img_bytes:
                break
    except Exception as exc:
        print(f"[image_gen] AI image generation fallback triggered: {exc}")

    if img_bytes:
        img = Image.open(io.BytesIO(img_bytes))
        img = _fit_discover_1200x675(img)
    else:
        img = _fallback_editorial_cover(platform)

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
