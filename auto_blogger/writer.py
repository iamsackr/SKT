"""Multi-pass editorial writer & humanizer optimized for Google Discover and Search."""

import re
from typing import List, Tuple

from .config import BANNED_AI_PHRASES, SITE_NAME, SITE_URL, SOCIAL_KIT_TOOLS
from .gemini_client import extract_json, generate_text

_WRITER_SYSTEM = (
    "You are a veteran tech journalist writing in the crisp, punchy, analytical style of Business Insider and The Verge. "
    "You follow Google Search Essentials and Helpful Content guidelines strictly: people-first, accurate, and genuinely useful. "
    "Write with high human burstiness: mix sharp 6-word sentences with detailed 25-word explanations, vary paragraph lengths "
    "(some 1-sentence paragraphs, some 3-4 sentences), use natural contractions, concrete specifics, and direct editorial voice. "
    "NEVER use stiff academic transitions ('Moreover', 'Furthermore', 'Additionally') or AI buzzwords ('delve', 'landscape', 'robust', 'seamless', 'leverage')."
)


def _select_internal_tools(platform: str) -> List[Tuple[str, str]]:
    key = (platform or "general").lower().strip()
    if key in SOCIAL_KIT_TOOLS:
        return SOCIAL_KIT_TOOLS[key][:3]
    # General fallback: top 3 popular tools
    return [
        SOCIAL_KIT_TOOLS["youtube"][0],
        SOCIAL_KIT_TOOLS["tiktok"][0],
        SOCIAL_KIT_TOOLS["instagram"][0],
    ]


def _find_banned_phrases(html_text: str) -> List[str]:
    low = re.sub(r"<[^>]+>", " ", html_text).lower()
    hits = []
    for pattern in BANNED_AI_PHRASES:
        if re.search(pattern, low):
            hits.append(pattern)
    return hits


