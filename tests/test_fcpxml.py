from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET

from src.fcpxml_exporter import export_fcpxml, parse_fcpx_time, validate_fcpxml_export
from src.media_probe import MediaInfo, file_url
from src.timeline import EditPlan, resolve_edit_plan


def _media(path: Path) -> MediaInfo:
    return MediaInfo(
        path=path,
        duration=Fraction(3, 1),
        width=1280,
        height=720,
        frame_rate=Fraction(30000, 1001),
        video_codec="h264",
        audio_codec="aac",
        audio_sample_rate=48000,
        audio_channels=2,
        has_video=True,
        has_audio=True,
    )


def test_file_url_encodes_spaces_and_windows_drive(tmp_path: Path):
    media = tmp_path / "clip name.mp4"
    media.write_bytes(b"fake")
    url = file_url(media)
    assert url.startswith("file:///")
    assert "clip%20name.mp4" in url
    if media.resolve().drive:
        assert f"file:///{media.resolve().drive}" in url or media.resolve().drive.rstrip(":") in url


def test_fcpxml_uses_media_rep_and_snapped_times(tmp_path: Path):
    source = tmp_path / "source clip.mp4"
    source.write_bytes(b"fake")
    media = _media(source)
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.2, "end": 1.1, "reason": "Keep A"}],
            "b_roll_cues": [
                {"start": 0.4, "end": 0.8, "description": "Insert", "priority": "high"}
            ],
            "vertical_clips": [],
            "social_pack": {},
        }
    )
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.08)
    output = tmp_path / "out.fcpxml"
    export_fcpxml(timeline, output, "job_slug")
    xml = output.read_text(encoding="utf-8")
    root = ET.fromstring(xml.split("<!DOCTYPE fcpxml>\n", 1)[1])

    assert root.attrib["version"] == "1.10"
    asset = root.find("./resources/asset")
    assert asset is not None
    assert "src" not in asset.attrib
    media_rep = asset.find("media-rep")
    assert media_rep is not None
    assert media_rep.attrib["kind"] == "original-media"
    assert "source%20clip.mp4" in media_rep.attrib["src"]

    fmt = root.find("./resources/format")
    assert fmt is not None
    assert fmt.attrib["frameDuration"] == "1001/30000s"

    clip = root.find("./library/event/project/sequence/spine/asset-clip")
    assert clip is not None
    assert clip.attrib["duration"].endswith("s")
    marker = clip.find("marker")
    assert marker is not None
    assert "high" in marker.attrib["value"]


def test_fcpxml_emits_one_spine_clip_per_keep_segment(tmp_path: Path):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"fake")
    media = MediaInfo(
        path=source,
        duration=Fraction(18, 1),
        width=1080,
        height=1920,
        frame_rate=Fraction(30, 1),
        video_codec="hevc",
        audio_codec="aac",
        audio_sample_rate=44100,
        audio_channels=2,
        has_video=True,
        has_audio=True,
    )
    plan = EditPlan.model_validate(
        {
            "keep_segments": [
                {"start": 0.0, "end": 3.86, "reason": "Opening"},
                {"start": 4.46, "end": 8.56, "reason": "Trail"},
                {"start": 8.72, "end": 11.88, "reason": "Voter beat"},
                {"start": 13.24, "end": 17.12, "reason": "Close"},
            ],
            "vertical_clips": [],
        }
    )
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.08)
    output = tmp_path / "parity.fcpxml"
    export_fcpxml(timeline, output, "parity", plan=plan)
    xml = output.read_text(encoding="utf-8")
    validate_fcpxml_export(xml, timeline, plan=plan)
    root = ET.fromstring(xml.split("<!DOCTYPE fcpxml>\n", 1)[1])
    spine_clips = root.findall("./library/event/project/sequence/spine/asset-clip")

    assert len(timeline.keep_segments) == len(plan.keep_segments)
    assert len(spine_clips) == len(plan.keep_segments)
    offsets = [parse_fcpx_time(clip.attrib["offset"]) for clip in spine_clips]
    starts = [clip.attrib["start"] for clip in spine_clips]
    durations = [parse_fcpx_time(clip.attrib["duration"]) for clip in spine_clips]
    accumulated = Fraction(0)
    for index, (offset, duration) in enumerate(zip(offsets, durations, strict=True)):
        assert offset == accumulated
        if index:
            assert offset > offsets[index - 1]
        accumulated += duration
    sequence = root.find("./library/event/project/sequence")
    assert sequence is not None
    assert parse_fcpx_time(sequence.attrib["duration"]) == accumulated
    assert offsets[0] == 0
    assert starts[2] != starts[1]
    assert all(clip.attrib["duration"].endswith("s") for clip in spine_clips)
    assert "Voter beat" in spine_clips[2].attrib["name"]


