"""Blogger API v3 OAuth2 client for publishing posts automatically."""

import os
from typing import List
import requests

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_BLOGGER_API = "https://www.googleapis.com/blogger/v3"


def _require_env(name: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if not val:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return val


def get_access_token() -> str:
    client_id = _require_env("BLOGGER_CLIENT_ID")
    client_secret = _require_env("BLOGGER_CLIENT_SECRET")
    refresh_token = _require_env("BLOGGER_REFRESH_TOKEN")

    resp = requests.post(
        _TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    resp.raise_for_status()
    token = resp.json().get("access_token")
    if not token:
        raise RuntimeError(f"OAuth2 token refresh failed: {resp.text}")
    return token


def get_recent_post_titles(blog_id: str, access_token: str, max_results: int = 30) -> List[str]:
    """Fetch recent published post titles to prevent duplicate topics."""
    url = f"{_BLOGGER_API}/blogs/{blog_id}/posts"
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        params={"maxResults": max_results, "fields": "items(title)"},
        timeout=30,
    )
    if resp.status_code != 200:
        print(f"[blogger] Warning fetching recent posts: HTTP {resp.status_code}")
        return []
    items = resp.json().get("items") or []
    return [item.get("title", "") for item in items if item.get("title")]


def publish_post(
    *,
    title: str,
    html_content: str,
    labels: List[str],
    blog_id: str | None = None,
    is_draft: bool = False,
) -> dict:
    """Publish a post to Blogger via Blogger API v3."""
    target_blog_id = (blog_id or _require_env("BLOGGER_BLOG_ID")).strip()
    access_token = get_access_token()

    clean_labels = [lbl.strip()[:50] for lbl in labels if lbl and lbl.strip()][:8]
    url = f"{_BLOGGER_API}/blogs/{target_blog_id}/posts/"
    payload = {
        "kind": "blogger#post",
        "blog": {"id": target_blog_id},
        "title": title.strip(),
        "content": html_content,
        "labels": clean_labels,
    }

    resp = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        params={"isDraft": "true" if is_draft else "false"},
        json=payload,
        timeout=45,
    )
    resp.raise_for_status()
    return resp.json()
