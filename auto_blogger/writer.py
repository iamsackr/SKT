"""Source-grounded editorial writer.

Pipeline: fetch real source text -> draft (rotating format) -> fact-check against
the source -> deterministic style check with targeted rewrites.
"""

import random
import re
from datetime import datetime, timezone
from typing import List, Tuple

import requests

from .config import BANNED_AI_PHRASES, SITE_NAME, SITE_URL, SOCIAL_KIT_TOOLS
from .gemini_client import extract_json, generate_text


class TopicSkipped(Exception):
    """Raised when there isn't enough reliable material to write an honest article."""


_WRITER_SYSTEM = (
    "You are an experienced tech blogger. You write plainly and accurately, the way a "
    "knowledgeable person explains the news to a friend. You follow Google's people-first "
    "content guidelines. You do not chase rhythm or drama: no stacks of one-line paragraphs, "
    "no punchy slogans. Use contractions naturally and be specific. "
    "You only state facts that appear in the source material you are given. If something is "
    "unknown or unconfirmed, you say so plainly instead of guessing. "
    "Never use stiff transitions ('Moreover', 'Furthermore', 'Additionally') or buzzwords "
    "('delve', 'landscape', 'robust', 'seamless', 'leverage')."
)

# Rotated per article so posts don't all share one template.
_FORMATS = [
    {
        "name": "news report",
        "brief": "a tight news report: lead with what happened, then context, then what is still unknown. No FAQ, no how-to steps.",
        "words": (500, 800),
    },
    {
        "name": "analysis",
        "brief": "an analysis with one clear argument and one honest counterpoint, written as flowing prose under a few h2 headings.",
        "words": (700, 1000),
    },
    {
        "name": "explainer",
        "brief": "an explainer that answers the two or three questions a curious reader would actually ask about this news, each under its own h2.",
        "words": (700, 1000),
    },
    {
        "name": "comparison",
        "brief": "a comparison against the previous version or a competitor, using only comparisons supported by the source. If the source has none, write a news report instead.",
        "words": (600, 900),
    },
]

_EXTRA_BANNED = [
    r"isn't (just|merely|a cosmetic|only)",
    r"it's not (just|merely|only|about)",
    r"then there's",
    r"child's play",
    r"different beast",
    r"the timing is",
    r"here's the thing",
    r"let's be honest",
    r"make no mistake",
    r"the bottom line",
    r"what this means for you",
]

_MAX_SHORT_PARAGRAPHS = 2
_SHORT_PARAGRAPH_WORDS = 8


def _select_internal_tools(platform: str) -> List[Tuple[str, str]]:
    """Return tool links only when the topic is genuinely about that platform."""
    key = (platform or "").lower().strip()
    return SOCIAL_KIT_TOOLS.get(key, [])[:2]


def _fetch_source_text(url: str, limit: int = 6000) -> str:
    """Fetch readable article text. Returns '' on failure."""
    if not url:
        return ""
    try:
        try:
            import trafilatura

            downloaded = trafilatura.fetch_url(url) or ""
            text = trafilatura.extract(downloaded) or ""
            if text:
                return text[:limit]
        except ImportError:
            pass
        resp = requests.get(
            url,
            timeout=12,
            headers={"User-Agent": "Mozilla/5.0 (compatible; SocialKitBot/1.0)"},
        )
        if resp.status_code != 200:
            return ""
        raw = re.sub(r"(?is)<(script|style|nav|footer|header)[^>]*>.*?</\1>", " ", resp.text)
        raw = re.sub(r"<[^>]+>", " ", raw)
        raw = re.sub(r"\s+", " ", raw).strip()
        return raw[:limit]
    except Exception:
        return ""


def _normalize(text: str) -> str:
    """Strip tags and normalise apostrophes/dashes so pattern checks actually match."""
    text = re.sub(r"<[^>]+>", " ", text)
    text = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("&#39;", "'")
        .replace("&rsquo;", "'")
        .replace("&apos;", "'")
    )
    return text.lower()


