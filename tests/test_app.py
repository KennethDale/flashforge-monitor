from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI

from flashforge_monitor.app import create_app
from flashforge_monitor.auth import OIDC
from flashforge_monitor.config import Config, ConfigError
from flashforge_monitor.simulator import FRAME, SimPrinter

H = {"X-Requested-With": "ffm"}


async def started(app: FastAPI) -> None:
    """Run lifespan startup by hand (httpx's ASGITransport doesn't) and wait for the first poll."""
    app.state.lifespan = app.router.lifespan_context(app)
    await app.state.lifespan.__aenter__()
    for _ in range(100):
        if app.state.monitor.state["online"]:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("printer never came online")


async def stopped(app: FastAPI) -> None:
    await app.state.lifespan.__aexit__(None, None, None)


@pytest.fixture
async def client(config: Config) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(config)
    await started(app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await stopped(app)


async def test_state_and_pages(client: httpx.AsyncClient):
    state = (await client.get("/api/state")).json()
    assert state["online"] and state["phase"] == "idle" and state["control"] is True
    assert "camera_url" not in state
    page = await client.get("/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert (await client.get("/manifest.webmanifest")).json()["display"] == "standalone"
    assert (await client.get("/sw.js")).headers["service-worker-allowed"] == "/"
    assert (await client.get("/healthz")).json()["printer_online"] is True
    assert (await client.get("/static/../app.py")).status_code == 404
    assert (await client.get("/api/me")).json()["read_only"] is False


async def test_controls_need_csrf_header_and_confirm(client: httpx.AsyncClient, sim: SimPrinter):
    sim.start_print()
    await asyncio.sleep(0.3)
    assert (await client.post("/api/job/pause")).status_code == 403
    assert (await client.post("/api/job/pause", headers=H)).status_code == 200
    assert sim.status == "PAUSED"
    assert (await client.post("/api/job/cancel", headers=H, json={})).status_code == 400
    assert (await client.post("/api/job/cancel", headers=H, json={"confirm": False})).status_code == 400
    assert sim.status == "PAUSED"
    assert (await client.post("/api/job/resume", headers=H)).status_code == 200
    assert (await client.post("/api/light", headers=H, json={"on": False})).status_code == 200
    assert sim.light is False


async def test_command_errors_are_readable(client: httpx.AsyncClient):
    response = await client.post("/api/job/pause", headers=H)
    assert response.status_code == 409 and "no print" in response.json()["error"]


async def test_history_and_temps(client: httpx.AsyncClient, sim: SimPrinter):
    sim.start_print("cube.gcode")
    await asyncio.sleep(0.4)
    history = (await client.get("/api/history")).json()
    assert history[0]["file"] == "cube.gcode" and history[0]["result"] == "running"
    temps = (await client.get("/api/temps")).json()
    assert temps["fields"][0] == "t" and len(temps["samples"]) >= 1


async def test_event_stream_over_real_server(config: Config, sim: SimPrinter):
    """ASGITransport buffers bodies, so the SSE endpoint is tested through a real uvicorn server."""
    import socket

    import uvicorn

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(config), host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10) as c:
            for _ in range(100):
                try:
                    if (await c.get("/healthz")).status_code == 200:
                        break
                except httpx.HTTPError:
                    await asyncio.sleep(0.05)
            sim.start_print("live.gcode")
            async with c.stream("GET", "/api/events") as response:
                assert response.headers["content-type"].startswith("text/event-stream")
                seen = []
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        seen.append(line)
                        if '"printing"' in line:
                            break
                assert seen and "live.gcode" in seen[-1]
    finally:
        server.should_exit = True
        await task


async def test_camera_snapshot(client: httpx.AsyncClient):
    response = await client.get("/api/camera/snapshot")
    assert response.status_code == 200 and response.content == FRAME


async def test_push_subscription_roundtrip(client: httpx.AsyncClient):
    assert len((await client.get("/api/push/key")).json()["key"]) > 60
    sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}}
    assert (await client.post("/api/push/subscribe", headers=H, json=sub)).status_code == 200
    assert (
        await client.post("/api/push/subscribe", headers=H, json={**sub, "endpoint": "http://x"})
    ).status_code == 400
    assert (
        await client.post("/api/push/unsubscribe", headers=H, json={"endpoint": sub["endpoint"]})
    ).status_code == 200