def write_humanized_article(topic_plan: dict) -> dict:
    """Run a 3-stage pipeline: outline/SEO -> deep draft -> humanizer polish."""
    platform = topic_plan.get("platform", "general")
    tools = _select_internal_tools(platform)
    tools_text = "\n".join(f"- {name}: {url}" for name, url in tools)
    facts_text = "\n".join(f"- {f}" for f in (topic_plan.get("key_facts") or []))

    # Stage 1: Draft full article + SEO metadata
    draft_prompt = f"""Write an in-depth, genuinely helpful, Discover-ready article about this trending topic:

Topic: {topic_plan.get('topic')}
Source Headline: {topic_plan.get('source_title')}
Source Reference URL: {topic_plan.get('source_url')}
Discover Angle: {topic_plan.get('discover_angle')}
Primary Keyword: {topic_plan.get('primary_keyword')}
Secondary Keywords: {', '.join(topic_plan.get('secondary_keywords') or [])}
Key Facts:
{facts_text}

Relevant {SITE_NAME} ({SITE_URL}) tools you can naturally mention where genuinely useful (link 1–2 of them naturally inside the body, never spammy):
{tools_text}

Google Quality & Helpful Content Rules (CRITICAL):
- People-first & original value: don't just rehash the headline — explain *why* this update matters, *who* it affects (creators, editors, social media managers, viewers), and exact actionable steps they can take today.
- Accuracy & transparency: only state facts supported by the topic/facts above. When referencing the breaking report, naturally mention or cite the source context (without fabricating quotes or stats).
- No spam / clickbait: natural keyword usage only (no stuffing), honest headline that delivers on its promise.

Requirements:
1. Title: 52–72 characters, specific, intriguing for Google Discover, includes the core topic naturally, NO ALL CAPS, NO clickbait lies.
2. Search Description: 135–155 characters summarizing the value clearly.
3. Article Body (HTML only — NO <html>, <head>, <body>, or <h1> tags, start directly with a strong 2-sentence hook <p>):
   - Length: 1,100 to 1,450 words.
   - Structure:
     * Opening hook that gets straight to what happened and why creators/users care right now.
     * Short "Quick Summary" callout box using <div class="skt-takeaways" style="background:#f5f3ff;border-left:4px solid #6d28d9;padding:16px 20px;border-radius:8px;margin:20px 0;color:#0f172a;"> with 3-4 crisp bullet points.
     * 4 to 5 clear <h2> sections (plus <h3> subsections where helpful) breaking down what changed, who it affects, step-by-step practical workflow, and common mistakes to avoid.
     * A natural <h2>Frequently Asked Questions</h2> section with 3 concise Q&As.
   - Style rules:
     * Vary sentence length. Use contractions ("don't", "it's", "you'll") naturally.
     * Be concrete and specific. Explain *how* and *why*, not vague fluff.
     * STRICTLY AVOID AI clichés: never use "in today's fast-paced", "delve into", "game-changer", "tapestry", "testament to", "unlock the power", "navigating the landscape", "whether you're a seasoned", "it's worth noting", "in conclusion", "buckle up", "dive right in", "elevate your".
4. Image Prompt: A high-CTR, magazine-grade 16:9 editorial photo/3D render (like Wired or The Verge) that explicitly depicts the exact subject/product/brand of this article (for example: if about ChatGPT, show a smartphone or laptop screen displaying a glowing ChatGPT AI chat interface; if about a new AI model, show a futuristic glowing neural AI core or model benchmark visualization; if about Apple/iPhone, show a sleek iPhone in studio lighting; if about YouTube/TikTok, show a creator filming with a studio camera/ring light). Bold central focal point, dramatic lighting, vivid contrast, NO boring empty walls, NO watermarks.

Return valid JSON only:
{{
  "title": "...",
  "search_description": "...",
  "image_prompt": "...",
  "image_alt": "...",
  "html_body": "..."
}}"""

    raw_draft = generate_text(
        draft_prompt,
        system_instruction=_WRITER_SYSTEM,
        temperature=0.85,
        response_mime_type="application/json",
    )
    article = extract_json(raw_draft)

    # Stage 2: Dedicated Humanizer & Burstiness Polish Pass
    polish_prompt = f"""You are a senior human editor at a major tech publication doing a final de-AI rewrite before publishing.

Rewrite the HTML article below so it reads 100% human-written and avoids uniform AI rhythm:
- Vary sentence and paragraph lengths noticeably (include occasional short 1-sentence paragraphs and natural parenthetical asides).
- Eliminate ALL formal/AI transition words ("Moreover", "Furthermore", "Additionally", "Notably", "In conclusion", "It is worth noting") and buzzwords ("robust", "seamless", "leverage", "utilize", "streamline", "pivotal", "landscape", "delve").
- Avoid repeating the same grammatical structure across consecutive paragraphs or bullet points.
- Keep all facts, <h2>/<h3> headings, the skt-takeaways box, internal links to socialkittools.com, and the FAQ section intact.
- Ensure ZERO banned AI clichés appear anywhere.
- Return ONLY the polished HTML body (no markdown fences, no JSON wrapper).

HTML to polish:
{article.get('html_body', '')}"""

    polished_html = generate_text(
        polish_prompt,
        system_instruction=_WRITER_SYSTEM,
        temperature=0.75,
        response_mime_type="text/plain",
    )
    # Strip accidental markdown fences if any
    polished_html = re.sub(r"^```(?:html)?\s*|\s*```$", "", polished_html.strip()).strip()

    # Stage 3: Deterministic AI-cliché check & cleanup if any slipped through
    hits = _find_banned_phrases(polished_html)
    if hits:
        fix_prompt = (
            f"Remove or naturally rephrase these exact cliché patterns from the HTML below "
            f"without changing the structure or links: {', '.join(hits)}. "
            f"Return ONLY the clean HTML.\n\n{polished_html}"
        )
        polished_html = generate_text(
            fix_prompt,
            system_instruction=_WRITER_SYSTEM,
            temperature=0.6,
            response_mime_type="text/plain",
        )
        polished_html = re.sub(r"^```(?:html)?\s*|\s*```$", "", polished_html.strip()).strip()

    article["html_body"] = polished_html
    return article
