"""faster-whisper transcription with a JSON cache of word timestamps."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class WordStamp:
    word: str
    start: float
    end: float
    probability: float | None = None


@dataclass
class Transcript:
    language: str | None
    text: str
    words: list[WordStamp]
    segments: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "text": self.text,
            "words": [asdict(word) for word in self.words],
            "segments": self.segments,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Transcript":
        words = [WordStamp(**item) for item in data.get("words") or []]
        return cls(
            language=data.get("language"),
            text=data.get("text") or "",
            words=words,
            segments=list(data.get("segments") or []),
        )


def cache_path_for(audio_path: Path) -> Path:
    return audio_path.with_suffix(".transcript.json")


def load_cached_transcript(audio_path: Path) -> Transcript | None:
    cache = cache_path_for(audio_path)
    if not cache.exists():
        return None
    return Transcript.from_dict(json.loads(cache.read_text(encoding="utf-8")))


def save_transcript(audio_path: Path, transcript: Transcript) -> Path:
    cache = cache_path_for(audio_path)
    cache.write_text(json.dumps(transcript.to_dict(), indent=2), encoding="utf-8")
    return cache


def transcribe_audio(
    audio_path: Path,
    *,
    model_name: str = "base",
    device: str = "cpu",
    compute_type: str | None = None,
    use_cache: bool = True,
) -> Transcript:
    if use_cache:
        cached = load_cached_transcript(audio_path)
        if cached is not None:
            return cached

    from faster_whisper import WhisperModel

    resolved_compute = compute_type or ("float16" if device == "cuda" else "int8")
    model = WhisperModel(model_name, device=device, compute_type=resolved_compute)
    segments_iter, info = model.transcribe(
        str(audio_path),
        word_timestamps=True,
        vad_filter=True,
    )

    words: list[WordStamp] = []
    segments: list[dict[str, Any]] = []
    texts: list[str] = []
    for segment in segments_iter:
        texts.append(segment.text.strip())
        segment_words = []
        for word in segment.words or []:
            stamp = WordStamp(
                word=word.word.strip(),
                start=float(word.start),
                end=float(word.end),
                probability=float(word.probability) if word.probability is not None else None,
            )
            if stamp.word:
                words.append(stamp)
                segment_words.append(asdict(stamp))
        segments.append(
            {
                "id": segment.id,
                "start": float(segment.start),
                "end": float(segment.end),
                "text": segment.text.strip(),
                "words": segment_words,
            }
        )

    transcript = Transcript(
        language=getattr(info, "language", None),
        text=" ".join(part for part in texts if part).strip(),
        words=words,
        segments=segments,
    )
    save_transcript(audio_path, transcript)
    return transcript
