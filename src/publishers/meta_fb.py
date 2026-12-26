"""Meta Facebook Reels dry-run adapter."""

from __future__ import annotations

from src.publishers.base import BasePublisher, PublishPacket, is_vertical_9x16, missing_media

META_CAPTION_MAX = 2200
META_HASHTAG_MAX = 30
META_REEL_MAX_SECONDS = 90


class MetaFacebookPublisher(BasePublisher):
    platform = "meta_fb"
    credential_keys = ("META_ACCESS_TOKEN",)

    def validate(self, packet: PublishPacket) -> list[str]:
        errors: list[str] = []
        if not packet.items:
            errors.append("meta_fb packet has no items")
        for index, item in enumerate(packet.items, start=1):
            missing = missing_media(item)
            if missing:
                errors.append(missing)
            if item.kind != "reel":
                errors.append(f"meta_fb item {index} must be a reel")
            if not is_vertical_9x16(item.width, item.height):
                errors.append(f"meta_fb item {index} reel must be 9:16")
            if len(item.caption) > META_CAPTION_MAX:
                errors.append(f"meta_fb item {index} caption exceeds {META_CAPTION_MAX} characters")
            if len(item.hashtags) > META_HASHTAG_MAX:
                errors.append(f"meta_fb item {index} has more than {META_HASHTAG_MAX} hashtags")
            if item.duration_seconds is not None and item.duration_seconds > META_REEL_MAX_SECONDS:
                errors.append(f"meta_fb item {index} exceeds {META_REEL_MAX_SECONDS} seconds")
        return errors
