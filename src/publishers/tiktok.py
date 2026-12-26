"""TikTok 9:16 dry-run adapter."""

from __future__ import annotations

from src.publishers.base import BasePublisher, PublishPacket, is_vertical_9x16, missing_media

TIKTOK_CAPTION_MAX = 2200
TIKTOK_HASHTAG_MAX = 8
TIKTOK_MAX_SECONDS = 180


class TikTokPublisher(BasePublisher):
    platform = "tiktok"
    credential_keys = ("TIKTOK_ACCESS_TOKEN",)

    def validate(self, packet: PublishPacket) -> list[str]:
        errors: list[str] = []
        if not packet.items:
            errors.append("tiktok packet has no items")
        for index, item in enumerate(packet.items, start=1):
            missing = missing_media(item)
            if missing:
                errors.append(missing)
            if item.kind != "short":
                errors.append(f"tiktok item {index} must be a 9:16 short")
            if not is_vertical_9x16(item.width, item.height):
                errors.append(f"tiktok item {index} must be 9:16")
            caption = item.caption
            if item.hashtags:
                caption = f"{caption} {' '.join('#' + tag.lstrip('#') for tag in item.hashtags)}".strip()
            if len(caption) > TIKTOK_CAPTION_MAX:
                errors.append(f"tiktok item {index} caption exceeds {TIKTOK_CAPTION_MAX} characters")
            if len(item.hashtags) > TIKTOK_HASHTAG_MAX:
                errors.append(f"tiktok item {index} has more than {TIKTOK_HASHTAG_MAX} hashtags")
            if item.duration_seconds is not None and item.duration_seconds > TIKTOK_MAX_SECONDS:
                errors.append(f"tiktok item {index} exceeds {TIKTOK_MAX_SECONDS} seconds")
        return errors
