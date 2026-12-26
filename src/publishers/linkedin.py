"""LinkedIn hero or vertical dry-run adapter."""

from __future__ import annotations

from src.publishers.base import (
    BasePublisher,
    PublishPacket,
    is_landscape_16x9,
    is_vertical_9x16,
    missing_media,
)

LINKEDIN_COMMENTARY_MAX = 3000
LINKEDIN_HASHTAG_MAX = 5


class LinkedInPublisher(BasePublisher):
    platform = "linkedin"
    credential_keys = ("LINKEDIN_ACCESS_TOKEN",)

    def validate(self, packet: PublishPacket) -> list[str]:
        errors: list[str] = []
        if not packet.items:
            errors.append("linkedin packet has no items")
        for index, item in enumerate(packet.items, start=1):
            missing = missing_media(item)
            if missing:
                errors.append(missing)
            vertical = is_vertical_9x16(item.width, item.height)
            landscape = is_landscape_16x9(item.width, item.height)
            if not vertical and not landscape:
                errors.append(f"linkedin item {index} must be 16:9 or 9:16")
            if len(item.caption) > LINKEDIN_COMMENTARY_MAX:
                errors.append(
                    f"linkedin item {index} commentary exceeds {LINKEDIN_COMMENTARY_MAX} characters"
                )
            if len(item.hashtags) > LINKEDIN_HASHTAG_MAX:
                errors.append(f"linkedin item {index} has more than {LINKEDIN_HASHTAG_MAX} hashtags")
        return errors
