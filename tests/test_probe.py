import shutil
from pathlib import Path

import pytest

from src.ffmpeg_cmd import run_cmd
from src.media_probe import probe_media

FFMPEG = shutil.which("ffmpeg")


def _make_wav(path: Path, duration: float = 3.0) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={duration}",
            str(path),
        ]
    )


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to probe audio")
def test_audio_only_probe_sets_has_video_false(tmp_path: Path):
    source = tmp_path / "episode.wav"
    _make_wav(source)
    media = probe_media(source)
    assert media.has_video is False
    assert media.has_audio is True
    assert media.video_codec is None
    assert media.audio_codec is not None
    assert media.frame_rate == 30
    assert media.width == 1920
    assert media.height == 1080
    assert media.duration_seconds == pytest.approx(3.0, abs=0.05)