def test_audio_only_fcpxml_sets_has_video_0_and_has_audio_1(tmp_path: Path):
    source = tmp_path / "episode.wav"
    source.write_bytes(b"fake")
    media = MediaInfo(
        path=source,
        duration=Fraction(3, 1),
        width=1920,
        height=1080,
        frame_rate=Fraction(30, 1),
        video_codec=None,
        audio_codec="pcm_s16le",
        audio_sample_rate=48000,
        audio_channels=1,
        has_video=False,
        has_audio=True,
    )
    plan = EditPlan.model_validate(
        {
            "keep_segments": [{"start": 0.2, "end": 1.4, "reason": "Hook"}],
            "vertical_clips": [],
        }
    )
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.08)
    output = tmp_path / "audio.fcpxml"
    export_fcpxml(timeline, output, "episode")
    root = ET.fromstring(output.read_text(encoding="utf-8").split("<!DOCTYPE fcpxml>\n", 1)[1])
    asset = root.find("./resources/asset")
    assert asset is not None
    assert asset.attrib["hasVideo"] == "0"
    assert asset.attrib["hasAudio"] == "1"
    media_rep = asset.find("media-rep")
    assert media_rep is not None
    assert media_rep.attrib["kind"] == "original-media"
    assert "episode.wav" in media_rep.attrib["src"]


def test_fcpxml_clamps_marker_duration_to_parent_clip(tmp_path: Path):
    source = tmp_path / "episode.m4a"
    source.write_bytes(b"fake")
    media = MediaInfo(
        path=source,
        duration=Fraction(160, 1),
        width=1920,
        height=1080,
        frame_rate=Fraction(30, 1),
        video_codec=None,
        audio_codec="aac",
        audio_sample_rate=48000,
        audio_channels=2,
        has_video=False,
        has_audio=True,
    )
    plan = EditPlan.model_validate(
        {
            "keep_segments": [
                {"start": 76.42, "end": 88.76, "reason": "Building flag posts across the US"},
                {"start": 89.28, "end": 103.68, "reason": "Scaling the movement into 2028"},
            ],
            "b_roll_cues": [
                {
                    "start": 84.24,
                    "end": 91.72,
                    "description": "Map graphic highlighting local races across the US",
                    "priority": "high",
                }
            ],
            "vertical_clips": [],
        }
    )
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.08)
    output = tmp_path / "clamped.fcpxml"
    export_fcpxml(timeline, output, "clamped", plan=plan)
    xml = output.read_text(encoding="utf-8")
    validate_fcpxml_export(xml, timeline, plan=plan)
    root = ET.fromstring(xml.split("<!DOCTYPE fcpxml>\n", 1)[1])
    clip = root.findall("./library/event/project/sequence/spine/asset-clip")[0]
    marker = clip.find("marker")
    assert marker is not None
    clip_start = parse_fcpx_time(clip.attrib["start"])
    clip_end = clip_start + parse_fcpx_time(clip.attrib["duration"])
    marker_start = parse_fcpx_time(marker.attrib["start"])
    marker_end = marker_start + parse_fcpx_time(marker.attrib["duration"])
    assert clip_start <= marker_start < clip_end
    assert marker_end <= clip_end
    assert marker_end == clip_end


def test_fcpxml_spine_offsets_are_monotonic_and_markers_stay_clamped(tmp_path: Path):
    source = tmp_path / "episode.m4a"
    source.write_bytes(b"fake")
    media = MediaInfo(
        path=source,
        duration=Fraction(160, 1),
        width=1920,
        height=1080,
        frame_rate=Fraction(30, 1),
        video_codec=None,
        audio_codec="aac",
        audio_sample_rate=48000,
        audio_channels=2,
        has_video=False,
        has_audio=True,
    )
    plan = EditPlan.model_validate(
        {
            "keep_segments": [
                {"start": 76.42, "end": 88.76, "reason": "Building flag posts across the US"},
                {"start": 89.28, "end": 103.68, "reason": "Scaling the movement into 2028"},
            ],
            "b_roll_cues": [
                {
                    "start": 84.24,
                    "end": 91.72,
                    "description": "Map graphic highlighting local races across the US",
                    "priority": "high",
                }
            ],
            "vertical_clips": [],
        }
    )
    timeline = resolve_edit_plan(plan, media, pad_seconds=0.08)
    output = tmp_path / "monotonic.fcpxml"
    export_fcpxml(timeline, output, "monotonic", plan=plan)
    xml = output.read_text(encoding="utf-8")
    validate_fcpxml_export(xml, timeline, plan=plan)
    root = ET.fromstring(xml.split("<!DOCTYPE fcpxml>\n", 1)[1])
    clips = root.findall("./library/event/project/sequence/spine/asset-clip")
    offsets = [parse_fcpx_time(clip.attrib["offset"]) for clip in clips]
    assert offsets == sorted(offsets)
    assert all(later > earlier for earlier, later in zip(offsets, offsets[1:]))
    clip = clips[0]
    marker = clip.find("marker")
    assert marker is not None
    clip_start = parse_fcpx_time(clip.attrib["start"])
    clip_end = clip_start + parse_fcpx_time(clip.attrib["duration"])
    marker_start = parse_fcpx_time(marker.attrib["start"])
    marker_end = marker_start + parse_fcpx_time(marker.attrib["duration"])
    assert clip_start <= marker_start < clip_end
    assert marker_end <= clip_end
