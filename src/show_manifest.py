"""Compiled-show manifest schema, discovery, and backward-compatible fallback."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ShowKind = Literal["title_card", "talking_head", "data_slide", "ad_read", "credits"]
ShowRenderer = Literal[
    "ffmpeg_card",
    "ken_burns",
    "stat_card",
    "manim_chart",
    "remotion_stat",
    "ad_slate",
]
SHOW_KINDS = ("title_card", "talking_head", "data_slide", "ad_read", "credits")
DEFAULT_RENDERERS: dict[str, ShowRenderer] = {
    "title_card": "ffmpeg_card",
    "talking_head": "ken_burns",
    "data_slide": "stat_card",
    "ad_read": "ad_slate",
    "credits": "ffmpeg_card",
}


class ShowSegment(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    kind: ShowKind
    enabled: bool = True
    renderer: ShowRenderer | None = None
    start_sec: float | None = None
    end_sec: float | None = None
    duration_sec: float | None = None
    avatar_id: str | None = None
    speaker_id: str | None = None
    title: str | None = None
    kicker: str | None = None
    sponsor: str | None = None
    disclosure: str | None = None
    data_props: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _nonempty_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("segment id must be nonempty")
        return cleaned

    @model_validator(mode="after")
    def _timing_and_renderer(self) -> ShowSegment:
        if self.renderer is None:
            self.renderer = DEFAULT_RENDERERS[self.kind]
        if self.duration_sec is None and self.start_sec is not None and self.end_sec is not None:
            self.duration_sec = self.end_sec - self.start_sec
        if self.duration_sec is not None and self.duration_sec <= 0:
            raise ValueError(f"segment {self.id} duration_sec must be positive")
        if self.start_sec is not None and self.end_sec is not None and self.end_sec <= self.start_sec:
            raise ValueError(f"segment {self.id} is inverted or empty: {self.start_sec} -> {self.end_sec}")
        return self

    def resolved_avatar_key(self) -> str | None:
        return self.avatar_id or self.speaker_id


class ShowManifest(BaseModel):
    model_config = ConfigDict(extra="allow")

    job_slug: str
    aspect: str = "16:9"
    fps: int = 30
    audio_master: str = "broadcast.wav"
    enable_viseme: bool = False
    segments: list[ShowSegment] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    typography_override: dict[str, Any] | None = None

    @field_validator("job_slug")
    @classmethod
    def _nonempty_slug(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("job_slug must be nonempty")
        return cleaned

    @field_validator("fps")
    @classmethod
    def _positive_fps(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("fps must be positive")
        return value

    def enabled_segments(self) -> list[ShowSegment]:
        return [segment for segment in self.segments if segment.enabled]

    def is_active(self) -> bool:
        return bool(self.enabled_segments())


def load_show_manifest(path: Path) -> ShowManifest:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return ShowManifest.model_validate(payload)


def write_show_manifest(manifest: ShowManifest, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def find_show_manifest(
    source: Path,
    processing_dir: Path,
    explicit: Path | None = None,
) -> Path | None:
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(explicit)
    candidates.extend(
        [
            source.with_name(f"{source.stem}.show.json"),
            source.with_name(f"{source.stem}_show.json"),
            processing_dir / "show_manifest.json",
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def active_show_manifest(
    source: Path,
    processing_dir: Path,
    job_slug: str,
    explicit: Path | None = None,
) -> ShowManifest | None:
    path = find_show_manifest(source, processing_dir, explicit)
    if path is None:
        return None
    manifest = load_show_manifest(path)
    if not manifest.job_slug:
        manifest.job_slug = job_slug
    if manifest.job_slug != job_slug:
        manifest.notes.append(
            f"manifest job_slug {manifest.job_slug!r} does not match folder {job_slug!r}"
        )
        manifest.job_slug = job_slug
    if not manifest.is_active():
        return None
    return manifest
