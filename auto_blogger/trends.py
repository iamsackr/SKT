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
    DIRECT_TECH_RSS_FEEDS,
    GOOGLE_NEWS_RSS_FEEDS,
    GOOGLE_TRENDS_RSS_FEEDS,
    MENU_CATEGORIES,
    NICHE_KEYWORDS,
    REDDIT_JSON_FEEDS,
)
from .gemini_client import extract_json, generate_text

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


def fetch_direct_tech_rss() -> List[TrendCandidate]:
    """Fetch direct publisher RSS/Atom feeds with real, crawlable article URLs."""
    items: List[TrendCandidate] = []
    atom_ns = "{http://www.w3.org/2005/Atom}"
    for feed_url in DIRECT_TECH_RSS_FEEDS:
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
                                score=7,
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
                                score=7,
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


def _is_older_than_hours(published: str, max_hours: int = 48) -> bool:
    """Return True when a candidate's feed timestamp is older than max_hours."""
    raw = (published or "").strip()
    if not raw:
        return False
    dt = None
    try:
        dt = parsedate_to_datetime(raw)
    except Exception:
        pass
    if dt is None:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    age_sec = (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds()
    return age_sec > max_hours * 3600


def collect_candidates(excluded_titles: Set[str], excluded_hashes: Set[str]) -> List[TrendCandidate]:
    """Gather, deduplicate, and filter trending candidates."""
    raw = fetch_direct_tech_rss() + fetch_google_trends_rss() + fetch_google_news_rss()
    seen_fp = set(excluded_hashes)
    norm_excluded = {re.sub(r"[^a-z0-9]+", " ", t.lower()).strip() for t in excluded_titles}
    unique: List[TrendCandidate] = []

    for c in raw:
        if _is_older_than_hours(c.published, max_hours=48):
            continue
        fp = c.fingerprint
        norm = re.sub(r"[^a-z0-9]+", " ", c.title.lower()).strip()
        if fp in seen_fp or norm in norm_excluded:
            continue
        # Fuzzy word-overlap check against recently published titles
        c_words = set(norm.split())
        if len(c_words) >= 4 and any(
            len(c_words & set(ex.split())) / max(1, len(c_words)) >= 0.65
            for ex in norm_excluded if ex
        ):
            continue
        seen_fp.add(fp)
        unique.append(c)

    unique.sort(key=lambda x: x.score, reverse=True)
    return unique[:35]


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
    blob = f"{c.title} {c.summary} {c.source} {c.url}".lower()
    return sum(1 for kw in kws if kw in blob)


def pick_best_discover_topic(candidates: List[TrendCandidate], target_category: str = "") -> dict:
    """Use Gemini to pick the single best trending topic for Google Discover & Search."""
    if not candidates:
        raise RuntimeError("No fresh trending candidates found across RSS/Reddit feeds.")

    pool = list(candidates)
    if target_category:
        pool.sort(
            key=lambda c: (_category_match_score(c, target_category) > 0, _category_match_score(c, target_category), c.score),
            reverse=True,
        )
    pool = pool[:30]

    formatted = "\n".join(
        f"{idx + 1}. [{c.source}] {c.title} — {c.summary[:180]}"
        for idx, c in enumerate(pool)
    )

    categories_list = ", ".join(f'"{c}"' for c in MENU_CATEGORIES)
    cat_hint = (
        f'\nMANDATORY CATEGORY ROTATION: This run\'s assigned category is "{target_category}". '
        f'Pick a story from the list above that fits "{target_category}" (look at the top items) '
        f'and set "category" to "{target_category}".\n'
        if target_category
        else ""
    )
    prompt = f"""You are the Managing Editor for Social Kit Tools (socialkittools.com), covering Latest Tech, AI Models, AI Tools, Social Media, and Creator Tips.

Below are live trending topics right now:
{formatted}
{cat_hint}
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
    return choice
