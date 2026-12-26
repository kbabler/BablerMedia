"""Audio-only audiogram renderer using FFmpeg showwaves and ASS captions."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.config import BrandProfile
from src.ffmpeg_cmd import run_cmd, stage_filter_file
from src.media_probe import MediaInfo
from src.timeline import ResolvedTimeline, TimelineClip, TimelineSegment

COVER_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
WAVE_OPACITY = 0.68
VERTICAL_AUDIOGRAM_MARGIN_V = 300
HERO_AUDIOGRAM_MARGIN_V = 80


@dataclass(frozen=True)
class AudiogramLayout:
    width: int
    height: int
    cover_max_w: int
    cover_max_h: int
    cover_y: int
    wave_w: int
    wave_h: int
    wave_y: int
    caption_top: int

    @property
    def cover_bottom(self) -> int:
        return self.cover_y + self.cover_max_h

    @property
    def wave_bottom(self) -> int:
        return self.wave_y + self.wave_h


def audiogram_caption_margin(brand: BrandProfile, *, vertical: bool) -> int:
    if brand.caption_preset == "bold_center":
        return brand.caption.margin_v
    if vertical:
        return max(brand.caption.margin_v, VERTICAL_AUDIOGRAM_MARGIN_V)
    return min(brand.caption.margin_v, HERO_AUDIOGRAM_MARGIN_V)


def layout_for(
    width: int,
    height: int,
    caption_margin_v: int,
    caption_preset: str = "clean_bottom",
) -> AudiogramLayout:
    caption_top = max(0, height - caption_margin_v - 160)
    caption_bottom = height
    if caption_preset == "bold_center":
        caption_top = height // 2 - 80
        caption_bottom = height // 2 + 80
    if height >= width:
        cover_max = 640 if caption_preset == "bold_center" else 1000
        cover_y = 64 if caption_preset == "bold_center" else 112
        wave_h = 120
        wave_w = 980
        if caption_preset == "bold_center":
            wave_y = caption_bottom + 56
        else:
            wave_y = caption_top - 48 - wave_h
    else:
        cover_max = 300 if caption_preset == "bold_center" else 600
        cover_y = 28 if caption_preset == "bold_center" else 24
        wave_h = 96
        wave_w = 1560
        if caption_preset == "bold_center":
            wave_y = caption_bottom + 40
        else:
            wave_y = caption_top - 32 - wave_h
    layout = AudiogramLayout(
        width=width,
        height=height,
        cover_max_w=cover_max,
        cover_max_h=cover_max,
        cover_y=cover_y,
        wave_w=wave_w,
        wave_h=wave_h,
        wave_y=wave_y,
        caption_top=caption_top,
    )
    cover_hits_captions = layout.cover_y < caption_bottom and layout.cover_bottom > caption_top
    wave_hits_captions = layout.wave_y < caption_bottom and layout.wave_bottom > caption_top
    if layout.cover_bottom >= layout.wave_y or cover_hits_captions or wave_hits_captions:
        raise ValueError(
            f"Audiogram layout overlaps captions for {width}x{height}: "
            f"cover_bottom={layout.cover_bottom} wave={layout.wave_y}-{layout.wave_bottom} "
            f"caption_band={caption_top}-{caption_bottom}"
        )
    return layout


def find_cover_image(source: Path) -> Path | None:
    for suffix in COVER_EXTENSIONS:
        candidate = source.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


def _hero_caption_margin(brand: BrandProfile) -> int:
    return audiogram_caption_margin(brand, vertical=False)


def _encode_args(output_name: str) -> list[str]:
    return [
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
        output_name,
    ]


def _build_graph(
    *,
    audio_label: str,
    duration: float,
    layout: AudiogramLayout,
    brand: BrandProfile,
    cover_input: int | None,
    ass_name: str | None,
) -> str:
    fps = 30
    parts = [
        f"color=c={brand.audiogram_background}:s={layout.width}x{layout.height}:r={fps}:d={duration:.6f}[bg]"
    ]
    base = "bg"
    if cover_input is not None:
        cover_w = layout.cover_max_w
        cover_h = layout.cover_max_h
        parts.append(f"[{cover_input}:v]split=2[cbg][cfg]")
        parts.append(
            f"[cbg]scale={cover_w}:{cover_h}:force_original_aspect_ratio=increase,"
            f"crop={cover_w}:{cover_h},boxblur=20:2,setsar=1[coverbg]"
        )
        parts.append(
            f"[cfg]scale={cover_w}:{cover_h}:force_original_aspect_ratio=decrease,setsar=1[coverfg]"
        )
        parts.append("[coverbg][coverfg]overlay=(W-w)/2:(H-h)/2[cover]")
        parts.append(
            f"[{base}][cover]overlay=(W-w)/2:{layout.cover_y}[base]"
        )
        base = "base"
    parts.append(f"[{audio_label}]asplit=2[aout][awavin]")
    parts.append(
        f"[awavin]aformat=sample_fmts=fltp:channel_layouts=mono,"
        f"atrim=0:{duration:.6f},asetpts=PTS-STARTPTS[awave]"
    )
    parts.append(
        f"[awave]showwaves=s={layout.wave_w}x{layout.wave_h}:mode=cline:rate={fps}:"
        f"colors={brand.wave_color()}:scale=sqrt:draw=full,"
        f"format=rgba,colorchannelmixer=aa={WAVE_OPACITY:.2f}[wave]"
    )
    parts.append(
        f"[{base}][wave]overlay=(W-w)/2:{layout.wave_y}[mid]"
    )
    if ass_name:
        parts.append(f"[mid]ass={ass_name},format=yuv420p[v]")
    else:
        parts.append("[mid]format=yuv420p[v]")
    return ";".join(parts)


def render_audiogram_clip(
    media: MediaInfo,
    clip: TimelineClip,
    output_path: Path,
    brand: BrandProfile,
    ass_path: Path | None = None,
    cover_path: Path | None = None,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    duration = float(clip.duration)
    workdir = output_path.parent
    layout = layout_for(
        1080,
        1920,
        audiogram_caption_margin(brand, vertical=True),
        brand.caption_preset,
    )
    ass_name = stage_filter_file(ass_path, workdir, f"{output_path.stem}.ass") if ass_path else None

    args: list[str] = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{float(clip.start):.6f}",
        "-t",
        f"{duration:.6f}",
        "-i",
        str(media.path.resolve()),
    ]
    cover_input = None
    if cover_path is not None:
        args.extend(["-loop", "1", "-i", str(cover_path.resolve())])
        cover_input = 1

    graph = _build_graph(
        audio_label="0:a",
        duration=duration,
        layout=layout,
        brand=brand,
        cover_input=cover_input,
        ass_name=ass_name,
    )
    args.extend(
        [
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-map",
            "[aout]",
            "-t",
            f"{duration:.6f}",
            *_encode_args(output_path.name),
        ]
    )
    run_cmd(args, cwd=workdir)
    return output_path


def render_audiogram_hero(
    media: MediaInfo,
    segments: list[TimelineSegment],
    output_path: Path,
    brand: BrandProfile,
    ass_path: Path | None = None,
    cover_path: Path | None = None,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not segments:
        raise ValueError("Cannot render a hero audiogram with no keep segments")

    workdir = output_path.parent
    layout = layout_for(1920, 1080, _hero_caption_margin(brand), brand.caption_preset)
    ass_name = stage_filter_file(ass_path, workdir, f"{output_path.stem}.ass") if ass_path else None
    duration = float(sum(segment.duration for segment in segments))

    args: list[str] = ["ffmpeg", "-y", "-i", str(media.path.resolve())]
    cover_input = None
    if cover_path is not None:
        args.extend(["-loop", "1", "-i", str(cover_path.resolve())])
        cover_input = 1

    trim_parts: list[str] = []
    concat_labels: list[str] = []
    for index, segment in enumerate(segments):
        trim_parts.append(
            f"[0:a]atrim=start={float(segment.start):.6f}:end={float(segment.end):.6f},"
            f"asetpts=PTS-STARTPTS[a{index}]"
        )
        concat_labels.append(f"[a{index}]")
    concat = "".join(concat_labels) + f"concat=n={len(segments)}:v=0:a=1[acat]"
    graph = ";".join(trim_parts + [concat]) + ";" + _build_graph(
        audio_label="acat",
        duration=duration,
        layout=layout,
        brand=brand,
        cover_input=cover_input,
        ass_name=ass_name,
    )
    args.extend(
        [
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-map",
            "[aout]",
            "-t",
            f"{duration:.6f}",
            *_encode_args(output_path.name),
        ]
    )
    run_cmd(args, cwd=workdir)
    return output_path


def render_audiogram_vertical_clips(
    timeline: ResolvedTimeline,
    output_dir: Path,
    brand: BrandProfile,
    ass_paths: dict[int, Path],
    job_slug: str,
    cover_path: Path | None = None,
) -> list[Path]:
    rendered: list[Path] = []
    for index, clip in enumerate(timeline.vertical_clips, start=1):
        output = output_dir / f"{job_slug}_vertical_{index:02d}.mp4"
        render_audiogram_clip(
            timeline.media,
            clip,
            output,
            brand,
            ass_paths.get(index),
            cover_path,
        )
        rendered.append(output)
    return rendered
