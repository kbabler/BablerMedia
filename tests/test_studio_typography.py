import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from src.config import Settings, load_brand
from src.db import JobStore
from src.studio.app import create_app
from src.studio.auth import hash_password
from src.typography import merge_typography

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


def _write_job(settings: Settings) -> Path:
    folder = settings.ready_dir / JOB
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "social_copy.md").write_text("copy", encoding="utf-8")
    store = JobStore(settings.db_path)
    store.upsert_processing("abc123hash", Path("inbox/demo.mp4"), JOB, "personal")
    store.mark_completed("abc123hash")
    return folder


def test_style_titles_persist_without_renaming_keys(tmp_path: Path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    updated = client.put(
        "/api/brands/personal",
        json={
            "style_titles": {
                "ink_editorial": {"label": "Porch Ink"},
                "graphic_novel": {"label": "Night Comic"},
            }
        },
        headers={"x-csrf-token": csrf},
    )
    assert updated.status_code == 200
    payload = updated.json()["defaults"]["style_titles"]
    assert payload["ink_editorial"]["label"] == "Porch Ink"
    assert payload["graphic_novel"]["label"] == "Night Comic"
    assert payload["flat_vector"]["label"] == "flat_vector"
    text = (settings.brands_dir / "personal.yaml").read_text(encoding="utf-8")
    assert "ink_editorial:" in text
    assert "Porch Ink" in text
    listed = client.get("/api/brands").json()
    personal = next(item for item in listed["items"] if item["slug"] == "personal")
    assert personal["defaults"]["style_titles"]["ink_editorial"]["label"] == "Porch Ink"
    assert (settings.avatars_dir / "personal" / "ink_editorial").is_dir()


def test_sparse_job_typography_override_merge_and_reset(tmp_path: Path):
    settings = _settings(tmp_path)
    folder = _write_job(settings)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    headers = {"x-csrf-token": csrf}
    saved = client.put(
        f"/api/jobs/{JOB}/typography",
        json={"typography_override": {"subtitles": {"color": "#112233", "scale": 1.2}}},
        headers=headers,
    )
    assert saved.status_code == 200
    detail = saved.json()
    assert detail["typography_override"] == {"subtitles": {"color": "#112233", "scale": 1.2}}
    assert detail["typography"]["subtitles"]["color"] == "#112233"
    assert detail["typography"]["subtitles"]["scale"] == 1.2
    assert detail["typography"]["subtitles"]["font"] == detail["brand_typography"]["subtitles"]["font"]
    assert detail["typography"]["cards"]["title_font"] == detail["brand_typography"]["cards"]["title_font"]
    assert (folder / "typography_override.json").is_file()
    merged = merge_typography(detail["brand_typography"], detail["typography_override"])
    assert merged["subtitles"]["color"] == "#112233"
    reset = client.put(
        f"/api/jobs/{JOB}/typography",
        json={"reset": True},
        headers=headers,
    )
    assert reset.status_code == 200
    assert reset.json()["typography_override"] == {}
    assert reset.json()["typography"]["subtitles"]["color"] == reset.json()["brand_typography"]["subtitles"]["color"]
    assert not (folder / "typography_override.json").exists()


def test_save_to_brand_writes_effective_typography_and_clears_override(tmp_path: Path):
    settings = _settings(tmp_path)
    folder = _write_job(settings)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    saved = client.put(
        f"/api/jobs/{JOB}/typography",
        json={
            "typography_override": {"subtitles": {"color": "#112233"}, "cards": {"accent_color": "#AABBCC"}},
            "save_to_brand": True,
        },
        headers={"x-csrf-token": csrf},
    )
    assert saved.status_code == 200
    detail = saved.json()
    assert detail["typography_override"] == {}
    assert detail["brand_typography"]["subtitles"]["color"] == "#112233"
    assert detail["brand_typography"]["cards"]["accent_color"] == "#AABBCC"
    assert detail["typography"]["subtitles"]["color"] == "#112233"
    brand = load_brand("personal", settings.brands_dir)
    assert brand.typography.subtitles.color == "#112233"
    assert brand.typography.cards.accent_color == "#AABBCC"
    assert not (folder / "typography_override.json").exists()


def test_invalid_font_and_color_are_rejected(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_job(settings)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    headers = {"x-csrf-token": csrf}
    bad_brand_font = client.put(
        "/api/brands/personal",
        json={"typography": {"subtitles": {"font": "Comic Sans"}}},
        headers=headers,
    )
    assert bad_brand_font.status_code == 400
    bad_brand_color = client.put(
        "/api/brands/personal",
        json={"typography": {"cards": {"accent_color": "gold"}}},
        headers=headers,
    )
    assert bad_brand_color.status_code == 400
    bad_job_font = client.put(
        f"/api/jobs/{JOB}/typography",
        json={"typography_override": {"cards": {"title_font": "Wingdings"}}},
        headers=headers,
    )
    assert bad_job_font.status_code == 400
    bad_job_color = client.put(
        f"/api/jobs/{JOB}/typography",
        json={"typography_override": {"subtitles": {"outline_color": "not-a-color"}}},
        headers=headers,
    )
    assert bad_job_color.status_code == 400
    brand = load_brand("personal", settings.brands_dir)
    assert brand.typography.subtitles.font == "Arial"


def test_style_titles_and_typography_reject_invalid_slugs(tmp_path: Path):
    settings = _settings(tmp_path)
    _write_job(settings)
    secret = tmp_path / "secret.txt"
    secret.write_text("keep", encoding="utf-8")
    client = TestClient(create_app(settings))
    csrf = _login(client)
    headers = {"x-csrf-token": csrf}
    bad_brand = client.put(
        "/api/brands/Personal",
        json={"style_titles": {"ink_editorial": {"label": "Nope"}}},
        headers=headers,
    )
    assert bad_brand.status_code == 400
    traversal_brand = client.put(
        "/api/brands/../personal",
        json={"style_titles": {"ink_editorial": {"label": "Nope"}}},
        headers=headers,
    )
    assert traversal_brand.status_code in {400, 404, 405, 422}
    bad_job = client.put(
        "/api/jobs/../demo_job/typography",
        json={"typography_override": {"subtitles": {"color": "#112233"}}},
        headers=headers,
    )
    assert bad_job.status_code in {400, 404, 405, 422}
    encoded_job = client.put(
        "/api/jobs/demo_job%2F..%2Fsecret.txt/typography",
        json={"reset": True},
        headers=headers,
    )
    assert encoded_job.status_code in {400, 404, 422}
    invalid_job = client.put(
        "/api/jobs/Demo Job/typography",
        json={"reset": True},
        headers=headers,
    )
    assert invalid_job.status_code == 400
    assert secret.read_text(encoding="utf-8") == "keep"
    assert (settings.brands_dir / "personal.yaml").is_file()
    brand = load_brand("personal", settings.brands_dir)
    assert brand.style_titles["ink_editorial"].label == "Ink Editorial"
