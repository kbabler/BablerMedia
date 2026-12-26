"""Shared FFmpeg / ffprobe process helpers."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


class FFmpegError(RuntimeError):
    """Raised when FFmpeg or ffprobe exits unsuccessfully."""


def require_ffmpeg() -> None:
    missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]
    if missing:
        raise FFmpegError(
            "Missing required tools on PATH: "
            + ", ".join(missing)
            + ". Install FFmpeg and confirm `ffmpeg -version` works."
        )


def run_cmd(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        stderr = (result.stderr or result.stdout or "").strip()
        raise FFmpegError(f"{args[0]} failed ({result.returncode}): {stderr[-4000:]}")
    return result


def ffprobe_json(path: Path) -> dict[str, Any]:
    require_ffmpeg()
    result = run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    return json.loads(result.stdout)


def escape_filter_path(path: Path) -> str:
    """Escape a filesystem path for an FFmpeg filter argument."""
    text = path.resolve().as_posix()
    return (
        text.replace("\\", "/")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("[", r"\[")
        .replace("]", r"\]")
    )


def stage_filter_file(source: Path, workdir: Path, staged_name: str) -> str:
    """Copy a sidecar into workdir and return a relative name safe for ass/lut filters."""
    workdir.mkdir(parents=True, exist_ok=True)
    destination = workdir / staged_name
    if source.resolve() != destination.resolve():
        destination.write_bytes(source.read_bytes())
    return staged_name
