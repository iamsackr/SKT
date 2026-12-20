"""Live trending topic discovery & Discover-potential scoring for Social Kit Tools."""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import List, Set
import requests

from .config import (
    CREATOR_SOCIAL_RSS_FEEDS,
    DIRECT_TECH_RSS_FEEDS,
    GOOGLE_NEWS_RSS_FEEDS,
    GOOGLE_TRENDS_RSS_FEEDS,
    MENU_CATEGORIES,
    NICHE_KEYWORDS,
    REDDIT_JSON_FEEDS,
)
from .gemini_client import _discover_text_models, extract_json, generate_text, get_api_key

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; SocialKitAutoBlogger/1.0; +https://www.socialkittools.com)"
}


@dataclass
class TrendCandidate:
    title: str
    url: str
    source: str
    summary: str
    published: str
    score: int = 0

    @property
    def fingerprint(self) -> str:
        norm = re.sub(r"[^a-z0-9]+", " ", self.title.lower()).strip()
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


_NICHE_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(kw) for kw in NICHE_KEYWORDS) + r")\b",
    re.IGNORECASE,
)


def _matches_niche(text: str) -> bool:
    return bool(_NICHE_PATTERN.search(text or ""))


def _clean_html_text(raw: str) -> str:
    return re.sub(r"<[^>]+>", " ", raw or "").strip()


def fetch_direct_tech_rss(feeds: List[str] | None = None, base_score: int = 7) -> List[TrendCandidate]:
    """Fetch direct publisher RSS/Atom feeds with real, crawlable article URLs."""
    items: List[TrendCandidate] = []
    atom_ns = "{http://www.w3.org/2005/Atom}"
    for feed_url in (feeds if feeds is not None else DIRECT_TECH_RSS_FEEDS):
        try:
            resp = requests.get(feed_url, headers=_HEADERS, timeout=20)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            # Standard RSS 2.0
            rss_items = root.findall("./channel/item")
            if rss_items:
                for item in rss_items[:8]:
                    title = (item.findtext("title") or "").strip()
                    link = (item.findtext("link") or "").strip()
                    pub = (item.findtext("pubDate") or "").strip()
                    desc = _clean_html_text(item.findtext("description") or "")
                    if title and link:
                        items.append(
                            TrendCandidate(
                                title=title,
                                url=link,
                                source=feed_url.split("/")[2],
                                summary=desc[:400],
                                published=pub,
                                score=base_score,
                            )
                        )
            else:
                # Atom feed (e.g. The Verge)
                for entry in root.findall(f"{atom_ns}entry")[:8]:
                    title = (entry.findtext(f"{atom_ns}title") or "").strip()
                    link_el = entry.find(f"{atom_ns}link")
                    link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
                    pub = (entry.findtext(f"{atom_ns}published") or entry.findtext(f"{atom_ns}updated") or "").strip()
                    desc = _clean_html_text(entry.findtext(f"{atom_ns}summary") or entry.findtext(f"{atom_ns}content") or "")
                    if title and link:
                        items.append(
                            TrendCandidate(
                                title=title,
                                url=link,
                                source=feed_url.split("/")[2],
                                summary=desc[:400],
                                published=pub,
                                score=base_score,
                            )
                        )
        except Exception as exc:
            print(f"[trends] Direct RSS warning ({feed_url}): {exc}")
    return items


def fetch_google_news_rss() -> List[TrendCandidate]:
    items: List[TrendCandidate] = []
    for feed_url in GOOGLE_NEWS_RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=_HEADERS, timeout=20)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            for item in root.findall("./channel/item")[:12]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                desc = _clean_html_text(item.findtext("description") or "")
                if title and link:
                    items.append(
                        TrendCandidate(
                            title=title,
                            url=link,
                            source="Google News",
                            summary=desc[:400],
                            published=pub,
                            score=5,
                        )
                    )
        except Exception as exc:
            print(f"[trends] Google News RSS warning ({feed_url[:50]}): {exc}")
    return items


def fetch_google_trends_rss() -> List[TrendCandidate]:
    items: List[TrendCandidate] = []
    for feed_url in GOOGLE_TRENDS_RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=_HEADERS, timeout=20)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            for item in root.findall("./channel/item")[:25]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                desc = _clean_html_text(item.findtext("description") or "")
                # Also inspect ht:news_item_title if present
                news_titles = " ".join(
                    (el.text or "") for el in item.iter() if el.tag.endswith("news_item_title")
                )
                combined = f"{title} {desc} {news_titles}"
                if title and _matches_niche(combined):
                    items.append(
                        TrendCandidate(
                            title=title,
                            url=link,
                            source="Google Trends",
                            summary=(news_titles or desc)[:400],
                            published=pub,
                            score=2,
                        )
                    )
        except Exception as exc:
            print(f"[trends] Google Trends RSS warning ({feed_url}): {exc}")
    return items


