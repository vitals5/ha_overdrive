"""End-to-end tests for OverdriveStreamBridge (WS H.264 -> HTTP MPEG-TS)."""

from __future__ import annotations

import asyncio
import io
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import aiohttp
import av
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image

from custom_components.overdrive.api import OverdriveApiClient
from custom_components.overdrive.stream_bridge import OverdriveStreamBridge
from tests.conftest import generate_h264_annexb_chunks


@dataclass
class MockWsStreamServerState:
    """Mutable state for the mock OverDrive WebSocket streaming server."""

    device_id: str = "byd-ws1234"
    access_code: str = "streamcode"
    jwt: str = "ws-jwt-1"
    ws_connections: int = 0
    active_ws_count: int = 0
    active_view: int = 0
    view_switches: list[int] = field(default_factory=list)
    sps_pps: bytes = b""
    frame_chunks: list[bytes] = field(default_factory=list)
    keep_open: bool = True
    close_first_with_1012: bool = False


def _build_ws_mock_app(state: MockWsStreamServerState) -> web.Application:
    """Build a mock OverDrive server serving auth, view switches, and /ws H.264."""
    app = web.Application()

    async def auth_status(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "deviceId": state.device_id})

    async def auth_token(request: web.Request) -> web.Response:
        body = await request.json()
        if body.get("token") != f"{state.device_id}-{state.access_code}":
            return web.json_response({"success": False, "error": "Invalid token"})
        return web.json_response(
            {"success": True, "jwt": state.jwt, "deviceId": state.device_id, "expiresIn": 3600}
        )

    async def set_view(request: web.Request) -> web.Response:
        if request.headers.get("Authorization") != f"Bearer {state.jwt}":
            return web.Response(status=401)
        mode = int(request.match_info["mode"])
        state.active_view = mode
        state.view_switches.append(mode)
        return web.json_response({"success": True, "viewMode": mode})

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        token = request.query.get("token")
        auth = request.headers.get("Authorization", "")
        if token != state.jwt and auth != f"Bearer {state.jwt}":
            return web.Response(status=401)

        ws = web.WebSocketResponse()
        await ws.prepare(request)
        state.ws_connections += 1
        state.active_ws_count += 1
        try:
            await ws.send_bytes(state.sps_pps)
            for chunk in state.frame_chunks[:3]:
                await ws.send_bytes(chunk)
                await asyncio.sleep(0.01)

            if state.close_first_with_1012 and state.ws_connections == 1:
                await ws.close(code=1012, message=b"Stream restarting")
                return ws

            for chunk in state.frame_chunks[3:]:
                await ws.send_bytes(chunk)
                await asyncio.sleep(0.01)

            while state.keep_open and not ws.closed:
                try:
                    msg = await ws.receive(timeout=0.05)
                except TimeoutError:
                    continue
                if msg.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.ERROR,
                ):
                    break
        finally:
            state.active_ws_count -= 1
        return ws

    app.router.add_get("/auth/status", auth_status)
    app.router.add_post("/auth/token", auth_token)
    app.router.add_post("/api/stream/view/{mode}", set_view)
    app.router.add_get("/ws", ws_handler)
    return app


async def _read_ts_bytes(
    session: aiohttp.ClientSession,
    url: str,
    min_bytes: int = 8_000,
    timeout: float = 4.0,
) -> bytes:
    """Read streamed MPEG-TS bytes until at least `min_bytes` or timeout."""
    buf = bytearray()
    async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
        assert resp.status == 200
        assert resp.headers["Content-Type"].startswith("video/mp2t")
        deadline = asyncio.get_running_loop().time() + timeout
        while len(buf) < min_bytes:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            try:
                chunk = await asyncio.wait_for(resp.content.read(4096), timeout=remaining)
            except TimeoutError:
                break
            if not chunk:
                break
            buf.extend(chunk)
    return bytes(buf)


def _decode_mpegts_frames(ts_bytes: bytes) -> list[av.VideoFrame]:
    """Decode MPEG-TS byte payload with PyAV."""
    frames: list[av.VideoFrame] = []
    with av.open(io.BytesIO(ts_bytes), format="mpegts") as container:
        for frame in container.decode(video=0):
            frames.append(frame)
    return frames


