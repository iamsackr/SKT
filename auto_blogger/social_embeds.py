"""Fetch official, source-backed Tweet and YouTube video embeds for articles."""

import os
import re
import urllib.parse
import requests

from .gemini_client import get_api_key

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

# Official verified brand/company X handles & YouTube channel names
_OFFICIAL_ACCOUNTS = {
    "openai": ("OpenAI", "OpenAI"),
    "chatgpt": ("OpenAI", "OpenAI"),
    "sora": ("OpenAI", "OpenAI"),
    "gemini": ("Google", "Google"),
    "google": ("Google", "Google"),
    "deepmind": ("GoogleDeepMind", "Google DeepMind"),
    "android": ("Android", "Android"),
    "pixel": ("madebygoogle", "Made by Google"),
    "youtube": ("YouTube", "YouTube"),
    "shorts": ("YouTubeCreators", "YouTube Creators"),
    "anthropic": ("AnthropicAI", "Anthropic"),
    "claude": ("AnthropicAI", "Anthropic"),
    "meta": ("Meta", "Meta"),
    "llama": ("AIatMeta", "AI at Meta"),
    "instagram": ("instagram", "Instagram"),
    "reels": ("creators", "Instagram Creators"),
    "tiktok": ("tiktok_us", "TikTok"),
    "whatsapp": ("WhatsApp", "WhatsApp"),
    "threads": ("threads", "Threads"),
    "grok": ("xai", "xAI"),
    "deepseek": ("deepseek_ai", "DeepSeek"),
    "perplexity": ("perplexity_ai", "Perplexity AI"),
    "midjourney": ("midjourney", "Midjourney"),
    "adobe": ("Adobe", "Adobe"),
    "snapchat": ("Snapchat", "Snapchat"),
    "pinterest": ("Pinterest", "Pinterest"),
    "reddit": ("Reddit", "Reddit"),
    "discord": ("discord", "Discord"),
    "telegram": ("telegram", "Telegram"),
    "apple": ("Apple", "Apple"),
    "iphone": ("Apple", "Apple"),
    "microsoft": ("Microsoft", "Microsoft"),
    "copilot": ("Microsoft", "Microsoft"),
    "nvidia": ("nvidia", "NVIDIA"),
    "samsung": ("SamsungMobile", "Samsung"),
    "x ": ("X", "X"),
}


def _extract_from_source_page(source_url: str) -> tuple[str | None, str | None]:
    """Extract tweet URL and YouTube videoId directly cited in the source article."""
    if not source_url or "news.google.com" in source_url:
        return None, None
    try:
        resp = requests.get(source_url, headers=_HEADERS, timeout=12)
        if resp.status_code != 200:
            return None, None
        html = resp.text
        tweet_m = re.search(r"https?://(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/(\d+)", html)
        tweet_url = None
        if tweet_m and tweet_m.group(1).lower() not in ("intent", "share", "home", "search"):
            tweet_url = f"https://twitter.com/{tweet_m.group(1)}/status/{tweet_m.group(2)}"

        yt_m = re.search(
            r"(?:youtube\.com/embed/|youtube-nocookie\.com/embed/|youtu\.be/)([A-Za-z0-9_-]{11})",
            html,
        )
        yt_id = yt_m.group(1) if yt_m else None
        return tweet_url, yt_id
    except Exception:
        return None, None


def _oembed_tweet(tweet_url: str) -> str | None:
    try:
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


def _detect_official_brand(topic_query: str) -> tuple[str, str] | None:
    low = (topic_query or "").lower()
    for kw, pair in _OFFICIAL_ACCOUNTS.items():
        if kw in low:
            return pair
    return None


def _find_tweet_via_gemini_search(topic_query: str, handle: str | None = None) -> str | None:
    """Use Gemini Google Search grounding to find a real, verifiable X/Twitter status URL."""
    try:
        api_key = get_api_key()
    except Exception:
        return None
    target = f"from @{handle} (or an official tech/news account) " if handle else ""
    prompt = (
        f"Find one real, recent X (Twitter) post URL {target}about: {topic_query}. "
        "Return ONLY the exact https://x.com/.../status/... URL, or NONE if not found."
    )
    for model in ("gemini-2.5-flash", "gemini-flash-latest", "gemini-2.0-flash"):
        try:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "tools": [{"google_search": {}}],
                    "generationConfig": {"temperature": 0.1},
                },
                timeout=20,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            text_parts = []
            for cand in data.get("candidates") or []:
                for p in cand.get("content", {}).get("parts") or []:
                    if p.get("text"):
                        text_parts.append(p["text"])
                gm = cand.get("groundingMetadata") or {}
                for ch in gm.get("groundingChunks") or []:
                    u = (ch.get("web") or {}).get("uri") or ""
                    if u:
                        text_parts.append(u)
            blob = "\n".join(text_parts)
            m = re.search(r"https?://(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/(\d{10,22})", blob)
            if m and m.group(1).lower() not in ("intent", "share", "home", "search", "i"):
                return f"https://twitter.com/{m.group(1)}/status/{m.group(2)}"
        except Exception:
            continue
    return None


