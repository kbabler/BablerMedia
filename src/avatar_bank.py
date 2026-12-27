"""Static character-bank resolver. Portraits are never generated per job."""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from src.config import REPO_ROOT

PRESETS = ("ink_editorial", "graphic_novel", "flat_vector", "clay_studio")
STYLES = PRESETS
POSES = ("neutral", "talking_a", "talking_b", "reaction_nod")
OPTIONAL_STILLS = ("thumb_16x9",)
BANK_ROOT = REPO_ROOT / "assets" / "avatars"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MIN_PNG_SIDE = 64
MAX_PNG_SIDE = 4096
MAX_PNG_BYTES = 8 * 1024 * 1024
POSE_FALLBACK: dict[str, tuple[str, ...]] = {
    "talking_b": ("talking_b", "talking_a", "neutral"),
    "talking_a": ("talking_a", "neutral"),
    "reaction_nod": ("reaction_nod", "neutral"),
    "neutral": ("neutral",),
    "thumb_16x9": ("thumb_16x9", "neutral"),
}
BankKind = Literal["brand", "guest"]


class BankError(ValueError):
    """Raised when a bank slug, path, or upload is rejected."""


@dataclass(frozen=True)
class AvatarResolution:
    requested: str | None
    preset: str
    path: Path | None
    fallback: bool
    note: str | None = None
    pose: str | None = None


def validate_slug(value: str, *, label: str = "slug") -> str:
    cleaned = (value or "").strip()
    if not cleaned or cleaned in {".", ".."} or any(part in cleaned for part in ("/", "\\", "..")):
        raise BankError(f"Invalid {label}")
    if not SLUG_RE.fullmatch(cleaned):
        raise BankError(f"Invalid {label}: use lowercase letters, digits, and underscores")
    if cleaned in {"guests", "_schemas"}:
        raise BankError(f"Reserved {label}: {cleaned}")
    return cleaned


def validate_style(style: str) -> str:
    cleaned = (style or "").strip()
    if cleaned not in STYLES:
        raise BankError(f"Unknown style {style!r}")
    return cleaned


def validate_pose(pose: str, *, allow_thumb: bool = True) -> str:
    cleaned = (pose or "").strip()
    allowed = POSES + OPTIONAL_STILLS if allow_thumb else POSES
    if cleaned not in allowed:
        raise BankError(f"Unknown pose {pose!r}")
    return cleaned


def brand_bank_dir(brand: str, bank_root: Path | None = None) -> Path:
    return (bank_root or BANK_ROOT) / validate_slug(brand, label="brand")


def guest_bank_dir(guest: str, bank_root: Path | None = None) -> Path:
    return (bank_root or BANK_ROOT) / "guests" / validate_slug(guest, label="guest")


def bank_dir_for(kind: BankKind, slug: str, bank_root: Path | None = None) -> Path:
    if kind == "guest":
        return guest_bank_dir(slug, bank_root)
    return brand_bank_dir(slug, bank_root)


def pose_file(folder: Path, style: str, pose: str) -> Path:
    return folder / style / f"{pose}.png"


def empty_bank_manifest(slug: str, *, kind: BankKind = "brand") -> dict[str, Any]:
    styles = {
        style: {
            "poses": {pose: f"{style}/{pose}.png" for pose in POSES},
            "thumb_16x9": f"{style}/thumb_16x9.png",
        }
        for style in STYLES
    }
    payload: dict[str, Any] = {
        "default_style": "ink_editorial",
        "default_preset": "ink_editorial",
        "styles": styles,
        "presets": {style: f"{style}/neutral.png" for style in STYLES},
    }
    payload["guest" if kind == "guest" else "brand"] = slug
    return payload


def load_bank_manifest(brand: str, bank_root: Path | None = None) -> dict[str, Any]:
    return load_pack_manifest("brand", brand, bank_root)