@pytest.fixture
async def ws_mock_server() -> AsyncIterator[tuple[MockWsStreamServerState, TestServer]]:
    """Start mock OverDrive WebSocket stream server with real H.264 frames."""
    sps_pps, frame_chunks = generate_h264_annexb_chunks(
        num_frames=10, width=128, height=96, fps=15
    )
    state = MockWsStreamServerState(sps_pps=sps_pps, frame_chunks=frame_chunks)
    app = _build_ws_mock_app(state)
    async with TestServer(app) as server:
        yield state, server


async def test_end_to_end_ws_to_mpegts_pyav_decode(
    ws_mock_server: tuple[MockWsStreamServerState, TestServer],
) -> None:
    """Stream real H.264 over /ws -> OverdriveStreamBridge -> HTTP MPEG-TS -> PyAV."""
    state, server = ws_mock_server
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, state.access_code)
        bridge = OverdriveStreamBridge(client, session, idle_timeout=0.3)
        await bridge.async_start()
        try:
            url = bridge.get_stream_url(view_mode=0)
            ts_bytes = await _read_ts_bytes(session, url, min_bytes=6_000)
            assert len(ts_bytes) > 0
            assert state.view_switches == [0]

            frames = _decode_mpegts_frames(ts_bytes)
            assert len(frames) >= 4
            assert all(f.width == 128 and f.height == 96 for f in frames)
        finally:
            state.keep_open = False
            await bridge.async_stop()


async def test_multi_viewer_fanout_and_cached_jpeg_and_idle_close(
    ws_mock_server: tuple[MockWsStreamServerState, TestServer],
) -> None:
    """Verify multi-viewer fan-out shares 1 /ws, caches JPEG, and closes on idle."""
    state, server = ws_mock_server
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, state.access_code)
        bridge = OverdriveStreamBridge(client, session, idle_timeout=0.25)
        await bridge.async_start()
        try:
            assert await bridge.async_get_cached_jpeg(0) is None

            url = bridge.get_stream_url(view_mode=0)
            t1 = asyncio.create_task(_read_ts_bytes(session, url, min_bytes=4_000))
            await asyncio.sleep(0.05)
            t2 = asyncio.create_task(_read_ts_bytes(session, url, min_bytes=4_000))

            ts1, ts2 = await asyncio.gather(t1, t2)
            assert state.ws_connections == 1
            assert len(_decode_mpegts_frames(ts1)) >= 1
            assert len(_decode_mpegts_frames(ts2)) >= 1

            # Cached keyframe should decode to valid JPEG
            jpeg = await bridge.async_get_cached_jpeg(0)
            assert jpeg is not None
            with Image.open(io.BytesIO(jpeg)) as img:
                assert img.format == "JPEG"
                assert img.size == (128, 96)

            # After both HTTP viewers disconnected, idle grace closes upstream /ws
            await asyncio.sleep(0.45)
            assert state.active_ws_count == 0
            assert not bridge.upstream_connected
        finally:
            state.keep_open = False
            await bridge.async_stop()


async def test_bridge_rejects_invalid_secret_and_bad_view(
    ws_mock_server: tuple[MockWsStreamServerState, TestServer],
) -> None:
    """Verify unauthorized path secret returns 403 and non-numeric view returns 400."""
    state, server = ws_mock_server
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, state.access_code)
        bridge = OverdriveStreamBridge(client, session, idle_timeout=0.3)
        await bridge.async_start()
        try:
            bad_secret_url = f"http://127.0.0.1:{bridge.port}/stream/wrongsecret/live.ts"
            async with session.get(bad_secret_url) as resp:
                assert resp.status == 403

            bad_view_url = f"http://127.0.0.1:{bridge.port}/stream/{bridge.secret}/view/abc.ts"
            async with session.get(bad_view_url) as resp:
                assert resp.status == 400
        finally:
            state.keep_open = False
            await bridge.async_stop()


async def test_ws_1012_restart_reconnects_seamlessly(
    ws_mock_server: tuple[MockWsStreamServerState, TestServer],
) -> None:
    """Verify upstream WS 1012 restart reconnects without dropping downstream client."""
    state, server = ws_mock_server
    state.close_first_with_1012 = True
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, state.access_code)
        bridge = OverdriveStreamBridge(client, session, idle_timeout=0.3)
        await bridge.async_start()
        try:
            url = bridge.get_stream_url(view_mode=0)
            ts_bytes = await _read_ts_bytes(session, url, min_bytes=6_000, timeout=5.0)
            assert state.ws_connections >= 2
            frames = _decode_mpegts_frames(ts_bytes)
            assert len(frames) >= 4
        finally:
            state.keep_open = False
            await bridge.async_stop()
