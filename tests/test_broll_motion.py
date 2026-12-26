import json
from pathlib import Path

from src.broll_resolver import resolve_broll
from src.motion import cue_hash, render_motion_cues
from src.timeline import BRollCue, EditPlan


def _plan(**cue) -> EditPlan:
    payload = {
        "keep_segments": [{"start": 0.0, "end": 2.0, "reason": "Hook"}],
        "b_roll_cues": [
            {
                "start": 0.2,
                "end": 0.8,
                "description": "Hands at desk writing notes",
                "priority": "medium",
                **cue,
            }
        ],
        "vertical_clips": [],
    }
    return EditPlan.model_validate(payload)


def test_broll_resolver_fetches_local_file_and_purges_by_default(tmp_path: Path):
    source = tmp_path / "hands.mp4"
    source.write_bytes(b"clip-bytes")
    index = tmp_path / "index.json"
    index.write_text(
        json.dumps(
            [
                {
                    "id": "hands-desk",
                    "description": "Hands at desk writing notes",
                    "orientation": "portrait",
                    "license": "CC0",
                    "duration": 3.0,
                    "url": source.as_uri(),
                }
            ]
        ),
        encoding="utf-8",
    )
    processing = tmp_path / "job"
    processing.mkdir()
    manifest = resolve_broll(
        _plan(),
        processing_dir=processing,
        media_width=1080,
        media_height=1920,
        index_path=index,
    )
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["items"][0]["status"] == "fetched"
    assert payload["items"][0]["id"] == "hands-desk"
    assert not (processing / "broll_tmp").exists()

    kept = resolve_broll(
        _plan(),
        processing_dir=processing,
        media_width=1080,
        media_height=1920,
        index_path=index,
        keep_broll=True,
    )
    kept_payload = json.loads(kept.read_text(encoding="utf-8"))
    assert Path(kept_payload["items"][0]["temp_path"]).exists()


def test_broll_falls_back_to_markers_when_license_or_orientation_miss(tmp_path: Path):
    index = tmp_path / "index.json"
    index.write_text(
        json.dumps(
            [
                {
                    "id": "hands-desk",
                    "description": "Hands at desk writing notes",
                    "orientation": "landscape",
                    "license": "CC0",
                    "duration": 3.0,
                    "url": "https://example.invalid/hands.mp4",
                }
            ]
        ),
        encoding="utf-8",
    )
    processing = tmp_path / "job"
    processing.mkdir()
    manifest = resolve_broll(
        _plan(),
        processing_dir=processing,
        media_width=1080,
        media_height=1920,
        index_path=index,
        fetcher=lambda url, dest: (_ for _ in ()).throw(RuntimeError("should not fetch")),
    )
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    assert payload["items"][0]["status"] == "marker"


def test_motion_skips_missing_remotion_and_records_marker_default(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("src.motion.shutil.which", lambda name: None)
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 1.0}],
            "b_roll_cues": [
                {"start": 0.1, "end": 0.4, "description": "Marker only"},
                {
                    "start": 0.5,
                    "end": 0.8,
                    "description": "Stat card",
                    "renderer": "remotion_stat",
                },
            ],
        }
    )
    manifest = render_motion_cues(plan, tmp_path, "demo_job")
    items = json.loads(manifest.read_text(encoding="utf-8"))["items"]
    assert items[0]["renderer"] == "resolve_marker"
    assert items[0]["status"] == "marker"
    assert items[1]["status"] == "skipped"


def test_motion_reuses_content_hash_cache(tmp_path: Path, monkeypatch):
    cue = BRollCue(start=0.1, end=0.5, description="Cached card", renderer="ffmpeg_card")
    cache = tmp_path / "cache"
    cache.mkdir()
    cached = cache / f"{cue_hash(cue)}.mp4"
    cached.write_bytes(b"cached-card")
    monkeypatch.setattr("src.motion.CACHE_DIR", cache)
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 1.0}],
            "b_roll_cues": [cue.model_dump()],
        }
    )
    manifest = render_motion_cues(plan, tmp_path / "job", "demo_job")
    items = json.loads(manifest.read_text(encoding="utf-8"))["items"]
    assert items[0]["status"] == "cached"
    assert (tmp_path / "job" / "motion" / "demo_job_01_ffmpeg_card.mp4").read_bytes() == b"cached-card"
