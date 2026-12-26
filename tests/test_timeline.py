from fractions import Fraction
from pathlib import Path

import pytest

from src.media_probe import MediaInfo
from src.timeline import EditPlan, SegmentValidationError, resolve_edit_plan


def _media() -> MediaInfo:
    return MediaInfo(
        path=Path("clip.mp4"),
        duration=Fraction(5, 1),
        width=1920,
        height=1080,
        frame_rate=Fraction(30, 1),
        video_codec="h264",
        audio_codec="aac",
        audio_sample_rate=48000,
        audio_channels=2,
        has_video=True,
        has_audio=True,
    )


def test_inverted_keep_segment_is_rejected():
    plan = EditPlan.model_validate(
        {"keep_segments": [{"start": 2.0, "end": 1.0}], "vertical_clips": []}
    )
    with pytest.raises(SegmentValidationError):
        resolve_edit_plan(plan, _media())


def test_out_of_range_keep_segment_is_rejected():
    plan = EditPlan.model_validate(
        {"keep_segments": [{"start": 0.0, "end": 9.0}], "vertical_clips": []}
    )
    with pytest.raises(SegmentValidationError):
        resolve_edit_plan(plan, _media())


def test_keep_segments_are_padded_and_snapped():
    plan = EditPlan.model_validate(
        {"keep_segments": [{"start": 1.0, "end": 2.0}], "vertical_clips": []}
    )
    timeline = resolve_edit_plan(plan, _media(), pad_seconds=0.08)
    assert timeline.keep_segments[0].start == Fraction(28, 30)
    assert timeline.keep_segments[0].end == Fraction(62, 30)


def test_adjacent_keep_segments_stay_separate_after_padding():
    media = MediaInfo(
        path=Path("clip.mp4"),
        duration=Fraction(18, 1),
        width=1080,
        height=1920,
        frame_rate=Fraction(30, 1),
        video_codec="h264",
        audio_codec="aac",
        audio_sample_rate=48000,
        audio_channels=2,
        has_video=True,
        has_audio=True,
    )
    plan = EditPlan.model_validate(
        {
            "keep_segments": [
                {"start": 4.46, "end": 8.56},
                {"start": 8.72, "end": 11.88},
            ],
            "vertical_clips": [],
        }
    )
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.08)
    assert len(timeline.keep_segments) == 2
    assert timeline.keep_segments[1].start >= timeline.keep_segments[0].end


def test_vertical_clips_are_clamped_to_media_duration():
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 2.0}],
            "vertical_clips": [{"start": -0.4, "end": 6.5, "title": "Overhang", "hook": "Hook"}],
        }
    )
    timeline = resolve_edit_plan(plan, _media(), pad_seconds=0.0)
    assert len(timeline.vertical_clips) == 1
    assert timeline.vertical_clips[0].start == Fraction(0)
    assert timeline.vertical_clips[0].end == Fraction(5)


def test_vertical_clip_outside_media_is_rejected():
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.0, "end": 2.0}],
            "vertical_clips": [{"start": 6.0, "end": 7.0, "title": "Past end"}],
        }
    )
    with pytest.raises(SegmentValidationError):
        resolve_edit_plan(plan, _media())
