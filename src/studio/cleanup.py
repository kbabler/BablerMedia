"""Guarded brand and job deletion with slug checks and path containment."""

from __future__ import annotations

import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.avatar_bank import BankError, validate_slug
from src.brand_profiles import brand_yaml_path, list_brand_slugs
from src.config import Settings
from src.db import JobStore
from src.publish_queue import PublishStore

JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
ACTIVE_JOB_STATUSES = {"processing", "running"}
TRASH_DIRNAME = "_trash"


class CleanupError(ValueError):
    """Raised when a delete request is invalid or unsafe."""


class CleanupConflict(RuntimeError):
    """Raised when a delete is blocked by an active job or last-brand guard."""


def validate_job_id(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned or cleaned in {".", ".."} or any(part in cleaned for part in ("/", "\\", "..")):
        raise CleanupError("Invalid job id")
    if not JOB_ID_RE.fullmatch(cleaned):
        raise CleanupError("Invalid job id")
    return cleaned


def contained_path(root: Path, *parts: str) -> Path:
    base = root.resolve()
    candidate = base.joinpath(*parts).resolve()
    if candidate != base and base not in candidate.parents:
        raise CleanupError("Path escapes allowed directory")
    return candidate


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def referencing_job_count(brand: str, db_path: Path) -> int:
    return sum(1 for job in JobStore(db_path).list_jobs() if job.brand == brand)


def delete_brand(brand: str, settings: Settings, *, purge: bool = False) -> dict[str, Any]:
    try:
        slug = validate_slug(brand, label="brand")
        yaml_path = brand_yaml_path(slug, settings.brands_dir)
    except BankError as exc:
        raise CleanupError(str(exc)) from exc
    if not yaml_path.is_file():
        raise FileNotFoundError(f"Unknown brand {slug}")
    remaining = [item for item in list_brand_slugs(settings.brands_dir) if item != slug]
    if not remaining:
        raise CleanupConflict("Cannot delete the last remaining brand")

    refs = referencing_job_count(slug, settings.db_path)
    bank_dir = contained_path(settings.avatars_dir, slug)
    quarantined = None
    purged = False
    if bank_dir.is_dir():
        if purge:
            shutil.rmtree(bank_dir)
            purged = True
        else:
            trash_root = contained_path(settings.avatars_dir, TRASH_DIRNAME)
            trash_root.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            dest = contained_path(trash_root, f"{slug}_{stamp}")
            if dest.exists():
                dest = contained_path(trash_root, f"{slug}_{stamp}_{slug}")
            shutil.move(str(bank_dir), str(dest))
            quarantined = str(dest)
    yaml_path.unlink()
    return {
        "ok": True,
        "brand": slug,
        "purged": purged,
        "quarantined": quarantined,
        "referencing_jobs": refs,
    }


def _job_is_active(job_id: str, settings: Settings, ingest_running: bool) -> bool:
    record = JobStore(settings.db_path).get_by_slug(job_id)
    if record and record.status in ACTIVE_JOB_STATUSES:
        return True
    processing = contained_path(settings.processing_dir, job_id)
    if ingest_running and processing.is_dir():
        return True
    return False


def _remove_contained(path: Path, root: Path) -> bool:
    resolved = path.resolve()
    base = root.resolve()
    if resolved == base or base not in resolved.parents:
        raise CleanupError("Path escapes allowed directory")
    if resolved.is_dir():
        shutil.rmtree(resolved)
        return True
    if resolved.is_file():
        resolved.unlink()
        return True
    return False


def _inbox_artifacts(job_id: str, settings: Settings, source_path: str | None) -> list[Path]:
    found: list[Path] = []
    inbox = settings.inbox_dir.resolve()
    if source_path:
        source = Path(source_path)
        if _is_within(source, inbox) and source.exists():
            found.append(source)
            stem = source.with_suffix("")
            for sidecar in inbox.glob(f"{stem.name}.*"):
                if sidecar.is_file() and sidecar != source:
                    found.append(sidecar)
    if inbox.is_dir():
        for path in inbox.iterdir():
            if path.name.startswith(f"{job_id}.") or path.stem == job_id:
                found.append(path)
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in found:
        resolved = path.resolve()
        if resolved in seen:
            continue
        if not _is_within(resolved, inbox):
            raise CleanupError("Path escapes allowed directory")
        seen.add(resolved)
        unique.append(resolved)
    return unique


def delete_job(job_id: str, settings: Settings, *, ingest_running: bool = False) -> dict[str, Any]:
    slug = validate_job_id(job_id)
    store = JobStore(settings.db_path)
    record = store.get_by_slug(slug)
    ready = contained_path(settings.ready_dir, slug)
    processing = contained_path(settings.processing_dir, slug)
    publish = contained_path(settings.publish_dir, slug)
    if record is None and not ready.is_dir() and not processing.is_dir() and not publish.is_dir():
        raise FileNotFoundError(f"Unknown job {slug}")
    if _job_is_active(slug, settings, ingest_running):
        raise CleanupConflict("Cannot delete an active or in-progress job")

    removed: list[str] = []
    for folder, root in (
        (ready, settings.ready_dir),
        (processing, settings.processing_dir),
        (publish, settings.publish_dir),
    ):
        if folder.exists() and _remove_contained(folder, root):
            removed.append(str(folder))
    for artifact in _inbox_artifacts(slug, settings, record.source_path if record else None):
        if artifact.exists() and _remove_contained(artifact, settings.inbox_dir):
            removed.append(str(artifact))

    deleted_rows = store.delete_by_slug(slug)
    PublishStore(settings.db_path).delete_for_job(slug)
    return {
        "ok": True,
        "job_id": slug,
        "deleted_records": deleted_rows,
        "removed": removed,
    }
