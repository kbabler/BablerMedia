"""SQLite job tracker keyed by source content hash."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def job_slug_for(path: Path, content_hash: str) -> str:
    stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in path.stem).strip("_")
    stem = stem or "clip"
    return f"{stem}_{content_hash[:8]}"


@dataclass
class JobRecord:
    content_hash: str
    source_path: str
    job_slug: str
    brand: str
    status: str
    error: str | None
    created_at: str
    updated_at: str


class JobStore:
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
                CREATE TABLE IF NOT EXISTS jobs (
                    content_hash TEXT PRIMARY KEY,
                    source_path TEXT NOT NULL,
                    job_slug TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def get(self, content_hash: str) -> JobRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE content_hash = ?",
                (content_hash,),
            ).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(self) -> list[JobRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY updated_at DESC, job_slug"
            ).fetchall()
        return [self._row_to_job(row) for row in rows]

    def get_by_slug(self, job_slug: str) -> JobRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_slug = ? ORDER BY updated_at DESC LIMIT 1",
                (job_slug,),
            ).fetchone()
        return self._row_to_job(row) if row else None

    def should_skip(self, content_hash: str) -> bool:
        job = self.get(content_hash)
        return job is not None and job.status == "completed"

    def upsert_processing(self, content_hash: str, source_path: Path, job_slug: str, brand: str) -> JobRecord:
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (content_hash, source_path, job_slug, brand, status, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'processing', NULL, ?, ?)
                ON CONFLICT(content_hash) DO UPDATE SET
                    source_path = excluded.source_path,
                    job_slug = excluded.job_slug,
                    brand = excluded.brand,
                    status = 'processing',
                    error = NULL,
                    updated_at = excluded.updated_at
                """,
                (content_hash, str(source_path), job_slug, brand, now, now),
            )
        job = self.get(content_hash)
        assert job is not None
        return job

    def mark_completed(self, content_hash: str) -> None:
        self._set_status(content_hash, "completed", None)

    def mark_failed(self, content_hash: str, error: str) -> None:
        self._set_status(content_hash, "failed", error)

    def _set_status(self, content_hash: str, status: str, error: str | None) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = ?, error = ?, updated_at = ?
                WHERE content_hash = ?
                """,
                (status, error, utc_now(), content_hash),
            )

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            content_hash=row["content_hash"],
            source_path=row["source_path"],
            job_slug=row["job_slug"],
            brand=row["brand"],
            status=row["status"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