def fetch_reddit_trends() -> List[TrendCandidate]:
    items: List[TrendCandidate] = []
    for feed_url in REDDIT_JSON_FEEDS:
        try:
            resp = requests.get(feed_url, headers=_HEADERS, timeout=20)
            resp.raise_for_status()
            children = resp.json().get("data", {}).get("children", [])
            for child in children[:10]:
                post = child.get("data", {})
                if post.get("stickied"):
                    continue
                title = (post.get("title") or "").strip()
                ups = int(post.get("ups") or 0)
                if not title or ups < 15:
                    continue
                items.append(
                    TrendCandidate(
                        title=title,
                        url=f"https://www.reddit.com{post.get('permalink', '')}",
                        source=f"Reddit r/{post.get('subreddit', 'social')}",
                        summary=(post.get("selftext") or "")[:350],
                        published="",
                        score=2 if ups < 100 else 4,
                    )
                )
        except Exception as exc:
            print(f"[trends] Reddit warning ({feed_url}): {exc}")
    return items


def fetch_x_trending_tech() -> List[TrendCandidate]:
    """Use Gemini Google Search grounding to find breaking tech & social media discussions on X right now."""
    items: List[TrendCandidate] = []
    try:
        api_key = get_api_key()
    except Exception:
        return items

    prompt = (
        "Find 6 breaking tech, AI, YouTube, Instagram, Facebook, X, or creator news stories "
        "that people are actively discussing on X (Twitter) and tech news in the last 1 to 2 hours. "
        "For each story, return a JSON array of objects with keys: "
        '"title", "url" (real article or official x.com post URL), "summary". '
        "Return JSON array only."
    )
    models = _discover_text_models(api_key) or ["gemini-flash-latest", "gemini-2.5-flash"]
    for model in models[:3]:
        try:
            resp = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "tools": [{"google_search": {}}],
                    "generationConfig": {"temperature": 0.2},
                },
                timeout=20,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            text_blob = ""
            for cand in data.get("candidates") or []:
                for p in cand.get("content", {}).get("parts") or []:
                    if p.get("text"):
                        text_blob += p["text"] + "\n"
            parsed = extract_json(text_blob)
            if isinstance(parsed, list):
                now_iso = datetime.now(timezone.utc).isoformat()
                for row in parsed[:6]:
                    t = (row.get("title") or "").strip()
                    u = (row.get("url") or "").strip()
                    s = (row.get("summary") or "").strip()
                    if t and u.startswith("http"):
                        items.append(
                            TrendCandidate(
                                title=t,
                                url=u,
                                source="X & Live Search",
                                summary=s[:400],
                                published=now_iso,
                                score=9,
                            )
                        )
            if items:
                break
        except Exception:
            continue
    return items


def _age_hours(published: str) -> float | None:
    """Return candidate age in hours, or None if timestamp is missing/unparseable."""
    raw = (published or "").strip()
    if not raw:
        return None
    dt = None
    try:
        dt = parsedate_to_datetime(raw)
    except Exception:
        pass
    if dt is None:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600.0)


_EVENT_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "over", "its",
    "your", "what", "when", "where", "how", "why", "now", "new", "adds", "add",
    "using", "about", "after", "more", "than", "will", "just", "rolls", "out",
    "launches", "launch", "announces", "announced", "unveils", "brings", "gets",
    "update", "updates", "feature", "features", "users", "tool", "tools", "app",
    "can", "are", "was", "has", "have", "says", "said", "report", "reports",
}


def _content_tokens(text: str) -> set:
    return {
        w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(w) >= 3 and w not in _EVENT_STOPWORDS
    }


def _is_same_event(title_a: str, title_b: str) -> bool:
    """Return True if two headlines likely describe the same news event or topic."""
    ta = _content_tokens(title_a)
    tb = _content_tokens(title_b)
    if not ta or not tb:
        return False
    shared = ta & tb
    if len(shared) >= 3:
        return True
    overlap = len(shared) / max(1, min(len(ta), len(tb)))
    return len(shared) >= 2 and overlap >= 0.50


def _is_direct_article_url(url: str) -> bool:
    low = (url or "").lower()
    return bool(low.startswith("http")) and "news.google.com" not in low and "trends.google.com" not in low


