"""Kinetic ASS captions remapped onto a clip's 0-based timeline."""

from __future__ import annotations

from pathlib import Path

from src.config import CaptionStyle
from src.transcribe import Transcript, WordStamp


def remap_words(words: list[WordStamp], clip_start: float, clip_end: float) -> list[WordStamp]:
    remapped: list[WordStamp] = []
    for word in words:
        if word.end <= clip_start or word.start >= clip_end:
            continue
        start = max(word.start, clip_start) - clip_start
        end = min(word.end, clip_end) - clip_start
        if end <= start:
            continue
        remapped.append(
            WordStamp(
                word=word.word,
                start=start,
                end=end,
                probability=word.probability,
            )
        )
    return remapped


def _ass_time(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    hours, rem = divmod(total_cs, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def _chunk_words(words: list[WordStamp], size: int) -> list[list[WordStamp]]:
    if size < 1:
        size = 1
    return [words[index : index + size] for index in range(0, len(words), size)]


def _attaches_to_previous(word: str) -> bool:
    stripped = word.lstrip()
    return stripped.startswith("-") or stripped.startswith("%")


def _join_caption_parts(parts: list[str], words: list[WordStamp]) -> str:
    if not parts:
        return ""
    chunks = [parts[0]]
    for part, word in zip(parts[1:], words[1:], strict=True):
        if not _attaches_to_previous(word.word):
            chunks.append(" ")
        chunks.append(part)
    return "".join(chunks)


def _preset_layout(caption_preset: str, style: CaptionStyle) -> tuple[int, int]:
    if caption_preset == "bold_center":
        return 5, 40
    return 2, style.margin_v


def build_ass(
    words: list[WordStamp],
    style: CaptionStyle,
    play_res: tuple[int, int] = (1080, 1920),
    caption_preset: str = "clean_bottom",
) -> str:
    alignment, margin_v = _preset_layout(caption_preset, style)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_res[0]}
PlayResY: {play_res[1]}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style.font},{style.size},{style.primary_color},{style.highlight_color},{style.outline_color},&H64000000,-1,0,0,0,100,100,0,0,1,{style.outline},{style.shadow},{alignment},60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for line in _chunk_words(words, style.words_per_line):
        if not line:
            continue
        for index, current in enumerate(line):
            parts = []
            for inner_index, word in enumerate(line):
                token = _escape_ass(word.word)
                if inner_index == index:
                    parts.append(r"{\c" + style.highlight_color + r"}" + token + r"{\c" + style.primary_color + "}")
                else:
                    parts.append(token)
            text = _join_caption_parts(parts, line)
            events.append(
                f"Dialogue: 0,{_ass_time(current.start)},{_ass_time(current.end)},Default,,0,0,0,,{text}"
            )
    return header + "\n".join(events) + ("\n" if events else "")


def remap_words_across_keeps(words: list[WordStamp], keeps: list[tuple[float, float]]) -> list[WordStamp]:
    remapped: list[WordStamp] = []
    cursor = 0.0
    for start, end in keeps:
        for word in remap_words(words, start, end):
            remapped.append(
                WordStamp(
                    word=word.word,
                    start=word.start + cursor,
                    end=word.end + cursor,
                    probability=word.probability,
                )
            )
        cursor += max(0.0, end - start)
    return remapped


def write_clip_captions(
    transcript: Transcript,
    clip_start: float,
    clip_end: float,
    output_path: Path,
    style: CaptionStyle,
    caption_preset: str = "clean_bottom",
    play_res: tuple[int, int] = (1080, 1920),
) -> Path:
    remapped = remap_words(transcript.words, clip_start, clip_end)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        build_ass(remapped, style, play_res=play_res, caption_preset=caption_preset),
        encoding="utf-8",
    )
    return output_path


def write_hero_captions(
    transcript: Transcript,
    keeps: list[tuple[float, float]],
    output_path: Path,
    style: CaptionStyle,
    caption_preset: str = "clean_bottom",
    play_res: tuple[int, int] = (1920, 1080),
) -> Path:
    remapped = remap_words_across_keeps(transcript.words, keeps)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        build_ass(remapped, style, play_res=play_res, caption_preset=caption_preset),
        encoding="utf-8",
    )
    return output_path
