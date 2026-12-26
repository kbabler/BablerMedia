"""ffprobe media inspection and rational frame-time helpers."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any
from urllib.parse import quote

from src.ffmpeg_cmd import ffprobe_json


def parse_rate(value: str | None) -> Fraction:
    if not value or value in {"0/0", "N/A"}:
        raise ValueError(f"Unusable frame rate: {value!r}")
    if "/" in value:
        num, den = value.split("/", 1)
        rate = Fraction(int(num), int(den))
    else:
        rate = Fraction(value)
    if rate <= 0:
        raise ValueError(f"Unusable frame rate: {value!r}")
    return rate


def frame_duration(rate: Fraction) -> Fraction:
    return Fraction(rate.denominator, rate.numerator)


def seconds_to_frames(seconds: float | Fraction, rate: Fraction) -> int:
    value = seconds if isinstance(seconds, Fraction) else Fraction(str(seconds))
    frames = value * rate
    return int(round(float(frames)))


def snap_seconds(seconds: float | Fraction, rate: Fraction) -> Fraction:
    frames = max(0, seconds_to_frames(seconds, rate))
    return frames * frame_duration(rate)


def format_fcpx_time(value: Fraction | int) -> str:
    rational = value if isinstance(value, Fraction) else Fraction(value)
    if rational.denominator == 1:
        return f"{rational.numerator}s"
    return f"{rational.numerator}/{rational.denominator}s"


def file_url(path: Path) -> str:
    resolved = path.resolve()
    posix = resolved.as_posix()
    if resolved.drive:
        # Windows: file:///C:/folder/clip.mp4
        encoded = quote(posix, safe="/:")
        return "file:///" + encoded.lstrip("/")
    encoded = quote(posix, safe="/")
    return "file://" + encoded


def is_drop_frame_rate(rate: Fraction) -> bool:
    return rate in {Fraction(30000, 1001), Fraction(60000, 1001)}


def nominal_fps(rate: Fraction) -> int:
    return int(round(float(rate)))


def frames_to_timecode(frame_index: int, rate: Fraction, *, drop_frame: bool | None = None) -> str:
    drop = is_drop_frame_rate(rate) if drop_frame is None else drop_frame
    fps = nominal_fps(rate)
    if frame_index < 0:
        raise ValueError("frame_index must be >= 0")

    if not drop:
        frames = frame_index % fps
        total_seconds = frame_index // fps
        seconds = total_seconds % 60
        minutes = (total_seconds // 60) % 60
        hours = total_seconds // 3600
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}"

    drop_frames = 2 if fps == 30 else 4 if fps == 60 else 0
    if drop_frames == 0:
        return frames_to_timecode(frame_index, rate, drop_frame=False)

    frames_per_10_min = fps * 60 * 10 - drop_frames * 9
    frames_per_min = fps * 60 - drop_frames
    ten_min_chunks, remainder = divmod(frame_index, frames_per_10_min)
    extra_minutes = 0
    if remainder >= drop_frames:
        extra_minutes = (remainder - drop_frames) // frames_per_min
    adjusted = frame_index + drop_frames * 9 * ten_min_chunks + drop_frames * extra_minutes
    frames = adjusted % fps
    total_seconds = adjusted // fps
    seconds = total_seconds % 60
    minutes = (total_seconds // 60) % 60
    hours = total_seconds // 3600
    return f"{hours:02d}:{minutes:02d}:{seconds:02d};{frames:02d}"


@dataclass(frozen=True)
class MediaInfo:
    path: Path
    duration: Fraction
    width: int
    height: int
    frame_rate: Fraction
    video_codec: str | None
    audio_codec: str | None
    audio_sample_rate: int | None
    audio_channels: int | None
    has_video: bool
    has_audio: bool

    @property
    def duration_seconds(self) -> float:
        return float(self.duration)

    @property
    def frame_duration(self) -> Fraction:
        return frame_duration(self.frame_rate)

    def snap(self, seconds: float | Fraction) -> Fraction:
        snapped = snap_seconds(seconds, self.frame_rate)
        if snapped > self.duration:
            return snap_seconds(self.duration, self.frame_rate)
        return snapped


def _stream(streams: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    for stream in streams:
        if stream.get("codec_type") == kind:
            return stream
    return None


def probe_media(path: Path) -> MediaInfo:
    path = path.resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    payload = ffprobe_json(path)
    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}
    video = _stream(streams, "video")
    audio = _stream(streams, "audio")
    if video is None and audio is None:
        raise ValueError(f"No audio or video stream found in {path}")

    if video is None:
        duration_raw = (audio or {}).get("duration") or fmt.get("duration")
        if duration_raw in (None, "N/A"):
            raise ValueError(f"Could not read duration for {path}")
        return MediaInfo(
            path=path,
            duration=Fraction(str(duration_raw)),
            width=1920,
            height=1080,
            frame_rate=Fraction(30, 1),
            video_codec=None,
            audio_codec=audio.get("codec_name") if audio else None,
            audio_sample_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
            audio_channels=int(audio["channels"]) if audio and audio.get("channels") else None,
            has_video=False,
            has_audio=True,
        )

    rate = parse_rate(video.get("r_frame_rate") or video.get("avg_frame_rate"))
    duration_raw = video.get("duration") or fmt.get("duration")
    if duration_raw in (None, "N/A"):
        raise ValueError(f"Could not read duration for {path}")
    duration = Fraction(str(duration_raw))

    return MediaInfo(
        path=path,
        duration=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        frame_rate=rate,
        video_codec=video.get("codec_name"),
        audio_codec=audio.get("codec_name") if audio else None,
        audio_sample_rate=int(audio["sample_rate"]) if audio and audio.get("sample_rate") else None,
        audio_channels=int(audio["channels"]) if audio and audio.get("channels") else None,
        has_video=True,
        has_audio=audio is not None,
    )
