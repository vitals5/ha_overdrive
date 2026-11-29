"""Tests for OverdriveApiClient against a realistic mock OverDrive HTTP server."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.overdrive.api import (
    OverdriveApiClient,
    OverdriveAuthError,
    OverdriveConnectionError,
    OverdriveError,
    OverdriveRateLimitError,
    OverdriveStreamError,
)


@dataclass
class MockOverdriveServerState:
    """Mutable state backing the mock OverDrive HTTP server."""

    device_id: str = "byd-test1234"
    access_code: str = "secret1234"
    valid_jwt: str = "jwt-token-1"
    token_calls: int = 0
    rate_limit_next_login: bool = False
    view_poll_counts: dict[int, int] = field(default_factory=dict)
    view_status_calls: list[int] = field(default_factory=list)
    oem_disabled: bool = False
    snapshot_available: bool = True
    current_quality: str = "MEDIUM"
    active_view_mode: int = 0
    notifications_unavailable: bool = False
    notification_queries: list[dict[str, str]] = field(default_factory=list)


def _create_mock_app(state: MockOverdriveServerState) -> web.Application:
    """Build an aiohttp.web.Application mimicking OverDrive port 8080."""
    app = web.Application()

    def _is_authed(request: web.Request) -> bool:
        auth = request.headers.get("Authorization", "")
        return auth == f"Bearer {state.valid_jwt}"

    async def handle_auth_status(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "deviceId": state.device_id})

    async def handle_auth_token(request: web.Request) -> web.Response:
        state.token_calls += 1
        if state.rate_limit_next_login:
            state.rate_limit_next_login = False
            return web.json_response(
                {"success": False, "error": "Too many attempts. Locked for 30 seconds."}
            )
        body = await request.json()
        expected = f"{state.device_id}-{state.access_code}"
        if body.get("token") == expected:
            return web.json_response(
                {
                    "success": True,
                    "jwt": state.valid_jwt,
                    "deviceId": state.device_id,
                    "expiresIn": 2_592_000,
                }
            )
        return web.json_response({"success": False, "error": "Invalid device token"})

    async def handle_status(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response(
            {
                "status": "ok",
                "deviceId": state.device_id,
                "appVersion": "v66.0",
                "acc": True,
            }
        )

    async def handle_stream_status(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response(
            {
                "pipelineRunning": True,
                "streamingEnabled": True,
                "wsPort": 8887,
                "viewMode": state.active_view_mode,
                "viewName": "Mosaic",
            }
        )

    async def handle_stream_quality(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if request.method == "POST":
            preset = request.match_info["preset"].upper()
            state.current_quality = preset
            return web.json_response({"success": True, "quality": preset})
        return web.json_response(
            {
                "success": True,
                "current": state.current_quality,
                "options": [
                    {"id": "LOW", "name": "Low (600k)", "width": 640, "height": 480, "fps": 8},
                    {"id": "MEDIUM", "name": "Medium (1M)", "width": 768, "height": 576, "fps": 10},
                ],
            }
        )

    async def handle_combined(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response({"available": True, "concurrentAvmSupported": True})

    async def handle_view(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        mode = int(request.match_info["mode"])
        assert "client" in request.query and "selection" in request.query
        count = state.view_poll_counts.get(mode, 0) + 1
        state.view_poll_counts[mode] = count

        if mode == 6 and state.oem_disabled:
            return web.json_response(
                {
                    "success": False,
                    "viewMode": 6,
                    "errorCode": "oem_disabled",
                    "error": "OEM Dashcam disabled on this vehicle",
                }
            )
        if mode == 1 and count < 3:
            return web.json_response(
                {
                    "success": False,
                    "viewMode": 1,
                    "starting": True,
                    "errorCode": "pano_starting",
                }
            )
        if mode == 6:
            if count == 1:
                return web.json_response(
                    {
                        "success": False,
                        "viewMode": 6,
                        "starting": True,
                        "errorCode": "pano_starting",
                    }
                )
            if count == 2:
                return web.json_response(
                    {
                        "success": False,
                        "viewMode": 6,
                        "starting": True,
                        "errorCode": "oem_starting",
                    }
                )

        state.active_view_mode = mode
        return web.json_response({"success": True, "viewMode": mode})

    async def handle_view_status(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        mode = int(request.match_info["mode"])
        state.view_status_calls.append(mode)
        state.active_view_mode = mode
        return web.json_response({"success": True, "viewMode": mode})

    async def handle_snapshot(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if not state.snapshot_available:
            return web.Response(status=404, text="No frame available")
        return web.Response(body=b"\xff\xd8\xff\xe0MOCKJPEG", content_type="image/jpeg")

    async def handle_notifications_log(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        state.notification_queries.append(dict(request.query))
        if state.notifications_unavailable:
            return web.Response(status=503, text="Notifications not initialized")
        return web.json_response(
            {
                "success": True,
                "notifications": [
                    {
                        "id": 12,
                        "ts": 1_732_886_000_123,
                        "category": "surveillance.motion.alert",
                        "severity": "warn",
                        "title": "Person detected",
                        "body": "Motion near front camera",
                        "tag": "sentry-12",
                        "url": "/events.html?filter=sentry",
                        "data": {"camera": "front"},
                    }
                ],
                "total": 1,
                "page": int(request.query.get("page", "1")),
                "pageSize": int(request.query.get("pageSize", "20")),
                "totalPages": 1,
            }
        )

    app.router.add_get("/auth/status", handle_auth_status)
    app.router.add_post("/auth/token", handle_auth_token)
    app.router.add_get("/status", handle_status)
    app.router.add_get("/api/stream/status", handle_stream_status)
    app.router.add_get("/api/stream/quality", handle_stream_quality)
    app.router.add_post("/api/stream/quality/{preset}", handle_stream_quality)
    app.router.add_get("/api/stream/combined-availability", handle_combined)
    app.router.add_post("/api/stream/view/{mode}", handle_view)
    app.router.add_get("/api/stream/view-status/{mode}", handle_view_status)
    app.router.add_get("/snapshot/{view_id}", handle_snapshot)
    app.router.add_get("/api/notifications/log", handle_notifications_log)
    return app


@pytest.fixture
async def mock_overdrive() -> AsyncIterator[tuple[MockOverdriveServerState, TestServer]]:
    """Launch a mock OverDrive server on loopback."""
    state = MockOverdriveServerState()
    app = _create_mock_app(state)
    async with TestServer(app) as server:
        yield state, server


async def test_auth_bare_and_prefixed_token_and_caching(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
) -> None:
    """Authenticate using bare access code or pre-prefixed token and cache JWT."""
    state, server = mock_overdrive
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, "SECRET1234")
        status = await client.async_get_status()
        assert status["deviceId"] == "byd-test1234"
        await client.async_get_stream_status()
        await client.async_get_stream_quality()
        assert state.token_calls == 1

        prefixed = OverdriveApiClient(
            session, server.host, server.port, "byd-test1234-secret1234"
        )
        jwt = await prefixed.async_authenticate()
        assert jwt == state.valid_jwt


async def test_401_triggers_single_token_refresh(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
) -> None:
    """Refresh expired/revoked JWT transparently once on HTTP 401."""
    state, server = mock_overdrive
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, "secret1234")
        await client.async_authenticate()
        assert state.token_calls == 1

        state.valid_jwt = "jwt-token-2"
        status = await client.async_get_status()
        assert status["appVersion"] == "v66.0"
        assert state.token_calls == 2


async def test_auth_errors_and_connection_errors(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
) -> None:
    """Map invalid auth, rate limiting, and unreachable host to specific exceptions."""
    state, server = mock_overdrive
    async with aiohttp.ClientSession() as session:
        bad = OverdriveApiClient(session, server.host, server.port, "wrongcode")
        with pytest.raises(OverdriveAuthError):
            await bad.async_authenticate()

        state.rate_limit_next_login = True
        with pytest.raises(OverdriveRateLimitError):
            await bad.async_authenticate()

        down = OverdriveApiClient(session, "127.0.0.1", 1, "secret1234", timeout=0.5)
        with pytest.raises(OverdriveConnectionError):
            await down.async_get_auth_status()


async def test_view_cold_start_polling_avm_and_dvr(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify AVM re-POSTs and DVR transitions from view POST to view-status GET."""
    state, server = mock_overdrive

    async def fast_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("custom_components.overdrive.api.asyncio.sleep", fast_sleep)

    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, "secret1234")

        res_avm = await client.async_set_view_mode(1)
        assert res_avm["success"] is True
        assert state.view_poll_counts[1] == 3

        res_dvr = await client.async_set_view_mode(6)
        assert res_dvr["success"] is True
        assert state.view_poll_counts[6] == 2
        assert state.view_status_calls == [6]

        state.oem_disabled = True
        with pytest.raises(OverdriveStreamError, match="OEM Dashcam disabled"):
            await client.async_set_view_mode(6)


async def test_snapshot_200_and_404(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
) -> None:
    """Return raw JPEG bytes on 200 and None on 404."""
    state, server = mock_overdrive
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, "secret1234")

        jpg = await client.async_get_snapshot(0)
        assert jpg is not None and jpg.startswith(b"\xff\xd8\xff")

        state.snapshot_available = False
        assert await client.async_get_snapshot(0) is None


async def test_notifications_log_query_and_503_status(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
) -> None:
    """Query /api/notifications/log with filters and preserve HTTP status on errors."""
    state, server = mock_overdrive
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, "secret1234")

        res = await client.async_get_notifications_log(
            from_ms=1_732_885_000_000,
            page=2,
            page_size=25,
            group="surveillance",
            severity="warn",
        )
        assert res["success"] is True
        assert len(res["notifications"]) == 1
        assert state.notification_queries[-1] == {
            "page": "2",
            "pageSize": "25",
            "from": "1732885000000",
            "group": "surveillance",
            "severity": "warn",
        }

        state.notifications_unavailable = True
        with pytest.raises(OverdriveError) as exc_info:
            await client.async_get_notifications_log()
        assert exc_info.value.status == 503
