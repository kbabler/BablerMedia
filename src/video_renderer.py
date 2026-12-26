"""9:16 vertical renderer and optional keep-segment master concat."""

from __future__ import annotations

from pathlib import Path

from src.config import BrandProfile
from src.ffmpeg_cmd import run_cmd, stage_filter_file
from src.media_probe import MediaInfo
from src.timeline import ResolvedTimeline, TimelineClip, TimelineSegment


def _even(value: int) -> int:
    return value if value % 2 == 0 else value - 1


def vertical_crop_filter(media: MediaInfo, crop_mode: str = "center") -> str:
    if crop_mode != "center":
        crop_mode = "center"
    width = media.width
    height = media.height
    target_ratio = 9 / 16
    source_ratio = width / height if height else target_ratio
    if source_ratio > target_ratio:
        crop_h = _even(height)
        crop_w = _even(int(round(crop_h * target_ratio)))
        x = max(0, (width - crop_w) // 2)
        y = 0
    else:
        crop_w = _even(width)
        crop_h = _even(int(round(crop_w / target_ratio)))
        x = 0
        y = max(0, (height - crop_h) // 2)
    return f"crop={crop_w}:{crop_h}:{x}:{y},scale=1080:1920"


def _video_filters(
    media: MediaInfo,
    brand: BrandProfile,
    ass_name: str | None,
    lut_name: str | None,
) -> str:
    filters = [vertical_crop_filter(media, brand.crop_mode)]
    if lut_name is not None:
        filters.append(f"lut3d=file={lut_name}")
    if ass_name is not None:
        filters.append(f"ass={ass_name}")
    filters.append("format=yuv420p")
    return ",".join(filters)


def render_vertical_clip(
    media: MediaInfo,
    clip: TimelineClip,
    output_path: Path,
    brand: BrandProfile,
    ass_path: Path | None = None,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workdir = output_path.parent
    ass_name = stage_filter_file(ass_path, workdir, f"{output_path.stem}.ass") if ass_path else None
    lut = brand.resolved_lut()
    lut_name = stage_filter_file(lut, workdir, f"{output_path.stem}.cube") if lut else None
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{float(clip.start):.6f}",
            "-to",
            f"{float(clip.end):.6f}",
            "-i",
            str(media.path),
            "-vf",
            _video_filters(media, brand, ass_name, lut_name),
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-pix_fmt",
            "yuv420p",
            output_path.name,
        ],
        cwd=workdir,
    )
    return output_path


def render_master(
    media: MediaInfo,
    segments: list[TimelineSegment],
    output_path: Path,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not segments:
        raise ValueError("Cannot render a master with no keep segments")

    args: list[str] = ["ffmpeg", "-y"]
    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    for index, segment in enumerate(segments):
        args.extend(
            [
                "-ss",
                f"{float(segment.start):.6f}",
                "-to",
                f"{float(segment.end):.6f}",
                "-i",
                str(media.path),
            ]
        )
        filter_parts.append(f"[{index}:v]setpts=PTS-STARTPTS[v{index}]")
        if media.has_audio:
            filter_parts.append(f"[{index}:a]asetpts=PTS-STARTPTS[a{index}]")
            concat_inputs.append(f"[v{index}][a{index}]")
        else:
            concat_inputs.append(f"[v{index}]")

    if media.has_audio:
        filter_parts.append(
            "".join(concat_inputs) + f"concat=n={len(segments)}:v=1:a=1[v][a]"
        )
        maps = ["-map", "[v]", "-map", "[a]"]
    else:
        filter_parts.append("".join(concat_inputs) + f"concat=n={len(segments)}:v=1:a=0[v]")
        maps = ["-map", "[v]"]

    args.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            *maps,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-pix_fmt",
            "yuv420p",
            str(output_path),
        ]
    )
    run_cmd(args)
    return output_path


def render_vertical_clips(
    timeline: ResolvedTimeline,
    output_dir: Path,
    brand: BrandProfile,
    ass_paths: dict[int, Path],
    job_slug: str,
) -> list[Path]:
    rendered: list[Path] = []
    for index, clip in enumerate(timeline.vertical_clips, start=1):
        output = output_dir / f"{job_slug}_vertical_{index:02d}.mp4"
        render_vertical_clip(
            timeline.media,
            clip,
            output,
            brand,
            ass_paths.get(index),
        )
        rendered.append(output)
    return rendered