def _find_banned_phrases(html_text: str) -> List[str]:
    low = _normalize(html_text)
    hits = []
    for pattern in list(BANNED_AI_PHRASES) + _EXTRA_BANNED:
        if re.search(pattern, low):
            hits.append(pattern)
    return hits


def _style_problems(html_text: str) -> List[str]:
    problems = [f"banned pattern: {p}" for p in _find_banned_phrases(html_text)]
    if "\u2014" in html_text or "&mdash;" in html_text or "&#8212;" in html_text:
        problems.append("em dashes (replace with commas, periods or parentheses)")
    paragraphs = re.findall(r"(?is)<p[^>]*>(.*?)</p>", html_text)
    short = [
        p for p in paragraphs
        if 0 < len(re.sub(r"<[^>]+>", " ", p).split()) <= _SHORT_PARAGRAPH_WORDS
    ]
    if len(short) > _MAX_SHORT_PARAGRAPHS:
        problems.append(
            f"{len(short)} very short paragraphs (max {_MAX_SHORT_PARAGRAPHS}); merge the extras into neighbouring paragraphs"
        )
    return problems


def _strip_fences(text: str) -> str:
    return re.sub(r"^```(?:html)?\s*|\s*```$", "", text.strip()).strip()


def write_humanized_article(topic_plan: dict) -> dict:
    """Write one article. Raises TopicSkipped when the material is too thin to be accurate."""
    platform = topic_plan.get("platform", "general")
    tools = _select_internal_tools(platform)
    key_facts = [f for f in (topic_plan.get("key_facts") or []) if f]
    facts_text = "\n".join(f"- {f}" for f in key_facts)

    source_text = _fetch_source_text(topic_plan.get("source_url", ""))
    has_source = len(source_text) >= 800
    if not has_source:
        raise TopicSkipped("Could not retrieve full readable source article text.")

    fmt = random.choice(_FORMATS)
    low_words, high_words = fmt["words"]
    today = datetime.now(timezone.utc).strftime("%B %d, %Y")

    tools_block = ""
    if tools:
        tools_text = "\n".join(f"- {name}: {url}" for name, url in tools)
        tools_block = (
            f"\nOptional internal links ({SITE_NAME}, {SITE_URL}). Link at most one, only if it is "
            f"genuinely useful to a reader of THIS story, otherwise skip them:\n{tools_text}\n"
        )

    draft_prompt = f"""Today's date is {today}. Write an article for a tech blog.

Topic: {topic_plan.get('topic')}
Source headline: {topic_plan.get('source_title')}
Source URL: {topic_plan.get('source_url')}
Angle: {topic_plan.get('discover_angle')}
Primary keyword: {topic_plan.get('primary_keyword')}
Secondary keywords: {', '.join(topic_plan.get('secondary_keywords') or [])}

Key facts:
{facts_text}

SOURCE TEXT (the only place facts may come from, besides the key facts):
{source_text}
{tools_block}
FORMAT: write this as {fmt['brief']}
LENGTH: {low_words} to {high_words} words. Shorter is fine if the material is thin. Never pad.

RULES
- Use only facts from the source text and key facts. Do not invent numbers, benchmarks, prices, quotes, names or dates.
- Never describe a future event as if it already happened. Compare every date to today's date ({today}).
- Name where information comes from in the text (for example "according to the company's announcement"). Do not write "reports say" without saying whose.
- Mark anything unconfirmed as unconfirmed.
- Lead with the most important fact. No scene-setting opener.
- Add one angle of your own that is supported by the material: who this matters for, or one honest doubt.
- Vary sentence length naturally. Use contractions. Do not use em dashes. At most two one-sentence paragraphs in the whole article.
- Do not use these structures: "It isn't just X, it's Y", "Then there's...", stacks of exactly three items, dramatic one-line paragraphs.
- Do not use AI cliches: "in today's fast-paced", "delve", "game-changer", "unlock", "navigating the landscape", "in conclusion", "it's worth noting".

OUTPUT REQUIREMENTS
1. title: 52 to 72 characters, specific and honest, no ALL CAPS, no clickbait.
2. search_description: 135 to 155 characters.
3. html_body: HTML only. Allowed tags: h2, h3, p, ul, li, strong, a. No html/head/body/h1 tags. Start directly with a <p>. End with a final <p> reading: Source: <a href="{topic_plan.get('source_url')}" rel="nofollow noopener" target="_blank">{topic_plan.get('source_title')}</a>
4. image_prompt: a 16:9 editorial photo or 3D render that clearly shows the exact subject of the article (the real product, brand or concept). Bold focal point, dramatic lighting, no watermarks, no text overlays.
5. image_alt: short, descriptive alt text.

Return valid JSON only:
{{
  "title": "...",
  "search_description": "...",
  "image_prompt": "...",
  "image_alt": "...",
  "html_body": "..."
}}"""

    raw = generate_text(
        draft_prompt,
        system_instruction=_WRITER_SYSTEM,
        temperature=0.8,
        response_mime_type="application/json",
    )
    article = extract_json(raw)
    html = _strip_fences(article.get("html_body", ""))
    if not html:
        raise TopicSkipped("Draft came back without an article body.")

    # Pass 2: fact-check against the source
    check_prompt = f"""You are a careful fact-checking editor. Today's date is {today}.

Compare the ARTICLE to the REFERENCE. Remove or soften every claim, number, date, quote or
named detail that the REFERENCE does not support. Fix any sentence that describes a future
event as already happened. Where you remove something, make sure the paragraph still reads
naturally. Keep the HTML structure, links and the final Source line. Do not add new facts.
Return ONLY the corrected HTML, with no markdown fences.

REFERENCE:
{source_text}

ARTICLE:
{html}"""
    html = _strip_fences(
        generate_text(
            check_prompt,
            system_instruction=_WRITER_SYSTEM,
            temperature=0.3,
            response_mime_type="text/plain",
        )
    ) or html

    # Pass 3: deterministic style check with targeted sentence rewrites (up to 2 tries).
    for _ in range(2):
        problems = _style_problems(html)
        if not problems:
            break
        fix_prompt = (
            "Fix ONLY these problems in the HTML below by rewriting the entire sentences that "
            "contain them (do not just swap in synonyms). Do not change facts, links, headings "
            "or the final Source line. Return ONLY the HTML.\n\n"
            "PROBLEMS:\n- " + "\n- ".join(problems) + "\n\nHTML:\n" + html
        )
        fixed = _strip_fences(
            generate_text(
                fix_prompt,
                system_instruction=_WRITER_SYSTEM,
                temperature=0.5,
                response_mime_type="text/plain",
            )
        )
        if fixed:
            html = fixed

    article["html_body"] = html
    article["title"] = (article.get("title") or topic_plan.get("topic") or "").strip()
    article["style_problems_left"] = _style_problems(html)
    article["has_source"] = has_source
    article["reference_text"] = source_text
    return article


