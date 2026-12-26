"""Local-first studio auth: scrypt hashes and HMAC-signed session cookies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

from src.config import REPO_ROOT, Settings

SESSION_COOKIE = "babler_studio_session"
CSRF_HEADER = "x-csrf-token"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
SESSION_TTL_SECONDS = 60 * 60 * 12
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt_bytes = salt or os.urandom(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt_bytes,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_bytes.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n_raw, r_raw, p_raw, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=bytes.fromhex(salt_hex),
        n=int(n_raw),
        r=int(r_raw),
        p=int(p_raw),
        dklen=len(bytes.fromhex(digest_hex)),
    )
    return hmac.compare_digest(digest.hex(), digest_hex)


def _b64encode(payload: bytes) -> str:
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _b64decode(payload: str) -> bytes:
    padding = "=" * (-len(payload) % 4)
    return base64.urlsafe_b64decode(payload + padding)


def sign_session(secret: str, data: dict[str, Any]) -> str:
    body = _b64encode(json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def read_session(secret: str, token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    body, signature = token.rsplit(".", 1)
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        data = json.loads(_b64decode(body).decode("utf-8"))
    except (ValueError, json.JSONDecodeError):
        return None
    expires = float(data.get("exp") or 0)
    if expires < time.time():
        return None
    return data


def new_session() -> dict[str, Any]:
    return {
        "sid": secrets.token_urlsafe(16),
        "csrf": secrets.token_urlsafe(24),
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }


def load_auth_fallback(repo_root: Path | None = None) -> dict[str, str]:
    path = (repo_root or REPO_ROOT) / "auth.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(key): str(value) for key, value in payload.items() if value}


def resolve_auth_material(settings: Settings) -> tuple[str, str]:
    fallback = load_auth_fallback()
    secret = settings.studio_secret or fallback.get("secret") or fallback.get("STUDIO_SECRET")
    password_hash = (
        settings.studio_password_hash
        or fallback.get("password_hash")
        or fallback.get("STUDIO_PASSWORD_HASH")
    )
    if not secret or not password_hash:
        raise RuntimeError(
            "Studio auth is not configured. Set STUDIO_SECRET and STUDIO_PASSWORD_HASH in .env "
            "or provide auth.json outside git."
        )
    return secret, password_hash


def auth_configured(settings: Settings) -> bool:
    try:
        resolve_auth_material(settings)
    except RuntimeError:
        return False
    return True


def is_loopback_host(host: str | None) -> bool:
    return (host or "127.0.0.1").strip() in LOOPBACK_HOSTS


def auth_required(settings: Settings) -> bool:
    if settings.studio_auth_required or settings.studio_allow_lan:
        return True
    return not is_loopback_host(settings.studio_host)


def assert_bind_allowed(settings: Settings) -> None:
    host = (settings.studio_host or "127.0.0.1").strip()
    if is_loopback_host(host):
        return
    if not settings.studio_allow_lan:
        raise RuntimeError(
            f"Refusing to bind studio to {host}. Keep STUDIO_HOST=127.0.0.1, "
            "or set STUDIO_ALLOW_LAN=true with auth configured."
        )
    if not auth_configured(settings):
        raise RuntimeError("LAN bind requires STUDIO_SECRET and STUDIO_PASSWORD_HASH.")


def assert_startup_allowed(settings: Settings) -> None:
    assert_bind_allowed(settings)
    if auth_required(settings) and not auth_configured(settings):
        raise RuntimeError(
            "STUDIO_SECRET and STUDIO_PASSWORD_HASH are required when "
            "STUDIO_AUTH_REQUIRED=true, STUDIO_ALLOW_LAN=true, or the bind host is not loopback."
        )
