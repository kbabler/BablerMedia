import shutil
import struct
import zlib
from pathlib import Path

from fastapi.testclient import TestClient

from src.config import Settings
from src.studio.app import create_app
from src.studio.auth import hash_password

PASSWORD = "studio-test-password"
SECRET = "studio-test-secret-value"
REPO_ROOT = Path(__file__).resolve().parent.parent


def _png(width: int = 64, height: int = 64) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + (b"\x10\x20\x30" * width) for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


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


def test_list_brands_includes_defaults_and_readiness(tmp_path: Path):
    client = TestClient(create_app(_settings(tmp_path)))
    _login(client)
    payload = client.get("/api/brands").json()
    assert "personal" in payload["brands"]
    personal = next(item for item in payload["items"] if item["slug"] == "personal")
    assert personal["defaults"]["avatar_style"] == "ink_editorial"
    assert personal["readiness"]["ink_editorial"]["total"] == 4
    assert personal["readiness"]["ink_editorial"]["ready"] >= 1


def test_create_brand_scaffolds_yaml_and_bank(tmp_path: Path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    created = client.post(
        "/api/brands",
        json={"slug": "night_desk"},
        headers={"x-csrf-token": csrf},
    )
    assert created.status_code == 200
    assert (settings.brands_dir / "night_desk.yaml").is_file()
    assert (settings.avatars_dir / "night_desk" / "bank.json").is_file()
    assert (settings.avatars_dir / "night_desk" / "ink_editorial").is_dir()
    rejected = client.post(
        "/api/brands",
        json={"slug": "../escape"},
        headers={"x-csrf-token": csrf},
    )
    assert rejected.status_code == 400


def test_update_brand_defaults_persists_yaml(tmp_path: Path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    updated = client.put(
        "/api/brands/personal",
        json={
            "visualizer_mode": "radial",
            "visualizer_opacity": 0.4,
            "visualizer_vignette": 0.2,
            "visualizer_grain": 0.1,
            "cover_style": "cover_fill",
            "avatar_style": "clay_studio",
            "show_defaults": {"title_card": True, "data_slide": False, "ad_read": True, "credits": False},
        },
        headers={"x-csrf-token": csrf},
    )
    assert updated.status_code == 200
    text = (settings.brands_dir / "personal.yaml").read_text(encoding="utf-8")
    assert "visualizer_mode: radial" in text
    assert "avatar_style: clay_studio" in text
    assert "data_slide: false" in text
    payload = updated.json()
    assert payload["defaults"]["cover_style"] == "cover_fill"
    assert payload["defaults"]["show_defaults"]["credits"] is False


def test_png_upload_validates_magic_and_writes_bank(tmp_path: Path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    bad = client.post(
        "/api/brands/personal/avatars/ink_editorial/talking_a",
        files={"file": ("pose.jpg", b"not-a-png", "image/jpeg")},
        headers={"x-csrf-token": csrf},
    )
    assert bad.status_code == 400
    tiny = client.post(
        "/api/brands/personal/avatars/ink_editorial/talking_a",
        files={"file": ("pose.png", _png(32, 32), "image/png")},
        headers={"x-csrf-token": csrf},
    )
    assert tiny.status_code == 400
    uploaded = client.post(
        "/api/brands/personal/avatars/ink_editorial/talking_a",
        files={"file": ("pose.png", _png(), "image/png")},
        headers={"x-csrf-token": csrf},
    )
    assert uploaded.status_code == 200
    dest = settings.avatars_dir / "personal" / "ink_editorial" / "talking_a.png"
    assert dest.is_file()
    preview = client.get("/api/brands/personal/avatars/ink_editorial/talking_a")
    assert preview.status_code == 200
    assert preview.content.startswith(b"\x89PNG")


def test_guest_scaffold_and_upload(tmp_path: Path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))
    csrf = _login(client)
    created = client.post("/api/guests", json={"slug": "alex_rivera"}, headers={"x-csrf-token": csrf})
    assert created.status_code == 200
    uploaded = client.post(
        "/api/guests/alex_rivera/avatars/flat_vector/neutral",
        files={"file": ("neutral.png", _png(), "image/png")},
        headers={"x-csrf-token": csrf},
    )
    assert uploaded.status_code == 200
    listing = client.get("/api/guests").json()
    assert "alex_rivera" in listing["guests"]
    guest = next(item for item in listing["items"] if item["slug"] == "alex_rivera")
    assert guest["readiness"]["flat_vector"]["ready"] == 1


def test_brand_routes_require_auth_and_csrf(tmp_path: Path):
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))
    assert client.get("/api/brands").status_code == 401
    assert client.get("/api/guests").status_code == 401
    csrf = _login(client)
    missing = client.post("/api/brands", json={"slug": "csrf_brand"})
    assert missing.status_code == 403
    missing_guest = client.post("/api/guests", json={"slug": "csrf_guest"})
    assert missing_guest.status_code == 403
    missing_put = client.put("/api/brands/personal", json={"avatar_style": "flat_vector"})
    assert missing_put.status_code == 403
    missing_upload = client.post(
        "/api/brands/personal/avatars/ink_editorial/neutral",
        files={"file": ("pose.png", _png(), "image/png")},
    )
    assert missing_upload.status_code == 403
    ok = client.post("/api/brands", json={"slug": "csrf_brand"}, headers={"x-csrf-token": csrf})
    assert ok.status_code == 200
