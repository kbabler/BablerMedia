"""Metadata-first b-roll resolver. Temp bytes stay in the job folder and are purged by default."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname, urlopen

from src.config import REPO_ROOT
from src.timeline import BRollCue, EditPlan

DEFAULT_INDEX = REPO_ROOT / "broll" / "index.json"
DEFAULT_LICENSES = ("CC0", "Pexels", "Pixabay", "public-domain")
FetchFn = Callable[[str, Path], None]


def load_index(path: Path | None = None) -> list[dict]:
    index_path = path or DEFAULT_INDEX
    if not index_path.exists():
        return []
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"B-roll index must be a list: {index_path}")
    return payload


def orientation_for(width: int, height: int) -> str:
    if height > width:
        return "portrait"
    if width > height:
        return "landscape"
    return "square"


def _tokens(text: str) -> set[str]:
    return {part for part in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split() if len(part) > 3}


def match_clip(
    cue: BRollCue,
    catalog: list[dict],
    *,
    orientation: str,
    allowed_licenses: tuple[str, ...] = DEFAULT_LICENSES,
) -> dict | None:
    cue_tokens = _tokens(cue.description)
    for item in catalog:
        if str(item.get("orientation") or "") != orientation:
            continue
        if str(item.get("license") or "") not in allowed_licenses:
            continue
        if cue_tokens and cue_tokens.isdisjoint(_tokens(str(item.get("description") or ""))):
            continue
        return item
    return None


def default_fetch(url: str, dest: Path) -> None:
    parsed = urlparse(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if parsed.scheme in {"", "file"}:
        source = Path(url2pathname(unquote(parsed.path))) if parsed.scheme == "file" else Path(url)
        shutil.copyfile(source, dest)
        return
    with urlopen(url, timeout=20) as response, dest.open("wb") as handle:  # noqa: S310 - caller controls index URLs
        shutil.copyfileobj(response, handle)


def resolve_broll(
    plan: EditPlan,
    *,
    processing_dir: Path,
    media_width: int,
    media_height: int,
    keep_broll: bool = False,
    index_path: Path | None = None,
    allowed_licenses: tuple[str, ...] = DEFAULT_LICENSES,
    fetcher: FetchFn | None = None,
) -> Path:
    catalog = load_index(index_path)
    orientation = orientation_for(media_width, media_height)
    tmp_dir = processing_dir / "broll_tmp"
    fetch = fetcher or default_fetch
    items: list[dict] = []
    for index, cue in enumerate(plan.b_roll_cues, start=1):
        match = match_clip(
            cue,
            catalog,
            orientation=orientation,
            allowed_licenses=allowed_licenses,
        )
        record = {
            "index": index,
            "description": cue.description,
            "start": cue.start,
            "end": cue.end,
            "status": "marker",
            "orientation": orientation,
        }
        if match is None:
            items.append(record)
            continue
        suffix = Path(str(match.get("url") or "clip.mp4")).suffix or ".mp4"
        dest = tmp_dir / f"{match['id']}{suffix}"
        try:
            fetch(str(match["url"]), dest)
            record.update(
                {
                    "status": "fetched",
                    "id": match["id"],
                    "license": match.get("license"),
                    "url": match.get("url"),
                    "temp_path": str(dest),
                }
            )
        except Exception as exc:  # noqa: BLE001 - unmatched or failed fetches stay markers
            record["status"] = "marker"
            record["error"] = str(exc)
        items.append(record)
    manifest = processing_dir / "broll_manifest.json"
    manifest.write_text(json.dumps({"items": items}, indent=2) + "\n", encoding="utf-8")
    if not keep_broll and tmp_dir.exists():
        shutil.rmtree(tmp_dir)
        for item in items:
            item.pop("temp_path", None)
        manifest.write_text(json.dumps({"items": items}, indent=2) + "\n", encoding="utf-8")
    return manifest
