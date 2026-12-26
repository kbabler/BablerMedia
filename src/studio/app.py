"""FastAPI studio: auth guard, job API, publish actions, and static cockpit."""

from __future__ import annotations

import secrets
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import REPO_ROOT, Settings, get_settings, load_brand
from src.pipeline import is_media, process_video
from src.publish_queue import PublishStateError, PublishStore, approve_job, queue_job, run_queue
from src.publishers import PLATFORMS
from src.studio.auth import (
    CSRF_HEADER,
    SESSION_COOKIE,
    auth_configured,
    auth_required,
    new_session,
    read_session,
    resolve_auth_material,
    sign_session,
    verify_password,
)
from src.db import JobStore
from src.studio.jobs import job_detail, list_studio_jobs
from src.studio.media import media_response, resolve_job_file

STATIC_DIR = Path(__file__).resolve().parent / "static"
PUBLIC_PATHS = {"/health", "/login"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_INGEST_LOCK = threading.Lock()
_INGEST_STATE: dict[str, Any] = {"running": False, "error": None, "source": None}


class SocialCopyBody(BaseModel):
    text: str


class JobNameBody(BaseModel):
    display_name: str


class PublishQueueBody(BaseModel):
    job_slug: str
    platforms: list[str] | None = None


class PublishApproveBody(BaseModel):
    job_slug: str
    platforms: list[str] = Field(min_length=1)


class PublishRunBody(BaseModel):
    job_slug: str | None = None
    dry_run: bool = True
    live: bool = False


def _origin_ok(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin:
        referer = request.headers.get("referer")
        if not referer:
            return True
        origin = referer
    parsed = urlparse(origin)
    host = request.headers.get("host", "")
    return parsed.netloc == host


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="BablerMedia Studio", docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.loopback_secret = secrets.token_urlsafe(32)

    def current_settings() -> Settings:
        return app.state.settings

    def signing_secret() -> str:
        cfg = current_settings()
        if auth_configured(cfg):
            secret, _ = resolve_auth_material(cfg)
            return secret
        return app.state.loopback_secret

    def session_from_request(request: Request) -> dict[str, Any] | None:
        return read_session(signing_secret(), request.cookies.get(SESSION_COOKIE))

    def csrf_error(request: Request, session: dict[str, Any]) -> JSONResponse | None:
        if request.method in SAFE_METHODS:
            return None
        if not _origin_ok(request):
            return JSONResponse({"detail": "CSRF origin check failed"}, status_code=403)
        token = request.headers.get(CSRF_HEADER)
        if not token or token != session.get("csrf"):
            return JSONResponse({"detail": "CSRF token missing or invalid"}, status_code=403)
        return None

    def attach_session_cookie(response, session: dict[str, Any]):
        response.set_cookie(
            SESSION_COOKIE,
            sign_session(signing_secret(), session),
            httponly=True,
            samesite="lax",
            secure=False,
            path="/",
        )
        return response

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        path = request.url.path
        cfg = current_settings()
        required = auth_required(cfg)
        if path.startswith("/static/") or path == "/health":
            return await call_next(request)
        if not required:
            if path == "/login" or (path == "/login" and request.method == "POST"):
                return RedirectResponse("/", status_code=303)
            session = session_from_request(request)
            issued = session is None
            if session is None:
                session = new_session()
            request.state.session = session
            blocked = csrf_error(request, session)
            if blocked is not None:
                if issued:
                    attach_session_cookie(blocked, session)
                return blocked
            response = await call_next(request)
            if issued:
                attach_session_cookie(response, session)
            return response
        if path in PUBLIC_PATHS or (path == "/login" and request.method == "POST"):
            return await call_next(request)
        try:
            session = session_from_request(request)
        except RuntimeError as exc:
            if path.startswith("/api/") or path.startswith("/media"):
                return JSONResponse({"detail": str(exc)}, status_code=503)
            return RedirectResponse("/login", status_code=303)
        if session is None:
            if path.startswith("/api/") or path.startswith("/media"):
                return JSONResponse({"detail": "Authentication required"}, status_code=401)
            return RedirectResponse("/login", status_code=303)
        request.state.session = session
        blocked = csrf_error(request, session)
        if blocked is not None:
            return blocked
        return await call_next(request)

    @app.get("/health")
    def health() -> dict[str, Any]:
        cfg = current_settings()
        return {
            "ok": True,
            "dry_run_only": cfg.dry_run_only,
            "auth_configured": auth_configured(cfg),
            "auth_required": auth_required(cfg),
        }

    @app.get("/login")
    def login_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "login.html")

    @app.post("/login")
    async def login(request: Request) -> JSONResponse:
        cfg = current_settings()
        if not auth_required(cfg):
            return RedirectResponse("/", status_code=303)
        secret, password_hash = resolve_auth_material(cfg)
        content_type = request.headers.get("content-type", "")
        password = ""
        if "application/json" in content_type:
            payload = await request.json()
            password = str(payload.get("password") or "")
        else:
            form = await request.form()
            password = str(form.get("password") or "")
        if not verify_password(password, password_hash):
            raise HTTPException(status_code=401, detail="Invalid password")
        session = new_session()
        response = JSONResponse({"ok": True, "csrf": session["csrf"]})
        response.set_cookie(
            SESSION_COOKIE,
            sign_session(secret, session),
            httponly=True,
            samesite="lax",
            secure=False,
            path="/",
        )
        return response

    @app.post("/logout")
    def logout() -> JSONResponse:
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response

    @app.get("/api/session")
    def api_session(request: Request) -> dict[str, Any]:
        cfg = current_settings()
        return {
            "ok": True,
            "csrf": request.state.session["csrf"],
            "dry_run_only": cfg.dry_run_only,
            "auth_required": auth_required(cfg),
            "platforms": list(PLATFORMS),
        }

    @app.get("/api/brands")
    def api_brands() -> dict[str, Any]:
        cfg = current_settings()
        brands = sorted(path.stem for path in cfg.brands_dir.glob("*.yaml"))
        return {"brands": brands}

    @app.get("/api/jobs")
    def api_jobs() -> dict[str, Any]:
        return {"jobs": list_studio_jobs(current_settings()), "ingest": dict(_INGEST_STATE)}

    @app.get("/api/jobs/{slug}")
    def api_job(slug: str) -> dict[str, Any]:
        try:
            return job_detail(slug, current_settings())
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/jobs/{slug}/name")
    def api_job_name(slug: str, body: JobNameBody) -> dict[str, Any]:
        cfg = current_settings()
        folder = cfg.ready_dir / slug
        record = JobStore(cfg.db_path).get_by_slug(slug)
        if record is None and not folder.is_dir():
            raise HTTPException(status_code=404, detail=f"Unknown job {slug}")
        try:
            display_name = JobStore(cfg.db_path).set_display_name(slug, body.display_name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "job_slug": slug, "display_name": display_name}

    @app.put("/api/jobs/{slug}/social-copy")
    def api_social_copy(slug: str, body: SocialCopyBody) -> dict[str, Any]:
        folder = current_settings().ready_dir / slug
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail=f"Unknown job {slug}")
        path = folder / "social_copy.md"
        path.write_text(body.text, encoding="utf-8")
        return {"ok": True, "path": str(path)}

    @app.post("/api/jobs/ingest")
    async def api_ingest(
        brand: str = Form("personal"),
        notes: str = Form(""),
        render_master: bool = Form(True),
        media: UploadFile | None = File(None),
        cover: UploadFile | None = File(None),
        inbox_name: str | None = Form(None),
    ) -> dict[str, Any]:
        cfg = current_settings()
        try:
            brand_profile = load_brand(brand, cfg.brands_dir)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        cfg.inbox_dir.mkdir(parents=True, exist_ok=True)
        if media is not None and media.filename:
            filename = Path(media.filename).name
            dest = cfg.inbox_dir / filename
            dest.write_bytes(await media.read())
        elif inbox_name:
            dest = cfg.inbox_dir / Path(inbox_name).name
        else:
            raise HTTPException(status_code=400, detail="Provide a media upload or inbox filename")
        if not dest.exists() or not is_media(dest):
            raise HTTPException(status_code=400, detail=f"Not a supported media file: {dest.name}")
        if notes.strip():
            dest.with_suffix(".txt").write_text(notes, encoding="utf-8")
        if cover is not None and cover.filename:
            cover_name = Path(cover.filename).name
            suffix = Path(cover_name).suffix.lower() or ".jpeg"
            (cfg.inbox_dir / f"{dest.stem}{suffix}").write_bytes(await cover.read())

        def _run() -> None:
            try:
                process_video(
                    dest,
                    brand_profile,
                    cfg,
                    render_master_flag=render_master,
                )
            except Exception as exc:  # noqa: BLE001 - surface pipeline errors to the cockpit
                _INGEST_STATE["error"] = str(exc)
            finally:
                _INGEST_STATE["running"] = False

        with _INGEST_LOCK:
            if _INGEST_STATE["running"]:
                raise HTTPException(status_code=409, detail="An ingest job is already running")
            _INGEST_STATE.update({"running": True, "error": None, "source": dest.name})
        thread = threading.Thread(target=_run, daemon=True)
        thread.start()
        return {"ok": True, "source": dest.name, "brand": brand}

    @app.get("/api/publish/queue")
    def api_publish_queue(job_slug: str | None = None) -> dict[str, Any]:
        rows = PublishStore(current_settings().db_path).list_jobs(job_slug)
        return {
            "items": [
                {
                    "job_slug": row.job_slug,
                    "platform": row.platform,
                    "status": row.status,
                    "payload_hash": row.payload_hash,
                    "error": row.error,
                    "external_id": row.external_id,
                }
                for row in rows
            ]
        }

    @app.post("/api/publish/queue")
    def api_publish_stage(body: PublishQueueBody) -> dict[str, Any]:
        cfg = current_settings()
        try:
            records = queue_job(
                body.job_slug,
                ready_dir=cfg.ready_dir,
                publish_dir=cfg.publish_dir,
                db_path=cfg.db_path,
                repo_root=REPO_ROOT,
                platforms=body.platforms,
            )
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "items": [
                {"job_slug": row.job_slug, "platform": row.platform, "status": row.status}
                for row in records
            ]
        }

    @app.post("/api/publish/approve")
    def api_publish_approve(body: PublishApproveBody) -> dict[str, Any]:
        try:
            records = approve_job(body.job_slug, body.platforms, db_path=current_settings().db_path)
        except PublishStateError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "items": [
                {"job_slug": row.job_slug, "platform": row.platform, "status": row.status}
                for row in records
            ]
        }

    @app.post("/api/publish/run")
    def api_publish_run(body: PublishRunBody) -> dict[str, Any]:
        cfg = current_settings()
        live = body.live or not body.dry_run
        if live and cfg.dry_run_only:
            raise HTTPException(status_code=403, detail="Live publish is disabled while DRY_RUN_ONLY=true")
        try:
            results = run_queue(
                db_path=cfg.db_path,
                publish_dir=cfg.publish_dir,
                dry_run=not live,
                job_slug=body.job_slug,
            )
        except PublishStateError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "items": [
                {
                    "job_slug": record.job_slug,
                    "platform": record.platform,
                    "status": record.status,
                    "result": result.to_dict(),
                }
                for record, result in results
            ]
        }

    @app.get("/api/media/{slug}/{name:path}")
    def api_media(slug: str, name: str, request: Request):
        cfg = current_settings()
        path = resolve_job_file(slug, name, [cfg.ready_dir, cfg.publish_dir])
        return media_response(path, request)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
