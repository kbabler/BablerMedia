"""Gemini structured producer for keep segments, B-roll, clips, and social copy."""

from __future__ import annotations

import json
import time
from typing import Any

from src.config import BrandProfile, Settings
from src.media_probe import MediaInfo
from src.timeline import EditPlan, SegmentValidationError, resolve_edit_plan
from src.transcribe import Transcript


class GeminiProducerError(RuntimeError):
    """Raised when Gemini cannot return a usable edit plan."""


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


def build_prompt(
    media: MediaInfo,
    transcript: Transcript,
    brand: BrandProfile,
    notes: str | None,
    dead_air_seconds: float,
) -> str:
    rules = "\n".join(f"- {rule}" for rule in brand.prompt_rules) or "- Keep the cut honest and concise."
    notes_block = notes.strip() if notes else "(none)"
    return f"""
You are a senior short-form producer. Return a JSON edit plan for this talking-head video.

Media duration seconds: {media.duration_seconds:.3f}
Brand: {brand.name}
Tone: {brand.tone}
Audience: {brand.audience}

Rules:
{rules}
- Remove dead air longer than {dead_air_seconds:.2f} seconds.
- keep_segments must be chronological, non-inverted, and inside 0..duration.
- Provide at most 3 vertical_clips suitable for 9:16 social posts.
- B-roll cues mark moments that would benefit from cutaway footage.
- Do not invent quotes that are not in the transcript.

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
            resolve_edit_plan(plan, media, pad_seconds=settings.keep_pad_seconds)
            return plan
        except (SegmentValidationError, ValueError, GeminiProducerError) as exc:
            last_error = exc
        except Exception as exc:  # network / API / schema failures
            last_error = exc
        if attempt < settings.gemini_retries:
            time.sleep(2 ** (attempt - 1))

    raise GeminiProducerError(f"Gemini producer failed after retries: {last_error}") from last_error
