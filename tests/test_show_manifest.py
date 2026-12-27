from pathlib import Path

import pytest
from pydantic import ValidationError

from src.show_manifest import (
    ShowManifest,
    active_show_manifest,
    find_show_manifest,
    load_show_manifest,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_show_manifest_validates_fixture():
    manifest = load_show_manifest(FIXTURES / "show_manifest.json")
    assert manifest.job_slug == "demo_show"
    assert manifest.aspect == "16:9"
    assert [segment.kind for segment in manifest.enabled_segments()] == [
        "title_card",
        "talking_head",
        "data_slide",
        "ad_read",
        "credits",
    ]
    talking = manifest.segments[1]
    assert talking.duration_sec == pytest.approx(0.8)
    assert talking.resolved_avatar_key() == "ink_editorial"
    assert talking.speaker_id == "SPEAKER_00"


def test_show_manifest_rejects_inverted_segment():
    with pytest.raises(ValidationError):
        ShowManifest.model_validate(
            {
                "job_slug": "bad",
                "segments": [
                    {"id": "host", "kind": "talking_head", "start_sec": 4.0, "end_sec": 1.0}
                ],
            }
        )


def test_absent_or_disabled_manifest_keeps_hero_path(tmp_path: Path):
    source = tmp_path / "episode.wav"
    source.write_bytes(b"fake")
    processing = tmp_path / "job"
    processing.mkdir()
    assert find_show_manifest(source, processing) is None
    assert active_show_manifest(source, processing, "episode_abcd") is None

    disabled = processing / "show_manifest.json"
    disabled.write_text(
        """
        {
          "job_slug": "episode_abcd",
          "segments": [
            {"id": "open", "kind": "title_card", "duration_sec": 1.0, "enabled": false}
          ]
        }
        """,
        encoding="utf-8",
    )
    assert active_show_manifest(source, processing, "episode_abcd") is None


def test_sidecar_show_json_is_discovered(tmp_path: Path):
    source = tmp_path / "episode.wav"
    source.write_bytes(b"fake")
    sidecar = tmp_path / "episode.show.json"
    sidecar.write_text((FIXTURES / "show_manifest.json").read_text(encoding="utf-8"), encoding="utf-8")
    processing = tmp_path / "job"
    processing.mkdir()
    found = find_show_manifest(source, processing)
    assert found == sidecar
    manifest = active_show_manifest(source, processing, "episode_abcd")
    assert manifest is not None
    assert manifest.is_active()
