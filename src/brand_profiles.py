"""Read and write brand YAML plus default show-segment toggles."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.avatar_bank import STYLES, BankError, scaffold_pack, validate_slug, validate_style
from src.config import BrandProfile, load_brand
from src.show_manifest import SHOW_KINDS
from src.typography import (
    TypographyError,
    brand_style_titles,
    brand_typography,
    normalize_style_titles,
    normalize_typography,
)

EDITABLE_SHOW_TOGGLES = ("title_card", "data_slide", "ad_read", "credits")
VISUALIZER_MODES = ("showwaves", "showfreqs", "radial")
COVER_STYLES = ("blur_square", "cover_fill")


def brand_yaml_path(slug: str, brands_dir: Path) -> Path:
    slug = validate_slug(slug, label="brand")
    path = (brands_dir / f"{slug}.yaml").resolve()
    if path.parent != brands_dir.resolve():
        raise BankError("Invalid brand")
    return path


def brand_defaults(profile: BrandProfile) -> dict[str, Any]:
    show_defaults = getattr(profile, "show_defaults", None)
    if hasattr(show_defaults, "model_dump"):
        toggles = show_defaults.model_dump()
    elif isinstance(show_defaults, dict):
        toggles = show_defaults
    else:
        toggles = {kind: True for kind in EDITABLE_SHOW_TOGGLES}
    return {
        "visualizer_mode": profile.visualizer_mode,
        "visualizer_opacity": profile.visualizer_opacity,
        "visualizer_vignette": profile.visualizer_vignette,
        "visualizer_grain": profile.visualizer_grain,
        "cover_style": profile.cover_style,
        "avatar_style": getattr(profile, "avatar_style", "ink_editorial") or "ink_editorial",
        "show_defaults": {kind: bool(toggles.get(kind, True)) for kind in EDITABLE_SHOW_TOGGLES},
        "style_titles": brand_style_titles(profile),
        "typography": brand_typography(profile),
    }


def list_brand_slugs(brands_dir: Path) -> list[str]:
    return sorted(path.stem for path in brands_dir.glob("*.yaml"))


def scaffold_brand(slug: str, brands_dir: Path, bank_root: Path, template: str = "personal") -> Path:
    slug = validate_slug(slug, label="brand")
    dest = brand_yaml_path(slug, brands_dir)
    if dest.exists():
        raise BankError(f"Brand {slug} already exists")
    template = validate_slug(template, label="template")
    source = brands_dir / f"{template}.yaml"
    if source.is_file():
        data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    else:
        data = {}
    data["name"] = slug
    data.setdefault("avatar_style", "ink_editorial")
    data.setdefault(
        "show_defaults",
        {kind: True for kind in EDITABLE_SHOW_TOGGLES},
    )
    data.setdefault("style_titles", {style: {"label": style} for style in STYLES})
    brands_dir.mkdir(parents=True, exist_ok=True)
    dest.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    scaffold_pack("brand", slug, bank_root)
    return dest


def update_brand_defaults(slug: str, brands_dir: Path, updates: dict[str, Any]) -> BrandProfile:
    path = brand_yaml_path(slug, brands_dir)
    if not path.is_file():
        raise FileNotFoundError(f"Unknown brand {slug}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if "visualizer_mode" in updates:
        mode = str(updates["visualizer_mode"])
        if mode not in VISUALIZER_MODES:
            raise BankError(f"Unknown visualizer mode {mode}")
        data["visualizer_mode"] = mode
    if "visualizer_opacity" in updates:
        data["visualizer_opacity"] = _unit_interval(updates["visualizer_opacity"], "visualizer_opacity")
    if "visualizer_vignette" in updates:
        data["visualizer_vignette"] = _unit_interval(updates["visualizer_vignette"], "visualizer_vignette")
    if "visualizer_grain" in updates:
        data["visualizer_grain"] = _unit_interval(updates["visualizer_grain"], "visualizer_grain")
    if "cover_style" in updates:
        cover = str(updates["cover_style"])
        if cover not in COVER_STYLES:
            raise BankError(f"Unknown cover style {cover}")
        data["cover_style"] = cover
    if "avatar_style" in updates:
        data["avatar_style"] = validate_style(str(updates["avatar_style"]))
    if "show_defaults" in updates:
        incoming = updates["show_defaults"] or {}
        current = dict(data.get("show_defaults") or {kind: True for kind in EDITABLE_SHOW_TOGGLES})
        for kind in EDITABLE_SHOW_TOGGLES:
            if kind in incoming:
                current[kind] = bool(incoming[kind])
        data["show_defaults"] = current
    if "style_titles" in updates:
        try:
            data["style_titles"] = normalize_style_titles(updates["style_titles"])
        except TypographyError as exc:
            raise BankError(str(exc)) from exc
    if "typography" in updates:
        try:
            incoming = normalize_typography(updates["typography"], sparse=True)
        except TypographyError as exc:
            raise BankError(str(exc)) from exc
        current_type = dict(data.get("typography") or {})
        for group in ("subtitles", "cards"):
            merged = dict(current_type.get(group) or {})
            merged.update(incoming.get(group) or {})
            if merged:
                current_type[group] = merged
        data["typography"] = current_type
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return load_brand(slug, brands_dir)


def _unit_interval(value: Any, label: str) -> float:
    number = float(value)
    if number < 0 or number > 1:
        raise BankError(f"{label} must be between 0 and 1")
    return number


def known_show_kinds() -> tuple[str, ...]:
    return SHOW_KINDS


def known_styles() -> tuple[str, ...]:
    return STYLES
