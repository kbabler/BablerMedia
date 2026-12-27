import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.config import Settings
from src.db import JobStore
from src.ffmpeg_cmd import run_cmd
from src.studio.app import create_app
from src.studio.auth import hash_password
from src.timeline import EditPlan

PASSWORD = "studio-test-password"
SECRET = "studio-test-secret-value"
FFMPEG = shutil.which("ffmpeg")
REPO_ROOT = Path(__file__).resolve().parent.parent
JOB = "demo_job"


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "studio_secret": SECRET,
        "studio_password_hash": hash_password(PASSWORD),
        "studio_host": "127.0.0.1",
        "studio_auth_required": True,
        "dry_run_only": True,
        "inbox_dir": tmp_path / "01_inbox",
        "processing_dir": tmp_path / "02_processing",
        "ready_dir": tmp_path / "03_ready",
        "publish_dir": tmp_path / "04_publish",
        "brands_dir": REPO_ROOT / "brands",
        "db_path": tmp_path / "jobs.sqlite",
    }
    values.update(overrides)
    for key in ("inbox_dir", "processing_dir", "ready_dir", "publish_dir"):
        Path(values[key]).mkdir(parents=True, exist_ok=True)
    return Settings(**values)


def _login(client: TestClient) -> str:
    response = client.post("/login", json={"password": PASSWORD})
    assert response.status_code == 200
    return response.json()["csrf"]


def _write_ready_job(ready_dir: Path, db_path: Path, *, real_media: bool = False) -> Path:
    folder = ready_dir / JOB
    folder.mkdir(parents=True, exist_ok=True)
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 2.0, "reason": "Hook"}],
            "vertical_clips": [
                {"start": 0.0, "end": 2.0, "title": "Hook clip", "hook": "Watch this first."}
            ],
            "social_pack": {
                "titles": ["Front Porch Hook"],
                "captions": ["A short caption for the independent movement."],
                "hashtags": ["IndependentMovement"],
                "description": "Executive summary for the publish packet.",
            },
        }
    )
    (folder / "edit_plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    (folder / "social_copy.md").write_text("# Social copy\n\nOriginal notes.\n", encoding="utf-8")
    (folder / f"{JOB}.fcpxml").write_text("<fcpxml />", encoding="utf-8")
    (folder / f"{JOB}_markers.edl").write_text("TITLE: markers\n", encoding="utf-8")
    hero = folder / f"{JOB}_HERO.mp4"
    vertical = folder / f"{JOB}_vertical_01.mp4"
    if real_media:
        _make_video(hero, 1920, 1080)
        _make_video(vertical, 1080, 1920)
    else:
        hero.write_bytes(b"0123456789abcdef")
        vertical.write_bytes(b"vertical-bytes")
    store = JobStore(db_path)
    store.upsert_processing("abc123hash", Path("inbox/demo.mp4"), JOB, "personal")
    store.mark_completed("abc123hash")
    return folder


def _make_video(path: Path, width: int, height: int, duration: float = 1.0) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={width}x{height}:d={duration}:r=30",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={duration}",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ]
    )


def _loopback_csrf(client: TestClient) -> str:
    listing = client.get("/api/jobs")
    assert listing.status_code == 200
    session = client.get("/api/session")
    assert session.status_code == 200
    return session.json()["csrf"]


def test_loopback_jobs_without_login(tmp_path: Path):
    settings = _settings(
        tmp_path,
        studio_auth_required=False,
        studio_secret=None,
        studio_password_hash=None,
    )
    _write_ready_job(settings.ready_dir, settings.db_path)
    client = TestClient(create_app(settings))
    listing = client.get("/api/jobs")
    assert listing.status_code == 200
    assert JOB in [job["job_slug"] for job in listing.json()["jobs"]]
    csrf = _loopback_csrf(client)
    denied = client.put(f"/api/jobs/{JOB}/social-copy", json={"text": "Nope"})
    assert denied.status_code == 403
    saved = client.put(
        f"/api/jobs/{JOB}/social-copy",
        json={"text": "Loopback copy"},
        headers={"x-csrf-token": csrf},
    )
    assert saved.status_code == 200