def load_pack_manifest(kind: BankKind, slug: str, bank_root: Path | None = None) -> dict[str, Any]:
    folder = bank_dir_for(kind, slug, bank_root)
    path = folder / "bank.json"
    payload = empty_bank_manifest(slug, kind=kind)
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            payload.update(loaded)
    payload.setdefault("brand" if kind == "brand" else "guest", slug)
    default_style = str(payload.get("default_style") or payload.get("default_preset") or "ink_editorial")
    if default_style not in STYLES:
        default_style = "ink_editorial"
    payload["default_style"] = default_style
    payload["default_preset"] = default_style
    payload.setdefault("presets", {style: f"{style}/neutral.png" for style in STYLES})
    payload.setdefault("styles", empty_bank_manifest(slug, kind=kind)["styles"])
    return payload


def write_pack_manifest(kind: BankKind, slug: str, payload: dict[str, Any], bank_root: Path | None = None) -> Path:
    folder = bank_dir_for(kind, slug, bank_root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "bank.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def scaffold_pack(kind: BankKind, slug: str, bank_root: Path | None = None) -> Path:
    folder = bank_dir_for(kind, slug, bank_root)
    folder.mkdir(parents=True, exist_ok=True)
    for style in STYLES:
        (folder / style).mkdir(parents=True, exist_ok=True)
    manifest_path = folder / "bank.json"
    if not manifest_path.is_file():
        write_pack_manifest(kind, slug, empty_bank_manifest(slug, kind=kind), bank_root)
    return folder


def _existing_image(folder: Path, name: str) -> Path | None:
    direct = folder / name
    if direct.is_file():
        return direct
    stem = Path(name).stem
    for suffix in IMAGE_SUFFIXES:
        candidate = folder / f"{stem}{suffix}"
        if candidate.is_file():
            return candidate
        nested = folder / stem / f"neutral{suffix}"
        if nested.is_file():
            return nested
    return None


def find_pose_file(folder: Path, style: str, pose: str) -> Path | None:
    candidate = pose_file(folder, style, pose)
    if candidate.is_file():
        return candidate
    if pose == "neutral":
        return _existing_image(folder, f"{style}.png")
    return None


def resolve_pose_path(
    folder: Path,
    style: str,
    pose: str = "neutral",
) -> tuple[Path | None, str | None, bool, str | None]:
    requested_pose = pose if pose in POSE_FALLBACK else "neutral"
    for candidate in POSE_FALLBACK.get(requested_pose, ("neutral",)):
        path = find_pose_file(folder, style, candidate)
        if path is not None:
            fallback = candidate != requested_pose
            note = None
            if fallback:
                note = f"{requested_pose} missing for {style}; using {candidate}"
            return path, candidate, fallback, note
    return None, None, True, f"no {style} stills in {folder}"


def resolve_avatar(
    brand: str,
    avatar_id: str | None,
    *,
    bank_root: Path | None = None,
    fallback_image: Path | None = None,
    pose: str = "neutral",
    kind: BankKind = "brand",
) -> AvatarResolution:
    folder = bank_dir_for(kind, brand, bank_root)
    manifest = load_pack_manifest(kind, brand, bank_root)
    default_style = str(manifest.get("default_style") or "ink_editorial")
    presets: dict[str, str] = dict(manifest.get("presets") or {})
    requested = (avatar_id or "").strip() or None
    style = requested if requested in STYLES or requested in presets else default_style
    path, used_pose, pose_fallback, pose_note = resolve_pose_path(folder, style, pose)
    if path is not None:
        note = pose_note
        fallback = pose_fallback
        if requested and requested != style:
            fallback = True
            note = f"avatar_id {requested!r} is not a bank preset; using {style}"
        return AvatarResolution(requested, style, path, fallback, note, used_pose)

    if style != default_style:
        default_path, used_pose, _, _ = resolve_pose_path(folder, default_style, pose)
        if default_path is not None:
            note = (
                f"preset {style!r} is missing from assets/avatars/{brand}/; "
                f"falling back to {default_style}"
            )
            return AvatarResolution(requested, default_style, default_path, True, note, used_pose)

    if fallback_image is not None and fallback_image.is_file():
        note = (
            f"no approved stills in assets/avatars/{brand}/; "
            f"falling back to {fallback_image.name}"
        )
        return AvatarResolution(requested, default_style, fallback_image, True, note, None)

    note = f"no approved stills in assets/avatars/{brand}/ and no brand cover fallback"
    return AvatarResolution(requested, default_style, None, True, note, None)


def inspect_png(data: bytes, content_type: str | None = None) -> tuple[int, int]:
    if content_type and content_type.split(";")[0].strip().lower() not in {
        "image/png",
        "application/octet-stream",
    }:
        raise BankError("Avatar upload must be a PNG")
    if len(data) > MAX_PNG_BYTES:
        raise BankError("PNG exceeds the 8 MB upload limit")
    if len(data) < 24 or not data.startswith(PNG_MAGIC) or data[12:16] != b"IHDR":
        raise BankError("File is not a valid PNG")
    width, height = struct.unpack(">II", data[16:24])
    if width < MIN_PNG_SIDE or height < MIN_PNG_SIDE:
        raise BankError(f"PNG must be at least {MIN_PNG_SIDE}x{MIN_PNG_SIDE}")
    if width > MAX_PNG_SIDE or height > MAX_PNG_SIDE:
        raise BankError(f"PNG must be at most {MAX_PNG_SIDE}x{MAX_PNG_SIDE}")
    return width, height


def save_pose_png(
    kind: BankKind,
    slug: str,
    style: str,
    pose: str,
    data: bytes,
    *,
    content_type: str | None = None,
    bank_root: Path | None = None,
) -> dict[str, Any]:
    slug = validate_slug(slug, label=kind)
    style = validate_style(style)
    pose = validate_pose(pose)
    width, height = inspect_png(data, content_type)
    folder = scaffold_pack(kind, slug, bank_root)
    dest = pose_file(folder, style, pose)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    manifest = load_pack_manifest(kind, slug, bank_root)
    styles = dict(manifest.get("styles") or {})
    style_entry = dict(styles.get(style) or {})
    poses = dict(style_entry.get("poses") or {})
    if pose == "thumb_16x9":
        style_entry["thumb_16x9"] = f"{style}/{pose}.png"
    else:
        poses[pose] = f"{style}/{pose}.png"
        style_entry["poses"] = poses
    styles[style] = style_entry
    manifest["styles"] = styles
    presets = dict(manifest.get("presets") or {})
    presets[style] = f"{style}/neutral.png"
    manifest["presets"] = presets
    write_pack_manifest(kind, slug, manifest, bank_root)
    return {
        "ok": True,
        "slug": slug,
        "style": style,
        "pose": pose,
        "path": str(dest),
        "width": width,
        "height": height,
    }


def pack_readiness(kind: BankKind, slug: str, bank_root: Path | None = None) -> dict[str, Any]:
    folder = bank_dir_for(kind, slug, bank_root)
    styles: dict[str, Any] = {}
    for style in STYLES:
        poses = {}
        ready = 0
        warnings: list[str] = []
        for pose in POSES:
            path = find_pose_file(folder, style, pose)
            present = path is not None
            poses[pose] = {
                "present": present,
                "file": f"{style}/{pose}.png" if present else None,
            }
            if present:
                ready += 1
            else:
                resolved, used, fallback, note = resolve_pose_path(folder, style, pose)
                if fallback and note:
                    warnings.append(note)
                poses[pose]["fallback"] = used if resolved is not None else None
        thumb = find_pose_file(folder, style, "thumb_16x9")
        styles[style] = {
            "ready": ready,
            "total": len(POSES),
            "poses": poses,
            "thumb_16x9": thumb is not None,
            "warnings": warnings,
        }
    return styles


def list_guest_slugs(bank_root: Path | None = None) -> list[str]:
    root = (bank_root or BANK_ROOT) / "guests"
    if not root.is_dir():
        return []
    slugs = []
    for path in sorted(root.iterdir()):
        if path.is_dir() and SLUG_RE.fullmatch(path.name):
            slugs.append(path.name)
    return slugs
