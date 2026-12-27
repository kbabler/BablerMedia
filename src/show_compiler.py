"""Deterministic compiled-show segment renderers, audio-normalized concat, and cache."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.avatar_bank import resolve_avatar
from src.config import REPO_ROOT, BrandProfile
from src.ffmpeg_cmd import escape_filter_path, ffprobe_json, run_cmd
from src.motion import _tool_available
from src.show_manifest import ShowManifest, ShowSegment, write_show_manifest
from src.show_sidecars import segment_duration
from src.typography import brand_typography, ffmpeg_color, font_file, merge_typography

CACHE_DIR = REPO_ROOT / ".cache" / "show"
SHOW_WIDTH = 1920
SHOW_HEIGHT = 1080
AUDIO_RATE = 48000
AUDIO_CHANNELS = 2


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("%", r"\%")
    )


def _fontfile(name: str = "Arial") -> str:
    path = font_file(name)
    if path and path.is_file():
        return escape_filter_path(path)
    return ""


def _drawtext(text: str, *, size: int, y: str, color: str = "white", font_name: str = "Arial") -> str:
    font = _fontfile(font_name)
    font_arg = f":fontfile='{font}'" if font else ""
    return (
        f"drawtext=text='{_escape_drawtext(text[:80])}'{font_arg}:fontcolor={color}:"
        f"fontsize={size}:x=(w-text_w)/2:y={y}"
    )


def _resolved_typography(brand: BrandProfile, manifest: ShowManifest) -> dict:
    override = getattr(manifest, "typography_override", None)
    if override is None and hasattr(manifest, "model_extra"):
        override = (manifest.model_extra or {}).get("typography_override")
    return merge_typography(brand_typography(brand), override if isinstance(override, dict) else None)


def _segment_hash(
    segment: ShowSegment,
    *,
    brand: str,
    avatar_path: Path | None,
    audio_master: Path | None,
    fps: int,
    typography: dict | None = None,
) -> str:
    payload = {
        "segment": segment.model_dump(),
        "brand": brand,
        "avatar": str(avatar_path) if avatar_path else None,
        "avatar_mtime": avatar_path.stat().st_mtime if avatar_path and avatar_path.exists() else None,
        "audio": str(audio_master) if audio_master else None,
        "fps": fps,
        "size": [SHOW_WIDTH, SHOW_HEIGHT],
        "typography": typography or {},
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _has_audio(path: Path) -> bool:
    payload = ffprobe_json(path)
    return any(stream.get("codec_type") == "audio" for stream in payload.get("streams") or [])


def _silent_audio_args(duration: float) -> list[str]:
    return [
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=channel_layout=stereo:sample_rate={AUDIO_RATE}:duration={duration:.3f}",
    ]


def _encode_tail(output_path: Path) -> list[str]:
    return [
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        str(AUDIO_RATE),
        "-ac",
        str(AUDIO_CHANNELS),
        "-shortest",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def render_card_segment(
    segment: ShowSegment,
    output_path: Path,
    *,
    duration: float,
    background: str,
    lines: list[tuple[str, int, str, str, str]],
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    filters = [
        _drawtext(text, size=size, y=y, color=color, font_name=font_name)
        for text, size, y, color, font_name in lines
        if text
    ]
    vf = ",".join(filters) if filters else "null"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={background}:s={SHOW_WIDTH}x{SHOW_HEIGHT}:d={duration:.3f}:r=30",
            *_silent_audio_args(duration),
            "-vf",
            vf,
            "-t",
            f"{duration:.3f}",
            *_encode_tail(output_path),
        ]
    )
    return output_path


def render_talking_head(
    segment: ShowSegment,
    output_path: Path,
    *,
    duration: float,
    avatar_path: Path | None,
    audio_master: Path | None,
    background: str,
    fps: int,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, int(round(duration * fps)))
    start = segment.start_sec or 0.0
    args: list[str] = ["ffmpeg", "-y"]
    if avatar_path and avatar_path.is_file():
        args.extend(["-loop", "1", "-i", str(avatar_path)])
        video_filter = (
            f"[0:v]scale={SHOW_WIDTH}:{SHOW_HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={SHOW_WIDTH}:{SHOW_HEIGHT},"
            f"zoompan=z='min(zoom+0.0008,1.08)':d={frames}:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={SHOW_WIDTH}x{SHOW_HEIGHT}:fps={fps},"
            f"setsar=1[v]"
        )
    else:
        args.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c={background}:s={SHOW_WIDTH}x{SHOW_HEIGHT}:d={duration:.3f}:r={fps}",
            ]
        )
        video_filter = "[0:v]setsar=1[v]"
    if audio_master and audio_master.is_file():
        args.extend(["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(audio_master)])
        audio_filter = f"[1:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo,apad=whole_dur={duration:.3f}[a]"
    else:
        args.extend(_silent_audio_args(duration))
        audio_filter = f"[1:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo[a]"
    args.extend(
        [
            "-filter_complex",
            f"{video_filter};{audio_filter}",
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-t",
            f"{duration:.3f}",
            *_encode_tail(output_path),
        ]
    )
    run_cmd(args)
    return output_path


def render_ad_read(
    segment: ShowSegment,
    output_path: Path,
    *,
    duration: float,
    avatar_path: Path | None,
    audio_master: Path | None,
    background: str,
    text_color: str = "white",
    accent_color: str = "0xD6A15C",
    font_name: str = "Arial",
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    sponsor = segment.sponsor or segment.title or "Sponsor"
    disclosure = segment.disclosure or "Paid partnership"
    start = segment.start_sec or 0.0
    args: list[str] = ["ffmpeg", "-y"]
    if avatar_path and avatar_path.is_file():
        args.extend(["-loop", "1", "-i", str(avatar_path)])
        video = (
            f"[0:v]scale=720:720:force_original_aspect_ratio=increase,crop=720:720[avatar];"
            f"color=c={background}:s={SHOW_WIDTH}x{SHOW_HEIGHT}:d={duration:.3f}:r=30[bg];"
            f"[bg][avatar]overlay=80:(H-h)/2,"
            f"{_drawtext(sponsor, size=56, y='180', color=text_color, font_name=font_name)},"
            f"{_drawtext(disclosure, size=32, y='860', color=accent_color, font_name=font_name)}[v]"
        )
    else:
        args.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c={background}:s={SHOW_WIDTH}x{SHOW_HEIGHT}:d={duration:.3f}:r=30",
            ]
        )
        video = (
            f"[0:v]{_drawtext(sponsor, size=56, y='420', color=text_color, font_name=font_name)},"
            f"{_drawtext(disclosure, size=32, y='520', color=accent_color, font_name=font_name)}[v]"
        )
    if audio_master and audio_master.is_file() and segment.start_sec is not None:
        args.extend(["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(audio_master)])
        audio = f"[1:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo,apad=whole_dur={duration:.3f}[a]"
    else:
        args.extend(_silent_audio_args(duration))
        audio = f"[1:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo[a]"
    args.extend(
        [
            "-filter_complex",
            f"{video};{audio}",
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-t",
            f"{duration:.3f}",
            *_encode_tail(output_path),
        ]
    )
    run_cmd(args)
    return output_path


def _card_lines(
    segment: ShowSegment,
    *,
    text_color: str = "white",
    accent_color: str = "0xD6A15C",
    font_name: str = "Arial",
) -> list[tuple[str, int, str, str, str]]:
    if segment.kind == "title_card":
        return [
            (segment.kicker or "BablerMedia", 32, "360", accent_color, font_name),
            (segment.title or "Untitled episode", 64, "460", text_color, font_name),
        ]
    if segment.kind == "credits":
        return [
            (segment.title or "Credits", 56, "420", text_color, font_name),
            (segment.kicker or "BablerMedia", 32, "520", accent_color, font_name),
        ]
    props = segment.data_props or {}
    label = str(props.get("label") or segment.title or "Stat")
    value = str(props.get("value") or props.get("stat") or "")
    return [
        (label, 36, "400", accent_color, font_name),
        (value or "—", 72, "480", text_color, font_name),
    ]


def render_segment(
    segment: ShowSegment,
    output_path: Path,
    *,
    brand: BrandProfile,
    manifest: ShowManifest,
    audio_master: Path | None,
    fallback_image: Path | None = None,
    bank_root: Path | None = None,
) -> dict[str, str | None]:
    duration = max(0.4, segment_duration(segment, fallback=3.0))
    avatar = resolve_avatar(
        brand.name,
        segment.resolved_avatar_key(),
        bank_root=bank_root,
        fallback_image=fallback_image,
    )
    record: dict[str, str | None] = {
        "id": segment.id,
        "kind": segment.kind,
        "renderer": segment.renderer,
        "avatar_preset": avatar.preset,
        "avatar_path": str(avatar.path) if avatar.path else None,
        "note": avatar.note,
        "status": "rendered",
    }
    renderer = segment.renderer or "ffmpeg_card"
    if renderer in {"manim_chart", "remotion_stat"} and not _tool_available(renderer):
        record["note"] = (
            (record["note"] + "; " if record["note"] else "")
            + f"{renderer} tool is not installed; using stat_card"
        )
        renderer = "stat_card"
        record["renderer"] = renderer
    elif renderer in {"manim_chart", "remotion_stat"}:
        record["note"] = (
            (record["note"] + "; " if record["note"] else "")
            + f"{renderer} adapter is gated until a local project is configured; using stat_card"
        )
        renderer = "stat_card"
        record["renderer"] = renderer

    typography = _resolved_typography(brand, manifest)
    cards = typography.get("cards") or {}
    background = ffmpeg_color(cards.get("bg_color") or brand.audiogram_background)
    text_color = ffmpeg_color(cards.get("text_color") or "#FFFFFF")
    accent_color = ffmpeg_color(cards.get("accent_color") or "#D6A15C")
    font_name = str(cards.get("title_font") or "Arial")
    if segment.kind == "talking_head":
        if manifest.enable_viseme:
            record["note"] = (
                (record["note"] + "; " if record["note"] else "")
                + "viseme rigs stay disabled; using Ken Burns still"
            )
        render_talking_head(
            segment,
            output_path,
            duration=duration,
            avatar_path=avatar.path,
            audio_master=audio_master,
            background=background,
            fps=manifest.fps,
        )
    elif segment.kind == "ad_read":
        render_ad_read(
            segment,
            output_path,
            duration=duration,
            avatar_path=avatar.path,
            audio_master=audio_master,
            background=background,
            text_color=text_color,
            accent_color=accent_color,
            font_name=font_name,
        )
    else:
        render_card_segment(
            segment,
            output_path,
            duration=duration,
            background=background,
            lines=_card_lines(segment, text_color=text_color, accent_color=accent_color, font_name=font_name),
        )
    return record


def normalize_segment(source: Path, output_path: Path, *, fps: int, duration: float) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    video = (
        f"[0:v]scale={SHOW_WIDTH}:{SHOW_HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={SHOW_WIDTH}:{SHOW_HEIGHT}:(ow-iw)/2:(oh-ih)/2,fps={fps},format=yuv420p,setsar=1[v]"
    )
    args = ["ffmpeg", "-y", "-i", str(source)]
    if _has_audio(source):
        audio = f"[0:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo,apad=whole_dur={duration:.3f}[a]"
        args.extend(["-filter_complex", f"{video};{audio}", "-map", "[v]", "-map", "[a]"])
    else:
        args.extend(_silent_audio_args(duration))
        audio = f"[1:a]aformat=sample_rates={AUDIO_RATE}:channel_layouts=stereo[a]"
        args.extend(["-filter_complex", f"{video};{audio}", "-map", "[v]", "-map", "[a]"])
    args.extend(["-t", f"{duration:.3f}", *_encode_tail(output_path)])
    run_cmd(args)
    return output_path


def concat_segments(segment_paths: list[Path], output_path: Path, list_path: Path) -> Path:
    if not segment_paths:
        raise ValueError("Cannot concatenate an empty show")
    lines = []
    for path in segment_paths:
        posix = path.resolve().as_posix().replace("'", r"'\''")
        lines.append(f"file '{posix}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-c",
            "copy",
            str(output_path),
        ]
    )
    return output_path


def resolve_audio_master(manifest: ShowManifest, processing_dir: Path, source: Path) -> Path | None:
    candidates = [
        processing_dir / manifest.audio_master,
        Path(manifest.audio_master),
        processing_dir / "broadcast.wav",
        source,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def compile_show(
    manifest: ShowManifest,
    *,
    processing_dir: Path,
    job_slug: str,
    brand: BrandProfile,
    source: Path,
    fallback_image: Path | None = None,
    bank_root: Path | None = None,
    cache_dir: Path | None = None,
) -> Path:
    enabled = manifest.enabled_segments()
    if not enabled:
        raise ValueError("Show manifest has no enabled segments")
    segments_dir = processing_dir / "segments"
    segments_dir.mkdir(parents=True, exist_ok=True)
    audio_master = resolve_audio_master(manifest, processing_dir, source)
    cache_root = cache_dir or CACHE_DIR
    cache_root.mkdir(parents=True, exist_ok=True)
    normalized: list[Path] = []
    records: list[dict[str, str | None]] = []
    for index, segment in enumerate(enabled):
        raw_path = segments_dir / f"seg_{index:02d}.mp4"
        norm_path = segments_dir / f"norm_{index:02d}.mp4"
        avatar = resolve_avatar(
            brand.name,
            segment.resolved_avatar_key(),
            bank_root=bank_root,
            fallback_image=fallback_image,
        )
        digest = _segment_hash(
            segment,
            brand=brand.name,
            avatar_path=avatar.path,
            audio_master=audio_master,
            fps=manifest.fps,
            typography=_resolved_typography(brand, manifest),
        )
        cached = cache_root / f"{digest}.mp4"
        duration = max(0.4, segment_duration(segment, fallback=3.0))
        if cached.exists():
            raw_path.write_bytes(cached.read_bytes())
            record = {
                "id": segment.id,
                "kind": segment.kind,
                "renderer": segment.renderer,
                "status": "cached",
                "avatar_preset": avatar.preset,
                "avatar_path": str(avatar.path) if avatar.path else None,
                "note": avatar.note,
            }
        else:
            record = render_segment(
                segment,
                raw_path,
                brand=brand,
                manifest=manifest,
                audio_master=audio_master,
                fallback_image=fallback_image,
                bank_root=bank_root,
            )
            cached.write_bytes(raw_path.read_bytes())
        if avatar.note and avatar.note not in manifest.notes:
            manifest.notes.append(avatar.note)
        if record.get("note") and record["note"] not in manifest.notes:
            manifest.notes.append(str(record["note"]))
        normalize_segment(raw_path, norm_path, fps=manifest.fps, duration=duration)
        normalized.append(norm_path)
        record["path"] = str(raw_path)
        records.append(record)

    show_path = processing_dir / f"{job_slug}_SHOW.mp4"
    concat_segments(normalized, show_path, segments_dir / "concat.txt")
    write_show_manifest(manifest, processing_dir / "show_manifest.json")
    (processing_dir / "show_render.json").write_text(
        json.dumps({"segments": records, "show": show_path.name}, indent=2) + "\n",
        encoding="utf-8",
    )
    return show_path
