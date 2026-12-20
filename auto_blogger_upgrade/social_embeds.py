"""Fetch official, source-backed Tweet and YouTube video embeds for articles."""

import os
import re
import urllib.parse
import requests

from .gemini_client import _discover_text_models, get_api_key

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}
_PAGE_HTML_CACHE: dict[str, str] = {}


def _fetch_page_html(url: str) -> str:
    """Fetch and cache page HTML for the current run to avoid duplicate requests."""
    if not url or "news.google.com" in url:
        return ""
    if url in _PAGE_HTML_CACHE:
        return _PAGE_HTML_CACHE[url]
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=12)
        if resp.status_code == 200:
            _PAGE_HTML_CACHE[url] = resp.text
            return resp.text
    except Exception:
        pass
    _PAGE_HTML_CACHE[url] = ""
    return ""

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
    "twitter": ("X", "X"),
}


_NEWS_DOMAINS = (
    "theverge.com", "wired.com", "9to5google.com", "9to5mac.com", "engadget.com",
    "androidauthority.com", "techcrunch.com", "searchenginejournal.com", "ppc.land",
    "mediapost.com", "socialmediaexaminer.com", "buffer.com", "reuters.com",
    "bloomberg.com", "wsj.com", "nytimes.com", "cnbc.com", "forbes.com",
    "businessinsider.com", "theguardian.com", "bbc.com", "cnn.com", "arstechnica.com",
    "mashable.com", "gizmodo.com", "zdnet.com", "cnet.com", "news.google.com",
    "doubleclick.net", "googletagmanager.com", "google-analytics.com", "schema.org",
    "w3.org", "facebook.com/sharer", "twitter.com/intent", "linkedin.com/sharing",
    "trends.google.com", "google.com/trends",
)


def _is_official_primary_url(url: str) -> bool:
    low = (url or "").lower()
    if not low.startswith("http"):
        return False
    if any(bad in low for bad in _NEWS_DOMAINS):
        return False
    if re.search(r"https?://(?:x|twitter)\.com/[A-Za-z0-9_]+/status/\d+", low):
        return True
    if any(k in low for k in (
        "blog.google", "openai.com", "anthropic.com", "about.fb.com", "ai.meta.com",
        "newsroom.", "blog.", "press.", "support.google.com", "developers.",
        "github.com/", ".gov", "youtube.com/watch", "youtu.be/",
        "apple.com/newsroom", "blogs.microsoft.com", "nvidianews.", "fujifilm.com",
    )):
        return True
    return False


_TRUSTED_OUTLETS = {
    "reuters.com": "Reuters",
    "apnews.com": "Associated Press",
    "bloomberg.com": "Bloomberg",
    "wsj.com": "The Wall Street Journal",
    "ft.com": "Financial Times",
    "bbc.com": "BBC",
    "nytimes.com": "The New York Times",
    "cnbc.com": "CNBC",
    "theverge.com": "The Verge",
    "wired.com": "Wired",
    "techcrunch.com": "TechCrunch",
    "arstechnica.com": "Ars Technica",
    "9to5google.com": "9to5Google",
    "9to5mac.com": "9to5Mac",
    "engadget.com": "Engadget",
    "androidauthority.com": "Android Authority",
    "searchenginejournal.com": "Search Engine Journal",
    "socialmediaexaminer.com": "Social Media Examiner",
    "buffer.com": "Buffer",
}


def _trusted_outlet_label(url: str) -> str | None:
    low = (url or "").lower()
    for dom, name in _TRUSTED_OUTLETS.items():
        if dom in low:
            return name
    return None


