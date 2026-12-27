"""Brand typography defaults, sparse job overrides, and renderer color/font helpers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.config import REPO_ROOT, BrandProfile, CaptionStyle

ALLOWED_FONTS = (
    "Arial",
    "Georgia",
    "Impact",
    "Times New Roman",
    "Courier New",
    "DejaVu Sans",
    "Segoe UI",
    "Jersey 25",
)
FONT_FILES = {
    "Arial": [
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
    ],
    "Georgia": [
        Path(r"C:\Windows\Fonts\georgia.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"),
    ],
    "Impact": [Path(r"C:\Windows\Fonts\impact.ttf")],
    "Times New Roman": [
        Path(r"C:\Windows\Fonts\times.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"),
    ],
    "Courier New": [
        Path(r"C:\Windows\Fonts\cour.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"),
    ],
    "DejaVu Sans": [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")],
    "Segoe UI": [Path(r"C:\Windows\Fonts\segoeui.ttf")],
    "Jersey 25": [REPO_ROOT / "src" / "studio" / "static" / "fonts" / "Jersey25-Regular.ttf"],
}
HEX_COLOR_RE = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")
FFMPEG_COLOR_RE = re.compile(r"^0x[0-9A-Fa-f]{6}$")
ASS_COLOR_RE = re.compile(r"^&H[0-9A-Fa-f]{8}$")
SUBTITLE_KEYS = ("font", "color", "bg_color", "outline_color", "scale")
CARD_KEYS = ("title_font", "text_color", "bg_color", "accent_color")
STYLE_KEYS = ("ink_editorial", "graphic_novel", "flat_vector", "clay_studio")


class TypographyError(ValueError):
    """Raised when a font, color, scale, or style title is rejected."""


def validate_font(value: Any, *, label: str = "font") -> str:
    cleaned = " ".join(str(value or "").split())
    if cleaned not in ALLOWED_FONTS:
        raise TypographyError(f"Unknown {label}: {value}")
    return cleaned


def validate_color(value: Any, *, label: str = "color") -> str:
    cleaned = str(value or "").strip()
    if HEX_COLOR_RE.fullmatch(cleaned) or FFMPEG_COLOR_RE.fullmatch(cleaned) or ASS_COLOR_RE.fullmatch(cleaned):
        return hex_color(cleaned)
    raise TypographyError(f"Invalid {label}: {value}")


def validate_scale(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise TypographyError("scale must be a number") from exc
    if number < 0.5 or number > 2.0:
        raise TypographyError("scale must be between 0.5 and 2.0")
    return number


def validate_style_label(value: Any) -> str:
    cleaned = " ".join(str(value or "").split())
    if not cleaned:
        raise TypographyError("Style title cannot be empty")
    if len(cleaned) > 40:
        raise TypographyError("Style title must be 40 characters or fewer")
    return cleaned


def hex_color(value: str) -> str:
    cleaned = value.strip()
    if HEX_COLOR_RE.fullmatch(cleaned):
        raw = cleaned[1:]
        if len(raw) == 3:
            raw = "".join(ch * 2 for ch in raw)
        return f"#{raw.upper()}"
    if FFMPEG_COLOR_RE.fullmatch(cleaned):
        return f"#{cleaned[2:].upper()}"
    if ASS_COLOR_RE.fullmatch(cleaned):
        body = cleaned[2:]
        alpha, blue, green, red = body[0:2], body[2:4], body[4:6], body[6:8]
        if alpha.upper() == "00":
            return f"#{red}{green}{blue}".upper()
        return f"#{red}{green}{blue}{alpha}".upper()
    raise TypographyError(f"Invalid color: {value}")


def ffmpeg_color(value: str) -> str:
    hex_value = hex_color(value)
    return f"0x{hex_value[1:7]}"


def ass_color(value: str) -> str:
    hex_value = hex_color(value)
    raw = hex_value[1:]
    red, green, blue = raw[0:2], raw[2:4], raw[4:6]
    alpha = raw[6:8] if len(raw) == 8 else "00"
    return f"&H{alpha}{blue}{green}{red}"


def font_file(name: str) -> Path | None:
    for candidate in FONT_FILES.get(name, []):
        if candidate.is_file():
            return candidate
    for candidate in FONT_FILES["Arial"]:
        if candidate.is_file():
            return candidate
    return None


def default_style_titles() -> dict[str, dict[str, str]]:
    return {style: {"label": style} for style in STYLE_KEYS}


def caption_typography(profile: BrandProfile) -> dict[str, Any]:
    caption = profile.caption
    return {
        "subtitles": {
            "font": caption.font if caption.font in ALLOWED_FONTS else "Arial",
            "color": hex_color(caption.primary_color) if _looks_like_color(caption.primary_color) else "#FFFFFF",
            "bg_color": "#00000000",
            "outline_color": hex_color(caption.outline_color) if _looks_like_color(caption.outline_color) else "#000000",
            "scale": 1.0,
        },
        "cards": {
            "title_font": caption.font if caption.font in ALLOWED_FONTS else "Arial",
            "text_color": "#FFFFFF",
            "bg_color": hex_color(profile.audiogram_background)
            if _looks_like_color(profile.audiogram_background)
            else "#101418",
            "accent_color": "#D6A15C",
        },
    }


def _looks_like_color(value: str | None) -> bool:
    if not value:
        return False
    try:
        hex_color(value)
        return True
    except TypographyError:
        return False


def normalize_style_titles(raw: Any) -> dict[str, dict[str, str]]:
    titles = default_style_titles()
    if not raw:
        return titles
    if not isinstance(raw, dict):
        raise TypographyError("style_titles must be a mapping")
    for style, payload in raw.items():
        if style not in STYLE_KEYS:
            raise TypographyError(f"Unknown style {style}")
        if hasattr(payload, "model_dump"):
            payload = payload.model_dump()
        if isinstance(payload, str):
            titles[style] = {"label": validate_style_label(payload)}
        elif isinstance(payload, dict):
            titles[style] = {"label": validate_style_label(payload.get("label") or style)}
        else:
            raise TypographyError(f"Invalid style title for {style}")
    return titles


def normalize_typography(raw: Any, *, sparse: bool = False) -> dict[str, Any]:
    if raw is None:
        return {} if sparse else caption_typography(BrandProfile(name="default"))
    if not isinstance(raw, dict):
        raise TypographyError("typography must be a mapping")
    result: dict[str, Any] = {}
    if "subtitles" in raw and raw["subtitles"] is not None:
        result["subtitles"] = _normalize_group(raw["subtitles"], SUBTITLE_KEYS, kind="subtitles", sparse=sparse)
    elif not sparse:
        result["subtitles"] = caption_typography(BrandProfile(name="default"))["subtitles"]
    if "cards" in raw and raw["cards"] is not None:
        result["cards"] = _normalize_group(raw["cards"], CARD_KEYS, kind="cards", sparse=sparse)
    elif not sparse:
        result["cards"] = caption_typography(BrandProfile(name="default"))["cards"]
    unknown = set(raw) - {"subtitles", "cards"}
    if unknown:
        raise TypographyError(f"Unknown typography group {sorted(unknown)[0]}")
    return result


def _normalize_group(raw: Any, keys: tuple[str, ...], *, kind: str, sparse: bool) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise TypographyError(f"{kind} must be a mapping")
    unknown = set(raw) - set(keys)
    if unknown:
        raise TypographyError(f"Unknown {kind} field {sorted(unknown)[0]}")
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if value is None and sparse:
            continue
        if key in {"font", "title_font"}:
            cleaned[key] = validate_font(value, label=key)
        elif key == "scale":
            cleaned[key] = validate_scale(value)
        else:
            cleaned[key] = validate_color(value, label=key)
    if not sparse:
        defaults = caption_typography(BrandProfile(name="default"))[kind]
        merged = dict(defaults)
        merged.update(cleaned)
        return merged
    return cleaned


def brand_style_titles(profile: BrandProfile) -> dict[str, dict[str, str]]:
    return normalize_style_titles(getattr(profile, "style_titles", None))


def brand_typography(profile: BrandProfile) -> dict[str, Any]:
    incoming = getattr(profile, "typography", None)
    if incoming:
        payload = incoming.model_dump() if hasattr(incoming, "model_dump") else incoming
        return normalize_typography(payload, sparse=False)
    return caption_typography(profile)


def merge_typography(base: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    merged = {
        "subtitles": dict(base.get("subtitles") or {}),
        "cards": dict(base.get("cards") or {}),
    }
    if not override:
        return merged
    sparse = normalize_typography(override, sparse=True)
    for group in ("subtitles", "cards"):
        merged[group].update(sparse.get(group) or {})
    return merged


def sparse_override(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    return normalize_typography(raw, sparse=True)


def apply_subtitle_style(caption: CaptionStyle, typography: dict[str, Any]) -> CaptionStyle:
    subtitles = typography.get("subtitles") or {}
    scale = float(subtitles.get("scale") or 1.0)
    updates: dict[str, Any] = {}
    if subtitles.get("font"):
        updates["font"] = subtitles["font"]
    if subtitles.get("color"):
        updates["primary_color"] = ass_color(subtitles["color"])
    if subtitles.get("outline_color"):
        updates["outline_color"] = ass_color(subtitles["outline_color"])
    if subtitles.get("bg_color"):
        updates["back_color"] = ass_color(subtitles["bg_color"])
    updates["size"] = max(12, int(round(caption.size * scale)))
    return caption.model_copy(update=updates)


def load_override_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return sparse_override(payload)


def write_override_file(path: Path, override: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not override:
        if path.exists():
            path.unlink()
        return
    path.write_text(json.dumps(override, indent=2) + "\n", encoding="utf-8")
