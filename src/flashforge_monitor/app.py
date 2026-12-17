"""The web application: JSON API, live updates, camera, login and the static PWA."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from flashforge_core.monitor import Monitor
from flashforge_core.printer import Printer, PrinterError, PrinterRejected
from flashforge_core.store import Store
from pydantic import BaseModel
from starlette.middleware.sessions import SessionMiddleware

from . import __version__
from .auth import OIDC, SESSION_SECONDS, AuthError, current_user, require_csrf
from .camera import BOUNDARY, CameraHub
from .config import Config
from .push import MESSAGES, PUSH_EVENTS, Pusher

log = logging.getLogger("flashforge_monitor")
STATIC = Path(__file__).parent / "static"

CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'"
)


class LightBody(BaseModel):
    on: bool


class CancelBody(BaseModel):
    confirm: bool = False


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscription(BaseModel):
    endpoint: str
    keys: PushKeys


class PushEndpoint(BaseModel):
    endpoint: str


def _session_secret(config: Config) -> str:
    if config.secret_key:
        return config.secret_key
    path = config.data_dir / "session_secret"
    config.data_dir.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


def _pretty(file: str) -> str:
    name = file
    for _ in range(2):
        for suffix in (".3mf", ".gcode", ".gx"):
            if name.lower().endswith(suffix):
                name = name[: -len(suffix)]
    return name or "Your print"


def create_app(config: Config, *, printer: Printer | None = None, oidc: OIDC | None = None) -> FastAPI:
    store = Store(config.data_dir / "history.db")
    pusher = Pusher(store, config.data_dir, config.vapid_subject)
    printer = printer or Printer(
        host=config.printer_host,
        serial=config.printer_serial,
        check_code=config.printer_check_code,
        tcp_port=config.tcp_port,
        api_port=config.api_port,
        camera_port=config.camera_port,
    )

    async def on_event(kind: str, state: dict[str, Any], job: dict[str, Any] | None) -> None:
        if kind in PUSH_EVENTS:
            title, body = MESSAGES[kind]
            await pusher.notify(title, body.format(file=_pretty((job or {}).get("file", ""))), tag="print")

    monitor = Monitor(
        printer,
        store,
        name=config.printer_name,
        poll_active=config.poll_active,
        poll_idle=config.poll_idle,
        can_control=config.can_control,
        on_event=on_event,
    )
    camera = CameraHub(lambda: printer.default_camera_url)
    login = oidc or (OIDC(config) if config.auth == "oidc" else None)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        monitor.start()
        try:
            yield
        finally:
            await monitor.stop()
            await camera.shutdown()
            if login:
                await login.aclose()
            store.close()

    app = FastAPI(
        title="FlashForge Monitor",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = config
    app.state.monitor = monitor
    app.state.store = store
    app.state.camera = camera
    app.add_middleware(
        SessionMiddleware,
        secret_key=_session_secret(config),
        max_age=SESSION_SECONDS,
        same_site="lax",
        https_only=config.public_url.startswith("https://"),
        session_cookie="ffm_session",
    )

    @app.middleware("http")
    async def headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path.startswith(("/api/", "/auth/")):
            response.headers["Cache-Control"] = "no-store"
        return response

    # --- public ------------------------------------------------------------------------------
    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        return {"ok": True, "printer_online": monitor.state.get("online", False), "version": __version__}

    @app.get("/manifest.webmanifest")
    async def manifest() -> FileResponse:
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    async def service_worker() -> FileResponse:
        return FileResponse(
            STATIC / "sw.js",
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    @app.get("/auth/login")
    async def auth_login(request: Request, next: str = "/") -> Response:  # noqa: A002
        if login is None:
            return RedirectResponse("/")
        try:
            url = await login.begin(request.session, next)
        except AuthError as error:
            return HTMLResponse(_message_page("Sign-in is unavailable", str(error)), status_code=503)
        return RedirectResponse(url)

    @app.get("/auth/callback")
    async def auth_callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
        if login is None:
            return RedirectResponse("/")
        if error or not code:
            return HTMLResponse(_message_page("Sign-in cancelled", "The login provider did not sign you in."), 400)
        try:
            target = await login.finish(request.session, code, state)
        except AuthError as failure:
            return HTMLResponse(_message_page("Not signed in", str(failure)), status_code=403)
        return RedirectResponse(target, status_code=303)

    @app.post("/auth/logout", dependencies=[Depends(require_csrf)])
    async def auth_logout(request: Request) -> dict[str, bool]:
        request.session.clear()
        return {"ok": True}

    # --- the app shell: needs a session, otherwise bounce to the login -------------------------
    @app.get("/", response_model=None)
    async def index(request: Request) -> Response:
        try:
            current_user(request)
        except HTTPException:
            return RedirectResponse("/auth/login?next=" + quote(request.url.path))
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/static/{path:path}")
    async def static_files(path: str) -> Response:
        target = (STATIC / path).resolve()
        if not target.is_file() or STATIC.resolve() not in target.parents:
            raise HTTPException(404)
        return FileResponse(target, headers={"Cache-Control": "no-cache"})

    # --- API ---------------------------------------------------------------------------------
    api = Depends(current_user)

    @app.get("/api/me")
    async def me(user: dict[str, Any] = api) -> dict[str, Any]:
        return {
            "user": user.get("name", ""),
            "auth": config.auth,
            "read_only": not monitor.can_control,
            "version": __version__,
        }

    @app.get("/api/state")
    async def state(_: dict[str, Any] = api) -> dict[str, Any]:
        return monitor.snapshot()

    @app.get("/api/temps")
    async def temps(_: dict[str, Any] = api) -> dict[str, Any]:
        return {
            "fields": ["t", "nozzle", "bed", "nozzle_target", "bed_target"],
            "samples": list(monitor.temps),
        }

    @app.get("/api/history")
    async def history(_: dict[str, Any] = api) -> list[dict[str, Any]]:
        return store.history(50)

    @app.get("/api/events")
    async def events(request: Request, _: dict[str, Any] = api) -> StreamingResponse:
        queue = monitor.subscribe()

        async def stream() -> AsyncIterator[str]:
            try:
                while True:
                    try:
                        async with asyncio.timeout(20):
                            snap = await queue.get()
                    except TimeoutError:
                        if await request.is_disconnected():
                            return
                        yield ": keepalive\n\n"
                        continue
                    yield f"data: {json.dumps(snap)}\n\n"
            finally:
                monitor.unsubscribe(queue)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/camera")
    async def camera_stream(_: dict[str, Any] = api) -> StreamingResponse:
        return StreamingResponse(
            camera.frames(),
            media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/camera/snapshot")
    async def camera_snapshot(_: dict[str, Any] = api) -> Response:
        frame = await camera.snapshot()
        if frame is None:
            raise HTTPException(503, "The printer camera is not available.")
        return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def run(name: str, on: bool | None = None) -> dict[str, bool]:
        try:
            await monitor.command(name, on=on)
        except PrinterRejected as error:
            raise HTTPException(409, str(error)) from error
        except PrinterError as error:
            raise HTTPException(502, str(error)) from error
        return {"ok": True}

    guard = [Depends(require_csrf)]

    @app.post("/api/job/pause", dependencies=guard)
    async def job_pause(_: dict[str, Any] = api) -> dict[str, bool]:
        return await run("pause")

    @app.post("/api/job/resume", dependencies=guard)
    async def job_resume(_: dict[str, Any] = api) -> dict[str, bool]:
        return await run("resume")

    @app.post("/api/job/cancel", dependencies=guard)
    async def job_cancel(body: CancelBody, _: dict[str, Any] = api) -> dict[str, bool]:
        if not body.confirm:
            raise HTTPException(400, "Cancelling needs confirm=true")
        return await run("cancel")

    @app.post("/api/light", dependencies=guard)
    async def light(body: LightBody, _: dict[str, Any] = api) -> dict[str, bool]:
        return await run("light", on=body.on)

    # --- push --------------------------------------------------------------------------------
    @app.get("/api/push/key")
    async def push_key(_: dict[str, Any] = api) -> dict[str, str]:
        return {"key": pusher.public_key}

    @app.post("/api/push/subscribe", dependencies=guard)
    async def push_subscribe(body: PushSubscription, user: dict[str, Any] = api) -> dict[str, bool]:
        if not body.endpoint.startswith("https://") or len(body.endpoint) > 1024:
            raise HTTPException(400, "Bad push endpoint")
        store.add_subscription(body.endpoint, body.keys.p256dh, body.keys.auth, user.get("sub", ""))
        return {"ok": True}

    @app.post("/api/push/unsubscribe", dependencies=guard)
    async def push_unsubscribe(body: PushEndpoint, _: dict[str, Any] = api) -> dict[str, bool]:
        store.remove_subscription(body.endpoint)
        return {"ok": True}

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException) -> JSONResponse:
        return JSONResponse({"error": error.detail}, status_code=error.status_code)

    return app


def _message_page(title: str, text: str) -> str:
    from html import escape

    return (
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)}</title><link rel=stylesheet href=/static/style.css>"
        f"<main class=message><h1>{escape(title)}</h1><p>{escape(text)}</p><p><a href=/auth/login>Try again</a></p></main>"
    )
