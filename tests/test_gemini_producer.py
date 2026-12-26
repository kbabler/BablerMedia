from datetime import date
from fractions import Fraction
from pathlib import Path

from src.config import BrandProfile
from src.gemini_producer import build_prompt, sanitize_social_pack
from src.media_probe import MediaInfo
from src.timeline import SocialPack
from src.transcribe import Transcript


def _media() -> MediaInfo:
    return MediaInfo(
        path=Path("clip.mp4"),
        duration=Fraction(12, 1),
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


def test_prompt_injects_current_year_and_forbids_ungrounded_years():
    prompt = build_prompt(
        _media(),
        Transcript(language="en", text="We are close to the finish line.", words=[], segments=[]),
        BrandProfile(name="personal"),
        notes=None,
        dead_air_seconds=0.45,
        year=2026,
    )
    assert "Current year: 2026" in prompt
    assert "Do not invent event years, election years, or campaign years." in prompt
    assert "social_pack.newsletter" in prompt
    assert "Pull quotes must be spoken words from the transcript." in prompt
    assert str(date.today().year)  # clock is available to the producer


def test_sanitize_social_pack_strips_ungrounded_election_year():
    pack = SocialPack(
        titles=["On the trail"],
        captions=["See you in 2024"],
        hashtags=["#Election2024", "#CampaignTrail"],
        description="Notes from 2024.",
    )
    transcript = Transcript(
        language="en",
        text="I cannot wait to give the finish line.",
        words=[],
        segments=[],
    )
    cleaned = sanitize_social_pack(pack, transcript)
    assert cleaned.hashtags == ["#Election", "#CampaignTrail"]
    assert "2024" not in cleaned.captions[0]
    assert "2024" not in cleaned.description
