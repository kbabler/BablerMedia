import json
import shutil
from pathlib import Path

import pytest

from src.config import load_brand
from src.ffmpeg_cmd import run_cmd
from src.media_probe import probe_media
from src.show_compiler import compile_show, concat_segments, normalize_segment
from src.show_manifest import load_show_manifest
from src.show_sidecars import append_show_fcpxml, append_show_markers_edl
from src.timeline import EditPlan, resolve_edit_plan
from src.fcpxml_exporter import export_fcpxml, validate_fcpxml_export
from src.marker_edl import export_marker_edl
from src.media_probe import MediaInfo
from fractions import Fraction

FFMPEG = shutil.which("ffmpeg")
FIXTURES = Path(__file__).parent / "fixtures"


def _write_wav(path: Path, duration: float = 1.2) -> None:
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


def test_concat_list_writes_normalized_file_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    first = tmp_path / "norm_00.mp4"
    second = tmp_path / "norm_01.mp4"
    first.write_bytes(b"a")
    second.write_bytes(b"b")
    captured: dict[str, list[str]] = {}

    def fake_run(args, cwd=None):
        captured["args"] = args
        Path(args[-1]).write_bytes(b"show")
        return None

    monkeypatch.setattr("src.show_compiler.run_cmd", fake_run)
    output = tmp_path / "demo_SHOW.mp4"
    concat_segments([first, second], output, tmp_path / "concat.txt")
    listing = (tmp_path / "concat.txt").read_text(encoding="utf-8")
    assert "norm_00.mp4" in listing
    assert "norm_01.mp4" in listing
    assert captured["args"][:6] == ["ffmpeg", "-y", "-f", "concat", "-safe", "0"]
    assert output.read_bytes() == b"show"


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required for show compilation")
def test_compile_show_writes_audio_normalized_show(tmp_path: Path):
    processing = tmp_path / "job"
    processing.mkdir()
    wav = processing / "broadcast.wav"
    _write_wav(wav, 1.2)
    source = tmp_path / "episode.wav"
    source.write_bytes(wav.read_bytes())
    manifest = load_show_manifest(FIXTURES / "show_manifest.json")
    brand = load_brand("personal")
    show_path = compile_show(
        manifest,
        processing_dir=processing,
        job_slug="demo_show",
        brand=brand,
        source=source,
        cache_dir=tmp_path / "cache",
    )
    assert show_path.exists()
    info = probe_media(show_path)
    assert info.width == 1920
    assert info.height == 1080
    assert info.has_audio is True
    assert info.audio_channels == 2
    assert (processing / "segments" / "seg_00.mp4").exists()
    assert (processing / "show_manifest.json").exists()
    render = json.loads((processing / "show_render.json").read_text(encoding="utf-8"))
    assert len(render["segments"]) == 5
    first = probe_media(processing / "segments" / "norm_00.mp4")
    talking = probe_media(processing / "segments" / "norm_01.mp4")
    assert first.has_audio and talking.has_audio
    assert first.audio_sample_rate == 48000
    assert talking.audio_channels == 2


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required for normalize")
def test_normalize_adds_silent_stereo_when_segment_has_no_audio(tmp_path: Path):
    silent_video = tmp_path / "card.mp4"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=1280x720:d=0.5:r=30",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(silent_video),
        ]
    )
    output = tmp_path / "norm.mp4"
    normalize_segment(silent_video, output, fps=30, duration=0.5)
    info = probe_media(output)
    assert info.has_audio is True
    assert info.audio_channels == 2
    assert info.width == 1920
    assert info.height == 1080


def test_show_markers_append_without_breaking_keep_spine(tmp_path: Path):
    source = tmp_path / "episode.wav"
    source.write_bytes(b"fake")
    media = MediaInfo(
        path=source,
        duration=Fraction(3, 1),
        width=1920,
        height=1080,
        frame_rate=Fraction(30, 1),
        video_codec=None,
        audio_codec="aac",
        audio_sample_rate=48000,
        audio_channels=2,
        has_video=False,
        has_audio=True,
    )
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 2.0, "reason": "Hook"}],
            "b_roll_cues": [
                {"start": 0.4, "end": 0.8, "description": "Insert", "priority": "high"}
            ],
            "vertical_clips": [],
        }
    )
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.0)
    fcpxml = tmp_path / "demo.fcpxml"
    edl = tmp_path / "demo_markers.edl"
    export_fcpxml(timeline, fcpxml, "demo", plan=plan)
    export_marker_edl(timeline, edl, "demo")
    manifest = load_show_manifest(FIXTURES / "show_manifest.json")
    show = tmp_path / "demo_SHOW.mp4"
    show.write_bytes(b"show")
    append_show_markers_edl(timeline, edl, manifest)
    append_show_fcpxml(fcpxml, show, manifest)
    xml = fcpxml.read_text(encoding="utf-8")
    validate_fcpxml_export(xml, timeline, plan=plan)
    assert 'name="demo_show SHOW"' in xml
    assert "rShowMedia" in xml
    markers = edl.read_text(encoding="utf-8")
    assert "[show] title_card open" in markers
    assert "[show] talking_head host" in markers
    assert markers.count("|C:ResolveColorGreen") == 5
