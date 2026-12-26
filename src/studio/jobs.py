"""Read-only job inspection over SQLite and ready/publish folders."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.config import Settings
from src.db import JobRecord, JobStore
from src.publish_queue import PublishStore


def _artifact_map(folder: Path, slug: str) -> dict[str, Any]:
    verticals = sorted(path.name for path in folder.glob(f"{slug}_vertical_*.mp4"))
    hero = folder / f"{slug}_HERO.mp4"
    master = folder / f"{slug}_MASTER.mp4"
    fcpxml = folder / f"{slug}.fcpxml"
    markers = folder / f"{slug}_markers.edl"
    social = folder / "social_copy.md"
    return {
        "ready_dir": str(folder),
        "verticals": verticals,
        "hero": hero.name if hero.exists() else None,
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
        "master": None,
        "fcpxml": None,
        "markers_edl": None,
        "social_copy": False,
        "edit_plan": False,
        "transcript": False,
    }
    publish_rows = PublishStore(settings.db_path).list_jobs(slug)
    return {
        "job_slug": slug,
        "status": record.status if record else ("ready" if folder.is_dir() else "unknown"),
        "brand": record.brand if record else None,
        "source_path": record.source_path if record else None,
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
    return detail