def collect_candidates(
    excluded_titles: Set[str],
    excluded_hashes: Set[str],
    excluded_urls: Set[str] | None = None,
) -> List[TrendCandidate]:
    """Gather, deduplicate, and filter trending candidates.

    Tech/AI news prefers <=1h-2h (expanding up to 12h if needed); Social Media
    & Creator Tips RSS feeds publish less frequently so they are allowed up to 36h-48h.
    Google Trends RSS (no full article URL) is excluded.
    """
    raw = (
        fetch_x_trending_tech()
        + fetch_direct_tech_rss()
        + fetch_direct_tech_rss(CREATOR_SOCIAL_RSS_FEEDS, base_score=8)
        + fetch_google_news_rss()
    )
    norm_excluded = {re.sub(r"[^a-z0-9]+", " ", t.lower()).strip() for t in excluded_titles if t}
    bad_urls = {(u or "").strip().rstrip("/") for u in (excluded_urls or set()) if u}

    def _filter_by_window(max_hrs: float, social_max_hrs: float = 36.0, allow_undated: bool = False) -> List[TrendCandidate]:
        seen_fp = set(excluded_hashes)
        out: List[TrendCandidate] = []
        for c in raw:
            if "trends.google.com" in (c.url or "").lower():
                continue
            age = _age_hours(c.published)
            if age is None and not allow_undated:
                continue
            is_social = _category_match_score(c, "Social Media") > 0 or _category_match_score(c, "Creator Tips") > 0
            limit = social_max_hrs if is_social else max_hrs
            if age is not None and age > limit:
                continue
            clean_url = (c.url or "").strip().rstrip("/")
            if clean_url and clean_url in bad_urls:
                continue
            fp = c.fingerprint
            norm = re.sub(r"[^a-z0-9]+", " ", c.title.lower()).strip()
            if fp in seen_fp or norm in norm_excluded:
                continue
            if any(_is_same_event(c.title, ex) for ex in excluded_titles if ex):
                continue
            if any(_is_same_event(c.title, prev.title) for prev in out):
                continue
            seen_fp.add(fp)
            recency_bonus = 6 if (age is not None and age <= 1.0) else (3 if (age is not None and age <= 2.0) else 0)
            out.append(
                TrendCandidate(
                    title=c.title,
                    url=c.url,
                    source=c.source,
                    summary=c.summary,
                    published=c.published,
                    score=c.score + recency_bonus,
                )
            )
        return out

    unique = _filter_by_window(1.0, social_max_hrs=36.0, allow_undated=False)
    direct_count = sum(1 for c in unique if _is_direct_article_url(c.url))
    if direct_count < 3:
        print("[trends] Fewer than 3 direct candidates within 1 hour; expanding window to 2 hours...")
        unique = _filter_by_window(2.0, social_max_hrs=36.0, allow_undated=False)
        direct_count = sum(1 for c in unique if _is_direct_article_url(c.url))
    if direct_count < 3:
        print("[trends] Fewer than 3 direct candidates within 2 hours; expanding to 12 hours...")
        unique = _filter_by_window(12.0, social_max_hrs=48.0, allow_undated=True)

    # Always prefer direct crawlable publisher URLs over news.google.com wrappers
    unique.sort(key=lambda x: (1 if _is_direct_article_url(x.url) else 0, x.score), reverse=True)
    return unique[:50]


_CATEGORY_KEYWORDS = {
    "AI Models": [
        "llm", "gpt", "gemini", "claude", "llama", "grok", "deepseek", "mistral",
        "model", "openai", "anthropic", "reasoning", "weights", "benchmark", "multimodal",
    ],
    "AI Tools": [
        "tool", "app", "agent", "copilot", "perplexity", "midjourney", "sora", "veo",
        "generator", "workflow", "plugin", "extension", "cursor", "assistant", "coding", "automation",
    ],
    "Latest Tech": [
        "apple", "iphone", "android", "samsung", "google", "pixel", "microsoft", "windows",
        "nvidia", "chip", "browser", "chrome", "cybersecurity", "smartphone", "hardware", "device",
    ],
    "Social Media": [
        "youtube", "tiktok", "instagram", "facebook", "twitter", "x.com", "threads",
        "snapchat", "pinterest", "reddit", "whatsapp", "telegram", "discord", "social", "reels", "shorts",
    ],
    "Creator Tips": [
        "creator", "youtuber", "influencer", "monetization", "editing", "thumbnail",
        "caption", "transcript", "podcast", "streaming", "capcut", "views", "subscribers",
        "algorithm", "buffer", "socialmediaexaminer", "marketing", "growth", "engagement",
    ],
}


def _category_match_score(c: TrendCandidate, category: str) -> int:
    kws = _CATEGORY_KEYWORDS.get(category, [])
    if not kws:
        return 0
    title = c.title.lower()
    rest = f"{c.summary} {c.source} {c.url}".lower()
    # Title matches count triple: a passing mention in the summary should
    # not make an AI story count as Social Media or Latest Tech.
    return sum(3 for kw in kws if kw in title) + sum(1 for kw in kws if kw in rest)


