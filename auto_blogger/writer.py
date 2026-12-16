"""Source-grounded editorial writer for Social Kit Tools.

Pipeline:
1. Fetch readable source text.
2. Draft a useful, naturally written article.
3. Fact-check and edit the draft against the source.
4. Run deterministic style checks.

This module improves editorial quality. It cannot guarantee human authorship or
a particular AI-detector score. Review facts and legal/medical/financial claims
before publication.
"""

import random
import re
from datetime import datetime, timezone
from typing import List, Tuple

import requests

from .config import BANNED_AI_PHRASES, SITE_NAME, SITE_URL, SOCIAL_KIT_TOOLS
from .gemini_client import extract_json, generate_text
from .social_embeds import find_official_primary_source


class TopicSkipped(Exception):
    """Raised when there is not enough reliable material for an accurate article."""


_WRITER_SYSTEM = (
    "You are an experienced technology and creator-economy editor explaining a story "
    "to a reader in plain, direct English. Sound like a sharp, practical veteran sharing "
    "what actually happened and what it means, not a marketing writer or press release. "
    "Be honest about what is thin, unconfirmed, or still unexplained in the reporting. "
    "Vary sentence and paragraph lengths naturally; mix concise direct sentences with "
    "clear, well-structured explanations and crisp bullet points where readers benefit. "
    "Use contractions naturally. Never invent firsthand testing, quotes, personal "
    "experiences, or unverified facts. Attribute claims to the named source, state "
    "uncertainty plainly, and avoid inflated AI buzzwords, stock transitions, and generic wrap-ups."
)

