"""YouTube Shorts and long-form dry-run adapter."""

from __future__ import annotations

from src.publishers.base import (
    BasePublisher,
    PublishPacket,
    is_landscape_16x9,
    is_vertical_9x16,
    missing_media,
)

YOUTUBE_TITLE_MAX = 100
YOUTUBE_DESCRIPTION_MAX = 5000
YOUTUBE_HASHTAG_MAX = 15
YOUTUBE_SHORT_MAX_SECONDS = 180


class YouTubePublisher(BasePublisher):
    platform = "youtube"
    credential_keys = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")

    def validate(self, packet: PublishPacket) -> list[str]:
        errors: list[str] = []
        if not packet.items:
            errors.append("youtube packet has no items")
        for index, item in enumerate(packet.items, start=1):
            missing = missing_media(item)
            if missing:
                errors.append(missing)
            if len(item.title) > YOUTUBE_TITLE_MAX:
                errors.append(f"youtube item {index} title exceeds {YOUTUBE_TITLE_MAX} characters")
            if len(item.caption) > YOUTUBE_DESCRIPTION_MAX:
                errors.append(
                    f"youtube item {index} description exceeds {YOUTUBE_DESCRIPTION_MAX} characters"
                )
            if len(item.hashtags) > YOUTUBE_HASHTAG_MAX:
                errors.append(f"youtube item {index} has more than {YOUTUBE_HASHTAG_MAX} hashtags")
            if item.privacy not in {"private", "unlisted", "public"}:
                errors.append(f"youtube item {index} has invalid privacy {item.privacy!r}")
            if item.kind == "short":
                if not is_vertical_9x16(item.width, item.height):
                    errors.append(f"youtube short {index} must be 9:16")
                if item.duration_seconds is not None and item.duration_seconds > YOUTUBE_SHORT_MAX_SECONDS:
                    errors.append(
                        f"youtube short {index} exceeds {YOUTUBE_SHORT_MAX_SECONDS} seconds"
                    )
            elif item.kind == "longform":
                if not is_landscape_16x9(item.width, item.height):
                    errors.append(f"youtube long-form {index} must be 16:9")
            else:
                errors.append(f"youtube item {index} has unsupported kind {item.kind!r}")
        return errors
