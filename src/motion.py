"""Optional motion-graphics adapters for b_roll_cues."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from src.config import REPO_ROOT
from src.ffmpeg_cmd import run_cmd
from src.timeline import BRollCue, EditPlan

CACHE_DIR = REPO_ROOT / ".cache" / "motion"


def cue_hash(cue: BRollCue) -> str:
    payload = json.dumps(cue.model_dump(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("%", r"\%")
    )


def render_ffmpeg_card(cue: BRollCue, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    duration = max(0.4, cue.end - cue.start)
    label = _escape_drawtext(cue.description[:80] or "B-roll")
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x101418:s=1280x720:d={duration:.3f}:r=30",
            "-vf",
            f"drawtext=text='{label}':fontcolor=white:fontsize=42:x=(w-text_w)/2:y=(h-text_h)/2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(output_path),
        ]
    )
    return output_path


def _tool_available(renderer: str) -> bool:
    if renderer == "remotion_stat":
        return shutil.which("npx") is not None
    if renderer == "manim_chart":
        return shutil.which("manim") is not None
    return True


def _render_cached(cue: BRollCue, renderer: str, output_path: Path) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = CACHE_DIR / f"{cue_hash(cue)}.mp4"
    if cached.exists():
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(cached.read_bytes())
        return "cached"
    if renderer == "ffmpeg_card":
        render_ffmpeg_card(cue, cached)
    else:
        # Remotion/Manim stay gated. Presence of the tool is not enough to invent a project render.
        return "skipped"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(cached.read_bytes())
    return "rendered"


def render_motion_cues(plan: EditPlan, processing_dir: Path, job_slug: str) -> Path:
    motion_dir = processing_dir / "motion"
    items: list[dict[str, str | float]] = []
    for index, cue in enumerate(plan.b_roll_cues, start=1):
        renderer = cue.renderer
        record: dict[str, str | float] = {
            "index": index,
            "description": cue.description,
            "renderer": renderer,
            "start": cue.start,
            "end": cue.end,
            "status": "marker",
        }
        if renderer == "resolve_marker":
            items.append(record)
            continue
        if renderer in {"remotion_stat", "manim_chart"} and not _tool_available(renderer):
            record["status"] = "skipped"
            record["reason"] = f"{renderer} tool is not installed"
            items.append(record)
            continue
        output = motion_dir / f"{job_slug}_{index:02d}_{renderer}.mp4"
        try:
            record["status"] = _render_cached(cue, renderer, output)
            if record["status"] != "skipped":
                record["path"] = str(output)
            elif renderer in {"remotion_stat", "manim_chart"}:
                record["reason"] = f"{renderer} adapter is gated until a local project is configured"
        except Exception as exc:  # noqa: BLE001 - keep the daily timeline moving
            record["status"] = "skipped"
            record["reason"] = str(exc)
        items.append(record)
    manifest = processing_dir / "motion_manifest.json"
    manifest.write_text(json.dumps({"items": items}, indent=2) + "\n", encoding="utf-8")
    return manifest
