"""Safe media path resolution and Range-enabled file responses."""

from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import Response, StreamingResponse

SAFE_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def resolve_job_file(slug: str, name: str, roots: list[Path]) -> Path:
    if not slug or any(part in slug for part in ("/", "\\", "..")):
        raise HTTPException(status_code=400, detail="Invalid job slug")
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise HTTPException(status_code=400, detail="Invalid media path")
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise HTTPException(status_code=400, detail="Invalid media path")
    for root in roots:
        job_root = (root / slug).resolve()
        candidate = (job_root / relative).resolve()
        if _is_within(candidate, job_root) and candidate.is_file():
            return candidate
    raise HTTPException(status_code=404, detail="Media not found")


def _parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    if not header or not header.startswith("bytes="):
        return None
    spec = header.split("=", 1)[1].split(",", 1)[0].strip()
    start_raw, _, end_raw = spec.partition("-")
    try:
        if start_raw == "":
            length = int(end_raw)
            start = max(size - length, 0)
            end = size - 1
        else:
            start = int(start_raw)
            end = int(end_raw) if end_raw else size - 1
    except ValueError as exc:
        raise HTTPException(status_code=416, detail="Invalid Range header") from exc
    if start < 0 or end < start or start >= size:
        raise HTTPException(status_code=416, detail="Range not satisfiable")
    return start, min(end, size - 1)


def _iter_file(path: Path, start: int, end: int, chunk_size: int = 1024 * 256):
    with path.open("rb") as handle:
        handle.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            chunk = handle.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def media_response(path: Path, request: Request) -> Response:
    size = path.stat().st_size
    media_type = "application/octet-stream"
    suffix = path.suffix.lower()
    if suffix == ".mp4":
        media_type = "video/mp4"
    elif suffix in {".json", ".txt", ".md", ".edl", ".fcpxml", ".ass"}:
        media_type = "text/plain; charset=utf-8"
    byte_range = _parse_range(request.headers.get("range"), size)
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{path.name}"',
    }
    if byte_range is None:
        headers["Content-Length"] = str(size)
        return StreamingResponse(
            _iter_file(path, 0, size - 1 if size else 0),
            media_type=media_type,
            headers=headers,
        )
    start, end = byte_range
    headers["Content-Length"] = str(end - start + 1)
    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(
        _iter_file(path, start, end),
        status_code=206,
        media_type=media_type,
        headers=headers,
    )
