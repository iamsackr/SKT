"""Scan all live Blogger posts, revert thin (<350w) posts to Draft, and fix layout on good posts."""

import argparse
import os
import re
import time
import requests

from .blogger_client import get_access_token, _BLOGGER_API, _require_env
from .writer import _place_summary_box_after_first_p


def _plain_word_count(html_text: str) -> int:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html_text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\bSource:\s*.*$", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    return len(text.split()) if text else 0


def _dedupe_source_lines(html_text: str) -> str:
    matches = list(re.finditer(r"(?is)<p[^>]*>\s*(?:<strong>)?\s*source\s*:.*?</p>", html_text or ""))
    if len(matches) <= 1:
        return html_text
    # Keep only the last Source: paragraph
    out = html_text
    for m in reversed(matches[:-1]):
        out = out[:m.start()] + out[m.end():]
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _list_live_posts(blog_id: str, token: str) -> list[dict]:
    posts = []
    page_token = None
    while True:
        params = {
            "status": "LIVE",
            "maxResults": 50,
            "fields": "nextPageToken,items(id,title,url,content)",
        }
        if page_token:
            params["pageToken"] = page_token
        r = requests.get(
            f"{_BLOGGER_API}/blogs/{blog_id}/posts",
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=30,
        )
        r.raise_for_status()
        data = r.json()
        posts.extend(data.get("items") or [])
        page_token = data.get("nextPageToken")
        if not page_token:
            break
    return posts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-words", type=int, default=350)
    parser.add_argument("--apply", action="store_true", help="Actually revert thin posts and patch layout fixes")
    args = parser.parse_args()

    blog_id = _require_env("BLOGGER_BLOG_ID")
    token = get_access_token()
    posts = _list_live_posts(blog_id, token)
    print(f"[cleanup] Found {len(posts)} live posts. min_words={args.min_words}, apply={args.apply}")

    reverted = 0
    patched = 0
    kept = 0

    for idx, post in enumerate(posts, 1):
        pid = post["id"]
        title = (post.get("title") or "").strip()
        content = post.get("content") or ""
        wc = _plain_word_count(content)

        if wc < args.min_words:
            print(f"[cleanup] ({idx}/{len(posts)}) THIN ({wc}w) -> revert to Draft: {title}")
            if args.apply:
                r = requests.post(
                    f"{_BLOGGER_API}/blogs/{blog_id}/posts/{pid}/revert",
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=30,
                )
                if r.status_code == 429:
                    time.sleep(5)
                    r = requests.post(
                        f"{_BLOGGER_API}/blogs/{blog_id}/posts/{pid}/revert",
                        headers={"Authorization": f"Bearer {token}"},
                        timeout=30,
                    )
                r.raise_for_status()
                reverted += 1
                time.sleep(1.2)
            else:
                reverted += 1
            continue

        fixed = _dedupe_source_lines(content)
        fixed = _place_summary_box_after_first_p(fixed)
        if fixed != content:
            print(f"[cleanup] ({idx}/{len(posts)}) FIX layout ({wc}w): {title}")
            if args.apply:
                r = requests.patch(
                    f"{_BLOGGER_API}/blogs/{blog_id}/posts/{pid}",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"content": fixed},
                    timeout=30,
                )
                if r.status_code == 429:
                    time.sleep(5)
                    r = requests.patch(
                        f"{_BLOGGER_API}/blogs/{blog_id}/posts/{pid}",
                        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                        json={"content": fixed},
                        timeout=30,
                    )
                r.raise_for_status()
                patched += 1
                time.sleep(1.2)
            else:
                patched += 1
        else:
            kept += 1

    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(f"[cleanup] Done ({mode}): total={len(posts)}, reverted_thin={reverted}, layout_fixed={patched}, clean_kept={kept}")


if __name__ == "__main__":
    main()
