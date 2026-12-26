"""Substack draft-bundle adapter. Live posting stays manual."""

from __future__ import annotations

from src.publishers.base import BasePublisher, PublishPacket, PublishResult, missing_media

SUBSTACK_TITLE_MAX = 120


class SubstackPublisher(BasePublisher):
    platform = "substack"
    credential_keys = ()

    def validate(self, packet: PublishPacket) -> list[str]:
        errors: list[str] = []
        if not packet.items:
            errors.append("substack packet has no items")
        for index, item in enumerate(packet.items, start=1):
            if item.kind != "draft":
                errors.append(f"substack item {index} must be a draft bundle")
            if item.media_path:
                missing = missing_media(item)
                if missing:
                    errors.append(missing)
            if not item.title:
                errors.append(f"substack item {index} is missing a title")
            if len(item.title) > SUBSTACK_TITLE_MAX:
                errors.append(f"substack item {index} title exceeds {SUBSTACK_TITLE_MAX} characters")
            if not item.caption:
                errors.append(f"substack item {index} is missing draft body copy")
        return errors

    def publish(self, packet: PublishPacket) -> PublishResult:
        errors = self.validate(packet)
        if errors:
            return PublishResult(
                status="failed",
                error="; ".join(errors),
                details={"mode": "live", "platform": self.platform},
            )
        return PublishResult(
            status="skipped",
            warnings=["Substack live publish is manual; use the staged draft bundle."],
            details={"mode": "live", "platform": self.platform},
        )
