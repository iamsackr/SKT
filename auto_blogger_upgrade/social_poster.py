"""Auto-share published Blogger articles to Facebook, Instagram, and X (browser only, no paid APIs)."""

import os
import re
import time
import requests

from .x_browser import has_x_browser_credentials, post_x_via_browser

_GRAPH_BASE = "https://graph.facebook.com/v21.0"

_X_DAILY_LIMIT = int(
    os.environ.get("X_DAILY_LIMIT") or "50"
)

def _hashtags(category: str, labels: list[str] | None = None) -> str:
    tags = []
    for raw in [category, *(labels or [])]:
        cleaned = re.sub(r"[^A-Za-z0-9]", "", (raw or "").strip())
        if cleaned and cleaned.lower() != "blog" and f"#{cleaned}" not in tags:
            tags.append(f"#{cleaned}")
        if len(tags) >= 4:
            break
    return " ".join(tags)

def _post_facebook(title: str, description: str, post_url: str, tags: str) -> bool:
    page_id = (os.environ.get("FB_PAGE_ID") or "").strip()
    token = (os.environ.get("FB_PAGE_ACCESS_TOKEN") or "").strip()
    if not page_id or not token:
        return False

    message_parts = [title]
    if description:
        message_parts.append(description)
    if tags:
        message_parts.append(tags)
    message = "\n\n".join(message_parts)

    try:
        resp = requests.post(
            f"{_GRAPH_BASE}/{page_id}/feed",
            data={"message": message, "link": post_url, "access_token": token},
            timeout=25,
        )
        if resp.status_code in (200, 201):
            print(f"[social_poster] Facebook posted: {resp.json().get('id')}")
            return True
        print(f"[social_poster] Facebook warning {resp.status_code}: {resp.text[:200]}")
    except Exception as exc:
        print(f"[social_poster] Facebook error: {exc}")
    return False

def _post_instagram(title: str, description: str, post_url: str, image_url: str, tags: str) -> bool:
    ig_user_id = (os.environ.get("IG_USER_ID") or "").strip()
    token = (os.environ.get("IG_ACCESS_TOKEN") or os.environ.get("FB_PAGE_ACCESS_TOKEN") or "").strip()
    if not ig_user_id or not token or not image_url.startswith("http"):
        return False

    caption_parts = [title]
    if description:
        caption_parts.append(description)
    caption_parts.append(f"Read full story: {post_url} (or via link in bio at socialkittools.com)")
    if tags:
        caption_parts.append(tags)
    caption = "\n\n".join(caption_parts)[:2200]

    try:
        create = requests.post(
            f"{_GRAPH_BASE}/{ig_user_id}/media",
            data={"image_url": image_url, "caption": caption, "access_token": token},
            timeout=30,
        )
        if create.status_code not in (200, 201):
            print(f"[social_poster] Instagram container warning {create.status_code}: {create.text[:200]}")
            return False

        creation_id = (create.json() or {}).get("id")
        if not creation_id:
            return False

        # Wait briefly for Meta to finish fetching/processing the image URL
        for _ in range(5):
            time.sleep(3)
            st = requests.get(
                f"{_GRAPH_BASE}/{creation_id}",
                params={"fields": "status_code", "access_token": token},
                timeout=15,
            )
            if st.status_code == 200:
                code = (st.json() or {}).get("status_code")
                if code == "FINISHED":
                    break
                if code == "ERROR":
                    print(f"[social_poster] Instagram media error: {st.text[:200]}")
                    return False

        pub = requests.post(
            f"{_GRAPH_BASE}/{ig_user_id}/media_publish",
            data={"creation_id": creation_id, "access_token": token},
            timeout=30,
        )
        if pub.status_code in (200, 201):
            print(f"[social_poster] Instagram posted: {pub.json().get('id')}")
            return True
        print(f"[social_poster] Instagram publish warning {pub.status_code}: {pub.text[:200]}")
    except Exception as exc:
        print(f"[social_poster] Instagram error: {exc}")
    return False

def _post_x(title: str, post_url: str, tags: str, today_x_count: int) -> bool:
    if today_x_count >= _X_DAILY_LIMIT:
        print(f"[social_poster] X daily limit ({_X_DAILY_LIMIT}) reached; skipping to protect quota.")
        return False

    # Keep total tweet cleanly under 280 characters (URL counts as 23 chars via t.co)
    short_tags = " ".join(tags.split()[:2])
    max_title_len = 240 - len(short_tags)
    headline = title if len(title) <= max_title_len else title[: max_title_len - 1].rstrip() + "…"
    tweet_text = "\n\n".join(p for p in [headline, post_url, short_tags] if p)

    # Free Playwright browser automation only. Twitter/X paid API removed.
    if not has_x_browser_credentials():
        print("[social_poster] X browser credentials not configured; skipping X.")
        return False
    if post_x_via_browser(tweet_text):
        return True
    print("[social_poster] Browser X post failed; skipping (no API fallback).")
    return False

