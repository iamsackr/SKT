"""Fetch ONE real, topic-matched social embed (X, YouTube, Instagram, Facebook, or Reddit)."""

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


def _find_rss_social_item(site_domain: str, query: str) -> tuple[str, str] | None:
    """Find a real social post/thread link via Google News RSS."""
    if not query:
        return None
    try:
        q = urllib.parse.quote(f"site:{site_domain} {query}")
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
    """Return ONLY ONE real embedded/featured social source (prefer X/Twitter or YouTube)."""
    # 1. Prefer X / Twitter post if indexed
    x_post = _find_rss_social_item("x.com", topic_query) or _find_rss_social_item("twitter.com", topic_query)
    if x_post:
        t_title, t_link = x_post
        return (
            '<div class="skt-embed-social" style="margin:24px 0;padding:16px 20px;background:#f8fafc;border:1px solid #e2e8f0;border-left:4px solid #0f172a;border-radius:10px;">'
            '<div style="font-size:0.78rem;font-weight:700;text-transform:uppercase;color:#0f172a;margin-bottom:6px;">Related Post on X (Twitter)</div>'
            f'<a href="{html.escape(t_link, quote=True)}" target="_blank" rel="noopener noreferrer" style="color:#0f172a;font-weight:600;text-decoration:none;">{html.escape(t_title, quote=True)} &rarr;</a>'
            '</div>'
        )

    # 2. Otherwise embed real YouTube video
    vid = find_youtube_video_id(topic_query)
    if vid:
        return (
            '<div class="skt-embed-video" style="margin:28px 0;">'
            '<div style="position:relative;padding-bottom:56.25%;height:0;overflow:hidden;border-radius:12px;border:1px solid #e2e8f0;">'
            f'<iframe src="https://www.youtube.com/embed/{vid}" title="Related YouTube Video" '
            'style="position:absolute;top:0;left:0;width:100%;height:100%;border:0;" '
            'loading="lazy" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe>'
            '</div></div>'
        )

    # 3. Otherwise fallback to 1 real Instagram, Facebook, or Reddit post
    for domain, label, accent in [
        ("instagram.com", "Related Post on Instagram", "#db2777"),
        ("facebook.com", "Related Post on Facebook", "#1877f2"),
        ("reddit.com", "Community Discussion on Reddit", "#ea580c"),
    ]:
        found = _find_rss_social_item(domain, topic_query)
        if found:
            s_title, s_link = found
            return (
                f'<div class="skt-embed-social" style="margin:24px 0;padding:16px 20px;background:#f8fafc;border:1px solid #e2e8f0;border-left:4px solid {accent};border-radius:10px;">'
                f'<div style="font-size:0.78rem;font-weight:700;text-transform:uppercase;color:{accent};margin-bottom:6px;">{label}</div>'
                f'<a href="{html.escape(s_link, quote=True)}" target="_blank" rel="noopener noreferrer" style="color:#0f172a;font-weight:600;text-decoration:none;">{html.escape(s_title, quote=True)} &rarr;</a>'
                '</div>'
            )

    return ""


def inject_embeds_into_html(body_html: str, topic_query: str) -> str:
    """Insert ONE real social embed before the 3rd <h2> (or at end)."""
    embed_html = build_social_embeds_html(topic_query)
    if not embed_html:
        return body_html

    matches = list(re.finditer(r"<h2\b", body_html, flags=re.IGNORECASE))
    if len(matches) >= 3:
        pos = matches[2].start()
        return body_html[:pos] + embed_html + "\n" + body_html[pos:]
    return body_html + "\n" + embed_html
