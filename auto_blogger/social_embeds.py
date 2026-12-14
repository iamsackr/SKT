"""Fetch ONE real visual embed (official X/Twitter tweet embed or playable YouTube iframe)."""

import re
import urllib.parse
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


def find_twitter_embed_html(query: str) -> str | None:
    """Find a real tweet status URL and fetch its official Twitter oEmbed widget."""
    if not query:
        return None
    try:
        q = urllib.parse.quote(f"site:x.com/status {query}")
        search_resp = requests.get(
            f"https://html.duckduckgo.com/html/?q={q}",
            headers=_HEADERS,
            timeout=12,
        )
        if search_resp.status_code == 200:
            m = re.search(r"https?://(?:x|twitter)\.com/[A-Za-z0-9_]+/status/(\d+)", search_resp.text)
            if m:
                tweet_url = m.group(0).replace("https://x.com/", "https://twitter.com/")
                oembed = requests.get(
                    "https://publish.twitter.com/oembed",
                    params={"url": tweet_url, "omit_script": "false", "dnt": "true"},
                    timeout=10,
                )
                if oembed.status_code == 200:
                    embed_html = (oembed.json().get("html") or "").strip()
                    if embed_html:
                        return f'<div class="skt-embed-tweet" style="margin:24px auto;max-width:550px;">{embed_html}</div>'
    except Exception:
        pass
    return None


def build_social_embeds_html(topic_query: str) -> str:
    """Return real visual embeds (official Tweet widget AND playable YouTube player)."""
    blocks = []
    tweet_html = find_twitter_embed_html(topic_query)
    if tweet_html:
        blocks.append(tweet_html)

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
    return "\n".join(blocks)


def inject_embeds_into_html(body_html: str, topic_query: str) -> str:
    """Insert ONE real visual embed before the 3rd <h2> (or at end)."""
    embed_html = build_social_embeds_html(topic_query)
    if not embed_html:
        return body_html

    matches = list(re.finditer(r"<h2\b", body_html, flags=re.IGNORECASE))
    if len(matches) >= 3:
        pos = matches[2].start()
        return body_html[:pos] + embed_html + "\n" + body_html[pos:]
    return body_html + "\n" + embed_html
