import json
import shutil
from pathlib import Path

import pytest

from src.db import JobStore
from src.ffmpeg_cmd import run_cmd
from src.publish_queue import (
    PublishStateError,
    PublishStore,
    approve_job,
    queue_job,
    run_queue,
)
from src.publishers.base import PublishItem, PublishPacket
from src.publishers.linkedin import LinkedInPublisher
from src.publishers.meta_fb import MetaFacebookPublisher
from src.publishers.substack import SubstackPublisher
from src.publishers.tiktok import TikTokPublisher
from src.publishers.youtube import YouTubePublisher
from src.timeline import EditPlan

FFMPEG = shutil.which("ffmpeg")
REPO_ROOT = Path(__file__).resolve().parent.parent
FRONTPORCH = REPO_ROOT / "03_ready" / "frontporch_123a555e"


def _write_plan(folder: Path, job_slug: str) -> None:
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 2.0, "reason": "Hook"}],
            "vertical_clips": [
                {"start": 0.0, "end": 2.0, "title": "Hook clip", "hook": "Watch this first."}
            ],
            "social_pack": {
                "titles": ["Front Porch Hook"],
                "captions": ["A short caption for the independent movement."],
                "hashtags": ["IndependentMovement", "Nonpartisan"],
                "description": "Executive summary for the publish packet.",
            },
        }
    )
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "edit_plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    (folder / "social_copy.md").write_text("# Social copy\n\nNotes excerpt.\n", encoding="utf-8")
    (folder / f"{job_slug}_vertical_01.mp4").write_bytes(b"placeholder")
    (folder / f"{job_slug}_HERO.mp4").write_bytes(b"placeholder")


def _make_video(path: Path, width: int, height: int, duration: float = 1.0) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={width}x{height}:d={duration}:r=30",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={duration}",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ]
    )


def _packet(platform: str, item: PublishItem) -> PublishPacket:
    packet = PublishPacket(
        job_slug="demo_job",
        platform=platform,
        source_job_hash="abc123",
        items=[item],
    )
    packet.refresh_hash()
    return packet


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to probe publish media")
def test_queue_starts_pending_and_blocks_unapproved_publish(tmp_path: Path):
    job_slug = "demo_job"
    ready = tmp_path / "ready"
    folder = ready / job_slug
    _write_plan(folder, job_slug)
    _make_video(folder / f"{job_slug}_vertical_01.mp4", 1080, 1920)
    _make_video(folder / f"{job_slug}_HERO.mp4", 1920, 1080)
    db_path = tmp_path / "jobs.sqlite"
    JobStore(db_path)

    records = queue_job(
        job_slug,
        ready_dir=ready,
        publish_dir=tmp_path / "publish",
        db_path=db_path,
        repo_root=tmp_path,
        platforms=["youtube", "linkedin"],
    )
    assert {record.status for record in records} == {"pending_approval"}
    with pytest.raises(PublishStateError, match="blocked until approval"):
        run_queue(db_path=db_path, publish_dir=tmp_path / "publish", dry_run=True)


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to probe publish media")
def test_approve_dry_run_is_idempotent_and_does_not_duplicate(tmp_path: Path):
    job_slug = "demo_job"
    ready = tmp_path / "ready"
    folder = ready / job_slug
    _write_plan(folder, job_slug)
    _make_video(folder / f"{job_slug}_vertical_01.mp4", 1080, 1920)
    _make_video(folder / f"{job_slug}_HERO.mp4", 1920, 1080)
    db_path = tmp_path / "jobs.sqlite"
    publish_dir = tmp_path / "publish"
    JobStore(db_path)

    first = queue_job(
        job_slug,
        ready_dir=ready,
        publish_dir=publish_dir,
        db_path=db_path,
        repo_root=tmp_path,
        platforms=["youtube"],
    )
    second = queue_job(
        job_slug,
        ready_dir=ready,
        publish_dir=publish_dir,
        db_path=db_path,
        repo_root=tmp_path,
        platforms=["youtube"],
    )
    assert first[0].id == second[0].id
    approve_job(job_slug, ["youtube"], db_path=db_path)
    run_queue(db_path=db_path, publish_dir=publish_dir, dry_run=True, job_slug=job_slug)
    receipt = (publish_dir / job_slug / "youtube" / "receipt.json").read_text(encoding="utf-8")
    run_queue(db_path=db_path, publish_dir=publish_dir, dry_run=True, job_slug=job_slug)
    again = (publish_dir / job_slug / "youtube" / "receipt.json").read_text(encoding="utf-8")
    assert receipt == again
    store = PublishStore(db_path)
    rows = store.list_jobs(job_slug)
    assert len(rows) == 1
    assert rows[0].status == "dry_run"
    packet = json.loads((publish_dir / job_slug / "youtube" / "packet.json").read_text(encoding="utf-8"))
    blob = json.dumps(packet).lower()
    assert "access_token" not in blob
    assert "client_secret" not in blob