def pick_best_discover_topic(
    candidates: List[TrendCandidate],
    target_category: str = "",
    recent_titles: List[str] | None = None,
) -> dict:
    """Use Gemini to pick the single best trending topic for Google Discover & Search."""
    if not candidates:
        raise RuntimeError("No fresh trending candidates found across RSS/Reddit feeds.")

    direct_pool = [c for c in candidates if _is_direct_article_url(c.url)]
    pool = direct_pool if len(direct_pool) >= 3 else [c for c in candidates if "trends.google.com" not in (c.url or "").lower()]
    category_fallback = False
    if target_category:
        # Hard filter: when enough direct-URL stories genuinely fit the target
        # category, the editor may only choose among those.
        matches = [c for c in pool if _category_match_score(c, target_category) >= 3]
        if len(matches) >= 3:
            pool = matches
        else:
            category_fallback = True
        pool.sort(
            key=lambda c: (
                1 if _is_direct_article_url(c.url) else 0,
                _category_match_score(c, target_category) > 0,
                _category_match_score(c, target_category),
                c.score,
            ),
            reverse=True,
        )
    else:
        pool.sort(key=lambda c: (1 if _is_direct_article_url(c.url) else 0, c.score), reverse=True)
    direct_pool = [c for c in pool if _is_direct_article_url(c.url)]
    if len(direct_pool) >= 3:
        pool = direct_pool[:18]
    else:
        pool = pool[:18]

    formatted = "\n".join(
        f"{idx + 1}. [{c.source}] {c.title} — {c.summary[:130]}"
        for idx, c in enumerate(pool)
    )

    categories_list = ", ".join(f'"{c}"' for c in MENU_CATEGORIES)
    if target_category and not category_fallback:
        cat_hint = (
            f'\nMANDATORY CATEGORY: Every story below was pre-filtered to fit "{target_category}". '
            f'Pick the best one and set "category" to exactly "{target_category}".\n'
        )
    elif target_category:
        cat_hint = (
            f'\nCATEGORY NOTE: Too few stories genuinely fit "{target_category}" right now. '
            f'Pick the single best story overall and assign its TRUE category from {categories_list}. '
            f'NEVER force a story into a category it does not belong to.\n'
        )
    else:
        cat_hint = ""
    recent_block = ""
    if recent_titles:
        recent_lines = "\n".join(f"- {t}" for t in recent_titles[-15:] if t)
        recent_block = (
            "\nALREADY PUBLISHED TOPICS (STRICTLY DO NOT pick any story about these same events, "
            "announcements, or products — every post must be a completely different event):\n"
            f"{recent_lines}\n"
        )
    prompt = f"""You are the Managing Editor for Social Kit Tools (socialkittools.com), covering Latest Tech, AI Models, AI Tools, Social Media, and Creator Tips.

Below are live trending topics right now:
{formatted}
{cat_hint}{recent_block}
Pick the ONE topic with the highest potential to get featured in Google Discover AND rank in Google Search today.

Return valid JSON only with these exact keys:
{{
  "chosen_index": 1,
  "topic": "Clear, specific topic summary",
  "category": "EXACTLY ONE OF: {categories_list}",
  "platform": "ai|tech|youtube|tiktok|instagram|facebook|twitter|pinterest|snapchat|general",
  "discover_angle": "Why readers on Google Discover will click this right now (specific hook, not clickbait)",
  "primary_keyword": "main SEO search phrase",
  "secondary_keywords": ["kw1", "kw2", "kw3", "kw4"],
  "labels": ["Exact Category Name", "Specific Subtag 1", "Specific Subtag 2"],
  "key_facts": ["fact 1 from the trend", "fact 2", "fact 3"]
}}"""

    raw = generate_text(
        prompt,
        temperature=0.4,
        response_mime_type="application/json",
    )
    choice = extract_json(raw)
    idx = max(0, min(len(pool) - 1, int(choice.get("chosen_index", 1)) - 1))
    picked = pool[idx]
    choice["source_title"] = picked.title
    choice["source_url"] = picked.url
    choice["fingerprint"] = picked.fingerprint
    choice["category_fallback"] = category_fallback
    if target_category and not category_fallback:
        choice["category"] = target_category

    # Guard against mismatched category labels
    chosen_cat = (choice.get("category") or "").strip()
    if chosen_cat in ("Social Media", "Creator Tips") and _category_match_score(picked, "Social Media") == 0 and _category_match_score(picked, "Creator Tips") == 0:
        if _category_match_score(picked, "AI Models") > _category_match_score(picked, "AI Tools"):
            choice["category"] = "AI Models"
        elif _category_match_score(picked, "AI Tools") > 0:
            choice["category"] = "AI Tools"
        else:
            choice["category"] = "Latest Tech"
    final_cat = (choice.get("category") or "").strip()
    choice["max_source_age_hours"] = 48.0 if final_cat in ("Social Media", "Creator Tips") else 12.0
    return choice
