"""Approval-first publish queue, packet staging, and SQLite state machine."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from src.db import JobStore, utc_now
from src.media_probe import probe_media
from src.publishers import PLATFORMS, get_publisher
from src.publishers.base import (
    PublishItem,
    PublishPacket,
    PublishResult,
    canonical_json,
    idempotency_key,
)
from src.publishers.substack import render_substack_draft
from src.timeline import EditPlan

PUBLISH_STATUSES = (
    "pending_approval",
    "approved",
    "dry_run",
    "published",
    "failed",
    "skipped",
)

ALLOWED_TRANSITIONS = {
    "pending_approval": {"approved", "skipped"},
    "approved": {"dry_run", "published", "failed", "skipped"},
    "dry_run": {"dry_run", "published", "failed", "skipped"},
    "published": set(),
    "failed": {"approved", "skipped"},
    "skipped": set(),
}


class PublishStateError(ValueError):
    """Raised when a publish job cannot move to the requested state."""


@dataclass
class PublishJobRecord:
    id: int
    job_slug: str
    platform: str
    payload_hash: str
    idempotency_key: str
    status: str
    packet_path: str
    source_job_hash: str
    error: str | None
    external_id: str | None
    external_url: str | None
    created_at: str
    updated_at: str


@dataclass
class ReadyJob:
    job_slug: str
    folder: Path
    plan: EditPlan
    source_job_hash: str
    verticals: list[Path]
    hero: Path | None
    master: Path | None
    notes: str


class PublishStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS publish_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_slug TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    packet_path TEXT NOT NULL,
                    source_job_hash TEXT NOT NULL,
                    error TEXT,
                    external_id TEXT,
                    external_url TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def delete_for_job(self, job_slug: str) -> int:
        with self._connect() as conn:
            deleted = conn.execute("DELETE FROM publish_jobs WHERE job_slug = ?", (job_slug,)).rowcount
        return int(deleted or 0)

    def get_by_key(self, key: str) -> PublishJobRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM publish_jobs WHERE idempotency_key = ?",
                (key,),
            ).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(
        self,
        job_slug: str | None = None,
        statuses: Iterable[str] | None = None,
    ) -> list[PublishJobRecord]:
        clauses: list[str] = []
        params: list[str] = []
        if job_slug:
            clauses.append("job_slug = ?")
            params.append(job_slug)
        if statuses:
            status_list = list(statuses)
            placeholders = ", ".join("?" for _ in status_list)
            clauses.append(f"status IN ({placeholders})")
            params.extend(status_list)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM publish_jobs {where} ORDER BY job_slug, platform, id",
                params,
            ).fetchall()
        return [self._row_to_job(row) for row in rows]

    def upsert_pending(self, packet: PublishPacket, packet_path: Path) -> PublishJobRecord:
        key = idempotency_key(packet.job_slug, packet.platform, packet.payload_hash)
        existing = self.get_by_key(key)
        if existing is not None:
            return existing
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO publish_jobs (
                    job_slug, platform, payload_hash, idempotency_key, status, packet_path,
                    source_job_hash, error, external_id, external_url, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 'pending_approval', ?, ?, NULL, NULL, NULL, ?, ?)
                """,
                (
                    packet.job_slug,
                    packet.platform,
                    packet.payload_hash,
                    key,
                    str(packet_path),
                    packet.source_job_hash,
                    now,
                    now,
                ),
            )
        job = self.get_by_key(key)
        assert job is not None
        return job

    def transition(
        self,
        record: PublishJobRecord,
        status: str,
        *,
        error: str | None = None,
        external_id: str | None = None,
        external_url: str | None = None,
    ) -> PublishJobRecord:
        if status not in PUBLISH_STATUSES:
            raise PublishStateError(f"Unknown publish status {status!r}")
        allowed = ALLOWED_TRANSITIONS[record.status]
        if status != record.status and status not in allowed:
            raise PublishStateError(
                f"Cannot move {record.idempotency_key} from {record.status} to {status}"
            )
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE publish_jobs
                SET status = ?, error = ?, external_id = ?, external_url = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    error,
                    external_id if external_id is not None else record.external_id,
                    external_url if external_url is not None else record.external_url,
                    utc_now(),
                    record.id,
                ),
            )
        updated = self.get_by_key(record.idempotency_key)
        assert updated is not None
        return updated

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> PublishJobRecord:
        return PublishJobRecord(
            id=row["id"],
            job_slug=row["job_slug"],
            platform=row["platform"],
            payload_hash=row["payload_hash"],
            idempotency_key=row["idempotency_key"],
            status=row["status"],
            packet_path=row["packet_path"],
            source_job_hash=row["source_job_hash"],
            error=row["error"],
            external_id=row["external_id"],
            external_url=row["external_url"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )


def _media_meta(path: Path) -> tuple[int, int, float]:
    info = probe_media(path)
    return info.width, info.height, info.duration_seconds


def _media_ref(path: Path) -> str:
    return str(path.resolve())


def load_ready_job(ready_dir: Path, job_slug: str, db_path: Path, repo_root: Path) -> ReadyJob:
    folder = ready_dir / job_slug
    if not folder.is_dir():
        raise FileNotFoundError(f"Ready job not found: {folder}")
    plan_path = folder / "edit_plan.json"
    if not plan_path.exists():
        raise FileNotFoundError(f"Missing edit_plan.json in {folder}")
    plan = EditPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
    store = JobStore(db_path)
    record = store.get_by_slug(job_slug)
    source_job_hash = record.content_hash if record else job_slug.rsplit("_", 1)[-1]
    notes = ""
    social_path = folder / "social_copy.md"
    if social_path.exists():
        notes = social_path.read_text(encoding="utf-8")
    verticals = sorted(folder.glob(f"{job_slug}_vertical_*.mp4"))
    hero = next(iter(sorted(folder.glob(f"{job_slug}_HERO.mp4"))), None)
    master = next(iter(sorted(folder.glob(f"{job_slug}_MASTER.mp4"))), None)
    return ReadyJob(
        job_slug=job_slug,
        folder=folder,
        plan=plan,
        source_job_hash=source_job_hash,
        verticals=verticals,
        hero=hero,
        master=master,
        notes=notes,
    )


def _title_for(plan: EditPlan, index: int, fallback: str) -> str:
    titles = plan.social_pack.titles
    if titles:
        return titles[min(index, len(titles) - 1)]
    if plan.vertical_clips and index < len(plan.vertical_clips):
        return plan.vertical_clips[index].title
    return fallback


def _caption_for(plan: EditPlan, index: int) -> str:
    captions = plan.social_pack.captions
    if captions:
        return captions[min(index, len(captions) - 1)]
    if plan.social_pack.description:
        return plan.social_pack.description
    if plan.vertical_clips and index < len(plan.vertical_clips):
        return plan.vertical_clips[index].hook
    return ""


def _item_from_media(
    path: Path,
    *,
    kind: str,
    title: str,
    caption: str,
    hashtags: list[str],
    repo_root: Path,
    notes: str = "",
    privacy: str = "private",
) -> PublishItem:
    width, height, duration = _media_meta(path)
    return PublishItem(
        kind=kind,
        media_path=_media_ref(path),
        title=title,
        caption=caption,
        hashtags=list(hashtags),
        privacy=privacy,  # type: ignore[arg-type]
        width=width,
        height=height,
        duration_seconds=duration,
        notes=notes,
    )


def build_platform_packet(job: ReadyJob, platform: str, repo_root: Path) -> PublishPacket:
    pack = job.plan.social_pack
    hashtags = [tag.lstrip("#") for tag in pack.hashtags]
    items: list[PublishItem] = []
    longform = job.hero or job.master

    if platform == "youtube":
        for index, path in enumerate(job.verticals):
            items.append(
                _item_from_media(
                    path,
                    kind="short",
                    title=_title_for(job.plan, index, path.stem),
                    caption=_caption_for(job.plan, index),
                    hashtags=hashtags,
                    repo_root=repo_root,
                )
            )
        if longform is not None:
            items.append(
                _item_from_media(
                    longform,
                    kind="longform",
                    title=_title_for(job.plan, 0, job.job_slug),
                    caption=pack.description or _caption_for(job.plan, 0),
                    hashtags=hashtags,
                    repo_root=repo_root,
                )
            )
    elif platform == "tiktok":
        for index, path in enumerate(job.verticals):
            hook = ""
            if index < len(job.plan.vertical_clips):
                hook = job.plan.vertical_clips[index].hook
            caption = hook or _caption_for(job.plan, index)
            items.append(
                _item_from_media(
                    path,
                    kind="short",
                    title=_title_for(job.plan, index, path.stem),
                    caption=caption,
                    hashtags=hashtags[:8],
                    repo_root=repo_root,
                )
            )
    elif platform == "linkedin":
        source = longform or (job.verticals[0] if job.verticals else None)
        if source is not None:
            summary = pack.description or _caption_for(job.plan, 0)
            items.append(
                _item_from_media(
                    source,
                    kind="hero" if longform is not None else "short",
                    title=_title_for(job.plan, 0, job.job_slug),
                    caption=summary,
                    hashtags=hashtags[:5],
                    repo_root=repo_root,
                )
            )
    elif platform == "meta_fb":
        for index, path in enumerate(job.verticals):
            items.append(
                _item_from_media(
                    path,
                    kind="reel",
                    title=_title_for(job.plan, index, path.stem),
                    caption=_caption_for(job.plan, index),
                    hashtags=hashtags,
                    repo_root=repo_root,
                )
            )
    elif platform == "substack":
        media = longform or (job.verticals[0] if job.verticals else None)
        media_path = _media_ref(media) if media else ""
        items.append(
            PublishItem(
                kind="draft",
                media_path=media_path,
                title=_title_for(job.plan, 0, job.job_slug),
                caption=render_substack_draft(job.plan, media_path, job.job_slug),
                hashtags=hashtags,
                privacy="private",
                notes=job.notes,
            )
        )
        if media is not None:
            width, height, duration = _media_meta(media)
            items[0].width = width
            items[0].height = height
            items[0].duration_seconds = duration
    else:
        raise ValueError(f"Unknown platform {platform!r}")

    packet = PublishPacket(
        job_slug=job.job_slug,
        platform=platform,
        source_job_hash=job.source_job_hash,
        items=items,
    )
    packet.refresh_hash()
    return packet


def packet_dir(publish_dir: Path, job_slug: str, platform: str) -> Path:
    return publish_dir / job_slug / platform


def write_packet(packet: PublishPacket, publish_dir: Path) -> Path:
    folder = packet_dir(publish_dir, packet.job_slug, packet.platform)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "packet.json"
    path.write_text(json.dumps(packet.to_dict(), indent=2) + "\n", encoding="utf-8")
    if packet.platform == "substack" and packet.items:
        draft = folder / "draft.md"
        item = packet.items[0]
        draft.write_text(item.caption.rstrip() + "\n", encoding="utf-8")
    return path


def write_receipt(packet: PublishPacket, result: PublishResult, publish_dir: Path, mode: str) -> Path:
    folder = packet_dir(publish_dir, packet.job_slug, packet.platform)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "receipt.json"
    payload = {
        "job_slug": packet.job_slug,
        "platform": packet.platform,
        "payload_hash": packet.payload_hash,
        "source_job_hash": packet.source_job_hash,
        "mode": mode,
        "result": result.to_dict(),
        "items": [item.to_dict() for item in packet.items],
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def queue_job(
    job_slug: str,
    *,
    ready_dir: Path,
    publish_dir: Path,
    db_path: Path,
    repo_root: Path,
    platforms: Iterable[str] | None = None,
) -> list[PublishJobRecord]:
    job = load_ready_job(ready_dir, job_slug, db_path, repo_root)
    store = PublishStore(db_path)
    selected = list(platforms) if platforms else list(PLATFORMS)
    records: list[PublishJobRecord] = []
    for platform in selected:
        packet = build_platform_packet(job, platform, repo_root)
        path = write_packet(packet, publish_dir)
        records.append(store.upsert_pending(packet, path))
    return records


def approve_job(
    job_slug: str,
    platforms: Iterable[str],
    *,
    db_path: Path,
) -> list[PublishJobRecord]:
    store = PublishStore(db_path)
    approved: list[PublishJobRecord] = []
    wanted = list(platforms)
    if not wanted:
        raise PublishStateError("Approve at least one platform")
    for platform in wanted:
        matches = [
            record
            for record in store.list_jobs(job_slug)
            if record.platform == platform
        ]
        if not matches:
            raise PublishStateError(f"No queued packet for {job_slug} on {platform}")
        record = matches[-1]
        if record.status == "approved":
            approved.append(record)
            continue
        approved.append(store.transition(record, "approved"))
    return approved


def _load_packet(record: PublishJobRecord) -> PublishPacket:
    path = Path(record.packet_path)
    return PublishPacket.from_dict(json.loads(path.read_text(encoding="utf-8")))


def run_queue(
    *,
    db_path: Path,
    publish_dir: Path,
    dry_run: bool = True,
    job_slug: str | None = None,
) -> list[tuple[PublishJobRecord, PublishResult]]:
    store = PublishStore(db_path)
    runnable = store.list_jobs(job_slug, statuses=("approved", "dry_run") if dry_run else ("approved", "dry_run"))
    results: list[tuple[PublishJobRecord, PublishResult]] = []
    pending = store.list_jobs(job_slug, statuses=("pending_approval",))
    if pending and not runnable:
        names = ", ".join(f"{row.job_slug}/{row.platform}" for row in pending)
        raise PublishStateError(f"Publish blocked until approval: {names}")

    for record in runnable:
        if record.status == "published":
            continue
        packet = _load_packet(record)
        publisher = get_publisher(record.platform)
        if dry_run:
            result = publisher.dry_run(packet)
            write_receipt(packet, result, publish_dir, "dry_run")
            next_status = "dry_run" if result.status == "dry_run" else "failed"
            updated = store.transition(
                record,
                next_status,
                error=result.error,
                external_id=result.external_id,
                external_url=result.external_url,
            )
        else:
            if record.status not in {"approved", "dry_run"}:
                raise PublishStateError(
                    f"Live publish blocked for {record.idempotency_key} in state {record.status}"
                )
            result = publisher.publish(packet)
            write_receipt(packet, result, publish_dir, "live")
            next_status = result.status if result.status in {"published", "failed", "skipped"} else "failed"
            updated = store.transition(
                record,
                next_status,
                error=result.error,
                external_id=result.external_id,
                external_url=result.external_url,
            )
        results.append((updated, result))
    return results


def assert_no_secrets(payload: dict) -> None:
    blob = canonical_json(payload).lower()
    for needle in ("access_token", "refresh_token", "client_secret", "api_key", "password"):
        if needle in blob:
            raise ValueError(f"Publish payload must not contain secret field {needle}")
