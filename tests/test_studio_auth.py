import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.config import Settings
from src.studio.app import create_app
from src.studio.auth import (
    SESSION_COOKIE,
    assert_bind_allowed,
    assert_startup_allowed,
    hash_password,
    read_session,
    sign_session,
    verify_password,
)
from src.studio.__main__ import main

PASSWORD = "studio-test-password"
SECRET = "studio-test-secret-value"


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "studio_secret": SECRET,
        "studio_password_hash": hash_password(PASSWORD),
        "studio_host": "127.0.0.1",
        "studio_port": 8765,
        "studio_allow_lan": False,
        "studio_auth_required": True,
        "dry_run_only": True,
        "inbox_dir": tmp_path / "01_inbox",
        "processing_dir": tmp_path / "02_processing",
        "ready_dir": tmp_path / "03_ready",
        "publish_dir": tmp_path / "04_publish",
        "brands_dir": Path(__file__).resolve().parent.parent / "brands",
        "db_path": tmp_path / "jobs.sqlite",
    }
    values.update(overrides)
    return Settings(**values)


def test_scrypt_hash_round_trip():
    stored = hash_password(PASSWORD)
    assert stored.startswith("scrypt$")
    assert verify_password(PASSWORD, stored)
    assert not verify_password("wrong", stored)


def test_session_cookie_is_hmac_signed_and_rejects_tampering():
    token = sign_session(SECRET, {"sid": "abc", "csrf": "token", "exp": 9999999999})
    assert read_session(SECRET, token)["csrf"] == "token"
    body, signature = token.rsplit(".", 1)
    tampered = f"{body}.{'0' * len(signature)}"
    assert read_session(SECRET, tampered) is None
    assert read_session("other-secret", token) is None


def test_hash_password_cli(capsys):
    assert main(["hash-password", "--password", PASSWORD]) == 0
    printed = capsys.readouterr().out.strip()
    assert verify_password(PASSWORD, printed)


def test_lan_bind_refused_without_flag(tmp_path: Path):
    settings = _settings(tmp_path, studio_host="0.0.0.0", studio_allow_lan=False)
    with pytest.raises(RuntimeError, match="Refusing to bind"):
        assert_bind_allowed(settings)


def test_lan_bind_allowed_with_flag_and_auth(tmp_path: Path):
    settings = _settings(tmp_path, studio_host="0.0.0.0", studio_allow_lan=True)
    assert_bind_allowed(settings)


def test_public_routes_and_login_cookie(tmp_path: Path):
    client = TestClient(create_app(_settings(tmp_path)))
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    login_page = client.get("/login")
    assert login_page.status_code == 200
    denied = client.get("/api/jobs")
    assert denied.status_code == 401
    bad = client.post("/login", json={"password": "nope"})
    assert bad.status_code == 401
    ok = client.post("/login", json={"password": PASSWORD})
    assert ok.status_code == 200
    cookie = ok.cookies.get(SESSION_COOKIE)
    assert cookie
    set_cookie = ok.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie or "samesite=lax" in set_cookie.lower()
    session = client.get("/api/session")
    assert session.status_code == 200
    assert session.json()["csrf"] == ok.json()["csrf"]


def test_unauthenticated_media_is_401(tmp_path: Path):
    client = TestClient(create_app(_settings(tmp_path)))
    response = client.get("/api/media/demo_job/demo_job_HERO.mp4")
    assert response.status_code == 401


def test_csrf_required_on_mutations(tmp_path: Path):
    client = TestClient(create_app(_settings(tmp_path)))
    client.post("/login", json={"password": PASSWORD})
    missing = client.post("/api/publish/queue", json={"job_slug": "demo_job"})
    assert missing.status_code == 403
    csrf = client.get("/api/session").json()["csrf"]
    foreign = client.post(
        "/api/publish/queue",
        json={"job_slug": "demo_job"},
        headers={"x-csrf-token": csrf, "Origin": "http://evil.example"},
    )
    assert foreign.status_code == 403


def test_loopback_allows_jobs_without_login(tmp_path: Path):
    settings = _settings(
        tmp_path,
        studio_auth_required=False,
        studio_secret=None,
        studio_password_hash=None,
    )
    client = TestClient(create_app(settings))
    listing = client.get("/api/jobs")
    assert listing.status_code == 200
    session = client.get("/api/session")
    assert session.status_code == 200
    assert session.json()["csrf"]
    assert session.json()["auth_required"] is False
    missing = client.post("/api/publish/queue", json={"job_slug": "demo_job"})
    assert missing.status_code == 403


def test_auth_required_still_returns_401(tmp_path: Path):
    client = TestClient(create_app(_settings(tmp_path, studio_auth_required=True)))
    assert client.get("/api/jobs").status_code == 401


def test_startup_refuses_lan_or_auth_required_without_credentials(tmp_path: Path):
    loopback = _settings(
        tmp_path,
        studio_auth_required=False,
        studio_secret=None,
        studio_password_hash=None,
    )
    assert_startup_allowed(loopback)
    lan = _settings(
        tmp_path,
        studio_host="0.0.0.0",
        studio_allow_lan=True,
        studio_secret=None,
        studio_password_hash=None,
    )
    with pytest.raises(RuntimeError, match="STUDIO_SECRET"):
        assert_startup_allowed(lan)
    required = _settings(
        tmp_path,
        studio_auth_required=True,
        studio_secret=None,
        studio_password_hash=None,
    )
    with pytest.raises(RuntimeError, match="STUDIO_SECRET"):
        assert_startup_allowed(required)


def test_auth_json_fallback(tmp_path: Path, monkeypatch):
    auth_path = tmp_path / "auth.json"
    auth_path.write_text(
        json.dumps({"secret": SECRET, "password_hash": hash_password(PASSWORD)}),
        encoding="utf-8",
    )
    monkeypatch.setattr("src.studio.auth.REPO_ROOT", tmp_path)
    settings = _settings(tmp_path, studio_secret=None, studio_password_hash=None)
    client = TestClient(create_app(settings))
    response = client.post("/login", json={"password": PASSWORD})
    assert response.status_code == 200
