import pytest

from src.caption_gen import remap_words
from src.transcribe import WordStamp


def test_caption_timestamps_remap_onto_clip_zero():
    words = [
        WordStamp("before", 0.0, 0.4),
        WordStamp("hello", 1.0, 1.4),
        WordStamp("world", 1.5, 1.9),
        WordStamp("after", 3.0, 3.4),
    ]
    remapped = remap_words(words, clip_start=1.0, clip_end=2.0)
    assert [word.word for word in remapped] == ["hello", "world"]
    assert remapped[0].start == pytest.approx(0.0)
    assert remapped[0].end == pytest.approx(0.4)
    assert remapped[1].start == pytest.approx(0.5)
    assert remapped[1].end == pytest.approx(0.9)


def test_partial_overlap_is_clamped_to_clip_bounds():
    words = [WordStamp("edge", 0.8, 1.3)]
    remapped = remap_words(words, clip_start=1.0, clip_end=2.0)
    assert len(remapped) == 1
    assert remapped[0].start == pytest.approx(0.0)
    assert remapped[0].end == pytest.approx(0.3)