async def test_read_only_mode(config: Config):
    app = create_app(replace(config, read_only=True))
    await started(app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        assert (await c.get("/api/state")).json()["control"] is False
        assert (await c.post("/api/light", headers=H, json={"on": False})).status_code == 409
    await stopped(app)


# --- OIDC ---------------------------------------------------------------------------------------
ISSUER = "https://id.example"


def provider(groups: list[str]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "userinfo_endpoint": f"{ISSUER}/userinfo",
                },
            )
        if path == "/token":
            form = parse_qs(request.content.decode())
            assert form["code_verifier"] and form["code"] == ["good"]
            return httpx.Response(200, json={"access_token": "tok"})
        if path == "/userinfo":
            assert request.headers["authorization"] == "Bearer tok"
            return httpx.Response(200, json={"sub": "u1", "name": "Ken", "groups": groups})
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
def oidc_config(config: Config) -> Config:
    return replace(
        config,
        auth="oidc",
        public_url="https://5m.example",
        oidc_issuer=ISSUER,
        oidc_client_id="cid",
        oidc_client_secret="secret",
        oidc_group="printer",
    )


async def login_client(oidc_config: Config, groups: list[str]) -> tuple[FastAPI, httpx.AsyncClient]:
    app = create_app(oidc_config, oidc=OIDC(oidc_config, provider(groups)))
    await started(app)
    return app, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://5m.example")


async def test_oidc_blocks_anonymous_and_redirects(oidc_config: Config):
    app, c = await login_client(oidc_config, ["printer"])
    async with c:
        assert (await c.get("/api/state")).status_code == 401
        assert (await c.post("/api/light", headers=H, json={"on": True})).status_code == 401
        assert (await c.get("/api/camera/snapshot")).status_code == 401
        assert (await c.get("/healthz")).status_code == 200
        page = await c.get("/")
        assert page.status_code in (302, 307) and page.headers["location"].startswith("/auth/login")
    await stopped(app)


async def test_oidc_login_flow_with_group(oidc_config: Config):
    app, c = await login_client(oidc_config, ["printer"])
    async with c:
        start = await c.get("/auth/login?next=/")
        url = urlparse(start.headers["location"])
        query = parse_qs(url.query)
        assert url.path == "/authorize" and query["code_challenge_method"] == ["S256"]
        assert query["redirect_uri"] == ["https://5m.example/auth/callback"]
        done = await c.get("/auth/callback", params={"code": "good", "state": query["state"][0]})
        assert done.status_code == 303
        assert (await c.get("/api/me")).json()["user"] == "Ken"
        assert (await c.get("/")).status_code == 200
        await c.post("/auth/logout", headers=H)
        assert (await c.get("/api/state")).status_code == 401
    await stopped(app)


async def test_oidc_rejects_user_outside_group_and_bad_state(oidc_config: Config):
    app, c = await login_client(oidc_config, ["other"])
    async with c:
        query = parse_qs(urlparse((await c.get("/auth/login")).headers["location"]).query)
        denied = await c.get("/auth/callback", params={"code": "good", "state": query["state"][0]})
        assert denied.status_code == 403 and "not allowed" in denied.text
        assert (await c.get("/api/state")).status_code == 401
        forged = await c.get("/auth/callback", params={"code": "good", "state": "forged"})
        assert forged.status_code == 403
    await stopped(app)


def test_config_validation():
    base = {"FFM_PRINTER_HOST": "10.0.0.5"}
    with pytest.raises(ConfigError, match="OIDC"):
        Config.from_env(base)
    cfg = Config.from_env({**base, "FFM_AUTH": "none"})
    assert cfg.printer_host == "10.0.0.5" and cfg.can_control is False
    oidc = {
        **base,
        "FFM_PUBLIC_URL": "https://x",
        "FFM_OIDC_ISSUER": "https://i",
        "FFM_OIDC_CLIENT_ID": "a",
        "FFM_OIDC_CLIENT_SECRET": "b",
    }
    with pytest.raises(ConfigError, match="FFM_OIDC_GROUP"):
        Config.from_env(oidc)
    assert Config.from_env({**oidc, "FFM_OIDC_GROUP": "g", "FFM_PRINTER_CHECK_CODE": "1"}).can_control
    assert Config.from_env({**oidc, "FFM_READ_ONLY": "true"}).read_only
    with pytest.raises(ConfigError, match="PRINTER_HOST"):
        Config.from_env({"FFM_AUTH": "none"})
