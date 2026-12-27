"""CLI and watch-folder pipeline for the BablerMedia engine."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from rich.console import Console
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from src.audio_prep import prepare_broadcast_wav
from src.audiogram import (
    audiogram_caption_margin,
    find_cover_image,
    render_audiogram_hero,
    render_audiogram_vertical_clips,
)
from src.caption_gen import write_clip_captions, write_hero_captions
from src.config import BrandProfile, Settings, get_settings, load_brand
from src.db import JobStore, hash_file, job_slug_for
from src.ffmpeg_cmd import FFmpegError, require_ffmpeg
from src.gemini_producer import produce_edit_plan, sanitize_social_pack
from src.media_probe import probe_media
from src.resolve_adapter import get_exporter
from src.timeline import EditPlan, render_social_copy, resolve_edit_plan
from src.typography import apply_subtitle_style, brand_typography, load_override_file, merge_typography
from src.transcribe import Transcript, transcribe_audio
from src.video_renderer import render_master, render_vertical_clips

console = Console()
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".m4v", ".avi", ".webm"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS | AUDIO_EXTENSIONS


def is_media(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in MEDIA_EXTENSIONS


def sidecar_notes(video_path: Path) -> str | None:
    notes = video_path.with_suffix(".txt")
    if notes.exists():
        return notes.read_text(encoding="utf-8")
    return None


def wait_for_stable_file(path: Path, stable_seconds: float) -> bool:
    last_size = -1
    stable_since: float | None = None
    deadline = time.time() + 120
    while time.time() < deadline:
        if not path.exists():
            return False
        size = path.stat().st_size
        now = time.time()
        if size == last_size and size > 0:
            if stable_since is None:
                stable_since = now
            elif now - stable_since >= stable_seconds:
                return True
        else:
            stable_since = None
            last_size = size
        time.sleep(0.25)
    return path.exists() and path.stat().st_size > 0


def _copy_ready(processing_dir: Path, ready_dir: Path) -> None:
    if ready_dir.exists():
        shutil.rmtree(ready_dir)
    shutil.copytree(processing_dir, ready_dir)


def process_video(
    source: Path,
    brand: BrandProfile,
    settings: Settings,
    *,
    render_master_flag: bool = False,
    edit_plan_path: Path | None = None,
    transcript_path: Path | None = None,
    skip_transcribe: bool = False,
    keep_broll: bool = False,
    show_manifest_path: Path | None = None,
) -> Path:
    require_ffmpeg()
    source = source.resolve()
    if not is_media(source):
        raise ValueError(f"Not a supported media file: {source}")

    store = JobStore(settings.db_path)
    content_hash = hash_file(source)
    if store.should_skip(content_hash):
        existing = store.get(content_hash)
        console.print(f"[yellow]Skipping completed job[/yellow] {existing.job_slug if existing else content_hash}")
        return settings.ready_dir / (existing.job_slug if existing else job_slug_for(source, content_hash))

    job_slug = job_slug_for(source, content_hash)
    processing_dir = settings.processing_dir / job_slug
    processing_dir.mkdir(parents=True, exist_ok=True)
    store.upsert_processing(content_hash, source, job_slug, brand.name)

    try:
        console.print(f"[cyan]Probing[/cyan] {source.name}")
        media = probe_media(source)
        (processing_dir / "media_info.json").write_text(
            json.dumps(
                {
                    "path": str(media.path),
                    "duration": str(media.duration),
                    "width": media.width,
                    "height": media.height,
                    "frame_rate": f"{media.frame_rate.numerator}/{media.frame_rate.denominator}",
                    "video_codec": media.video_codec,
                    "audio_codec": media.audio_codec,
                    "has_video": media.has_video,
                    "has_audio": media.has_audio,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        wav_path = processing_dir / "broadcast.wav"
        if media.has_audio:
            console.print("[cyan]Preparing broadcast audio[/cyan]")
            prepare_broadcast_wav(media, wav_path, brand.loudness_lufs)
        else:
            raise ValueError(f"{source.name} has no audio stream")

        if transcript_path:
            transcript = Transcript.from_dict(json.loads(transcript_path.read_text(encoding="utf-8")))
        elif skip_transcribe:
            transcript = Transcript(language=None, text="", words=[], segments=[])
        else:
            console.print("[cyan]Transcribing[/cyan]")
            transcript = transcribe_audio(
                wav_path,
                model_name=settings.whisper_model,
                device=settings.whisper_device,
            )
        transcript_payload = json.dumps(transcript.to_dict(), indent=2)
        (processing_dir / "transcript.json").write_text(transcript_payload, encoding="utf-8")
        (processing_dir / "broadcast.transcript.json").write_text(
            transcript_payload,
            encoding="utf-8",
        )

        if edit_plan_path:
            plan = EditPlan.model_validate_json(edit_plan_path.read_text(encoding="utf-8"))
        else:
            console.print("[cyan]Asking Gemini for an edit plan[/cyan]")
            plan = produce_edit_plan(
                media,
                transcript,
                brand,
                settings,
                notes=sidecar_notes(source),
            )
        plan.social_pack = sanitize_social_pack(
            plan.social_pack,
            transcript,
            sidecar_notes(source),
        )
        (processing_dir / "edit_plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")

        from src.broll_resolver import resolve_broll
        from src.motion import render_motion_cues

        render_motion_cues(plan, processing_dir, job_slug)
        resolve_broll(
            plan,
            processing_dir=processing_dir,
            media_width=media.width,
            media_height=media.height,
            keep_broll=keep_broll,
        )

        timeline = resolve_edit_plan(plan, media, pad_seconds=settings.keep_pad_seconds)
        exporter = get_exporter(settings.resolve_adapter)
        console.print(f"[cyan]Exporting timeline via {exporter.name}[/cyan]")
        exporter.export(timeline, processing_dir, job_slug)

        social_path = processing_dir / "social_copy.md"
        social_path.write_text(render_social_copy(timeline, job_slug), encoding="utf-8")

        ass_paths: dict[int, Path] = {}
        play_res = (1080, 1920)
        override = store.get_typography_override(job_slug) or load_override_file(
            settings.ready_dir / job_slug / "typography_override.json"
        )
        typography = merge_typography(brand_typography(brand), override)
        clip_style = apply_subtitle_style(brand.caption, typography)
        if not media.has_video:
            clip_style = clip_style.model_copy(
                update={"margin_v": audiogram_caption_margin(brand, vertical=True)}
            )
        for index, clip in enumerate(timeline.vertical_clips, start=1):
            ass_path = processing_dir / f"{job_slug}_vertical_{index:02d}.ass"
            write_clip_captions(
                transcript,
                float(clip.start),
                float(clip.end),
                ass_path,
                clip_style,
                caption_preset=brand.caption_preset,
                play_res=play_res,
            )
            ass_paths[index] = ass_path

        cover_path = find_cover_image(source) if not media.has_video else None
        if timeline.vertical_clips:
            console.print("[cyan]Rendering 9:16 clips[/cyan]")
            if media.has_video:
                render_vertical_clips(timeline, processing_dir, brand, ass_paths, job_slug)
            else:
                render_audiogram_vertical_clips(
                    timeline,
                    processing_dir,
                    brand,
                    ass_paths,
                    job_slug,
                    cover_path,
                )

        if render_master_flag:
            if media.has_video:
                console.print("[cyan]Rendering master[/cyan]")
                render_master(media, timeline.keep_segments, processing_dir / f"{job_slug}_MASTER.mp4")
            else:
                console.print("[cyan]Rendering hero audiogram[/cyan]")
                hero_style = apply_subtitle_style(brand.caption, typography).model_copy(
                    update={"margin_v": audiogram_caption_margin(brand, vertical=False)}
                )
                hero_ass = processing_dir / f"{job_slug}_HERO.ass"
                write_hero_captions(
                    transcript,
                    [(float(segment.start), float(segment.end)) for segment in timeline.keep_segments],
                    hero_ass,
                    hero_style,
                    caption_preset=brand.caption_preset,
                    play_res=(1920, 1080),
                )
                render_audiogram_hero(
                    media,
                    timeline.keep_segments,
                    processing_dir / f"{job_slug}_HERO.mp4",
                    brand,
                    hero_ass,
                    cover_path,
                )

        from src.show_compiler import compile_show
        from src.show_manifest import active_show_manifest
        from src.show_sidecars import append_show_fcpxml, append_show_markers_edl

        show_manifest = active_show_manifest(
            source,
            processing_dir,
            job_slug,
            explicit=show_manifest_path,
        )
        if show_manifest is not None:
            if override:
                show_manifest.typography_override = override
            console.print("[cyan]Compiling SHOW[/cyan]")
            show_path = compile_show(
                show_manifest,
                processing_dir=processing_dir,
                job_slug=job_slug,
                brand=brand,
                source=source,
                fallback_image=cover_path,
            )
            append_show_markers_edl(
                timeline,
                processing_dir / f"{job_slug}_markers.edl",
                show_manifest,
            )
            append_show_fcpxml(
                processing_dir / f"{job_slug}.fcpxml",
                show_path,
                show_manifest,
            )

        ready_dir = settings.ready_dir / job_slug
        _copy_ready(processing_dir, ready_dir)
        store.mark_completed(content_hash)
        console.print(f"[green]Ready[/green] {ready_dir}")
        return ready_dir
    except Exception as exc:
        store.mark_failed(content_hash, str(exc))
        raise


class InboxHandler(FileSystemEventHandler):
    def __init__(self, brand: BrandProfile, settings: Settings, render_master_flag: bool) -> None:
        self.brand = brand
        self.settings = settings
        self.render_master_flag = render_master_flag
        self._seen: set[str] = set()

    def on_created(self, event: FileSystemEvent) -> None:
        self._maybe_process(Path(str(event.src_path)))

    def on_modified(self, event: FileSystemEvent) -> None:
        self._maybe_process(Path(str(event.src_path)))

    def _maybe_process(self, path: Path) -> None:
        if path.is_dir() or not is_media(path):
            return
        key = str(path.resolve()) if path.exists() else str(path)
        if key in self._seen:
            return
        try:
            if not wait_for_stable_file(path, self.settings.watch_stable_seconds):
                console.print(f"[red]File never stabilized:[/red] {path}")
                return
            self._seen.add(key)
            process_video(
                path,
                self.brand,
                self.settings,
                render_master_flag=self.render_master_flag,
            )
        except Exception as exc:
            console.print(f"[red]Watch job failed for {path.name}:[/red] {exc}")


def watch_inbox(brand: BrandProfile, settings: Settings, render_master_flag: bool) -> None:
    settings.inbox_dir.mkdir(parents=True, exist_ok=True)
    handler = InboxHandler(brand, settings, render_master_flag)
    observer = Observer()
    observer.schedule(handler, str(settings.inbox_dir), recursive=False)
    observer.start()
    console.print(f"[green]Watching[/green] {settings.inbox_dir} as brand '{brand.name}'")
    try:
        for existing in sorted(settings.inbox_dir.iterdir()):
            if is_media(existing):
                handler._maybe_process(existing)
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        console.print("Stopping watcher")
    finally:
        observer.stop()
        observer.join()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.pipeline", description="BablerMedia engine")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Process one video or audio file")
    run.add_argument("path", type=Path)
    run.add_argument("--brand", default="personal")
    run.add_argument("--render-master", action="store_true")
    run.add_argument("--edit-plan", type=Path, help="Fixture edit plan JSON; skips Gemini")
    run.add_argument("--transcript", type=Path, help="Fixture transcript JSON; skips Whisper")
    run.add_argument("--keep-broll", action="store_true", help="Keep fetched b-roll bytes in broll_tmp")
    run.add_argument("--show-manifest", type=Path, help="Compiled-show manifest JSON")

    watch = sub.add_parser("watch", help="Watch 01_inbox for new footage or podcast audio")
    watch.add_argument("--brand", default="personal")
    watch.add_argument("--render-master", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    try:
        brand = load_brand(args.brand, settings.brands_dir)
        if args.command == "run":
            process_video(
                args.path,
                brand,
                settings,
                render_master_flag=args.render_master,
                edit_plan_path=args.edit_plan,
                transcript_path=args.transcript,
                keep_broll=args.keep_broll,
                show_manifest_path=args.show_manifest,
            )
            return 0
        if args.command == "watch":
            watch_inbox(brand, settings, args.render_master)
            return 0
        parser.error(f"Unknown command {args.command}")
        return 2
    except (FFmpegError, FileNotFoundError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1


if __name__ == "__main__":
    sys.exit(main())
