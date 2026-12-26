"""FCPXML 1.10 exporter with frame-snapped rationals and media-rep assets."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from src.media_probe import file_url, format_fcpx_time, is_drop_frame_rate
from src.timeline import EditPlan, ResolvedTimeline, TimelineCue, TimelineSegment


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


def parse_fcpx_time(value: str) -> Fraction:
    if not value.endswith("s"):
        raise ValueError(f"FCPXML time must end with 's': {value!r}")
    body = value[:-1]
    if "/" in body:
        numerator, denominator = body.split("/", 1)
        return Fraction(int(numerator), int(denominator))
    return Fraction(body)


def _marker_bounds(
    cue: TimelineCue,
    segment: TimelineSegment,
    frame_duration: Fraction,
) -> tuple[Fraction, Fraction] | None:
    local_start = cue.start
    if local_start < segment.start:
        local_start = segment.start
    if local_start >= segment.end:
        return None
    duration = max(cue.end - local_start, frame_duration)
    remaining = segment.end - local_start
    if duration > remaining:
        duration = remaining
    if duration <= 0:
        return None
    return local_start, duration


def _marker_xml(cue: TimelineCue, segment: TimelineSegment, frame_duration: Fraction) -> str | None:
    bounds = _marker_bounds(cue, segment, frame_duration)
    if bounds is None:
        return None
    local_start, duration = bounds
    value = escape(f"[{cue.priority}] {cue.description}")
    note = escape(cue.priority)
    return (
        f'              <marker start="{format_fcpx_time(local_start)}" '
        f'duration="{format_fcpx_time(duration)}" value="{value}" note="{note}"/>'
    )


def _cues_for_segment(cues: list[TimelineCue], segment: TimelineSegment) -> list[TimelineCue]:
    return [cue for cue in cues if segment.start <= cue.start < segment.end]


def _validate_timeline_against_plan(
    timeline: ResolvedTimeline,
    plan: EditPlan,
) -> None:
    if len(timeline.keep_segments) != len(plan.keep_segments):
        raise ValueError(
            f"Resolved keep count {len(timeline.keep_segments)} does not match "
            f"edit_plan.json keep count {len(plan.keep_segments)}"
        )
    media_end = timeline.media.snap(timeline.media.duration)
    for index, (segment, keep) in enumerate(
        zip(timeline.keep_segments, plan.keep_segments, strict=True),
        start=1,
    ):
        plan_start = Fraction(str(keep.start))
        plan_end = Fraction(str(keep.end))
        if segment.start < 0 or segment.end > media_end + timeline.media.frame_duration:
            raise ValueError(
                f"keep_segments[{index}] start {float(segment.start):.3f}s is outside "
                f"media duration {float(media_end):.3f}s"
            )
        if segment.start >= plan_end or segment.end <= plan_start:
            raise ValueError(
                f"keep_segments[{index}] {float(segment.start):.3f}-{float(segment.end):.3f}s "
                f"does not overlap edit_plan.json keep {keep.start:.3f}-{keep.end:.3f}s"
            )
        earliest_start = max(Fraction(0), plan_start - Fraction(1, 4))
        if segment.start < earliest_start or segment.start >= plan_end:
            raise ValueError(
                f"keep_segments[{index}] start {float(segment.start):.3f}s is outside "
                f"edit_plan.json keep {keep.start:.3f}-{keep.end:.3f}s"
            )

    plan_cues = [
        (Fraction(str(cue.start)), Fraction(str(cue.end)), cue.description) for cue in plan.b_roll_cues
    ]
    for cue in timeline.b_roll_cues:
        parent = next(
            (segment for segment in timeline.keep_segments if segment.start <= cue.start < segment.end),
            None,
        )
        if parent is None:
            raise ValueError(
                f"Marker {cue.description!r} start {float(cue.start):.3f}s is outside every keep segment"
            )
        bounds = _marker_bounds(cue, parent, timeline.media.frame_duration)
        if bounds is None:
            raise ValueError(
                f"Marker {cue.description!r} could not be clamped inside its parent clip"
            )
        marker_start, marker_duration = bounds
        if marker_start < parent.start or marker_start + marker_duration > parent.end:
            raise ValueError(
                f"Marker {cue.description!r} {float(marker_start):.3f}-"
                f"{float(marker_start + marker_duration):.3f}s exceeds clip "
                f"{float(parent.start):.3f}-{float(parent.end):.3f}s"
            )
        matched = False
        for plan_start, _plan_end, description in plan_cues:
            if description != cue.description:
                continue
            if abs(cue.start - timeline.media.snap(plan_start)) <= timeline.media.frame_duration:
                matched = True
                plan_keep = next(
                    (
                        keep
                        for keep in plan.keep_segments
                        if Fraction(str(keep.start)) - Fraction(1, 4)
                        <= plan_start
                        < Fraction(str(keep.end)) + Fraction(1, 4)
                    ),
                    None,
                )
                if plan_keep is None:
                    raise ValueError(
                        f"Marker {cue.description!r} start {float(plan_start):.3f}s is outside "
                        "every edit_plan.json keep segment"
                    )
                break
        if not matched:
            raise ValueError(
                f"Marker {cue.description!r} start {float(cue.start):.3f}s does not match "
                "any edit_plan.json b_roll cue"
            )


def validate_fcpxml_export(
    xml_text: str,
    timeline: ResolvedTimeline,
    plan: EditPlan | None = None,
) -> None:
    root = ET.fromstring(xml_text.split("<!DOCTYPE fcpxml>\n", 1)[-1])
    sequence = root.find("./library/event/project/sequence")
    if sequence is None:
        raise ValueError("FCPXML is missing a sequence")
    clips = sequence.findall("./spine/asset-clip")
    if len(clips) != len(timeline.keep_segments):
        raise ValueError(
            f"FCPXML spine clip count {len(clips)} does not match "
            f"{len(timeline.keep_segments)} keep segments"
        )

    expected_offset = Fraction(0)
    previous_offset: Fraction | None = None
    for index, (clip, segment) in enumerate(zip(clips, timeline.keep_segments, strict=True), start=1):
        offset = parse_fcpx_time(clip.attrib["offset"])
        start = parse_fcpx_time(clip.attrib["start"])
        duration = parse_fcpx_time(clip.attrib["duration"])
        if offset != expected_offset:
            raise ValueError(
                f"Spine clip {index} offset {clip.attrib['offset']} does not match "
                f"accumulated duration {format_fcpx_time(expected_offset)}"
            )
        if previous_offset is not None and offset <= previous_offset:
            raise ValueError(
                f"Spine clip {index} offset {clip.attrib['offset']} is not after "
                f"previous offset {format_fcpx_time(previous_offset)}"
            )
        if start != segment.start or duration != segment.duration:
            raise ValueError(
                f"Spine clip {index} start/duration {clip.attrib['start']}/"
                f"{clip.attrib['duration']} does not match resolved keep "
                f"{format_fcpx_time(segment.start)}/{format_fcpx_time(segment.duration)}"
            )
        clip_end = start + duration
        for marker in clip.findall("marker"):
            marker_start = parse_fcpx_time(marker.attrib["start"])
            marker_duration = parse_fcpx_time(marker.attrib["duration"])
            marker_end = marker_start + marker_duration
            if marker_start < start or marker_start >= clip_end:
                raise ValueError(
                    f"Marker on clip {index} start {marker.attrib['start']} is outside "
                    f"clip {clip.attrib['start']}-{format_fcpx_time(clip_end)}"
                )
            if marker_end > clip_end:
                raise ValueError(
                    f"Marker on clip {index} ends at {format_fcpx_time(marker_end)} past "
                    f"clip end {format_fcpx_time(clip_end)}"
                )
        expected_offset += duration
        previous_offset = offset

    sequence_duration = parse_fcpx_time(sequence.attrib["duration"])
    if sequence_duration != expected_offset:
        raise ValueError(
            f"Sequence duration {sequence.attrib['duration']} does not match "
            f"accumulated spine duration {format_fcpx_time(expected_offset)}"
        )
    if sequence_duration != timeline.duration:
        raise ValueError(
            f"Sequence duration {sequence.attrib['duration']} does not match "
            f"timeline duration {format_fcpx_time(timeline.duration)}"
        )
    if plan is not None:
        _validate_timeline_against_plan(timeline, plan)


def export_fcpxml(
    timeline: ResolvedTimeline,
    output_path: Path,
    project_name: str,
    plan: EditPlan | None = None,
) -> Path:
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
            marker = _marker_xml(cue, segment, media.frame_duration)
            if marker is not None:
                lines.append(marker)
        lines.append("            </asset-clip>")
        next_offset = offset + segment.duration
        if next_offset <= offset:
            raise ValueError(
                f"Spine offset failed to advance after keep {index}: "
                f"{format_fcpx_time(offset)} -> {format_fcpx_time(next_offset)}"
            )
        offset = next_offset

    if offset != sequence_duration:
        raise ValueError(
            f"Accumulated spine duration {format_fcpx_time(offset)} does not match "
            f"sequence duration {format_fcpx_time(sequence_duration)}"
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
    xml_text = "\n".join(lines)
    validate_fcpxml_export(xml_text, timeline, plan=plan)
    output_path.write_text(xml_text, encoding="utf-8")
    return output_path