def test_youtube_rejects_landscape_short(tmp_path: Path):
    media = tmp_path / "wide.mp4"
    media.write_bytes(b"fake")
    packet = _packet(
        "youtube",
        PublishItem(
            kind="short",
            media_path=str(media),
            title="Wide short",
            caption="Nope",
            width=1920,
            height=1080,
            duration_seconds=12,
        ),
    )
    errors = YouTubePublisher().validate(packet)
    assert any("9:16" in error for error in errors)


def test_tiktok_rejects_long_caption(tmp_path: Path):
    media = tmp_path / "vertical.mp4"
    media.write_bytes(b"fake")
    packet = _packet(
        "tiktok",
        PublishItem(
            kind="short",
            media_path=str(media),
            title="Hook",
            caption="x" * 2201,
            width=1080,
            height=1920,
            duration_seconds=12,
        ),
    )
    errors = TikTokPublisher().validate(packet)
    assert any("caption exceeds" in error for error in errors)


def test_linkedin_accepts_hero_and_rejects_square(tmp_path: Path):
    media = tmp_path / "hero.mp4"
    media.write_bytes(b"fake")
    good = _packet(
        "linkedin",
        PublishItem(
            kind="hero",
            media_path=str(media),
            title="Summary",
            caption="Executive summary",
            width=1920,
            height=1080,
        ),
    )
    assert LinkedInPublisher().validate(good) == []
    bad = _packet(
        "linkedin",
        PublishItem(
            kind="hero",
            media_path=str(media),
            title="Summary",
            caption="Executive summary",
            width=1080,
            height=1080,
        ),
    )
    assert any("16:9 or 9:16" in error for error in LinkedInPublisher().validate(bad))


def test_meta_rejects_long_reel(tmp_path: Path):
    media = tmp_path / "reel.mp4"
    media.write_bytes(b"fake")
    packet = _packet(
        "meta_fb",
        PublishItem(
            kind="reel",
            media_path=str(media),
            title="Reel",
            caption="Caption",
            width=1080,
            height=1920,
            duration_seconds=120,
        ),
    )
    errors = MetaFacebookPublisher().validate(packet)
    assert any("exceeds 90 seconds" in error for error in errors)


def test_substack_requires_draft_copy(tmp_path: Path):
    media = tmp_path / "hero.mp4"
    media.write_bytes(b"fake")
    packet = _packet(
        "substack",
        PublishItem(
            kind="draft",
            media_path=str(media),
            title="Draft",
            caption="",
        ),
    )
    errors = SubstackPublisher().validate(packet)
    assert any("draft body" in error for error in errors)


def test_live_publish_fails_without_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    media = tmp_path / "vertical.mp4"
    media.write_bytes(b"fake")
    monkeypatch.delenv("TIKTOK_ACCESS_TOKEN", raising=False)
    packet = _packet(
        "tiktok",
        PublishItem(
            kind="short",
            media_path=str(media),
            title="Hook",
            caption="Short caption",
            width=1080,
            height=1920,
            duration_seconds=8,
        ),
    )
    result = TikTokPublisher().publish(packet)
    assert result.status == "failed"
    assert result.error is not None
    assert "credentials missing" in result.error


@pytest.mark.skipif(not FRONTPORCH.exists(), reason="frontporch ready outputs are required")
@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg is required to probe publish media")
def test_frontporch_dry_run_without_network(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def _blocked(*_args, **_kwargs):
        raise AssertionError("publish dry-run must not open network connections")

    monkeypatch.setattr("socket.create_connection", _blocked)
    db_path = tmp_path / "jobs.sqlite"
    publish_dir = tmp_path / "publish"
    JobStore(db_path)
    records = queue_job(
        "frontporch_123a555e",
        ready_dir=FRONTPORCH.parent,
        publish_dir=publish_dir,
        db_path=db_path,
        repo_root=REPO_ROOT,
    )
    assert len(records) == 5
    assert all(record.status == "pending_approval" for record in records)
    approve_job(
        "frontporch_123a555e",
        ["youtube", "tiktok", "linkedin", "meta_fb", "substack"],
        db_path=db_path,
    )
    results = run_queue(
        db_path=db_path,
        publish_dir=publish_dir,
        dry_run=True,
        job_slug="frontporch_123a555e",
    )
    assert len(results) == 5
    assert all(result.status == "dry_run" for _, result in results)
    youtube = json.loads(
        (publish_dir / "frontporch_123a555e" / "youtube" / "packet.json").read_text(encoding="utf-8")
    )
    kinds = {item["kind"] for item in youtube["items"]}
    assert "short" in kinds
    assert "longform" in kinds
    assert all(item["privacy"] == "private" for item in youtube["items"])
    receipt = json.loads(
        (publish_dir / "frontporch_123a555e" / "youtube" / "receipt.json").read_text(encoding="utf-8")
    )
    assert receipt["mode"] == "dry_run"
    draft = publish_dir / "frontporch_123a555e" / "substack" / "draft.md"
    assert draft.exists()
    draft_text = draft.read_text(encoding="utf-8")
    assert draft_text.startswith("# The Independent Movement Is Real")
    assert "# Social copy:" not in draft_text
    assert "**Media:** `frontporch_123a555e_HERO.mp4`" in draft_text
    store = PublishStore(db_path)
    assert {row.status for row in store.list_jobs("frontporch_123a555e")} == {"dry_run"}
