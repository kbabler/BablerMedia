"""Read-only job inspection over SQLite and ready/publish folders."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config import Settings, load_brand
from src.db import JobRecord, JobStore
from src.publish_queue import PublishStore
from src.typography import brand_typography, load_override_file, merge_typography, sparse_override

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".m4v", ".avi", ".webm"}


def default_display_name(slug: str, source_path: str | None) -> str:
    if source_path:
        stem = Path(source_path).stem.strip()
        if stem:
            return stem
    if "_" in slug:
        return slug.rsplit("_", 1)[0]
    return slug


def media_kind_for(source_path: str | None, artifacts: dict[str, Any]) -> str:
    suffix = Path(source_path).suffix.lower() if source_path else ""
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if artifacts.get("master"):
        return "video"
    if artifacts.get("hero"):
        return "audio"
    return "unknown"


def origin_date_for(record: JobRecord | None, folder: Path) -> str | None:
    if record and record.created_at:
        return record.created_at
    if folder.is_dir():
        stamp = datetime.fromtimestamp(folder.stat().st_mtime, tz=timezone.utc)
        return stamp.isoformat()
    return None


def _artifact_map(folder: Path, slug: str) -> dict[str, Any]:
    verticals = sorted(path.name for path in folder.glob(f"{slug}_vertical_*.mp4"))
    hero = folder / f"{slug}_HERO.mp4"
    show = folder / f"{slug}_SHOW.mp4"
    master = folder / f"{slug}_MASTER.mp4"
    fcpxml = folder / f"{slug}.fcpxml"
    markers = folder / f"{slug}_markers.edl"
    social = folder / "social_copy.md"
    return {
        "ready_dir": str(folder),
        "verticals": verticals,
        "hero": hero.name if hero.exists() else None,
        "show": show.name if show.exists() else None,
        "master": master.name if master.exists() else None,
        "fcpxml": str(fcpxml) if fcpxml.exists() else None,
        "markers_edl": str(markers) if markers.exists() else None,
        "social_copy": social.exists(),
        "edit_plan": (folder / "edit_plan.json").exists(),
        "transcript": (folder / "transcript.json").exists(),
    }


def job_summary(record: JobRecord | None, slug: str, settings: Settings) -> dict[str, Any]:
    folder = settings.ready_dir / slug
    artifacts = _artifact_map(folder, slug) if folder.is_dir() else {
        "ready_dir": str(folder),
        "verticals": [],
        "hero": None,
        "show": None,
        "master": None,
        "fcpxml": None,
        "markers_edl": None,
        "social_copy": False,
        "edit_plan": False,
        "transcript": False,
    }
    publish_rows = PublishStore(settings.db_path).list_jobs(slug)
    store = JobStore(settings.db_path)
    display_name = store.get_display_name(slug) or (record.display_name if record else None)
    source_path = record.source_path if record else None
    return {
        "job_slug": slug,
        "display_name": display_name or default_display_name(slug, source_path),
        "status": record.status if record else ("ready" if folder.is_dir() else "unknown"),
        "brand": record.brand if record else None,
        "source_path": source_path,
        "media_kind": media_kind_for(source_path, artifacts),
        "origin_date": origin_date_for(record, folder),
        "content_hash": record.content_hash if record else None,
        "error": record.error if record else None,
        "updated_at": record.updated_at if record else None,
        "artifacts": artifacts,
        "publish": [
            {
                "platform": row.platform,
                "status": row.status,
                "payload_hash": row.payload_hash,
                "error": row.error,
            }
            for row in publish_rows
        ],
    }


def list_studio_jobs(settings: Settings) -> list[dict[str, Any]]:
    store = JobStore(settings.db_path)
    records = {record.job_slug: record for record in store.list_jobs()}
    slugs = set(records)
    if settings.ready_dir.exists():
        slugs.update(path.name for path in settings.ready_dir.iterdir() if path.is_dir())
    return [job_summary(records.get(slug), slug, settings) for slug in sorted(slugs)]


def job_detail(slug: str, settings: Settings) -> dict[str, Any]:
    record = JobStore(settings.db_path).get_by_slug(slug)
    folder = settings.ready_dir / slug
    if record is None and not folder.is_dir():
        raise FileNotFoundError(f"Unknown job {slug}")
    detail = job_summary(record, slug, settings)
    if folder.is_dir():
        transcript_path = folder / "transcript.json"
        plan_path = folder / "edit_plan.json"
        social_path = folder / "social_copy.md"
        detail["transcript"] = (
            json.loads(transcript_path.read_text(encoding="utf-8")) if transcript_path.exists() else None
        )
        detail["edit_plan"] = (
            json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.exists() else None
        )
        detail["social_copy_text"] = social_path.read_text(encoding="utf-8") if social_path.exists() else ""
        hooks = []
        if detail["edit_plan"]:
            hooks = [clip.get("hook") or "" for clip in detail["edit_plan"].get("vertical_clips") or []]
        detail["hooks"] = hooks
    publish_root = settings.publish_dir / slug
    packets = {}
    if publish_root.is_dir():
        for platform_dir in sorted(path for path in publish_root.iterdir() if path.is_dir()):
            packet_path = platform_dir / "packet.json"
            receipt_path = platform_dir / "receipt.json"
            draft_path = platform_dir / "draft.md"
            packets[platform_dir.name] = {
                "packet": json.loads(packet_path.read_text(encoding="utf-8")) if packet_path.exists() else None,
                "receipt": json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.exists() else None,
                "draft": draft_path.read_text(encoding="utf-8") if draft_path.exists() else None,
            }
    detail["packets"] = packets
    store = JobStore(settings.db_path)
    override = store.get_typography_override(slug) or load_override_file(folder / "typography_override.json")
    detail["typography_override"] = sparse_override(override) if override else {}
    brand_slug = detail.get("brand")
    if brand_slug:
        try:
            profile = load_brand(brand_slug, settings.brands_dir)
            base = brand_typography(profile)
        except FileNotFoundError:
            base = {"subtitles": {}, "cards": {}}
        detail["brand_typography"] = base
        detail["typography"] = merge_typography(base, detail["typography_override"])
    else:
        detail["brand_typography"] = None
        detail["typography"] = detail["typography_override"]
    return detail
