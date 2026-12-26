"""Broadcast-style audio extraction and loudness normalization."""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.ffmpeg_cmd import run_cmd
from src.media_probe import MediaInfo

PRE_FILTER = "highpass=f=80,afftdn=nr=8:nf=-25,acompressor=threshold=-18dB:ratio=3:attack=20:release=250"


def _extract_loudnorm_json(stderr: str) -> dict[str, str]:
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, re.DOTALL)
    if not match:
        raise RuntimeError("loudnorm first pass did not return measurement JSON")
    return json.loads(match.group(0))


def prepare_broadcast_wav(media: MediaInfo, output_wav: Path, target_lufs: float) -> Path:
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    if not media.has_audio:
        raise ValueError(f"{media.path} has no audio stream to transcribe")

    first = run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(media.path),
            "-vn",
            "-af",
            f"{PRE_FILTER},loudnorm=I={target_lufs}:TP=-1.5:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ]
    )
    measured = _extract_loudnorm_json(first.stderr)
    second_filter = (
        f"{PRE_FILTER},"
        f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11:"
        f"measured_I={measured['input_i']}:"
        f"measured_TP={measured['input_tp']}:"
        f"measured_LRA={measured['input_lra']}:"
        f"measured_thresh={measured['input_thresh']}:"
        f"offset={measured['target_offset']}:"
        "linear=true:print_format=summary"
    )
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(media.path),
            "-vn",
            "-af",
            second_filter,
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ]
    )
    return output_wav
