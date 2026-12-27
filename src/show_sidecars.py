"""Append compiled-show markers and a SHOW project without disturbing keep-segment spines."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import escape

from src.marker_edl import _hour_offset_frames, _sanitize
from src.media_probe import file_url, format_fcpx_time, frames_to_timecode, is_drop_frame_rate, seconds_to_frames
from src.show_manifest import ShowManifest, ShowSegment
from src.timeline import ResolvedTimeline


def segment_duration(segment: ShowSegment, fallback: float = 3.0) -> float:
    if segment.duration_sec is not None:
        return float(segment.duration_sec)
    if segment.start_sec is not None and segment.end_sec is not None:
        return float(segment.end_sec - segment.start_sec)
    return fallback


def show_timeline_cues(manifest: ShowManifest) -> list[tuple[ShowSegment, float, float]]:
    cursor = 0.0
    cues: list[tuple[ShowSegment, float, float]] = []
    for segment in manifest.enabled_segments():
        duration = max(0.4, segment_duration(segment))
        cues.append((segment, cursor, cursor + duration))
        cursor += duration
    return cues


def append_show_markers_edl(
    timeline: ResolvedTimeline,
    edl_path: Path,
    manifest: ShowManifest,
) -> Path:
    existing = edl_path.read_text(encoding="utf-8") if edl_path.exists() else ""
    lines = existing.rstrip().splitlines()
    if not lines:
        rate = timeline.media.frame_rate
        drop = is_drop_frame_rate(rate)
        lines = [f"TITLE: {manifest.job_slug}", f"FCM: {'DROP FRAME' if drop else 'NON-DROP FRAME'}", ""]
    event_index = 1
    for line in lines:
        parts = line.split()
        if parts and parts[0].isdigit() and len(parts[0]) == 3:
            event_index = max(event_index, int(parts[0]) + 1)
    rate = timeline.media.frame_rate
    drop = is_drop_frame_rate(rate)
    hour = _hour_offset_frames(timeline)
    if lines and lines[-1] != "":
        lines.append("")
    for segment, start, end in show_timeline_cues(manifest):
        start_frames = hour + seconds_to_frames(start, rate)
        duration_frames = max(1, seconds_to_frames(end - start, rate))
        start_tc = frames_to_timecode(start_frames, rate, drop_frame=drop)
        end_tc = frames_to_timecode(start_frames + 1, rate, drop_frame=drop)
        name = _sanitize(f"[show] {segment.kind} {segment.id}")
        lines.append(
            f"{event_index:03d}  001      V     C        {start_tc} {end_tc} {start_tc} {end_tc}"
        )
        lines.append(f" |C:ResolveColorGreen |M:{name} |D:{duration_frames}")
        lines.append("")
        event_index += 1
    edl_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return edl_path


def append_show_fcpxml(
    fcpxml_path: Path,
    show_path: Path,
    manifest: ShowManifest,
    *,
    width: int = 1920,
    height: int = 1080,
) -> Path:
    xml_text = fcpxml_path.read_text(encoding="utf-8")
    if f'name="{escape(manifest.job_slug)} SHOW"' in xml_text:
        return fcpxml_path
    fps = manifest.fps or 30
    frame_duration = Fraction(1, fps)
    cues = show_timeline_cues(manifest)
    total = Fraction(0)
    for _segment, start, end in cues:
        total += Fraction(str(round(end - start, 3)))
    if total <= 0:
        total = frame_duration
    asset_src = escape(file_url(show_path))
    show_name = escape(f"{manifest.job_slug} SHOW")
    resource_block = "\n".join(
        [
            (
                f'    <format id="rShow" name="FFVideoFormat{height}p{fps}" '
                f'frameDuration="{format_fcpx_time(frame_duration)}" '
                f'width="{width}" height="{height}"/>'
            ),
            (
                f'    <asset id="rShowMedia" name="{escape(show_path.name)}" start="0s" '
                f'duration="{format_fcpx_time(total)}" hasVideo="1" format="rShow" videoSources="1" '
                f'hasAudio="1" audioSources="1" audioChannels="2" audioRate="48000">'
            ),
            f'      <media-rep kind="original-media" src="{asset_src}"/>',
            "    </asset>",
        ]
    )
    clip_lines = []
    offset = Fraction(0)
    for segment, start, end in cues:
        duration = Fraction(str(round(end - start, 3)))
        clip_name = escape(f"{segment.kind}:{segment.id}")
        clip_lines.append(
            f'            <asset-clip ref="rShowMedia" offset="{format_fcpx_time(offset)}" '
            f'name="{clip_name}" start="{format_fcpx_time(offset)}" '
            f'duration="{format_fcpx_time(duration)}" tcFormat="NDF">'
        )
        marker_duration = min(duration, frame_duration * 2)
        clip_lines.append(
            f'              <marker start="{format_fcpx_time(offset)}" '
            f'duration="{format_fcpx_time(marker_duration)}" '
            f'value="{escape(f"[show] {segment.kind}")}" note="show"/>'
        )
        clip_lines.append("            </asset-clip>")
        offset += duration
    project_block = "\n".join(
        [
            f'      <project name="{show_name}">',
            (
                f'        <sequence format="rShow" duration="{format_fcpx_time(offset)}" '
                f'tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">'
            ),
            "          <spine>",
            *clip_lines,
            "          </spine>",
            "        </sequence>",
            "      </project>",
        ]
    )
    if "</resources>" not in xml_text or "</event>" not in xml_text:
        raise ValueError(f"Cannot append SHOW project to malformed FCPXML: {fcpxml_path}")
    xml_text = xml_text.replace("  </resources>", resource_block + "\n  </resources>", 1)
    xml_text = xml_text.replace("    </event>", project_block + "\n    </event>", 1)
    fcpxml_path.write_text(xml_text, encoding="utf-8")
    return fcpxml_path
