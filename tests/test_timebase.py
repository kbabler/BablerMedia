from fractions import Fraction

from src.media_probe import (
    format_fcpx_time,
    frame_duration,
    frames_to_timecode,
    parse_rate,
    seconds_to_frames,
    snap_seconds,
)


def test_parse_ntsc_rates_stay_exact():
    assert parse_rate("30000/1001") == Fraction(30000, 1001)
    assert parse_rate("24000/1001") == Fraction(24000, 1001)
    assert parse_rate("60000/1001") == Fraction(60000, 1001)


def test_frame_duration_is_reciprocal():
    assert frame_duration(Fraction(30000, 1001)) == Fraction(1001, 30000)
    assert frame_duration(Fraction(24000, 1001)) == Fraction(1001, 24000)
    assert frame_duration(Fraction(60000, 1001)) == Fraction(1001, 60000)


def test_snap_seconds_at_common_rates():
    rate_2398 = Fraction(24000, 1001)
    rate_2997 = Fraction(30000, 1001)
    rate_5994 = Fraction(60000, 1001)

    snapped_2398 = snap_seconds(1.0, rate_2398)
    snapped_2997 = snap_seconds(1.0, rate_2997)
    snapped_5994 = snap_seconds(1.0, rate_5994)

    assert snapped_2398 == seconds_to_frames(1.0, rate_2398) * frame_duration(rate_2398)
    assert snapped_2997 == seconds_to_frames(1.0, rate_2997) * frame_duration(rate_2997)
    assert snapped_5994 == seconds_to_frames(1.0, rate_5994) * frame_duration(rate_5994)
    assert format_fcpx_time(frame_duration(rate_2997)) == "1001/30000s"
    assert format_fcpx_time(Fraction(2, 1)) == "2s"


def test_drop_frame_timecode_uses_semicolon():
    rate = Fraction(30000, 1001)
    assert frames_to_timecode(0, rate) == "00:00:00;00"
    hour = frames_to_timecode(seconds_to_frames(3600, rate), rate)
    assert hour == "01:00:00;00"