# Varied editorial structures so articles adapt to the topic instead of using one template.
_FORMATS = [
    {
        "name": "straight news brief",
        "brief": (
            "Write a crisp, punchy straight news story using clean, engaging paragraphs "
            "(similar to a sharp tech news desk report). Do NOT force <h2> headings, "
            "Quick Highlights, or an FAQ if the story flows better as direct paragraphs. "
            "Lead with the key news, share concrete specs/numbers/quotes from the source, "
            "and keep every paragraph tight and 100% human-sounding."
        ),
        "words": (250, 460),
    },
    {
        "name": "news report",
        "brief": (
            "Write a tight, straightforward news report. Lead with 1-2 short intro paragraphs, "
            "add 1-2 focused headings only where they help readability, note what remains "
            "unexplained, and skip takeaways or FAQ unless readers genuinely need them."
        ),
        "words": (420, 720),
    },
    {
        "name": "practical guide",
        "brief": (
            "Write a practical, reader-first guide like an experienced practitioner explaining "
            "a platform or tool change. Open with what changed and why readers are asking about it, "
            "include a concise Quick Highlights list if helpful, contrast what works vs. what doesn't, "
            "and include a brief FAQ only if readers genuinely face unanswered practical questions."
        ),
        "words": (550, 850),
    },
    {
        "name": "explainer",
        "brief": (
            "Write a clear, question-driven explainer that breaks down how the new feature, model, "
            "or policy works in practice. Use descriptive topic-specific headings (never generic labels) "
            "and include a brief FAQ only if readers genuinely face unanswered practical questions."
        ),
        "words": (550, 850),
    },
    {
        "name": "news analysis",
        "brief": (
            "Write a grounded analysis. Put the announcement in industry context, clearly separate "
            "reported facts from interpretation, include a supported counterpoint if present in the "
            "source, and highlight what to watch next."
        ),
        "words": (550, 850),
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

_MAX_SHORT_PARAGRAPHS = 3
_SHORT_PARAGRAPH_WORDS = 8


def _select_internal_tools(platform: str) -> List[Tuple[str, str]]:
    """Return up to two relevant internal links for the named platform."""
    key = (platform or "").lower().strip()
    return SOCIAL_KIT_TOOLS.get(key, [])[:2]


def _resolve_google_news_url(url: str) -> str:
    """Decode Google News RSS wrapper URLs into the real publisher article URL."""
    if not url or "news.google.com" not in url:
        return url
    try:
        import googlenewsdecoder as _gnd

        decoder = getattr(_gnd, "gnewsdecoder", None) or getattr(_gnd, "new_decoderv1", None)
        if decoder:
            decoded = decoder(url, interval=1)
            if isinstance(decoded, dict) and decoded.get("status") and decoded.get("decoded_url"):
                real_url = decoded["decoded_url"].strip()
                print(f"[writer] Decoded Google News URL -> {real_url[:80]}")
                return real_url
    except Exception as exc:
        print(f"[writer] googlenewsdecoder warning: {exc}")
    try:
        r = requests.get(
            url,
            timeout=10,
            allow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"},
        )
        if r.url and "news.google.com" not in r.url:
            return r.url
    except Exception:
        pass
    return url


def _check_article_freshness(raw_html: str, max_hours: float = 6.0) -> None:
    """Raise TopicSkipped if the fetched page's own publish timestamp is older than max_hours."""
    if not raw_html:
        return
    m = re.search(
        r'(?:article:published_time|pubdate|datePublished)["\']?\s*(?:content|datetime)?[:=]\s*["\'](\d{4}-\d{2}-\d{2}T[^"\']+)["\']',
        raw_html,
        flags=re.I,
    )
    if not m:
        return
    try:
        dt = datetime.fromisoformat(m.group(1).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_hrs = (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600.0
        if age_hrs > max_hours:
            raise TopicSkipped(f"Source article is {age_hrs:.1f}h old (older than {max_hours:.0f}h limit).")
    except TopicSkipped:
        raise
    except Exception:
        pass


def _fetch_source_text(url: str, limit: int = 10000) -> str:
    """Fetch readable source text. Return an empty string if retrieval fails."""
    if not url:
        return ""
    url = _resolve_google_news_url(url)

    browser_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        raw_html = ""
        try:
            resp = requests.get(url, timeout=15, headers=browser_headers)
            if resp.status_code == 200 and resp.text:
                raw_html = resp.text
        except Exception:
            pass

        try:
            import trafilatura

            downloaded = raw_html or trafilatura.fetch_url(url)
            if downloaded:
                _check_article_freshness(downloaded)
                extracted = trafilatura.extract(
                    downloaded,
                    include_comments=False,
                    include_tables=True,
                    favor_precision=True,
                )
                if extracted and len(extracted.strip()) >= 280:
                    return extracted.strip()[:limit]
        except TopicSkipped:
            raise
        except ImportError:
            pass
        except Exception:
            pass

        if not raw_html:
            response = requests.get(url, timeout=15, headers=browser_headers)
            response.raise_for_status()
            raw_html = response.text

        _check_article_freshness(raw_html)
        raw = raw_html
        raw = re.sub(
            r"(?is)<(script|style|nav|footer|header|aside)[^>]*>.*?</\1>",
            " ",
            raw,
        )
        raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
        raw = re.sub(r"(?i)</(p|div|h[1-6]|li|blockquote)>", "\n", raw)
        raw = re.sub(r"<[^>]+>", " ", raw)
        raw = re.sub(r"&nbsp;", " ", raw, flags=re.I)
        raw = re.sub(r"&amp;", "&", raw, flags=re.I)
        raw = re.sub(r"&quot;", '"', raw, flags=re.I)
        raw = re.sub(r"\s+", " ", raw).strip()
        if len(raw) >= 280:
            return raw[:limit]
    except TopicSkipped:
        raise
    except Exception:
        pass

    # Fallback: Jina Reader (cleanly extracts text when sites block datacenter IPs)
    if url and "news.google.com" not in url:
        try:
            jr = requests.get(f"https://r.jina.ai/{url}", timeout=20, headers={"User-Agent": "Mozilla/5.0"})
            if jr.status_code == 200 and len(jr.text.strip()) >= 280:
                return jr.text.strip()[:limit]
        except Exception:
            pass
    return ""


def _normalize(text: str) -> str:
    """Normalize text before applying style checks."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("&#39;", "'")
        .replace("&rsquo;", "'")
        .replace("&apos;", "'")
        .replace("\u2014", " ")
        .replace("&mdash;", " ")
        .replace("&#8212;", " ")
    )
    return re.sub(r"\s+", " ", text).lower()


def _find_banned_phrases(html_text: str) -> List[str]:
    low = _normalize(html_text)
    hits = []
    for pattern in list(BANNED_AI_PHRASES) + _EXTRA_BANNED:
        try:
            if re.search(pattern, low, flags=re.I):
                hits.append(pattern)
        except re.error:
            if pattern.lower() in low:
                hits.append(pattern)
    return hits


def _style_problems(html_text: str) -> List[str]:
    """Find mechanical style issues; this is not an AI detector."""
    problems = [
        f"stock phrase: {phrase}"
        for phrase in _find_banned_phrases(html_text)
    ]

    if "\u2014" in html_text or "&mdash;" in html_text or "&#8212;" in html_text:
        problems.append("em dash found; use punctuation that suits the sentence")

    paragraphs = re.findall(r"(?is)<p[^>]*>(.*?)</p>", html_text)
    short = [
        paragraph
        for paragraph in paragraphs
        if 0 < len(re.sub(r"<[^>]+>", " ", paragraph).split())
        <= _SHORT_PARAGRAPH_WORDS
    ]
    if len(short) > _MAX_SHORT_PARAGRAPHS:
        problems.append(
            f"{len(short)} very short paragraphs; use no more than "
            f"{_MAX_SHORT_PARAGRAPHS} unless the format genuinely needs them"
        )

    if re.search(r"(?is)<h1\b", html_text):
        problems.append("article body must not contain an h1 heading")

    h2_pos = re.search(r"(?is)<h2\b", html_text)
    if h2_pos:
        before_h2 = html_text[:h2_pos.start()]
        if not re.search(r"(?is)<p\b", before_h2):
            problems.append("article must start with an intro paragraph before the first h2 heading")

    return problems


def _ensure_intro_paragraph(html: str, fallback_intro: str) -> str:
    """Guarantee that the article begins with a short <p> intro before the first <h2>."""
    cleaned = (html or "").lstrip()
    if not cleaned:
        return html
    h2_match = re.search(r"(?is)<h2\b", cleaned)
    if h2_match and not re.search(r"(?is)<p\b", cleaned[:h2_match.start()]):
        intro = (fallback_intro or "").strip()
        if intro:
            safe_intro = intro.replace("<", "&lt;").replace(">", "&gt;")
            return f"<p>{safe_intro}</p>\n" + cleaned
    return html


def _strip_fences(text: str) -> str:
    return re.sub(r"^```(?:html|json)?\s*|\s*```$", "", (text or "").strip(), flags=re.I)


def _source_line(source_url: str, source_title: str) -> str:
    """Build an official primary source attribution line (returns '' if no valid URL)."""
    low = (source_url or "").lower()
    if not source_url or any(b in low for b in ("trends.google.com", "news.google.com", "google.com/trends")):
        return ""
    safe_url = source_url.replace('"', "%22").replace(" ", "%20")
    safe_title = (source_title or "Official Announcement").replace("<", "&lt;").replace(">", "&gt;")
    return (
        f'<p><strong>Source:</strong> <a href="{safe_url}" '
        f'rel="nofollow noopener" target="_blank">{safe_title}</a></p>'
    )


def _choose_format(source_text: str, requested_format: str = "") -> dict:
    """Use an explicitly requested format or choose a sensible default."""
    requested = (requested_format or "").strip().lower()
    for item in _FORMATS:
        if item["name"] == requested:
            return item

    # Vary article structure strongly: 45% straight-paragraph news brief (zero H2s),
    # 25% tight news report, 30% structured guide/explainer/analysis.
    if len(source_text.split()) < 650:
        return random.choices([_FORMATS[0], _FORMATS[1]], weights=[65, 35], k=1)[0]
    return random.choices(_FORMATS, weights=[40, 20, 15, 15, 10], k=1)[0]


def _make_draft_prompt(topic_plan: dict, source_text: str, fmt: dict, today: str) -> str:
    platform = topic_plan.get("platform", "general")
    tools = _select_internal_tools(platform)

    key_facts = [str(item).strip() for item in (topic_plan.get("key_facts") or []) if item]
    facts_text = "\n".join(f"- {fact}" for fact in key_facts) or "(No additional key facts supplied.)"

    tools_block = ""
    if tools:
        tools_text = "\n".join(f"- {name}: {url}" for name, url in tools)
        tools_block = (
            f"\nOptional internal links from {SITE_NAME} ({SITE_URL}):\n{tools_text}\n"
            "Use at most one, and only when it directly helps the reader. "
            "Otherwise, do not add an internal link.\n"
        )

    source_url = topic_plan.get("source_url", "")
    source_title = topic_plan.get("source_title", "Original source")

    return f"""Write an original article for the technology website {SITE_NAME}.

DATE
Today's date: {today}

STORY
Topic: {topic_plan.get('topic', '')}
Source headline: {source_title}
Source URL: {source_url}
Angle: {topic_plan.get('discover_angle', '')}
Primary keyword: {topic_plan.get('primary_keyword', '')}
Secondary keywords: {', '.join(topic_plan.get('secondary_keywords') or [])}

KEY FACTS
{facts_text}

SOURCE MATERIAL
The source material below is the factual basis for the article. Key facts above may also
be used, but do not treat an unsupported planning note as proof if it conflicts with
the source.
---
{source_text}
---
{tools_block}

FORMAT ({fmt['name'].upper()})
{fmt['brief']}
{"IMPORTANT: For this 'straight news brief' format, write ONLY clean <p>...</p> paragraphs (5-9 short, punchy journalistic paragraphs). Do NOT include ANY <h2> headings, <h3> headings, <ul> bullet lists, Quick Highlights, or FAQ." if fmt['name'] == 'straight news brief' else ""}

LENGTH
Aim for {fmt['words'][0]} to {fmt['words'][1]} words. A shorter article is better than
padding a story with repetition. Do not invent sections merely to reach a word count.

EDITORIAL RULES
- Start with 1-2 short intro <p> paragraphs explaining the actual news or reader problem. Never start with an <h2> heading.
- Match the article structure to the FORMAT above: if it is a straight news brief, use clean, punchy paragraphs without forced <h2> headings, takeaways, or FAQ. Only include Quick Highlights / Key Takeaways, subheadings, or a brief <h2>Frequently Asked Questions</h2> section when the topic genuinely benefits from them — never use the same template on every post.
- Write like an experienced practitioner explaining things plainly to a reader, not a textbook or PR release.
- Explain who did what, when, and according to whom.
- Attribute allegations, estimates, plans, and opinions to the person or publication that reported or stated them.
- Be transparent about gaps: if the source leaves timing, mechanics, or pricing unexplained, say so plainly.
- Preserve uncertainty. Do not present a proposal as an action that definitely happened.
- Do not turn a court ruling or a spokesperson's argument into a universal legal conclusion.
- Adapt headings and structure to this specific story — do not force a repetitive template across articles.
- Do not repeat the same fact in multiple sections.
- Use descriptive, story-specific headings that tell readers what the section covers.
- Use plain, specific language. Avoid corporate wording, inflated adjectives, filler,
  repetitive transitions, and generic closing paragraphs.
- Vary sentence and paragraph length naturally. Do not force a fixed rhythm.
- Do not use em dashes.
- Do not copy long passages from the source. Common factual terms and proper names
  do not need awkward paraphrasing.
- Do not add facts, quotes, dates, figures, product capabilities, or legal claims
  that are absent from the supplied material.

OUTPUT REQUIREMENTS
Return valid JSON with these keys:
1. title: High-CTR, scroll-stopping Google Discover headline (52-70 characters) in plain,
   natural English. Give it a real curiosity hook, concrete stakes, or a specific surprising
   number/detail from the source (e.g., "Discord's New Privacy Rule: Change This Setting Before It Tracks You"
   or "Motorola's Wide Foldable Leaks Early — And the Specs Surprise"), NEVER a bland generic summary
   or clickbait lie.
2. search_description: accurate summary, ideally 135-155 characters.
3. image_prompt: A rich, detailed 45-70 word visual prompt for a High-CTR 16:9 Google Discover
   editorial hero photograph that directly illustrates this exact headline and makes readers
   curious to click. Specify:
   (a) the concrete physical foreground subject and visual metaphor tied to the headline
       (e.g., glowing sky-blue glass butterfly prism over a sleek smartphone for Bluesky,
       sunlit editorial newsprint turning into luminous data threads for a publishing AI deal,
       cinema camera rig and glowing red studio rim light for YouTube creator tips,
       dark matte server blades with warm amber fiber-optic light for Cloudflare),
   (b) camera framing and depth (35mm or 50mm f/1.8 shallow depth of field, clean 16:9 composition),
   (c) dramatic lighting, reflections, and rich color contrast (Wired / The Verge cover photo feel).
   Strictly NO readable text, NO logos with words, NO tiny UI screenshots, and NO garbled letters.
4. image_alt: SEO-friendly, natural 8-14 word alt text describing the post's topic and
   primary keyword (e.g., "Google Gemini Live agentic features and Messages access").
   NEVER use AI image-prompt terms like "8k", "editorial photography", "studio lighting",
   "16:9", "shallow depth of field", or "glowing orb".
5. html_body: HTML only. Allowed tags: h2, h3, p, ul, li, strong, a.
   ALWAYS start with 1-2 short intro <p> paragraphs (2-3 sentences summarizing the post) BEFORE the first <h2> heading — NEVER start with an <h2> heading.
   Do not include html, head, body, or h1 tags.
   Do NOT add a "Source:" line linking to any news article at the end.

Return JSON only. Do not wrap it in markdown fences."""


def _fact_check_prompt(html: str, source_text: str, today: str, source_line: str) -> str:
    return f"""You are a cautious copy editor and fact-checker. Today's date is {today}.

Check the ARTICLE against the REFERENCE. Make only edits needed for accuracy, clarity,
and the listed style issues.

FACT-CHECKING
- Remove or qualify claims the reference does not support.
- Keep allegations attributed to the party or publication making them.
- Keep reported plans distinct from actions that were completed.
- Preserve numbers, dates, names, quotations, and uncertainty accurately.
- Do not add outside knowledge or new facts.
- Do not imply that a legal decision settles issues it did not address.
- Do not invent a quote, source, test, personal experience, or observation.

EDITORIAL EDITING
- Replace vague or inflated wording with clear, specific language.
- Remove repeated points and generic conclusions.
- Keep sentence flow natural; do not make every paragraph the same length.
- Do not rewrite merely to change words when the existing sentence is clear.
- Do not use em dashes or stock transitions.
- Keep the opening intro paragraph(s), the article's existing structure (do not force headings or FAQ onto a straight news brief), and valid HTML.

The final source attribution must remain present and point to the supplied source:
{source_line}

Return ONLY corrected HTML. No markdown fences or explanation.

REFERENCE:
{source_text[:10000]}

ARTICLE:
{html[:12000]}"""


def write_humanized_article(topic_plan: dict) -> dict:
    """Write one source-grounded article.

    Raises TopicSkipped when source retrieval fails or the generated article is
    empty. The returned article should still be passed through quality_gate.evaluate().
    """
    source_url = (topic_plan.get("source_url") or "").strip()
    source_title = (topic_plan.get("source_title") or "Original source").strip()

    source_text = _fetch_source_text(source_url)
    if len(source_text) < 800:
        raise TopicSkipped("Could not retrieve enough readable source text.")

    today = datetime.now(timezone.utc).strftime("%B %d, %Y")
    fmt = _choose_format(source_text, topic_plan.get("format", ""))

    raw = generate_text(
        _make_draft_prompt(topic_plan, source_text, fmt, today),
        system_instruction=_WRITER_SYSTEM,
        temperature=0.65,
        response_mime_type="application/json",
    )

    try:
        article = extract_json(raw)
    except Exception as exc:
        raise TopicSkipped(f"Could not parse the generated article JSON: {exc}") from exc

    if not isinstance(article, dict):
        raise TopicSkipped("The writing model did not return a JSON object.")

    html = _strip_fences(article.get("html_body", ""))
    if not html:
        raise TopicSkipped("Draft came back without an article body.")

    # Fix the body in one editorial pass. Keep the original source as the factual basis.
    official_url, official_label = find_official_primary_source(
        topic_plan.get("topic") or source_title,
        source_url=source_url,
    )
    source_line = _source_line(official_url or "", official_label or "")
    checked = generate_text(
        _fact_check_prompt(
            html,
            source_text,
            today,
            source_line or "(Do NOT add any news-article Source link at the end.)",
        ),
        system_instruction=_WRITER_SYSTEM,
        temperature=0.2,
        response_mime_type="text/plain",
    )
    checked = _strip_fences(checked)

    if checked and "<p" in checked.lower():
        html = checked

    html = (
        html.replace("\u2014", ", ")
        .replace("&mdash;", ", ")
        .replace("&#8212;", ", ")
    )

    # Strip any trailing news-article Source: line; only append official primary statement if found.
    html = re.sub(
        r"(?is)<p[^>]*>\s*(?:<strong>)?\s*source\s*:.*?</p>\s*$",
        "",
        html,
    ).strip()
    if source_line:
        html += "\n" + source_line

    article["title"] = (article.get("title") or topic_plan.get("topic") or "").strip()
    article["search_description"] = (
        article.get("search_description")
        or topic_plan.get("search_description")
        or ""
    ).strip()
    html = _ensure_intro_paragraph(html, article["search_description"])
    article["html_body"] = html
    article["style_problems_left"] = _style_problems(html)
    article["has_source"] = True
    article["source_url"] = source_url
    article["source_title"] = source_title
    article["official_source_url"] = official_url or ""
    article["official_source_label"] = official_label or ""
    article["reference_text"] = source_text
    article["format_used"] = fmt["name"]
    article["editorial_review_required"] = True
    return article


def rewrite_to_pass_gate(article: dict, reasons: List[str]) -> dict:
    """Targetedly revise quality-gate failures without trying to game detectors."""
    html = article.get("html_body", "")
    reference = article.get("reference_text", "")
    if not html or not reference:
        article["style_problems_left"] = ["missing article body or reference text"]
        return article

    reasons_text = "\n".join(f"- {reason}" for reason in (reasons or []))
    official_url = article.get("official_source_url", "")
    official_label = article.get("official_source_label", "Official Announcement")
    source_line = _source_line(official_url, official_label) if official_url else ""

    needs_expand = any("too short" in r.lower() for r in (reasons or []))
    length_rule = (
        "- Expand the article to 550-750 words by adding concrete background, context, and practical implications supported by the reference."
        if needs_expand
        else "- Keep the article useful and close to its current length unless it contains padding."
    )

    prompt = f"""You are a senior technology-news editor revising an article that failed
an editorial quality check.

ISSUES TO ADDRESS
{reasons_text}

REQUIREMENTS
- Fix each listed issue where it is valid.
- Preserve facts and attribution supported by the reference.
- Do not add information or invent reporting.
- Do not mechanically replace words just to make the prose different.
- Remove repetition, filler, unsupported claims, and generic commentary.
{length_rule}
- Keep valid HTML, start with a short intro <p> paragraph before the first <h2> heading, and keep the source attribution at the end.
- Do not write for an AI detector or promise a detector score.

REFERENCE:
{reference[:10000]}

CURRENT ARTICLE:
{html[:12000]}

Return only the revised HTML body, without markdown fences or commentary."""

    rewritten = generate_text(
        prompt,
        system_instruction=_WRITER_SYSTEM,
        temperature=0.35,
        response_mime_type="text/plain",
    )
    rewritten = _strip_fences(rewritten)

    if rewritten and "<p" in rewritten.lower():
        rewritten = (
            rewritten.replace("\u2014", ", ")
            .replace("&mdash;", ", ")
            .replace("&#8212;", ", ")
        )
        rewritten = re.sub(
            r"(?is)<p[^>]*>\s*(?:<strong>)?\s*source\s*:.*?</p>\s*$",
            "",
            rewritten,
        ).strip()
        if source_line:
            rewritten += "\n" + source_line

        rewritten = _ensure_intro_paragraph(
            rewritten,
            article.get("search_description") or "",
        )
        article["html_body"] = rewritten
        article["style_problems_left"] = _style_problems(rewritten)
        article["editorial_review_required"] = True

    return article
