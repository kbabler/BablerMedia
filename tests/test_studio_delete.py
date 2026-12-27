import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from src.config import Settings
from src.db import JobStore
from src.studio.app import create_app
from src.studio.auth import hash_password

PASSWORD = "studio-test-password"
SECRET = "studio-test-secret-value"
REPO_ROOT = Path(__file__).resolve().parent.parent
JOB = "demo_job"


def _settings(tmp_path: Path, **overrides) -> Settings:
    brands_dir = tmp_path / "brands"
    avatars_dir = tmp_path / "avatars"
    shutil.copytree(REPO_ROOT / "brands", brands_dir)
    shutil.copytree(REPO_ROOT / "assets" / "avatars", avatars_dir)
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
        "brands_dir": brands_dir,
        "avatars_dir": avatars_dir,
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


def _write_job(settings: Settings, *, status: str = "completed") -> None:
    source = settings.inbox_dir / "demo.mp4"
    source.write_bytes(b"inbox-bytes")
    (settings.inbox_dir / "demo.txt").write_text("notes", encoding="utf-8")
    ready = settings.ready_dir / JOB
    ready.mkdir(parents=True, exist_ok=True)
    (ready / f"{JOB}_HERO.mp4").write_bytes(b"hero")
    processing = settings.processing_dir / JOB
    processing.mkdir(parents=True, exist_ok=True)
    (processing / "edit_plan.json").write_text("{}", encoding="utf-8")
    publish = settings.publish_dir / JOB / "youtube"
    publish.mkdir(parents=True, exist_ok=True)
    (publish / "packet.json").write_text("{}", encoding="utf-8")
    store = JobStore(settings.db_path)
    store.upsert_processing("abc123hash", source, JOB, "personal")
    if status == "completed":
        store.mark_completed("abc123hash")
    elif status == "failed":
        store.mark_failed("abc123hash", "boom")


def test_delete_brand_quarantines_bank_and_counts_jobs(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_job(settings)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    response = client.delete("/api/brands/client_example", headers={"x-csrf-token": csrf})
    assert response.status_code == 200
    payload = response.json()
    assert payload["brand"] == "client_example"
    assert payload["purged"] is False
    assert payload["referencing_jobs"] == 0
    assert not (settings.brands_dir / "client_example.yaml").exists()
    assert not (settings.avatars_dir / "client_example").exists()
    trash = list((settings.avatars_dir / "_trash").glob("client_example_*"))
    assert trash and trash[0].is_dir()
    remaining = client.get("/api/brands").json()["brands"]
    assert "client_example" not in remaining
    assert "personal" in remaining


def test_delete_brand_purge_and_referencing_jobs(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_job(settings)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    created = client.post("/api/brands", json={"slug": "night_desk"}, headers={"x-csrf-token": csrf})
    assert created.status_code == 200
    purged = client.delete(
        "/api/brands/night_desk",
        params={"purge": True},
        headers={"x-csrf-token": csrf},
    )
    assert purged.status_code == 200
    assert purged.json()["purged"] is True
    assert not (settings.avatars_dir / "night_desk").exists()
    assert not (settings.avatars_dir / "_trash").exists() or not list(
        (settings.avatars_dir / "_trash").glob("night_desk_*")
    )
    personal = client.delete("/api/brands/personal", headers={"x-csrf-token": csrf})
    assert personal.status_code == 200
    assert personal.json()["referencing_jobs"] == 1


def test_delete_last_brand_is_blocked(tmp_path: Path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    first = client.delete("/api/brands/client_example", headers={"x-csrf-token": csrf})
    assert first.status_code == 200
    blocked = client.delete("/api/brands/personal", headers={"x-csrf-token": csrf})
    assert blocked.status_code == 409
    assert (settings.brands_dir / "personal.yaml").is_file()
    assert (settings.avatars_dir / "personal").is_dir()


def test_delete_job_removes_db_and_artifacts(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_job(settings)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    response = client.delete(f"/api/jobs/{JOB}", headers={"x-csrf-token": csrf})
    assert response.status_code == 200
    assert JobStore(settings.db_path).get_by_slug(JOB) is None
    assert not (settings.ready_dir / JOB).exists()
    assert not (settings.processing_dir / JOB).exists()
    assert not (settings.publish_dir / JOB).exists()
    assert not (settings.inbox_dir / "demo.mp4").exists()
    assert not (settings.inbox_dir / "demo.txt").exists()
    listing = client.get("/api/jobs").json()["jobs"]
    assert JOB not in [job["job_slug"] for job in listing]


def test_delete_active_job_is_blocked(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_job(settings, status="processing")
    client = TestClient(create_app(settings))
    csrf = _login(client)
    blocked = client.delete(f"/api/jobs/{JOB}", headers={"x-csrf-token": csrf})
    assert blocked.status_code == 409
    assert (settings.ready_dir / JOB).is_dir()
    assert JobStore(settings.db_path).get_by_slug(JOB) is not None


def test_delete_rejects_path_traversal_and_invalid_ids(tmp_path: Path):
    settings = _settings(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("keep", encoding="utf-8")
    client = TestClient(create_app(settings))
    csrf = _login(client)
    headers = {"x-csrf-token": csrf}
    brand_dot = client.delete("/api/brands/../personal", headers=headers)
    assert brand_dot.status_code in {400, 404, 405, 422}
    brand_bad = client.delete("/api/brands/Personal", headers=headers)
    assert brand_bad.status_code == 400
    job_bad = client.delete("/api/jobs/../demo_job", headers=headers)
    assert job_bad.status_code in {400, 404, 405, 422}
    job_slash = client.delete("/api/jobs/demo_job/../../secret.txt", headers=headers)
    assert job_slash.status_code in {400, 404, 405, 422}
    encoded = client.delete("/api/jobs/demo_job%2F..%2Fsecret.txt", headers=headers)
    assert encoded.status_code in {400, 404, 422}
    assert secret.read_text(encoding="utf-8") == "keep"
    assert (settings.brands_dir / "personal.yaml").is_file()


def test_delete_routes_require_auth_and_csrf(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_job(settings)
    client = TestClient(create_app(settings))
    assert client.delete("/api/brands/client_example").status_code == 401
    assert client.delete(f"/api/jobs/{JOB}").status_code == 401
    csrf = _login(client)
    missing_brand = client.delete("/api/brands/client_example")
    assert missing_brand.status_code == 403
    missing_job = client.delete(f"/api/jobs/{JOB}")
    assert missing_job.status_code == 403
    ok_brand = client.delete("/api/brands/client_example", headers={"x-csrf-token": csrf})
    assert ok_brand.status_code == 200
    ok_job = client.delete(f"/api/jobs/{JOB}", headers={"x-csrf-token": csrf})
    assert ok_job.status_code == 200
