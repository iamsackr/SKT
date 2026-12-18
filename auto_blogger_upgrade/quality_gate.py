"""Automatic quality gate: decides 'publish' or 'skip' with no human in the loop.

Fails closed: anything ungrounded or templated is skipped so only verified articles publish.
"""

import difflib
import re
from datetime import datetime, timezone
from typing import List

from .gemini_client import extract_json, generate_text

MIN_WORDS = 350
MAX_SOURCE_OVERLAP = 0.12      # share of 8-word runs copied from the source
MAX_UNSUPPORTED_NUMBERS = 1    # numbers in the article that appear nowhere in the source
MIN_JUDGE_SCORE = 7
MIN_ORIGINALITY_SCORE = 6
TITLE_SIMILARITY_LIMIT = 0.75


def _plain(html: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _ngram_overlap(article_text: str, source_text: str, n: int = 8) -> float:
    a, b = article_text.lower().split(), source_text.lower().split()
    if len(a) < n or len(b) < n:
        return 0.0
    source_grams = {tuple(b[i:i + n]) for i in range(len(b) - n + 1)}
    total = len(a) - n + 1
    hits = sum(1 for i in range(total) if tuple(a[i:i + n]) in source_grams)
    return hits / max(1, total)


def _numbers(text: str) -> set:
    found = set()
    for m in re.findall(r"\d[\d,]*\.?\d*", text):
        cleaned = m.replace(",", "").rstrip(".")
        if not cleaned:
            continue
        try:
            if float(cleaned) > 31:          # ignore small counts and calendar days
                found.add(cleaned)
        except ValueError:
            pass
    return found


def _judge(article_text: str, reference: str, today: str) -> dict:
    prompt = f"""You are a strict fact-checking editor. Today's date is {today}.
Compare the ARTICLE to the REFERENCE material. Ignore any "Source:" attribution line at the end; it is not a claim.

Return JSON only:
{{
  "unsupported_claims": ["every specific claim, date, number or quote in the article that the reference does not support"],
  "future_stated_as_past": ["any future or unconfirmed event described as if it already happened"],
  "usefulness": <1-10, would a reader learn something real beyond the headline>,
  "originality": <1-10, original explanation and framing, not a reworded copy of the reference>,
  "headline_fulfilled": <true or false, does the article fully deliver what its opening promises>,
  "reads_like_template": <true or false>
}}

Scoring calibration:
- The facts come from the reference, so shared facts alone do not make originality low.
- Originality 1-3: near-copy, same order and phrasing as the reference.
- Originality 4-5: same order and framing, mostly reworded, generic commentary.
- Originality 6-7: reorganised around a reader question, with its own explanation, examples, checklist, timeline or comparison built only from the reference.
- Originality 8-10: substantial original analysis or practical guidance beyond the reference.
- reads_like_template is true only for generic filler, repeated stock headings or interchangeable paragraphs. A normal news structure with specific details is not a template.
- Usefulness 7 means a reader learns the key facts plus who is affected and what to do next.

REFERENCE:
{reference[:7000]}

ARTICLE:
{article_text[:7000]}"""
    raw = generate_text(
        prompt,
        system_instruction="You are a precise, skeptical fact-checker. Output JSON only.",
        temperature=0.1,
        response_mime_type="application/json",
        max_output_tokens=1024,
    )
    return extract_json(raw)


def evaluate(article: dict, published_titles: List[str] = None) -> dict:
    """Return {'decision': 'publish'|'skip', 'reasons': [...]}."""
    reasons: List[str] = []
    html = article.get("html_body", "")
    text = _plain(html)
    judge_text = re.sub(r"\bSource:\s*.*$", "", text, flags=re.I).strip()
    reference = article.get("reference_text", "") or ""
    today = datetime.now(timezone.utc).strftime("%B %d, %Y")

    # 1. Basic structure
    if len(text.split()) < MIN_WORDS:
        reasons.append("article too short")
    if not 35 <= len(article.get("title", "")) <= 78:
        reasons.append("title length out of range")
    if not 100 <= len(article.get("search_description", "")) <= 165:
        reasons.append("search description length out of range")
    # A visible Source line is preferred, but some feeds provide only an
    # aggregator URL and no independently linkable publisher URL. In that case,
    # retain source provenance in article metadata rather than rejecting a sound draft.
    if "Source:" not in text and not (
        article.get("source_url") and article.get("source_title")
    ):
        reasons.append("missing source attribution and source metadata")

    # 2. Never auto-publish without a real source article
    if not article.get("has_source"):
        reasons.append("no full source text (key facts only)")

    # 3. Style problems the writer could not fix
    if article.get("style_problems_left"):
        reasons.append(f"unresolved style problems: {article.get('style_problems_left')[:2]}")

    # 4. Copying / originality
    if reference:
        overlap = _ngram_overlap(text, reference)
        if overlap > MAX_SOURCE_OVERLAP:
            reasons.append(f"too much copied wording from source ({overlap:.0%})")

    # 5. Duplicate of an earlier post (string similarity OR shared event keywords)
    _stop = {
        "the", "and", "for", "with", "that", "this", "from", "into", "over", "its",
        "your", "what", "when", "where", "how", "why", "now", "new", "adds", "add",
        "update", "updates", "feature", "features", "users", "tool", "tools", "app",
        "rolls", "out", "launches", "announces", "unveils", "brings", "gets",
    }
    new_toks = {w for w in re.findall(r"[a-z0-9]+", article.get("title", "").lower()) if len(w) >= 3 and w not in _stop}
    for old in published_titles or []:
        if difflib.SequenceMatcher(None, article.get("title", "").lower(), old.lower()).ratio() > TITLE_SIMILARITY_LIMIT:
            reasons.append(f"title too similar to existing post: {old}")
            break
        old_toks = {w for w in re.findall(r"[a-z0-9]+", old.lower()) if len(w) >= 3 and w not in _stop}
        shared = new_toks & old_toks
        if len(shared) >= 3 or (len(shared) >= 2 and len(shared) / max(1, min(len(new_toks), len(old_toks))) >= 0.5):
            reasons.append(f"same event/topic as existing post: {old}")
            break

    # 6. Numbers that appear nowhere in the source (deterministic fact check)
    if reference:
        unsupported = _numbers(judge_text) - _numbers(reference)
        if len(unsupported) > MAX_UNSUPPORTED_NUMBERS:
            reasons.append(f"numbers not found in source: {sorted(unsupported)[:5]}")

    # 7. LLM judge (fails closed)
    try:
        verdict = _judge(judge_text, reference, today)
        if verdict.get("unsupported_claims"):
            reasons.append(f"unsupported claims: {verdict['unsupported_claims'][:3]}")
        if verdict.get("future_stated_as_past"):
            reasons.append(f"future event stated as past: {verdict['future_stated_as_past'][:2]}")
        if float(verdict.get("usefulness", 0)) < MIN_JUDGE_SCORE:
            reasons.append(f"usefulness score {verdict.get('usefulness')}")
        if float(verdict.get("originality", 0)) < MIN_ORIGINALITY_SCORE:
            reasons.append(f"originality score {verdict.get('originality')}")
        if verdict.get("headline_fulfilled") is False:
            reasons.append("headline promise not fulfilled by article")
        if verdict.get("reads_like_template"):
            reasons.append("judge says it reads like a template")
    except Exception as exc:
        reasons.append(f"judge failed: {exc}")

    return {"decision": "skip" if reasons else "publish", "reasons": reasons}