def find_official_primary_source(topic: str, source_url: str = "") -> tuple[str | None, str | None]:
    """Prefer a relevant official primary source; otherwise attribute the actual trusted outlet."""
    # 1. Prefer the actual trusted outlet name if source_url is a known publication
    low_src = (source_url or "").lower()
    outlet = _trusted_outlet_label(source_url) if source_url else None

    # 2. Check official primary links inside the source article only if they match the topic
    html = _fetch_page_html(source_url)
    if html:
        topic_anchors = [
            w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", topic or "")
            if w.lower() not in _YT_STOPWORDS
        ][:5]
        links = re.findall(r'href=["\'](https?://[^"\'>\s]+)["\']', html)
        for u in links:
            if not _is_official_primary_url(u):
                continue
            u_low = u.lower()
            # Skip generic/unrelated YouTube or social links in sidebars/footers
            if "youtube.com/" in u_low or "youtu.be/" in u_low:
                continue
            if topic_anchors and not any(a in u_low for a in topic_anchors):
                continue
            label = "Official Statement on X" if ("x.com/" in u_low or "twitter.com/" in u_low) else "Official Announcement"
            return u, label

    # 3. Optional Gemini Google Search grounding (off by default to save API quota)
    if os.environ.get("SKT_GEMINI_EMBED_SEARCH") == "1":
        try:
            api_key = get_api_key()
            prompt = (
                f"Find the official primary source URL for this topic: {topic}. "
                "It MUST be an official company blog post, official press release, official support/docs page, "
                "government regulator notice, or official X/Twitter post from the company itself — "
                "NOT a news article (no The Verge, Wired, 9to5Google, TechCrunch, Reuters, etc.). "
                "Return ONLY the exact https:// URL, or NONE if no official primary link exists."
            )
            models = _discover_text_models(api_key) or ["gemini-flash-latest", "gemini-2.5-flash"]
            for model in models[:2]:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "tools": [{"google_search": {}}],
                        "generationConfig": {"temperature": 0.1},
                    },
                    timeout=20,
                )
                if r.status_code != 200:
                    continue
                data = r.json()
                urls = []
                for cand in data.get("candidates") or []:
                    for p in cand.get("content", {}).get("parts") or []:
                        if p.get("text"):
                            urls.extend(re.findall(r"https?://[^\s<>\"')]+", p["text"]))
                    gm = cand.get("groundingMetadata") or {}
                    for ch in gm.get("groundingChunks") or []:
                        u = (ch.get("web") or {}).get("uri") or ""
                        if u:
                            urls.append(u)
                for u in urls:
                    u_clean = u.rstrip(".,;:)")
                    if _is_official_primary_url(u_clean):
                        label = "Official Statement on X" if ("x.com/" in u_clean or "twitter.com/" in u_clean) else "Official Announcement"
                        print(f"[social_embeds] Found official primary source: {u_clean}")
                        return u_clean, label
        except Exception:
            pass

    # 4. Trusted third-party fallback (never Google Trends/News)
    if source_url and not any(b in low_src for b in ("news.google.com", "trends.google.com", "google.com/trends")):
        if outlet:
            return source_url, outlet
        domain = urllib.parse.urlparse(source_url).netloc.replace("www.", "")
        if domain:
            name = domain.split(".")[0].capitalize()
            return source_url, name
    return None, None


def _extract_from_source_page(source_url: str) -> tuple[str | None, str | None]:
    """Extract tweet URL and YouTube videoId directly cited in the source article."""
    html = _fetch_page_html(source_url)
    if not html:
        return None, None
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
        if re.search(rf"\b{re.escape(kw.strip())}\b", low):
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
    models = _discover_text_models(api_key) or ["gemini-flash-latest", "gemini-2.5-flash"]
    for model in models[:4]:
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
    """Prefer tweet from the source article; else zero-token official search + oEmbed."""
    src_tweet, _ = _extract_from_source_page(source_url)
    if src_tweet:
        emb = _oembed_tweet(src_tweet)
        if emb:
            print(f"[social_embeds] Embedded Tweet from source article: {src_tweet}")
            return emb

    brand = _detect_official_brand(topic_query)
    if os.environ.get("SKT_GEMINI_EMBED_SEARCH") == "1":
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
    else:
        return None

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


_YT_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "over",
    "your", "what", "when", "where", "how", "why", "now", "new", "adds",
    "using", "about", "after", "more", "than", "will", "just", "all",
    "are", "was", "were", "has", "have", "had", "its", "their", "they",
    "official", "news", "report", "reports", "2024", "2025", "2026", "2027",
}


_GENERIC_TITLECASE_WORDS = {
    "appoints", "launches", "debuts", "unveils", "announces", "reveals",
    "introduces", "releases", "updates", "pushes", "tests", "adds", "brings",
    "creator", "creators", "economy", "trends", "trend", "shift", "shifts",
    "platform", "platforms", "feature", "features", "tool", "tools",
    "guide", "review", "study", "survey", "industry", "market", "digital",
    "online", "video", "videos", "model", "models", "agent", "agents",
    "accuracy", "warnings", "students", "customer", "feedback", "native",
    "customization", "drive", "holiday", "engagement", "backlash", "innovation",
}


def _extract_anchor_entities(topic_query: str) -> list[str]:
    """Extract primary brand/product/subject anchors from the headline."""
    brand = _detect_official_brand(topic_query)
    anchors: list[str] = []
    if brand:
        anchors.append(brand[1].lower())
        if brand[0].lower() not in anchors:
            anchors.append(brand[0].lower())
    for raw in re.findall(r"\b[A-Za-z0-9][A-Za-z0-9._-]{1,}\b", topic_query or ""):
        low = raw.lower()
        if low in _YT_STOPWORDS or low in _GENERIC_TITLECASE_WORDS or len(low) < 3 or low in {"ceo", "app", "apps", "ai", "tech"}:
            continue
        if any(c.isupper() for c in raw) or any(c.isdigit() for c in raw):
            if low not in anchors:
                anchors.append(low)
    return anchors


