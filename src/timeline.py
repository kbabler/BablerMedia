"""Shared edit model used by exporters, captions, and the renderer."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from src.media_probe import MediaInfo, snap_seconds

Priority = Literal["high", "medium", "low"]
BRollRenderer = Literal["ffmpeg_card", "remotion_stat", "manim_chart", "resolve_marker"]


class KeepSegment(BaseModel):
    start: float
    end: float
    reason: str | None = None


class BRollCue(BaseModel):
    start: float
    end: float
    description: str
    priority: Priority = "medium"
    renderer: BRollRenderer = "resolve_marker"


class VerticalClip(BaseModel):
    start: float
    end: float
    title: str
    hook: str = ""


class PullQuote(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    quote: str
    start: float = Field(default=0.0, validation_alias=AliasChoices("start", "start_sec"))
    context: str = ""


class Newsletter(BaseModel):
    synopsis: str = ""
    takeaways: list[str] = Field(default_factory=list)
    pull_quotes: list[PullQuote] = Field(default_factory=list)


class SocialPack(BaseModel):
    titles: list[str] = Field(default_factory=list)
    captions: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    description: str = ""
    newsletter: Newsletter | None = None


class EditPlan(BaseModel):
    keep_segments: list[KeepSegment]
    b_roll_cues: list[BRollCue] = Field(default_factory=list)
    vertical_clips: list[VerticalClip] = Field(default_factory=list)
    social_pack: SocialPack = Field(default_factory=SocialPack)

    @field_validator("vertical_clips")
    @classmethod
    def _limit_vertical_clips(cls, value: list[VerticalClip]) -> list[VerticalClip]:
        return value[:3]


@dataclass
class TimelineSegment:
    start: Fraction
    end: Fraction
    reason: str | None = None

    @property
    def duration(self) -> Fraction:
        return self.end - self.start


@dataclass
class TimelineCue:
    start: Fraction
    end: Fraction
    description: str
    priority: Priority
    timeline_start: Fraction
    timeline_end: Fraction


@dataclass
class TimelineClip:
    start: Fraction
    end: Fraction
    title: str
    hook: str

    @property
    def duration(self) -> Fraction:
        return self.end - self.start


@dataclass
class ResolvedTimeline:
    media: MediaInfo
    keep_segments: list[TimelineSegment]
    b_roll_cues: list[TimelineCue] = field(default_factory=list)
    vertical_clips: list[TimelineClip] = field(default_factory=list)
    social_pack: SocialPack = field(default_factory=SocialPack)

    @property
    def duration(self) -> Fraction:
        total = Fraction(0)
        for segment in self.keep_segments:
            total += segment.duration
        return total


class SegmentValidationError(ValueError):
    """Raised when an edit plan contains inverted or out-of-range segments."""


def _as_range(start: float, end: float, duration: float, label: str) -> tuple[float, float]:
    if end <= start:
        raise SegmentValidationError(f"{label} is inverted or empty: {start} -> {end}")
    if start < -0.05 or end > duration + 0.05:
        raise SegmentValidationError(
            f"{label} is out of range for media duration {duration:.3f}s: {start} -> {end}"
        )
    return start, end


def _pad_clamp(start: float, end: float, duration: float, pad: float) -> tuple[float, float]:
    return max(0.0, start - pad), min(duration, end + pad)


def _separate_keeps(segments: list[TimelineSegment], frame_duration: Fraction) -> list[TimelineSegment]:
    """Keep every validated segment as its own clip, even when padding makes neighbors touch."""
    if not segments:
        return []
    ordered = sorted(segments, key=lambda item: (item.start, item.end))
    separated: list[TimelineSegment] = []
    for segment in ordered:
        start = segment.start
        end = segment.end
        if separated and start < separated[-1].end:
            start = separated[-1].end
        if end <= start:
            end = start + frame_duration
        separated.append(TimelineSegment(start=start, end=end, reason=segment.reason))
    return separated


def clamp_vertical_clip(
    start: float,
    end: float,
    duration: float,
    label: str,
) -> tuple[float, float]:
    clamped_start = min(max(start, 0.0), duration)
    clamped_end = min(max(end, 0.0), duration)
    if clamped_end <= clamped_start:
        raise SegmentValidationError(
            f"{label} is inverted or empty after clamping to media duration {duration:.3f}s: "
            f"{start} -> {end}"
        )
    return clamped_start, clamped_end


def source_to_timeline(source_time: Fraction, keeps: list[TimelineSegment]) -> Fraction | None:
    cursor = Fraction(0)
    for segment in keeps:
        if segment.start <= source_time <= segment.end:
            return cursor + (source_time - segment.start)
        cursor += segment.duration
    return None


def resolve_edit_plan(
    plan: EditPlan,
    media: MediaInfo,
    *,
    pad_seconds: float = 0.08,
) -> ResolvedTimeline:
    duration = media.duration_seconds
    if not plan.keep_segments:
        raise SegmentValidationError("Edit plan has no keep_segments")

    keeps: list[TimelineSegment] = []
    for index, segment in enumerate(plan.keep_segments, start=1):
        start, end = _as_range(segment.start, segment.end, duration, f"keep_segments[{index}]")
        padded_start, padded_end = _pad_clamp(start, end, duration, pad_seconds)
        snapped_start = snap_seconds(padded_start, media.frame_rate)
        snapped_end = snap_seconds(padded_end, media.frame_rate)
        if snapped_end <= snapped_start:
            snapped_end = snapped_start + media.frame_duration
        if snapped_end > snap_seconds(media.duration, media.frame_rate) + media.frame_duration:
            snapped_end = media.snap(media.duration)
        keeps.append(TimelineSegment(snapped_start, snapped_end, segment.reason))

    keeps = _separate_keeps(keeps, media.frame_duration)
    media_end = media.snap(media.duration)
    clamped_keeps: list[TimelineSegment] = []
    for index, segment in enumerate(keeps, start=1):
        end = min(segment.end, media_end if media_end > 0 else segment.end)
        if end <= segment.start:
            raise SegmentValidationError(
                f"keep_segments[{index}] collapsed after padding and separation"
            )
        clamped_keeps.append(TimelineSegment(segment.start, end, segment.reason))
    keeps = clamped_keeps
    if len(keeps) != len(plan.keep_segments):
        raise SegmentValidationError("Validated keep segment count changed during timeline resolve")

    cues: list[TimelineCue] = []
    for index, cue in enumerate(plan.b_roll_cues, start=1):
        start, end = _as_range(cue.start, cue.end, duration, f"b_roll_cues[{index}]")
        snapped_start = media.snap(start)
        snapped_end = media.snap(end)
        if snapped_end <= snapped_start:
            snapped_end = snapped_start + media.frame_duration
        timeline_start = source_to_timeline(snapped_start, keeps)
        if timeline_start is None:
            continue
        cue_duration = snapped_end - snapped_start
        cues.append(
            TimelineCue(
                start=snapped_start,
                end=snapped_end,
                description=cue.description,
                priority=cue.priority,
                timeline_start=timeline_start,
                timeline_end=timeline_start + cue_duration,
            )
        )

    clips: list[TimelineClip] = []
    for index, clip in enumerate(plan.vertical_clips[:3], start=1):
        start, end = clamp_vertical_clip(
            clip.start,
            clip.end,
            duration,
            f"vertical_clips[{index}]",
        )
        snapped_start = media.snap(start)
        snapped_end = media.snap(end)
        if snapped_end <= snapped_start:
            snapped_end = min(media.snap(media.duration), snapped_start + media.frame_duration)
        if snapped_end <= snapped_start:
            raise SegmentValidationError(
                f"vertical_clips[{index}] is inverted or empty after snapping: {start} -> {end}"
            )
        clips.append(
            TimelineClip(
                start=snapped_start,
                end=snapped_end,
                title=clip.title,
                hook=clip.hook,
            )
        )

    return ResolvedTimeline(
        media=media,
        keep_segments=keeps,
        b_roll_cues=cues,
        vertical_clips=clips,
        social_pack=plan.social_pack,
    )


def render_social_copy(plan: EditPlan | ResolvedTimeline, job_slug: str) -> str:
    pack = plan.social_pack
    lines = [f"# Social copy: {job_slug}", ""]
    if pack.titles:
        lines.append("## Titles")
        lines.extend(f"- {title}" for title in pack.titles)
        lines.append("")
    if pack.captions:
        lines.append("## Captions")
        lines.extend(f"- {caption}" for caption in pack.captions)
        lines.append("")
    if pack.description:
        lines.append("## Description")
        lines.append(pack.description)
        lines.append("")
    if pack.hashtags:
        lines.append("## Hashtags")
        lines.append(" ".join(pack.hashtags))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
