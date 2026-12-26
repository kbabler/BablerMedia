"""Shared publisher contract, packet models, and constraint helpers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

PublishStatus = Literal["dry_run", "published", "failed", "skipped"]
Privacy = Literal["private", "unlisted", "public"]


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def payload_hash_for(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def idempotency_key(job_slug: str, platform: str, payload_hash: str) -> str:
    return f"{job_slug}:{platform}:{payload_hash}"


@dataclass
class PublishItem:
    kind: str
    media_path: str
    title: str
    caption: str
    hashtags: list[str] = field(default_factory=list)
    privacy: Privacy = "private"
    width: int | None = None
    height: int | None = None
    duration_seconds: float | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "media_path": self.media_path,
            "title": self.title,
            "caption": self.caption,
            "hashtags": list(self.hashtags),
            "privacy": self.privacy,
            "width": self.width,
            "height": self.height,
            "duration_seconds": self.duration_seconds,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PublishItem:
        return cls(
            kind=str(data["kind"]),
            media_path=str(data["media_path"]),
            title=str(data.get("title") or ""),
            caption=str(data.get("caption") or ""),
            hashtags=[str(tag) for tag in data.get("hashtags") or []],
            privacy=data.get("privacy") or "private",
            width=data.get("width"),
            height=data.get("height"),
            duration_seconds=data.get("duration_seconds"),
            notes=str(data.get("notes") or ""),
        )


@dataclass
class PublishPacket:
    job_slug: str
    platform: str
    source_job_hash: str
    items: list[PublishItem]
    payload_hash: str = ""

    def unsigned_dict(self) -> dict[str, Any]:
        return {
            "job_slug": self.job_slug,
            "platform": self.platform,
            "source_job_hash": self.source_job_hash,
            "items": [item.to_dict() for item in self.items],
        }

    def refresh_hash(self) -> str:
        self.payload_hash = payload_hash_for(self.unsigned_dict())
        return self.payload_hash

    def to_dict(self) -> dict[str, Any]:
        payload = self.unsigned_dict()
        payload["payload_hash"] = self.payload_hash or self.refresh_hash()
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PublishPacket:
        packet = cls(
            job_slug=str(data["job_slug"]),
            platform=str(data["platform"]),
            source_job_hash=str(data.get("source_job_hash") or ""),
            items=[PublishItem.from_dict(item) for item in data.get("items") or []],
            payload_hash=str(data.get("payload_hash") or ""),
        )
        if not packet.payload_hash:
            packet.refresh_hash()
        return packet


@dataclass
class PublishResult:
    status: PublishStatus
    external_id: str | None = None
    external_url: str | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "external_id": self.external_id,
            "external_url": self.external_url,
            "warnings": list(self.warnings),
            "error": self.error,
            "details": dict(self.details),
        }


class Publisher(Protocol):
    platform: str

    def validate(self, packet: PublishPacket) -> list[str]:
        ...

    def dry_run(self, packet: PublishPacket) -> PublishResult:
        ...

    def publish(self, packet: PublishPacket) -> PublishResult:
        ...


def aspect_ratio(width: int | None, height: int | None) -> float | None:
    if not width or not height:
        return None
    return width / height


def is_vertical_9x16(width: int | None, height: int | None, tolerance: float = 0.03) -> bool:
    ratio = aspect_ratio(width, height)
    return ratio is not None and abs(ratio - (9 / 16)) <= tolerance


def is_landscape_16x9(width: int | None, height: int | None, tolerance: float = 0.03) -> bool:
    ratio = aspect_ratio(width, height)
    return ratio is not None and abs(ratio - (16 / 9)) <= tolerance


def resolve_media_path(media_path: str) -> Path:
    path = Path(media_path)
    if path.exists():
        return path
    from src.config import REPO_ROOT

    candidate = REPO_ROOT / media_path
    return candidate


def missing_media(item: PublishItem) -> str | None:
    if not item.media_path:
        return "Missing media file"
    path = resolve_media_path(item.media_path)
    if not path.exists():
        return f"Missing media file: {item.media_path}"
    return None


def credential_warnings(platform: str, required: dict[str, str | None]) -> list[str]:
    missing = [name for name, value in required.items() if not value]
    if not missing:
        return []
    return [f"{platform} credentials missing: {', '.join(missing)}"]


def credential_error(platform: str, required: dict[str, str | None]) -> str | None:
    warnings = credential_warnings(platform, required)
    return warnings[0] if warnings else None


class BasePublisher:
    platform: str
    credential_keys: tuple[str, ...] = ()

    def credentials(self) -> dict[str, str | None]:
        import os

        return {key: os.getenv(key) or None for key in self.credential_keys}

    def validate(self, packet: PublishPacket) -> list[str]:
        raise NotImplementedError

    def dry_run(self, packet: PublishPacket) -> PublishResult:
        constraint_errors = self.validate(packet)
        warnings = list(constraint_errors)
        warnings.extend(credential_warnings(self.platform, self.credentials()))
        if constraint_errors:
            return PublishResult(
                status="failed",
                warnings=warnings,
                error="; ".join(constraint_errors),
                details={"mode": "dry_run", "platform": self.platform},
            )
        return PublishResult(
            status="dry_run",
            external_id=f"dry-run:{self.platform}:{packet.payload_hash[:12]}",
            external_url=None,
            warnings=warnings,
            details={
                "mode": "dry_run",
                "platform": self.platform,
                "item_count": len(packet.items),
            },
        )

    def publish(self, packet: PublishPacket) -> PublishResult:
        errors = self.validate(packet)
        cred_error = credential_error(self.platform, self.credentials())
        if cred_error:
            errors.append(cred_error)
        if errors:
            return PublishResult(
                status="failed",
                warnings=[],
                error="; ".join(errors),
                details={"mode": "live", "platform": self.platform},
            )
        return PublishResult(
            status="failed",
            error=(
                f"Live {self.platform} publish is gated. Dry-run first, then supply "
                "credentials in the environment before enabling a live adapter."
            ),
            details={"mode": "live", "platform": self.platform},
        )
