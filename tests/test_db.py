from pathlib import Path

from src.db import JobStore, hash_file, job_slug_for


def test_hash_based_skip_after_completion(tmp_path: Path):
    media = tmp_path / "take.mp4"
    media.write_bytes(b"same-bytes")
    digest = hash_file(media)
    store = JobStore(tmp_path / "jobs.sqlite")

    assert store.should_skip(digest) is False
    slug = job_slug_for(media, digest)
    store.upsert_processing(digest, media, slug, "personal")
    assert store.should_skip(digest) is False
    store.mark_completed(digest)
    assert store.should_skip(digest) is True

    again = tmp_path / "copy.mp4"
    again.write_bytes(b"same-bytes")
    assert hash_file(again) == digest
    assert store.should_skip(hash_file(again)) is True


def test_failed_jobs_are_retried(tmp_path: Path):
    media = tmp_path / "take.mp4"
    media.write_bytes(b"retry-me")
    digest = hash_file(media)
    store = JobStore(tmp_path / "jobs.sqlite")
    store.upsert_processing(digest, media, job_slug_for(media, digest), "personal")
    store.mark_failed(digest, "boom")
    assert store.should_skip(digest) is False


def test_display_name_round_trip(tmp_path: Path):
    store = JobStore(tmp_path / "jobs.sqlite")
    store.upsert_processing("abc", tmp_path / "frontporch.m4a", "frontporch_123a555e", "personal")
    assert store.get_display_name("frontporch_123a555e") is None
    assert store.set_display_name("frontporch_123a555e", "  Front Porch  ") == "Front Porch"
    assert store.get_display_name("frontporch_123a555e") == "Front Porch"
    assert store.get_by_slug("frontporch_123a555e").display_name == "Front Porch"
