"""FCPXML 1.10 exporter with frame-snapped rationals and media-rep assets."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import escape

from src.media_probe import file_url, format_fcpx_time, is_drop_frame_rate
from src.timeline import ResolvedTimeline, TimelineCue, TimelineSegment


def format_name(width: int, height: int, rate) -> str:
    fps = float(rate)
    mapping = {
        23.976: "2398",
        24.0: "24",
        25.0: "25",
        29.97: "2997",
        30.0: "30",
        50.0: "50",
        59.94: "5994",
        60.0: "60",
    }
    label = None
    for key, value in mapping.items():
        if abs(fps - key) < 0.02:
            label = value
            break
    if label is None:
        label = str(int(round(fps)))
    return f"FFVideoFormat{height}p{label}" if width >= height else f"FFVideoFormat{width}x{height}p{label}"


def _marker_xml(cue: TimelineCue, clip_start, frame_duration) -> str:
    local_start = cue.start
    duration = max(cue.end - cue.start, frame_duration)
    value = escape(f"[{cue.priority}] {cue.description}")
    note = escape(cue.priority)
    return (
        f'              <marker start="{format_fcpx_time(local_start)}" '
        f'duration="{format_fcpx_time(duration)}" value="{value}" note="{note}"/>'
    )


def _cues_for_segment(cues: list[TimelineCue], segment: TimelineSegment) -> list[TimelineCue]:
    return [cue for cue in cues if segment.start <= cue.start < segment.end]


def export_fcpxml(timeline: ResolvedTimeline, output_path: Path, project_name: str) -> Path:
    media = timeline.media
    output_path.parent.mkdir(parents=True, exist_ok=True)
    src = escape(file_url(media.path))
    tc_format = "DF" if is_drop_frame_rate(media.frame_rate) else "NDF"
    asset_duration = media.snap(media.duration)
    sequence_duration = timeline.duration
    audio_attrs = ""
    if media.has_audio:
        channels = media.audio_channels or 2
        rate = media.audio_sample_rate or 48000
        audio_attrs = f' hasAudio="1" audioSources="1" audioChannels="{channels}" audioRate="{rate}"'
    video_attrs = ' hasVideo="1" format="r1" videoSources="1"' if media.has_video else ' hasVideo="0" format="r1"'

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!DOCTYPE fcpxml>",
        '<fcpxml version="1.10">',
        "  <resources>",
        (
            f'    <format id="r1" name="{escape(format_name(media.width, media.height, media.frame_rate))}" '
            f'frameDuration="{format_fcpx_time(media.frame_duration)}" '
            f'width="{media.width}" height="{media.height}"/>'
        ),
        (
            f'    <asset id="r2" name="{escape(media.path.name)}" start="0s" '
            f'duration="{format_fcpx_time(asset_duration)}"{video_attrs}{audio_attrs}>'
        ),
        f'      <media-rep kind="original-media" src="{src}"/>',
        "    </asset>",
        "  </resources>",
        "  <library>",
        '    <event name="BablerMedia">',
        f'      <project name="{escape(project_name)}">',
        (
            f'        <sequence format="r1" duration="{format_fcpx_time(sequence_duration)}" '
            f'tcStart="0s" tcFormat="{tc_format}" audioLayout="stereo" audioRate="48k">'
        ),
        "          <spine>",
    ]

    offset = Fraction(0)
    for index, segment in enumerate(timeline.keep_segments, start=1):
        clip_name = escape(segment.reason or f"Keep {index}")
        lines.append(
            f'            <asset-clip ref="r2" offset="{format_fcpx_time(offset)}" '
            f'name="{clip_name}" start="{format_fcpx_time(segment.start)}" '
            f'duration="{format_fcpx_time(segment.duration)}" tcFormat="{tc_format}">'
        )
        for cue in _cues_for_segment(timeline.b_roll_cues, segment):
            lines.append(_marker_xml(cue, segment.start, media.frame_duration))
        lines.append("            </asset-clip>")
        offset += segment.duration

    spine_clips = sum(1 for line in lines if "<asset-clip " in line)
    if spine_clips != len(timeline.keep_segments):
        raise ValueError(
            f"FCPXML spine clip count {spine_clips} does not match "
            f"{len(timeline.keep_segments)} keep segments"
        )

    lines.extend(
        [
            "          </spine>",
            "        </sequence>",
            "      </project>",
            "    </event>",
            "  </library>",
            "</fcpxml>",
            "",
        ]
    )
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path