def rewrite_to_pass_gate(article: dict, reasons: List[str]) -> dict:
    """Rewrite an article in fresh, original human prose to fix quality_gate issues."""
    html = article.get("html_body", "")
    reference = article.get("reference_text", "")
    reasons_str = "\n- ".join(reasons)
    rewrite_prompt = f"""You are a senior human tech editor. The article draft below was flagged by our quality check for:
- {reasons_str}

Rewrite the HTML body completely in your own fresh, original, human words so that:
1. ZERO 8-word phrases are copied from the REFERENCE text (paraphrase everything naturally from scratch).
2. Every single issue listed above is completely fixed.
3. All facts, numbers, and dates remain strictly grounded in the REFERENCE, and the final Source: <a ...> line is preserved.
4. Keep the tone plain, engaging, and human (no em dashes, no AI buzzwords).

Return ONLY the rewritten HTML body (no markdown fences).

REFERENCE:
{reference[:5000]}

CURRENT HTML:
{html}"""

    rewritten = _strip_fences(
        generate_text(
            rewrite_prompt,
            system_instruction=_WRITER_SYSTEM,
            temperature=0.75,
            response_mime_type="text/plain",
        )
    )
    if rewritten:
        article["html_body"] = rewritten
        article["style_problems_left"] = _style_problems(rewritten)
    return article
