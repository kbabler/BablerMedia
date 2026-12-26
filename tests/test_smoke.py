import json
import shutil
from pathlib import Path

import pytest

from src.audio_prep import prepare_broadcast_wav
from src.caption_gen import write_clip_captions
from src.config import REPO_ROOT, get_settings, load_brand
from src.ffmpeg_cmd import run_cmd
from src.media_probe import probe_media
from src.pipeline import process_video
from src.timeline import EditPlan, resolve_edit_plan
from src.transcribe import Transcript
from src.video_renderer import render_vertical_clip

FFMPEG = shutil.which("ffmpeg")
FIXTURES = Path(__file__).parent / "fixtures"


def _make_synthetic_mp4(path: Path) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=1280x720:rate=30:duration=3",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=3",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ]
    )


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required for the smoke render")
def test_fixture_smoke_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "synthetic.mp4"
    _make_synthetic_mp4(source)

    media = probe_media(source)
    assert media.width == 1280
    assert media.height == 720
    assert media.has_audio

    wav = tmp_path / "broadcast.wav"
    prepare_broadcast_wav(media, wav, target_lufs=-16)
    assert wav.exists() and wav.stat().st_size > 0

    brand = load_brand("personal")
    transcript = Transcript.from_dict(json.loads((FIXTURES / "transcript.json").read_text(encoding="utf-8")))
    plan = EditPlan.model_validate_json((FIXTURES / "edit_plan.json").read_text(encoding="utf-8"))
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.08)

    ass_path = tmp_path / "clip.ass"
    clip = timeline.vertical_clips[0]
    write_clip_captions(transcript, float(clip.start), float(clip.end), ass_path, brand.caption)
    ass_text = ass_path.read_text(encoding="utf-8")
    assert "Dialogue:" in ass_text
    assert "Start" in ass_text

    vertical = tmp_path / "vertical.mp4"
    render_vertical_clip(media, clip, vertical, brand, ass_path)
    rendered = probe_media(vertical)
    assert rendered.width == 1080
    assert rendered.height == 1920

    settings = get_settings()
    monkeypatch.setattr(settings, "processing_dir", tmp_path / "processing")
    monkeypatch.setattr(settings, "ready_dir", tmp_path / "ready")
    monkeypatch.setattr(settings, "db_path", tmp_path / "jobs.sqlite")
    ready = process_video(
        source,
        brand,
        settings,
        render_master_flag=True,
        edit_plan_path=FIXTURES / "edit_plan.json",
        transcript_path=FIXTURES / "transcript.json",
    )
    assert (ready / "social_copy.md").exists()
    assert list(ready.glob("*.fcpxml"))
    assert list(ready.glob("*_markers.edl"))
    assert list(ready.glob("*_MASTER.mp4"))
    assert list(ready.glob("*_vertical_*.mp4"))
    assert REPO_ROOT.exists()