def _post_telegram(title: str, description: str, post_url: str, tags: str) -> bool:
    """Auto-publish to a Telegram channel via bot (best-effort)."""
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        print("[social_poster] Telegram credentials not configured; skipping.")
        return False
    text = f"*{title}*\n\n{description or ''}\n\n{post_url}\n{tags}".strip()
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "Markdown",
                "disable_web_page_preview": False,
            },
            timeout=25,
        )
        if resp.status_code == 200:
            print("[social_poster] Telegram posted")
            return True
        print(f"[social_poster] Telegram warning {resp.status_code}: {resp.text[:200]}")
    except Exception as exc:
        print(f"[social_poster] Telegram error: {exc}")
    return False

def _post_whatsapp(title: str, description: str, post_url: str, tags: str) -> bool:
    """Auto-publish to WhatsApp via WhatsApp Cloud API (best-effort)."""
    token = (os.environ.get("WHATSAPP_TOKEN") or "").strip()
    phone_id = (os.environ.get("WHATSAPP_PHONE_NUMBER_ID") or "").strip()
    to = (os.environ.get("WHATSAPP_TO") or "").strip()
    if not token or not phone_id or not to:
        print("[social_poster] WhatsApp credentials not configured; skipping.")
        return False
    text = f"*{title}*\n\n{description or ''}\n\nRead more: {post_url}\n{tags}"
    try:
        resp = requests.post(
            f"https://graph.facebook.com/v21.0/{phone_id}/messages",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "to": to, "type": "text", "body": text},
            timeout=25,
        )
        if resp.status_code == 200:
            print("[social_poster] WhatsApp posted")
            return True
        print(f"[social_poster] WhatsApp warning {resp.status_code}: {resp.text[:200]}")
    except Exception as exc:
        print(f"[social_poster] WhatsApp error: {exc}")
    return False

def _post_reddit(title: str, description: str, post_url: str, tags: str) -> bool:
    """Post to Reddit (socialkittools). Requires OAuth2 credentials; best-effort."""
    client_id = (os.environ.get("REDDIT_CLIENT_ID") or "").strip()
    refresh_token = (os.environ.get("REDDIT_REFRESH_TOKEN") or "").strip()
    if not client_id or not refresh_token:
        print("[social_poster] Reddit credentials not configured; skipping.")
        return False
    print("[social_poster] Reddit OAuth2 posting not fully wired; skipping.")
    return False

def _post_tumblr(title: str, description: str, post_url: str, tags: str) -> bool:
    """Post to Tumblr (socialkittools). Requires API keys; best-effort."""
    if not (os.environ.get("TUMBLR_CONSUMER_KEY") or "").strip():
        print("[social_poster] Tumblr credentials not configured; skipping.")
        return False
    print("[social_poster] Tumblr posting not fully wired; skipping.")
    return False

def _post_threads(title: str, description: str, post_url: str, tags: str) -> bool:
    """Post to Threads (social.kit.tools). Requires Instagram/Threads OAuth; best-effort."""
    if not (os.environ.get("THREADS_ACCESS_TOKEN") or "").strip():
        print("[social_poster] Threads credentials not configured; skipping.")
        return False
    print("[social_poster] Threads posting not fully wired; skipping.")
    return False

def publish_to_social_media(
    *,
    title: str,
    description: str,
    post_url: str,
    image_url: str,
    category: str,
    labels: list[str] | None = None,
    today_x_count: int = 0,
) -> dict[str, bool]:
    """Share a newly published Blogger post to configured social channels (best-effort)."""
    if not post_url:
        return {}
    tags = _hashtags(category, labels)
    return {
        "facebook": _post_facebook(title, description, post_url, tags),
        "instagram": _post_instagram(title, description, post_url, image_url, tags),
        "x": _post_x(title, post_url, tags, today_x_count),
        "telegram": _post_telegram(title, description, post_url, tags),
        "whatsapp": _post_whatsapp(title, description, post_url, tags),
        "reddit": _post_reddit(title, description, post_url, tags),
        "tumblr": _post_tumblr(title, description, post_url, tags),
        "threads": _post_threads(title, description, post_url, tags),
    }