def find_official_tweet(topic_query: str, source_url: str = "") -> str | None:
    """Prefer tweet from the source article; else search via Gemini Google Search + oEmbed."""
    src_tweet, _ = _extract_from_source_page(source_url)
    if src_tweet:
        emb = _oembed_tweet(src_tweet)
        if emb:
            print(f"[social_embeds] Embedded Tweet from source article: {src_tweet}")
            return emb

    brand = _detect_official_brand(topic_query)
    handle = brand[0] if brand else None
    gs_tweet = _find_tweet_via_gemini_search(topic_query, handle=handle)
    if gs_tweet:
        emb = _oembed_tweet(gs_tweet)
        if emb:
            print(f"[social_embeds] Embedded Tweet via Gemini Google Search: {gs_tweet}")
            return emb

    short_kw = " ".join((topic_query or "").split()[:5])
    queries = []
    if brand:
        handle, _ = brand
        queries.append((handle, f"site:x.com/{handle}/status {short_kw}"))
        queries.append((handle, f"site:x.com/{handle}/status"))
    queries.append((None, f"site:x.com/*/status {short_kw}"))

    for handle, q_raw in queries:
        try:
            q = urllib.parse.quote(q_raw)
            r = requests.get(f"https://html.duckduckgo.com/html/?q={q}", headers=_HEADERS, timeout=12)
            if r.status_code != 200:
                continue
            pattern = (
                rf"https?://(?:x|twitter)\.com/{re.escape(handle)}/status/(\d+)"
                if handle
                else r"https?://(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/(\d+)"
            )
            m = re.search(pattern, urllib.parse.unquote(r.text), re.IGNORECASE)
            if m:
                if handle:
                    url = f"https://twitter.com/{handle}/status/{m.group(1)}"
                else:
                    if m.group(1).lower() in ("intent", "share", "home", "search", "i"):
                        continue
                    url = f"https://twitter.com/{m.group(1)}/status/{m.group(2)}"
                emb = _oembed_tweet(url)
                if emb:
                    print(f"[social_embeds] Embedded Tweet via search: {url}")
                    return emb
        except Exception:
            pass
    return None


def find_official_youtube_id(topic_query: str, source_url: str = "") -> str | None:
    """Prefer YouTube video from source article; else search official brand / topic YouTube video."""
    _, src_yt = _extract_from_source_page(source_url)
    if src_yt:
        print(f"[social_embeds] Using YouTube video from source article: {src_yt}")
        return src_yt

    brand = _detect_official_brand(topic_query)
    search_term = f"{brand[1]} {topic_query}" if brand else topic_query
    q = urllib.parse.quote(search_term)
    try:
        resp = requests.get(
            f"https://www.youtube.com/results?search_query={q}",
            headers=_HEADERS,
            cookies={"CONSENT": "YES+cb"},
            timeout=15,
        )
        if resp.status_code == 200:
            ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', resp.text)
            if ids:
                print(f"[social_embeds] Found YouTube video via search: {ids[0]}")
                return ids[0]
    except Exception:
        pass

    # Fallback: DuckDuckGo site:youtube.com/watch (useful when datacenter IPs hit YouTube walls)
    try:
        ddg_q = urllib.parse.quote(f"site:youtube.com/watch {search_term}")
        r = requests.get(f"https://html.duckduckgo.com/html/?q={ddg_q}", headers=_HEADERS, timeout=12)
        if r.status_code == 200:
            m = re.search(r"youtube\.com/watch\?v=([A-Za-z0-9_-]{11})", urllib.parse.unquote(r.text))
            if m:
                print(f"[social_embeds] Found YouTube video via DDG fallback: {m.group(1)}")
                return m.group(1)
    except Exception:
        pass
    return None


def build_social_embeds_html(topic_query: str, source_url: str = "") -> str:
    """Return official, source-backed Tweet and/or YouTube embed."""
    blocks = []
    tweet_html = find_official_tweet(topic_query, source_url=source_url)
    if tweet_html:
        blocks.append(tweet_html)

    vid = find_official_youtube_id(topic_query, source_url=source_url)
    if vid:
        blocks.append(
            '<div class="skt-embed-video" style="margin:28px 0;">'
            '<div style="position:relative;padding-bottom:56.25%;height:0;overflow:hidden;border-radius:12px;border:1px solid #e2e8f0;">'
            f'<iframe src="https://www.youtube.com/embed/{vid}" title="Official Related Video" '
            'style="position:absolute;top:0;left:0;width:100%;height:100%;border:0;" '
            'loading="lazy" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe>'
            '</div></div>'
        )
    return "\n".join(blocks)


def inject_embeds_into_html(body_html: str, topic_query: str, source_url: str = "") -> str:
    """Insert official visual embeds before the 3rd <h2> (or at end)."""
    embed_html = build_social_embeds_html(topic_query, source_url=source_url)
    if not embed_html:
        return body_html

    matches = list(re.finditer(r"<h2\b", body_html, flags=re.IGNORECASE))
    if len(matches) >= 3:
        pos = matches[2].start()
        return body_html[:pos] + embed_html + "\n" + body_html[pos:]
    return body_html + "\n" + embed_html
