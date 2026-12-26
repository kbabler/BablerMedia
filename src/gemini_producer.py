"""Gemini structured producer for keep segments, B-roll, clips, and social copy."""

from __future__ import annotations

import json
import re
import time
from datetime import date
from typing import Any

from src.config import BrandProfile, Settings
from src.media_probe import MediaInfo
from src.timeline import EditPlan, Newsletter, PullQuote, SegmentValidationError, SocialPack, resolve_edit_plan
from src.transcribe import Transcript

YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")


class GeminiProducerError(RuntimeError):
    """Raised when Gemini cannot return a usable edit plan."""


def current_year() -> int:
    return date.today().year


def _transcript_payload(transcript: Transcript) -> list[dict[str, Any]]:
    if transcript.segments:
        return [
            {
                "start": segment.get("start"),
                "end": segment.get("end"),
                "text": segment.get("text"),
            }
            for segment in transcript.segments
        ]
    return [{"start": word.start, "end": word.end, "text": word.word} for word in transcript.words]


def grounded_years(transcript: Transcript, notes: str | None = None) -> set[str]:
    haystack = " ".join(
        part
        for part in (transcript.text, notes or "", *(segment.get("text") or "" for segment in transcript.segments))
        if part
    )
    return set(YEAR_RE.findall(haystack))


def _strip_ungrounded_years(text: str, allowed_years: set[str]) -> str:
    def replace(match: re.Match[str]) -> str:
        year = match.group(0)
        return year if year in allowed_years else ""

    cleaned = YEAR_RE.sub(replace, text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r" ?#(?=\s|$)", "", cleaned)
    return cleaned.strip(" -_,;:")


def _normalize_quote(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().strip("\"'“”").lower()


def sanitize_newsletter(
    newsletter: Newsletter | None,
    transcript: Transcript,
    notes: str | None = None,
) -> Newsletter | None:
    if newsletter is None:
        return None
    allowed = grounded_years(transcript, notes)
    haystack = _normalize_quote(transcript.text or "")
    quotes: list[PullQuote] = []
    for item in newsletter.pull_quotes:
        quote = _strip_ungrounded_years(item.quote, allowed)
        if not quote:
            continue
        if haystack and _normalize_quote(quote) not in haystack:
            continue
        quotes.append(
            PullQuote(
                quote=quote,
                start=max(0.0, float(item.start)),
                context=_strip_ungrounded_years(item.context, allowed),
            )
        )
    cleaned = Newsletter(
        synopsis=_strip_ungrounded_years(newsletter.synopsis, allowed),
        takeaways=[
            _strip_ungrounded_years(item, allowed)
            for item in newsletter.takeaways
            if item.strip()
        ][:5],
        pull_quotes=quotes[:5],
    )
    if not cleaned.synopsis and not cleaned.takeaways and not cleaned.pull_quotes:
        return None
    return cleaned


def sanitize_social_pack(
    pack: SocialPack,
    transcript: Transcript,
    notes: str | None = None,
) -> SocialPack:
    allowed = grounded_years(transcript, notes)
    return SocialPack(
        titles=[_strip_ungrounded_years(item, allowed) for item in pack.titles if item.strip()],
        captions=[_strip_ungrounded_years(item, allowed) for item in pack.captions if item.strip()],
        hashtags=[
            tag
            for tag in (_strip_ungrounded_years(item, allowed) for item in pack.hashtags)
            if tag and tag != "#"
        ],
        description=_strip_ungrounded_years(pack.description, allowed),
        newsletter=sanitize_newsletter(pack.newsletter, transcript, notes),
    )


def build_prompt(
    media: MediaInfo,
    transcript: Transcript,
    brand: BrandProfile,
    notes: str | None,
    dead_air_seconds: float,
    year: int | None = None,
) -> str:
    rules = "\n".join(f"- {rule}" for rule in brand.prompt_rules) or "- Keep the cut honest and concise."
    notes_block = notes.strip() if notes else "(none)"
    year = year or current_year()
    return f"""
You are a senior short-form producer. Return a JSON edit plan for this talking-head video.

Current year: {year}
Media duration seconds: {media.duration_seconds:.3f}
Brand: {brand.name}
Tone: {brand.tone}
Audience: {brand.audience}

Rules:
{rules}
- Remove dead air longer than {dead_air_seconds:.2f} seconds.
- keep_segments must be chronological, non-inverted, and inside 0..duration.
- Keep adjacent keep_segments separate; do not collapse a short beat such as 8.72-11.88 into a neighbor.
- Provide at most 3 vertical_clips suitable for 9:16 social posts.
- vertical_clips start/end must stay inside 0..duration.
- B-roll cues mark moments that would benefit from cutaway footage.
- Do not invent quotes that are not in the transcript.
- The current year is {year}. Do not invent event years, election years, or campaign years.
- Hashtags, titles, captions, and descriptions may include a year only when that year is spoken in the transcript or creator notes.
- Fill social_pack.newsletter when the transcript supports it:
  - synopsis: 2-3 sentence prose recap of the episode.
  - takeaways: 3-5 concise bullets.
  - pull_quotes: 3-5 verbatim quotes copied from the transcript, each with start in seconds and optional context.
- Pull quotes must be spoken words from the transcript. Do not paraphrase them.

Optional creator notes:
{notes_block}

Transcript segments:
{json.dumps(_transcript_payload(transcript), indent=2)}
""".strip()


def produce_edit_plan(
    media: MediaInfo,
    transcript: Transcript,
    brand: BrandProfile,
    settings: Settings,
    notes: str | None = None,
) -> EditPlan:
    if not settings.gemini_api_key:
        raise GeminiProducerError(
            "GEMINI_API_KEY is not set. Add it to .env or pass --edit-plan for a fixture run."
        )

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    prompt = build_prompt(media, transcript, brand, notes, settings.dead_air_seconds)
    last_error: Exception | None = None

    for attempt in range(1, settings.gemini_retries + 1):
        try:
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=EditPlan,
                    temperature=0.2,
                ),
            )
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, EditPlan):
                plan = parsed
            elif parsed is not None:
                plan = EditPlan.model_validate(parsed)
            else:
                plan = EditPlan.model_validate_json(response.text or "{}")
            plan.social_pack = sanitize_social_pack(plan.social_pack, transcript, notes)
            resolve_edit_plan(plan, media, pad_seconds=settings.keep_pad_seconds)
            return plan
        except (SegmentValidationError, ValueError, GeminiProducerError) as exc:
            last_error = exc
        except Exception as exc:  # network / API / schema failures
            last_error = exc
        if attempt < settings.gemini_retries:
            time.sleep(2 ** (attempt - 1))

    raise GeminiProducerError(f"Gemini producer failed after retries: {last_error}") from last_error
