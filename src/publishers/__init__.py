"""Platform publisher registry."""

from src.publishers.base import PublishPacket, PublishResult, Publisher
from src.publishers.linkedin import LinkedInPublisher
from src.publishers.meta_fb import MetaFacebookPublisher
from src.publishers.substack import SubstackPublisher
from src.publishers.tiktok import TikTokPublisher
from src.publishers.youtube import YouTubePublisher

PLATFORMS = ("youtube", "tiktok", "linkedin", "meta_fb", "substack")

_PUBLISHERS: dict[str, Publisher] = {
    "youtube": YouTubePublisher(),
    "tiktok": TikTokPublisher(),
    "linkedin": LinkedInPublisher(),
    "meta_fb": MetaFacebookPublisher(),
    "substack": SubstackPublisher(),
}


def get_publisher(platform: str) -> Publisher:
    try:
        return _PUBLISHERS[platform]
    except KeyError as exc:
        raise ValueError(f"Unknown platform {platform!r}. Use one of: {', '.join(PLATFORMS)}") from exc


__all__ = [
    "PLATFORMS",
    "PublishPacket",
    "PublishResult",
    "Publisher",
    "get_publisher",
]
