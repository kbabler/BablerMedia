"""Static character-bank resolver. Portraits are never generated per job."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from src.config import REPO_ROOT

PRESETS = ("ink_editorial", "graphic_novel", "flat_vector", "clay_studio")
BANK_ROOT = REPO_ROOT / "assets" / "avatars"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


@dataclass(frozen=True)
class AvatarResolution:
    requested: str | None
    preset: str
    path: Path | None
    fallback: bool
    note: str | None = None


def brand_bank_dir(brand: str, bank_root: Path | None = None) -> Path:
    return (bank_root or BANK_ROOT) / brand


def load_bank_manifest(brand: str, bank_root: Path | None = None) -> dict:
    path = brand_bank_dir(brand, bank_root) / "bank.json"
    if not path.is_file():
        return {
            "brand": brand,
            "default_preset": "ink_editorial",
            "presets": {preset: f"{preset}.png" for preset in PRESETS},
        }
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.setdefault("brand", brand)
    payload.setdefault("default_preset", "ink_editorial")
    payload.setdefault("presets", {preset: f"{preset}.png" for preset in PRESETS})
    return payload


def _existing_image(folder: Path, name: str) -> Path | None:
    direct = folder / name
    if direct.is_file():
        return direct
    stem = Path(name).stem
    for suffix in IMAGE_SUFFIXES:
        candidate = folder / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def resolve_avatar(
    brand: str,
    avatar_id: str | None,
    *,
    bank_root: Path | None = None,
    fallback_image: Path | None = None,
) -> AvatarResolution:
    folder = brand_bank_dir(brand, bank_root)
    manifest = load_bank_manifest(brand, bank_root)
    default_preset = str(manifest.get("default_preset") or "ink_editorial")
    presets: dict[str, str] = dict(manifest.get("presets") or {})
    requested = (avatar_id or "").strip() or None
    preset = requested if requested in PRESETS or requested in presets else default_preset
    filename = presets.get(preset) or f"{preset}.png"
    path = _existing_image(folder, filename) if folder.is_dir() else None
    if path is not None:
        note = None
        fallback = False
        if requested and requested != preset:
            fallback = True
            note = f"avatar_id {requested!r} is not a bank preset; using {preset}"
        return AvatarResolution(requested, preset, path, fallback, note)

    default_name = presets.get(default_preset) or f"{default_preset}.png"
    default_path = _existing_image(folder, default_name) if folder.is_dir() else None
    if default_path is not None:
        note = (
            f"preset {preset!r} is missing from assets/avatars/{brand}/; "
            f"falling back to {default_preset}"
        )
        return AvatarResolution(requested, default_preset, default_path, True, note)

    if fallback_image is not None and fallback_image.is_file():
        note = (
            f"no approved stills in assets/avatars/{brand}/; "
            f"falling back to {fallback_image.name}"
        )
        return AvatarResolution(requested, default_preset, fallback_image, True, note)

    note = f"no approved stills in assets/avatars/{brand}/ and no brand cover fallback"
    return AvatarResolution(requested, default_preset, None, True, note)