def test_jobs_list_and_detail(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_ready_job(settings.ready_dir, settings.db_path)
    client = TestClient(create_app(settings))
    _login(client)
    listing = client.get("/api/jobs")
    assert listing.status_code == 200
    slugs = [job["job_slug"] for job in listing.json()["jobs"]]
    assert JOB in slugs
    detail = client.get(f"/api/jobs/{JOB}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["artifacts"]["hero"] == f"{JOB}_HERO.mp4"
    assert payload["artifacts"]["show"] is None
    assert payload["artifacts"]["fcpxml"].endswith(f"{JOB}.fcpxml")
    assert "Original notes" in payload["social_copy_text"]
    listed = next(job for job in listing.json()["jobs"] if job["job_slug"] == JOB)
    assert listed["display_name"] == "demo"
    assert listed["brand"] == "personal"
    assert listed["media_kind"] == "video"
    assert listed["origin_date"]


def test_job_detail_exposes_show_when_present(tmp_path: Path):
    settings = _settings(tmp_path)
    folder = _write_ready_job(settings.ready_dir, settings.db_path)
    (folder / f"{JOB}_SHOW.mp4").write_bytes(b"show-bytes")
    client = TestClient(create_app(settings))
    _login(client)
    payload = client.get(f"/api/jobs/{JOB}").json()
    assert payload["artifacts"]["show"] == f"{JOB}_SHOW.mp4"
    assert payload["artifacts"]["hero"] == f"{JOB}_HERO.mp4"
    index = client.get("/")
    assert index.status_code == 200
    assert 'id="show-player"' in index.text


def test_job_display_name_can_be_edited(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_ready_job(settings.ready_dir, settings.db_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    renamed = client.put(
        f"/api/jobs/{JOB}/name",
        json={"display_name": "Front Porch Ep 1"},
        headers={"x-csrf-token": csrf},
    )
    assert renamed.status_code == 200
    assert renamed.json()["display_name"] == "Front Porch Ep 1"
    detail = client.get(f"/api/jobs/{JOB}").json()
    assert detail["display_name"] == "Front Porch Ep 1"
    assert detail["job_slug"] == JOB
    empty = client.put(
        f"/api/jobs/{JOB}/name",
        json={"display_name": "   "},
        headers={"x-csrf-token": csrf},
    )
    assert empty.status_code == 400


def test_social_copy_update(tmp_path: Path):
    settings = _settings(tmp_path)
    folder = _write_ready_job(settings.ready_dir, settings.db_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    response = client.put(
        f"/api/jobs/{JOB}/social-copy",
        json={"text": "Updated copy"},
        headers={"x-csrf-token": csrf},
    )
    assert response.status_code == 200
    assert (folder / "social_copy.md").read_text(encoding="utf-8") == "Updated copy"


def test_media_range_and_path_traversal(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_ready_job(settings.ready_dir, settings.db_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("nope", encoding="utf-8")
    client = TestClient(create_app(settings))
    _login(client)
    full = client.get(f"/api/media/{JOB}/{JOB}_HERO.mp4")
    assert full.status_code == 200
    assert full.headers["accept-ranges"] == "bytes"
    assert full.content == b"0123456789abcdef"
    partial = client.get(
        f"/api/media/{JOB}/{JOB}_HERO.mp4",
        headers={"Range": "bytes=0-3"},
    )
    assert partial.status_code == 206
    assert partial.content == b"0123"
    assert partial.headers["content-range"] == "bytes 0-3/16"
    traversal = client.get(f"/api/media/{JOB}/../../secret.txt")
    assert traversal.status_code in {400, 404}
    nested = client.get(f"/api/media/{JOB}/../secret.txt")
    assert nested.status_code in {400, 404}


def test_ingest_starts_pipeline_in_background(tmp_path: Path, monkeypatch):
    settings = _settings(tmp_path)
    seen = {}

    def fake_process(source, brand, cfg, *, render_master_flag=False, **kwargs):
        seen["source"] = Path(source).name
        seen["brand"] = brand.name
        seen["render_master_flag"] = render_master_flag
        seen["notes"] = Path(source).with_suffix(".txt").read_text(encoding="utf-8")
        return cfg.ready_dir / "fake"

    monkeypatch.setattr("src.studio.app.process_video", fake_process)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    response = client.post(
        "/api/jobs/ingest",
        data={"brand": "personal", "notes": "Keep the porch story.", "render_master": "true"},
        files={"media": ("clip.mp4", b"fake-bytes", "video/mp4")},
        headers={"x-csrf-token": csrf},
    )
    assert response.status_code == 200
    deadline = time.time() + 2
    while time.time() < deadline and "notes" not in seen:
        time.sleep(0.05)
    assert seen["source"] == "clip.mp4"
    assert seen["brand"] == "personal"
    assert seen["render_master_flag"] is True
    assert seen["notes"] == "Keep the porch story."
    assert (settings.inbox_dir / "clip.mp4").exists()
    assert (settings.inbox_dir / "clip.txt").read_text(encoding="utf-8") == "Keep the porch story."


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to probe publish media")
def test_publish_queue_approve_dry_run_and_live_block(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_ready_job(settings.ready_dir, settings.db_path, real_media=True)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    headers = {"x-csrf-token": csrf}
    queued = client.post(
        "/api/publish/queue",
        json={"job_slug": JOB, "platforms": ["youtube", "substack"]},
        headers=headers,
    )
    assert queued.status_code == 200
    assert {item["status"] for item in queued.json()["items"]} == {"pending_approval"}
    blocked = client.post(
        "/api/publish/run",
        json={"job_slug": JOB, "dry_run": True},
        headers=headers,
    )
    assert blocked.status_code == 400
    approved = client.post(
        "/api/publish/approve",
        json={"job_slug": JOB, "platforms": ["youtube", "substack"]},
        headers=headers,
    )
    assert approved.status_code == 200
    ran = client.post(
        "/api/publish/run",
        json={"job_slug": JOB, "dry_run": True, "live": False},
        headers=headers,
    )
    assert ran.status_code == 200
    assert {item["status"] for item in ran.json()["items"]} == {"dry_run"}
    live = client.post(
        "/api/publish/run",
        json={"job_slug": JOB, "dry_run": False, "live": True},
        headers=headers,
    )
    assert live.status_code == 403
    listing = client.get("/api/publish/queue", params={"job_slug": JOB})
    assert listing.status_code == 200
    detail = client.get(f"/api/jobs/{JOB}").json()
    assert detail["packets"]["substack"]["draft"]
    draft = client.get(f"/api/media/{JOB}/substack/draft.md")
    assert draft.status_code == 200
    assert draft.text
    assert "# Social copy:" not in draft.text
    assert draft.text.startswith("# Front Porch Hook")