def _youtube_video_matches_topic(vid: str, topic_query: str) -> bool:
    """Verify via YouTube oEmbed (0 AI tokens) that the video is genuinely about this article."""
    try:
        r = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"},
            timeout=8,
        )
        if r.status_code != 200:
            return False
        data = r.json()
        title = (data.get("title") or "").lower()
        author = (data.get("author_name") or "").lower()
        if not title:
            return False
        combined = f"{title} {author}"

        # 1. Require the primary subject/brand anchor (first anchor) to match
        anchors = _extract_anchor_entities(topic_query)
        if anchors:
            brand = _detect_official_brand(topic_query)
            primary_group = [brand[1].lower(), brand[0].lower()] if brand else [anchors[0]]
            if not any(re.search(rf"\b{re.escape(a)}\b", combined) for a in primary_group):
                return False

        # 2. Check specific (non-stopword) topic tokens against the video title
        tokens = list(dict.fromkeys(
            w for w in re.findall(r"[a-z0-9]+", (topic_query or "").lower())
            if len(w) >= 3 and w not in _YT_STOPWORDS
        ))
        if not tokens:
            return bool(anchors)
        matches = sum(1 for t in tokens if re.search(rf"\b{re.escape(t)}\b", title))
        brand = _detect_official_brand(topic_query)
        is_official_channel = bool(brand and brand[1].lower() in author)
        if is_official_channel:
            required = 1 if len(tokens) <= 2 else 2
        else:
            required = 2 if len(tokens) >= 2 else 1
            if len(tokens) >= 5:
                required = max(2, min(3, (len(tokens) + 1) // 2))
        return matches >= required
    except Exception:
        return False


def _find_youtube_via_gemini_search(topic_query: str) -> str | None:
    """Use Gemini Google Search grounding to find a YouTube video matching the exact post title."""
    try:
        api_key = get_api_key()
    except Exception:
        return None
    prompt = (
        f"Find one real, relevant YouTube video specifically about this topic/headline: {topic_query}. "
        "Prefer an official product announcement, demo, or reputable tech coverage of this exact story. "
        "Return ONLY the exact https://www.youtube.com/watch?v=... or https://youtu.be/... URL, or NONE if not found."
    )
    models = _discover_text_models(api_key) or ["gemini-flash-latest", "gemini-2.5-flash"]
    for model in models[:4]:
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
            ids = list(dict.fromkeys(re.findall(
                r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([A-Za-z0-9_-]{11})",
                blob,
            )))
            for vid in ids[:4]:
                if _youtube_video_matches_topic(vid, topic_query):
                    return vid
        except Exception:
            continue
    return None


def find_official_youtube_id(topic_query: str, source_url: str = "") -> str | None:
    """First priority: relevant YouTube video from source article; else strict zero-token search; else None."""
    _, src_yt = _extract_from_source_page(source_url)
    if src_yt:
        if _youtube_video_matches_topic(src_yt, topic_query):
            print(f"[social_embeds] Using relevant YouTube video from source article: {src_yt}")
            return src_yt
        print(f"[social_embeds] Skipping unrelated YouTube video in source article: {src_yt}")

    if os.environ.get("SKT_GEMINI_EMBED_SEARCH") == "1":
        gs_vid = _find_youtube_via_gemini_search(topic_query)
        if gs_vid:
            print(f"[social_embeds] Found relevant YouTube video via Gemini Google Search: {gs_vid}")
            return gs_vid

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
            ids = list(dict.fromkeys(re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', resp.text)))
            for vid in ids[:5]:
                if _youtube_video_matches_topic(vid, topic_query):
                    print(f"[social_embeds] Found relevant YouTube video via search: {vid}")
                    return vid
    except Exception:
        pass

    # Fallback: DuckDuckGo site:youtube.com/watch (useful when datacenter IPs hit YouTube walls)
    try:
        ddg_q = urllib.parse.quote(f"site:youtube.com/watch {search_term}")
        r = requests.get(f"https://html.duckduckgo.com/html/?q={ddg_q}", headers=_HEADERS, timeout=12)
        if r.status_code == 200:
            ids = list(dict.fromkeys(re.findall(r"youtube\.com/watch\?v=([A-Za-z0-9_-]{11})", urllib.parse.unquote(r.text))))
            for vid in ids[:5]:
                if _youtube_video_matches_topic(vid, topic_query):
                    print(f"[social_embeds] Found relevant YouTube video via DDG fallback: {vid}")
                    return vid
    except Exception:
        pass
    return None


def _build_youtube_embed_html(vid: str) -> str:
    return (
        '<div class="skt-embed-video" style="margin:26px 0;">'
        '<div style="position:relative;padding-bottom:56.25%;height:0;overflow:hidden;border-radius:12px;border:1px solid #e2e8f0;">'
        f'<iframe src="https://www.youtube.com/embed/{vid}" title="Official Related Video" '
        'style="position:absolute;top:0;left:0;width:100%;height:100%;border:0;" '
        'loading="lazy" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" allowfullscreen></iframe>'
        '</div></div>'
    )


def build_social_embeds_html(topic_query: str, source_url: str = "") -> str:
    """Return official, source-backed Tweet and/or YouTube embed."""
    blocks = []
    tweet_html = find_official_tweet(topic_query, source_url=source_url)
    if tweet_html:
        blocks.append(tweet_html)

    vid = find_official_youtube_id(topic_query, source_url=source_url)
    if vid:
        blocks.append(_build_youtube_embed_html(vid))
    return "\n".join(blocks)


def _pick_section_slot(sections: list[str], keywords: tuple[str, ...], default_idx: int, avoid_idx: int = -1) -> int:
    """Pick the best <h2> boundary index matching keywords while avoiding another embed's slot."""
    best_idx = -1
    best_score = 0
    for idx, text in enumerate(sections):
        if idx == avoid_idx or idx == 0:
            continue
        low = re.sub(r"<[^>]+>", " ", text).lower()
        if "frequently asked questions" in low or "faq" in low[:40]:
            continue
        score = sum(1 for kw in keywords if kw in low)
        if score > best_score:
            best_score = score
            best_idx = idx
    if best_idx != -1:
        return best_idx
    if default_idx != avoid_idx and 0 < default_idx < len(sections):
        return default_idx
    for idx in range(1, len(sections)):
        if idx != avoid_idx:
            return idx
    return -1


def inject_embeds_into_html(body_html: str, topic_query: str, source_url: str = "") -> str:
    """Place official X/Twitter post and YouTube video separately in relevant sections."""
    tweet_html = find_official_tweet(topic_query, source_url=source_url)
    vid = find_official_youtube_id(topic_query, source_url=source_url)
    video_html = _build_youtube_embed_html(vid) if vid else None

    if not tweet_html and not video_html:
        return body_html

    h2_matches = list(re.finditer(r"<h2\b", body_html, flags=re.IGNORECASE))
    if len(h2_matches) >= 3:
        # Build list of section slices ending at each <h2>
        bounds = [m.start() for m in h2_matches]
        sections = [body_html[:bounds[0]]]
        for i in range(len(bounds)):
            end = bounds[i + 1] if i + 1 < len(bounds) else len(body_html)
            sections.append(body_html[bounds[i]:end])

        tweet_slot = -1
        video_slot = -1
        if tweet_html:
            tweet_slot = _pick_section_slot(
                sections,
                ("announced", "statement", "post", "twitter", "x ", "said", "shared", "ceo", "company", "update"),
                default_idx=1,
            )
        if video_html:
            video_slot = _pick_section_slot(
                sections,
                ("video", "demo", "watch", "how ", "works", "feature", "shorts", "reels", "guide", "steps", "example"),
                default_idx=min(3, len(sections) - 1),
                avoid_idx=tweet_slot,
            )

        # Insert from end to start so string offsets stay valid
        insertions = []
        if tweet_html and 0 < tweet_slot < len(bounds):
            insertions.append((bounds[tweet_slot], tweet_html))
        elif tweet_html:
            insertions.append((bounds[0], tweet_html))

        if video_html and 0 < video_slot < len(bounds):
            insertions.append((bounds[video_slot], video_html))
        elif video_html:
            # Place before trailing Source: paragraph if present, else at end
            src_m = re.search(r"(?is)<p[^>]*>\s*(?:<strong>)?\s*source\s*:", body_html)
            pos = src_m.start() if src_m else len(body_html)
            insertions.append((pos, video_html))

        out = body_html
        for pos, block in sorted(insertions, key=lambda x: x[0], reverse=True):
            out = out[:pos] + block + "\n" + out[pos:]
        return out

    # Fallback for short articles with fewer than 3 <h2> tags: separate by paragraphs
    out = body_html
    if tweet_html:
        p_ends = [m.end() for m in re.finditer(r"</p>", out, flags=re.IGNORECASE)]
        if len(p_ends) >= 2:
            pos = p_ends[1]
            out = out[:pos] + "\n" + tweet_html + out[pos:]
        else:
            out = out + "\n" + tweet_html
    if video_html:
        src_m = re.search(r"(?is)<p[^>]*>\s*(?:<strong>)?\s*source\s*:", out)
        pos = src_m.start() if src_m else len(out)
        out = out[:pos] + video_html + "\n" + out[pos:]
    return out
