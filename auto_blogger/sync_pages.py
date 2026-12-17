"""Sync local blogger-pages HTML and safe tool/category pages to Blogger via API v3.

Note: Blogger API v3 supports creating and updating Pages (/v3/blogs/{blogId}/pages),
but does NOT provide an API endpoint to upload/replace the Blogger Theme XML.
Theme XML (theme-8930413804194971266.xml) must be uploaded manually in
Blogger -> Theme -> Edit HTML / Restore.
"""

import argparse
import time
from pathlib import Path
import requests

from .blogger_client import _BLOGGER_API, _require_env, get_access_token
from .config import SITE_URL, SOCIAL_KIT_TOOLS

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PAGES_DIR = _REPO_ROOT / "blogger-pages"

_STATIC_PAGE_TITLES = {
    "about.html": "About Us",
    "contact.html": "Contact Us",
    "disclaimer.html": "Disclaimer",
    "privacy.html": "Privacy Policy",
    "sitemap.html": "Sitemap",
    "terms.html": "Terms of Service",
}

_CATEGORY_PAGE_TITLES = {
    "youtube-tools.html": "YouTube Tools",
    "tiktok-tools.html": "TikTok Tools",
    "instagram-tools.html": "Instagram Tools",
    "facebook-tools.html": "Facebook Tools",
    "twitter-tools.html": "Twitter/X Tools",
    "pinterest-tools.html": "Pinterest Tools",
    "snapchat-tools.html": "Snapchat Tools",
    "creator-tools.html": "Creator Utilities",
}


def _list_existing_pages(blog_id: str, token: str) -> dict[str, dict]:
    """Return existing Blogger pages keyed by lowercase URL path (/p/slug.html)."""
    url = f"{_BLOGGER_API}/blogs/{blog_id}/pages"
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}"},
        params={"status": "live", "maxResults": 100},
        timeout=30,
    )
    resp.raise_for_status()
    by_slug: dict[str, dict] = {}
    for item in resp.json().get("items") or []:
        page_url = (item.get("url") or "").lower()
        if "/p/" in page_url:
            slug = page_url.split("/p/", 1)[1].strip("/")
            by_slug[slug] = item
    return by_slug


def _request_with_backoff(method: str, url: str, headers: dict, payload: dict) -> requests.Response:
    for attempt, wait_sec in enumerate((15, 30, 60), start=1):
        resp = requests.request(method, url, headers=headers, json=payload, timeout=30)
        if resp.status_code not in (429, 500, 502, 503):
            resp.raise_for_status()
            return resp
        print(f"[sync_pages] HTTP {resp.status_code} on attempt {attempt}/3; waiting {wait_sec}s...")
        time.sleep(wait_sec)
    resp.raise_for_status()
    return resp


def _upsert_page(blog_id: str, token: str, existing: dict[str, dict], slug: str, title: str, content: str, dry_run: bool = False) -> None:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    match = existing.get(slug.lower())
    if match and (match.get("content") or "").strip() == content.strip() and (match.get("title") or "").strip() == title.strip():
        print(f"[sync_pages] Unchanged /p/{slug} ({title})")
        return
    if dry_run:
        action = "UPDATE" if match else "CREATE"
        print(f"[sync_pages] [DRY-RUN] {action} /p/{slug} -> {title}")
        return

    if match:
        page_id = match["id"]
        _request_with_backoff(
            "PATCH",
            f"{_BLOGGER_API}/blogs/{blog_id}/pages/{page_id}",
            headers,
            {"title": title, "content": content},
        )
        print(f"[sync_pages] Updated /p/{slug} ({title})")
    else:
        _request_with_backoff(
            "POST",
            f"{_BLOGGER_API}/blogs/{blog_id}/pages",
            headers,
            {"kind": "blogger#page", "blog": {"id": blog_id}, "title": title, "content": content},
        )
        print(f"[sync_pages] Created /p/{slug} ({title})")
    time.sleep(2.5)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync static and safe tool pages to Blogger.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without calling Blogger write APIs.")
    args = parser.parse_args()

    blog_id = _require_env("BLOGGER_BLOG_ID").strip()
    token = get_access_token()
    existing = _list_existing_pages(blog_id, token)

    # 1. Sync legal/info pages from blogger-pages/
    for filename, title in _STATIC_PAGE_TITLES.items():
        path = _PAGES_DIR / filename
        if path.is_file():
            _upsert_page(blog_id, token, existing, filename, title, path.read_text(encoding="utf-8"), dry_run=args.dry_run)

    # 2. Ensure category hub pages exist (content is rendered dynamically by theme JS)
    for slug, title in _CATEGORY_PAGE_TITLES.items():
        if slug not in existing:
            body = f"<p>Explore our free, 100% browser-based {title} on <a href='{SITE_URL}/'>{SITE_URL}</a>.</p>"
            _upsert_page(blog_id, token, existing, slug, title, body, dry_run=args.dry_run)

    # 3. Ensure all safe tool pages exist (UI & guide rendered dynamically by theme JS)
    for _cat, tools in SOCIAL_KIT_TOOLS.items():
        for title, full_url in tools:
            slug = full_url.split("/p/", 1)[1]
            if slug not in existing:
                body = f"<p>{title} — 100% free client-side creator utility on Social Kit Tools. Your text and local files never leave your browser.</p>"
                _upsert_page(blog_id, token, existing, slug, title, body, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
