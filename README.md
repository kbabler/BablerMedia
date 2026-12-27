# BablerMedia

Local-first media engine that turns inbox footage into a Resolve-importable FCPXML timeline, captioned 9:16 clips, and social copy.

## Requirements

- Python 3.12+
- FFmpeg on `PATH` with `loudnorm`, `afftdn`, `ass`, `lut3d`, and `showwaves`

Check FFmpeg:

```bash
ffmpeg -version
ffmpeg -hide_banner -filters | findstr /I "loudnorm afftdn ass lut3d showwaves"
```

On macOS or Linux, use `grep -E "loudnorm|afftdn|ass|lut3d|showwaves"` instead of `findstr`.

## Setup

```bash
python -m venv .venv
```

Windows:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

macOS / Linux:

```bash
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Put your Gemini key in `.env`:

```
GEMINI_API_KEY=your_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
WHISPER_MODEL=small
WHISPER_DEVICE=cpu
RESOLVE_ADAPTER=fcpxml
```

## Quickstart

1. Drop a video or podcast audio file into `01_inbox/`. Supported audio: `.mp3`, `.wav`, `.m4a`, `.aac`, `.flac`, `.ogg`. An optional sidecar `.txt` with the same stem is passed to the producer as notes. Audio-only jobs may also use a same-stem cover image (`.jpg`, `.jpeg`, `.png`, `.webp`).
2. Run one file:

```bash
python -m src.pipeline run 01_inbox/your_clip.mp4 --brand personal
python -m src.pipeline run 01_inbox/episode.mp3 --brand personal --render-master
```

3. Or watch the inbox:

```bash
python -m src.pipeline watch --brand personal
```

Finished jobs land in `03_ready/{job_slug}/`:

- `{job_slug}.fcpxml` — FCPXML 1.10 timeline of keep segments
- `{job_slug}_markers.edl` — Resolve marker sidecar
- `{job_slug}_vertical_XX.mp4` — captioned 9:16 clips, or waveform audiograms for audio-only sources
- `{job_slug}_SHOW.mp4` — optional compiled episode when a `show_manifest.json` is present
- `social_copy.md` — titles, captions, hashtags, and description

Add `--render-master` to also write `{job_slug}_MASTER.mp4` from video keep segments, or `{job_slug}_HERO.mp4` as a captioned 16:9 audiogram for podcasts. Audio-only FCPXML uses `hasVideo="0"` and `hasAudio="1"` against the original podcast file.

Optional compiled show: place `{stem}.show.json` next to the inbox file, or pass `--show-manifest path\to\show_manifest.json`. Jobs without an active manifest keep the current HERO and social package. When a manifest has enabled segments, the pipeline writes `{job_slug}_SHOW.mp4` from cached title, talking-head, data, ad, and credits segments. Character stills live in `assets/avatars/{brand}/` and are never regenerated per job.

A restart skips any source whose SHA-256 is already marked completed in `jobs.sqlite`. Ingest never queues or publishes.

## Publish

Distribution is approval-first. Stage packets from a finished job, approve platforms, then dry-run:

```bash
python -m src.publish queue frontporch_123a555e
python -m src.publish approve frontporch_123a555e --platforms youtube,linkedin
python -m src.publish run --dry-run
python -m src.publish status
```

Packets land in `04_publish/{job_slug}/{platform}/` with media references, titles, captions, hashtags, and the source job hash. Tokens stay in `.env`; they are never written to SQLite or packet manifests. `run` defaults to dry-run and writes deterministic receipts. Live platform uploads stay gated.

## Studio UI

The local cockpit wraps the same pipeline and publish queue. It binds to `127.0.0.1:8765`. On loopback, `STUDIO_AUTH_REQUIRED` defaults to false, so the UI opens without a login wall. Mutations still require a same-origin CSRF token. Live publish stays rejected while `DRY_RUN_ONLY=true`.

LAN mode is separate. Set `STUDIO_ALLOW_LAN=true` or bind a non-loopback host only after configuring auth:

```bash
python -m src.studio hash-password
```

```
STUDIO_HOST=127.0.0.1
STUDIO_PORT=8765
STUDIO_AUTH_REQUIRED=false
STUDIO_SECRET=replace_with_a_long_random_string
STUDIO_PASSWORD_HASH=scrypt$...
STUDIO_ALLOW_LAN=false
DRY_RUN_ONLY=true
```

Startup refuses a LAN bind, or `STUDIO_AUTH_REQUIRED=true`, when `STUDIO_SECRET` or `STUDIO_PASSWORD_HASH` is missing. In auth-required mode, unauthenticated `/api/*` and media routes return 401. Session cookies are HttpOnly and SameSite=Lax. Optional `auth.json` can hold the same secret and hash; it is gitignored.

Then start the server and open [http://127.0.0.1:8765](http://127.0.0.1:8765):

```bash
python -m src.studio
```

The top bar switches between **Jobs** and **Brands & Bank**. Jobs keeps the existing cockpit. Brands & Bank edits brand YAML defaults and uploads approved PNG stills into `assets/avatars/{brand}/{style}/{pose}.png`. Guest packs live under `assets/avatars/guests/{guest_slug}/`. Missing poses fall back `talking_b` → `talking_a` → `neutral` → brand cover; jobs do not fail when optional poses are absent. Portraits are never generated per job.

## Resolve import

DaVinci Resolve Free drops FCPXML markers on import, so markers travel in the EDL sidecar.

1. **File → Import → Timeline** and choose `{job_slug}.fcpxml`.
2. In the Media Pool, right-click the imported timeline.
3. **Timelines → Import → Timeline Markers from EDL** and choose `{job_slug}_markers.edl`.

The EDL is timed from `01:00:00:00`, Resolve's default timeline start. Marker colors: high = red, medium = yellow, low = blue.

`RESOLVE_ADAPTER=studio` selects a stub exporter reserved for a future Resolve Studio scripting bridge.

## Brands

Profiles live in `brands/*.yaml`. Duplicate `brands/personal.yaml` or `brands/client_example.yaml`, change caption style, optional `caption_preset` (`clean_bottom` or `bold_center`), `crop_mode` (`center`), loudness, tone, audience, optional `.cube` LUT path, and prompt rules, then pass the new stem with `--brand`. Existing profiles without those style fields keep the defaults.

- `personal` targets -16 LUFS
- commercial / client profiles target -14 LUFS

## Fixture runs

Without a Gemini key you can still exercise export and render:

```bash
python -m src.pipeline run path\to\clip.mp4 --brand personal --edit-plan tests\fixtures\edit_plan.json --transcript tests\fixtures\transcript.json
```

## Tests

```bash
pytest
```

Unit tests cover rational frame math, FCPXML URL encoding, caption timestamp remap, hash-based skip, audio-only probing, audio FCPXML flags, caption `play_res`, publish state transitions, per-platform packet constraints, studio auth, and studio API smoke checks. The smoke tests build a short synthetic MP4 and a synthetic WAV, then run probe, audio prep, captions, FCPXML export, and 9:16 / hero renders from the fixture edit plan. Publish dry-run tests use local ready outputs and do not call external networks.
