"""Resolve marker EDL sidecar timed from 01:00:00:00."""

from __future__ import annotations

from pathlib import Path

from src.media_probe import frames_to_timecode, is_drop_frame_rate, seconds_to_frames
from src.timeline import ResolvedTimeline

PRIORITY_COLOR = {
    "high": "ResolveColorRed",
    "medium": "ResolveColorYellow",
    "low": "ResolveColorBlue",
}

START_HOUR_FRAMES_CACHE: dict[tuple[int, bool], int] = {}


def _hour_offset_frames(timeline: ResolvedTimeline) -> int:
    rate = timeline.media.frame_rate
    drop = is_drop_frame_rate(rate)
    key = (int(rate.numerator) * 1000 + int(rate.denominator), drop)
    if key not in START_HOUR_FRAMES_CACHE:
        START_HOUR_FRAMES_CACHE[key] = seconds_to_frames(3600, rate)
    return START_HOUR_FRAMES_CACHE[key]


def _sanitize(text: str) -> str:
    cleaned = text.replace("|", "/").replace("\n", " ").replace("\r", " ")
    return " ".join(cleaned.split())


def export_marker_edl(timeline: ResolvedTimeline, output_path: Path, title: str) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rate = timeline.media.frame_rate
    drop = is_drop_frame_rate(rate)
    fcm = "DROP FRAME" if drop else "NON-DROP FRAME"
    hour = _hour_offset_frames(timeline)
    lines = [f"TITLE: {title}", f"FCM: {fcm}", ""]

    for index, cue in enumerate(timeline.b_roll_cues, start=1):
        start_frames = hour + seconds_to_frames(cue.timeline_start, rate)
        duration_frames = max(1, seconds_to_frames(cue.timeline_end - cue.timeline_start, rate))
        start_tc = frames_to_timecode(start_frames, rate, drop_frame=drop)
        end_tc = frames_to_timecode(start_frames + 1, rate, drop_frame=drop)
        color = PRIORITY_COLOR.get(cue.priority, "ResolveColorYellow")
        name = _sanitize(f"[{cue.priority}] {cue.description}")
        event = f"{index:03d}"
        lines.append(
            f"{event}  001      V     C        {start_tc} {end_tc} {start_tc} {end_tc}"
        )
        lines.append(f" |C:{color} |M:{name} |D:{duration_frames}")
        lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path
