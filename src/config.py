"""Runtime settings and brand profile loading."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")


class CaptionStyle(BaseModel):
    font: str = "Arial"
    size: int = 72
    primary_color: str = "&H00FFFFFF"
    highlight_color: str = "&H0000E5FF"
    outline_color: str = "&H00000000"
    back_color: str = "&H64000000"
    outline: int = 4
    shadow: int = 1
    margin_v: int = 220
    words_per_line: int = 5


CaptionPreset = Literal["clean_bottom", "bold_center"]
CropMode = Literal["center"]
VisualizerMode = Literal["showwaves", "showfreqs", "radial"]
CoverStyle = Literal["blur_square", "cover_fill"]


class ShowDefaults(BaseModel):
    title_card: bool = True
    talking_head: bool = True
    data_slide: bool = True
    ad_read: bool = True
    credits: bool = True


class StyleTitle(BaseModel):
    label: str


class SubtitleTypography(BaseModel):
    font: str = "Arial"
    color: str = "#FFFFFF"
    bg_color: str = "#00000000"
    outline_color: str = "#000000"
    scale: float = 1.0


class CardTypography(BaseModel):
    title_font: str = "Arial"
    text_color: str = "#FFFFFF"
    bg_color: str = "#101418"
    accent_color: str = "#D6A15C"


class TypographyDefaults(BaseModel):
    subtitles: SubtitleTypography = Field(default_factory=SubtitleTypography)
    cards: CardTypography = Field(default_factory=CardTypography)


class BrandProfile(BaseModel):
    name: str
    loudness_lufs: float = -16.0
    tone: str = "conversational"
    audience: str = "general audience"
    lut_path: str | None = None
    caption: CaptionStyle = Field(default_factory=CaptionStyle)
    caption_preset: CaptionPreset = "clean_bottom"
    crop_mode: CropMode = "center"
    audiogram_background: str = "0x101418"
    audiogram_wave_color: str | None = None
    visualizer_mode: VisualizerMode = "showwaves"
    visualizer_opacity: float = 0.68
    visualizer_vignette: float = 0.0
    visualizer_grain: float = 0.0
    cover_style: CoverStyle = "blur_square"
    avatar_style: str = "ink_editorial"
    show_defaults: ShowDefaults = Field(default_factory=ShowDefaults)
    style_titles: dict[str, StyleTitle] = Field(default_factory=dict)
    typography: TypographyDefaults = Field(default_factory=TypographyDefaults)
    prompt_rules: list[str] = Field(default_factory=list)

    def wave_color(self) -> str:
        if self.audiogram_wave_color:
            return self.audiogram_wave_color
        return ass_color_to_ffmpeg(self.caption.highlight_color)

    def resolved_lut(self, repo_root: Path = REPO_ROOT) -> Path | None:
        if not self.lut_path:
            return None
        path = Path(self.lut_path)
        if not path.is_absolute():
            path = repo_root / path
        return path if path.exists() else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    whisper_model: str = Field(default="small", alias="WHISPER_MODEL")
    whisper_device: str = Field(default="cpu", alias="WHISPER_DEVICE")
    resolve_adapter: str = Field(default="fcpxml", alias="RESOLVE_ADAPTER")

    studio_host: str = Field(default="127.0.0.1", alias="STUDIO_HOST")
    studio_port: int = Field(default=8765, alias="STUDIO_PORT")
    studio_secret: str | None = Field(default=None, alias="STUDIO_SECRET")
    studio_password_hash: str | None = Field(default=None, alias="STUDIO_PASSWORD_HASH")
    studio_allow_lan: bool = Field(default=False, alias="STUDIO_ALLOW_LAN")
    studio_auth_required: bool = Field(default=False, alias="STUDIO_AUTH_REQUIRED")
    dry_run_only: bool = Field(default=True, alias="DRY_RUN_ONLY")

    inbox_dir: Path = REPO_ROOT / "01_inbox"
    processing_dir: Path = REPO_ROOT / "02_processing"
    ready_dir: Path = REPO_ROOT / "03_ready"
    publish_dir: Path = REPO_ROOT / "04_publish"
    brands_dir: Path = REPO_ROOT / "brands"
    avatars_dir: Path = REPO_ROOT / "assets" / "avatars"
    db_path: Path = REPO_ROOT / "jobs.sqlite"

    keep_pad_seconds: float = 0.08
    dead_air_seconds: float = 0.45
    watch_stable_seconds: float = 1.5
    gemini_retries: int = 4


def ass_color_to_ffmpeg(value: str) -> str:
    hexpart = value.replace("&H", "").replace("&", "").strip()
    hexpart = hexpart[-6:].rjust(6, "0")
    blue, green, red = hexpart[0:2], hexpart[2:4], hexpart[4:6]
    return f"0x{red}{green}{blue}"


def get_settings() -> Settings:
    return Settings()


def load_brand(name: str, brands_dir: Path | None = None) -> BrandProfile:
    directory = brands_dir or get_settings().brands_dir
    path = directory / f"{name}.yaml"
    if not path.exists():
        available = sorted(p.stem for p in directory.glob("*.yaml"))
        raise FileNotFoundError(
            f"Brand profile '{name}' not found at {path}. Available: {', '.join(available) or 'none'}"
        )
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data.setdefault("name", name)
    profile = BrandProfile.model_validate(data)
    if "typography" not in data:
        from src.typography import caption_typography

        profile = profile.model_copy(update={"typography": TypographyDefaults.model_validate(caption_typography(profile))})
    return profile
