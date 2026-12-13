"""Fetch real, topic-matched YouTube video & Reddit discussion embeds for articles."""

import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
import requests

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}


def find_youtube_video_id(query: str) -> str | None:
    """Return the first real YouTube videoId matching the article topic."""
    if not query:
        return None
    try:
        q = urllib.parse.quote(query)
        resp = requests.get(f"https://www.youtube.com/results?search_query={q}", headers=_HEADERS, timeout=15)
        if resp.status_code != 200:
            return None
        ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', resp.text)
        return ids[0] if ids else None
    except Exception:
        return None


def find_reddit_thread(query: str) -> tuple[str, str] | None:
    """Find a real Reddit discussion link via Google News RSS."""
    if not query:
        return None
    try:
        q = urllib.parse.quote(f"site:reddit.com {query}")
        url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
        resp = requests.get(url, headers=_HEADERS, timeout=15)
        if resp.status_code != 200:
            return None
        root = ET.fromstring(resp.content)
        item = root.find("./channel/item")
        if item is not None:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if title and link:
                return title, link
    except Exception:
        pass
    return None


def build_social_embeds_html(topic_query: str) -> str:
    """Build clean HTML with an embedded YouTube video and/or Reddit discussion."""
    blocks = []
    vid = find_youtube_video_id(topic_query)
    if vid:
        blocks.append(
            '<div class="skt-embed-video" style="margin:28px 0;">'
            '<div style="position:relative;padding-bottom:56.25%;height:0;overflow:hidden;border-radius:12px;border:1px solid #e2e8f0;">'
            f'<iframe src="https://www.youtube.com/embed/{vid}" title="Related YouTube Video" '
            'style="position:absolute;top:0;left:0;width:100%;height:100%;border:0;" '
            'loading="lazy" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe>'
            '</div></div>'
        )

    reddit = find_reddit_thread(topic_query)
    if reddit:
        r_title, r_link = reddit
        safe_title = html.escape(r_title, quote=True)
        safe_link = html.escape(r_link, quote=True)
        blocks.append(
            '<div class="skt-embed-reddit" style="margin:22px 0;padding:14px 18px;background:#f8fafc;border:1px solid #e2e8f0;border-left:4px solid #ea580c;border-radius:10px;">'
            '<div style="font-size:0.78rem;font-weight:700;text-transform:uppercase;color:#ea580c;margin-bottom:4px;">Community Discussion on Reddit</div>'
            f'<a href="{safe_link}" target="_blank" rel="noopener noreferrer" style="color:#0f172a;font-weight:600;text-decoration:none;">{safe_title} &rarr;</a>'
            '</div>'
        )
    return "\n".join(blocks)


def inject_embeds_into_html(body_html: str, topic_query: str) -> str:
    """Insert real social embeds before the 3rd <h2> (or before FAQ / end)."""
    embed_html = build_social_embeds_html(topic_query)
    if not embed_html:
        return body_html

    matches = list(re.finditer(r"<h2\b", body_html, flags=re.IGNORECASE))
    if len(matches) >= 3:
        pos = matches[2].start()
        return body_html[:pos] + embed_html + "\n" + body_html[pos:]
    return body_html + "\n" + embed_html
