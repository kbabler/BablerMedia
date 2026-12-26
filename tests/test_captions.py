import pytest

from src.caption_gen import build_ass, remap_words
from src.config import CaptionStyle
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


def test_caption_play_res_matches_vertical_and_hero_frames():
    words = [WordStamp("Hello", 0.0, 0.4)]
    style = CaptionStyle()
    vertical = build_ass(words, style, play_res=(1080, 1920))
    hero = build_ass(words, style, play_res=(1920, 1080))
    assert "PlayResX: 1080" in vertical
    assert "PlayResY: 1920" in vertical
    assert "PlayResX: 1920" in hero
    assert "PlayResY: 1080" in hero


def _visible_dialogue(ass: str) -> list[str]:
    lines = []
    for raw in ass.splitlines():
        if not raw.startswith("Dialogue:"):
            continue
        text = raw.split(",,", 1)[-1]
        lines.append(text.replace(r"{\c&H0000E5FF}", "").replace(r"{\c&H00FFFFFF}", ""))
    return lines


def test_caption_collapses_immediate_stutter_without_changing_source_words():
    words = [
        WordStamp("Now,", 0.0, 0.2),
        WordStamp("now", 0.22, 0.4),
        WordStamp("the", 0.42, 0.6),
    ]
    ass = build_ass(words, CaptionStyle(words_per_line=5))
    visible = " ".join(_visible_dialogue(ass))
    assert "Now the" in visible
    assert "Now, now" not in visible
    assert [word.word for word in words] == ["Now,", "now", "the"]


def test_caption_wrap_breaks_are_identical_across_highlight_events():
    words = [
        WordStamp("Independent", 0.0, 0.3),
        WordStamp("movement", 0.3, 0.6),
        WordStamp("candidates", 0.6, 0.9),
        WordStamp("organize", 0.9, 1.2),
    ]
    ass = build_ass(words, CaptionStyle(size=72, words_per_line=4), play_res=(640, 360))
    visible = _visible_dialogue(ass)
    assert visible
    assert all(r"\N" in line for line in visible)
    assert len(set(visible)) == 1


def test_caption_join_keeps_hyphen_and_percent_attached():
    words = [
        WordStamp("non", 0.0, 0.2),
        WordStamp("-divisive", 0.2, 0.5),
        WordStamp("46", 0.5, 0.7),
        WordStamp("%", 0.7, 0.8),
    ]
    ass = build_ass(words, CaptionStyle(words_per_line=4))
    visible = ass.replace(r"{\c&H0000E5FF}", "").replace(r"{\c&H00FFFFFF}", "")
    assert "non-divisive" in visible
    assert "non -divisive" not in visible
    assert "46%" in visible
    assert "46 %" not in visible
