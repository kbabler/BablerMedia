"""Substack draft-bundle adapter. Live posting stays manual."""

from __future__ import annotations

from pathlib import Path

from src.publishers.base import BasePublisher, PublishPacket, PublishResult, missing_media
from src.timeline import EditPlan, SocialPack

SUBSTACK_TITLE_MAX = 120


def format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def _hashtag_footer(tags: list[str]) -> str:
    formatted = []
    for tag in tags:
        cleaned = tag.strip().lstrip("#")
        if cleaned:
            formatted.append(f"#{cleaned}")
    return " ".join(formatted)


def _primary_title(plan: EditPlan, fallback: str) -> str:
    if plan.social_pack.titles:
        return plan.social_pack.titles[0]
    if plan.vertical_clips:
        return plan.vertical_clips[0].title
    return fallback


def _media_name(media_path: str) -> str:
    return Path(media_path).name if media_path else ""


def _newsletter_present(pack: SocialPack) -> bool:
    newsletter = pack.newsletter
    if newsletter is None:
        return False
    return bool(newsletter.synopsis.strip() or newsletter.takeaways or newsletter.pull_quotes)


def _highlights(plan: EditPlan) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for value in [
        *plan.social_pack.captions,
        *(clip.hook for clip in plan.vertical_clips),
    ]:
        text = value.strip()
        if text and text not in seen:
            seen.add(text)
            items.append(text)
    return items


def render_substack_draft(plan: EditPlan, media_path: str = "", job_slug: str = "") -> str:
    pack = plan.social_pack
    title = _primary_title(plan, job_slug or "Untitled")
    lines = [f"# {title}", ""]
    media_name = _media_name(media_path)

    if _newsletter_present(pack):
        newsletter = pack.newsletter
        assert newsletter is not None
        if newsletter.synopsis.strip():
            lines.append(newsletter.synopsis.strip())
            lines.append("")
        if newsletter.takeaways:
            lines.append("## Key Takeaways")
            lines.extend(f"* {item.strip()}" for item in newsletter.takeaways if item.strip())
            lines.append("")
        if newsletter.pull_quotes:
            lines.append("## Pull-Quotes")
            for item in newsletter.pull_quotes:
                quote = item.quote.strip().strip('"')
                stamp = format_timestamp(item.start)
                lines.append(f'> "{quote}" — `{stamp}`')
                lines.append("")
            if lines[-1] == "":
                lines.pop()
            lines.append("")
        lines.append("---")
        lines.append("")
    else:
        description = pack.description.strip()
        if description:
            lines.append(description)
            lines.append("")
        highlights = _highlights(plan)
        if highlights:
            lines.append("## Post Notes / Highlights")
            lines.extend(f"* {item}" for item in highlights)
            lines.append("")

    if media_name:
        lines.append(f"**Media:** `{media_name}`")
    footer = _hashtag_footer(pack.hashtags)
    if footer:
        if media_name:
            lines.append("")
        lines.append(footer)
    return "\n".join(lines).rstrip() + "\n"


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
