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
    OverdriveCommandError,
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
    step_up_next_unlock: bool = False
    fail_next_lock: bool = False
    posted_commands: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    drop_next_status: bool = False
    status_calls: int = 0
    drop_next_post: bool = False
    post_drop_attempts: int = 0
    connection_headers: list[str] = field(default_factory=list)
    v2l_conflict: bool = False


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
        state.connection_headers.append(request.headers.get("Connection", ""))
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        state.status_calls += 1
        if state.drop_next_status:
            state.drop_next_status = False
            assert request.transport is not None
            request.transport.close()
            return web.Response(status=200)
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

    async def handle_vehicle_state(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response(
            {"success": True, "doors": {"overall": 1}, "climate": {"acOn": False}}
        )

    async def handle_surveillance_status(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        return web.json_response(
            {"success": True, "status": {"enabled": True, "active": False, "totalEventsToday": 2}}
        )

    async def handle_charge_cap(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if request.method == "POST":
            body = await request.json()
            state.posted_commands.append((request.path, body))
            return web.json_response({"success": True, **body})
        return web.json_response(
            {"success": True, "percent": 80, "enabled": True, "supported": True}
        )

    async def handle_ac_limit(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if request.method == "POST":
            body = await request.json()
            state.posted_commands.append((request.path, body))
            return web.json_response(
                {"success": True, "supported": True, "available": True, **body}
            )
        return web.json_response(
            {"success": True, "supported": True, "available": True, "state": 4}
        )

    async def handle_recording_mode(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if request.method == "POST":
            body = await request.json()
            state.posted_commands.append((request.path, body))
            if not body.get("mode"):
                return web.json_response({"status": "error", "message": "No mode specified"})
            return web.json_response({"status": "ok", "mode": body["mode"]})
        return web.json_response({"status": "ok", "mode": "DRIVE_MODE"})

    async def handle_v2l(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if request.method == "POST":
            body = await request.json()
            state.posted_commands.append((request.path, body))
            if state.v2l_conflict:
                state.v2l_conflict = False
                return web.json_response(
                    {
                        "success": False,
                        "outcome": "adapter_not_connected",
                        "error": "Plug in the V2L adapter to start.",
                    },
                    status=409,
                )
            new_state = "starting" if body.get("action") == "start" else "stopping"
            return web.json_response(
                {"success": True, "v2l": {"supported": True, "state": new_state}}
            )
        return web.json_response(
            {
                "success": True,
                "supported": True,
                "state": "off",
                "adapterConnected": True,
                "gunState": 5,
                "remainingMinutes": None,
            }
        )

    async def handle_generic_command(request: web.Request) -> web.Response:
        if not _is_authed(request):
            return web.json_response({"error": "Unauthorized"}, status=401)
        if request.path == "/api/vehicle/find-car" and state.drop_next_post:
            state.drop_next_post = False
            state.post_drop_attempts += 1
            assert request.transport is not None
            request.transport.close()
            return web.Response(status=200)
        body = await request.json()
        state.posted_commands.append((request.path, body))
        if request.path == "/api/vehicle/unlock" and state.step_up_next_unlock:
            state.step_up_next_unlock = False
            return web.json_response(
                {"success": False, "error": "Unlock requires biometric approval"},
                status=428,
            )
        if request.path == "/api/vehicle/lock" and state.fail_next_lock:
            state.fail_next_lock = False
            return web.json_response({"success": False, "error": "BLOCKED_DRIVING"})
        return web.json_response({"success": True})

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
    app.router.add_get("/api/vehicle/state", handle_vehicle_state)
    app.router.add_get("/api/surveillance/status", handle_surveillance_status)
    app.router.add_get("/api/vehicle/charge-cap", handle_charge_cap)
    app.router.add_post("/api/vehicle/charge-cap", handle_charge_cap)
    app.router.add_get("/api/vehicle/ac-charge-current-limit", handle_ac_limit)
    app.router.add_post("/api/vehicle/ac-charge-current-limit", handle_ac_limit)
    app.router.add_get("/api/vehicle/v2l", handle_v2l)
    app.router.add_post("/api/vehicle/v2l", handle_v2l)
    app.router.add_get("/api/recording/mode", handle_recording_mode)
    app.router.add_post("/api/recording/mode", handle_recording_mode)
    for cmd_path in (
        "/api/vehicle/lock",
        "/api/vehicle/unlock",
        "/api/vehicle/find-car",
        "/api/vehicle/flash",
        "/api/vehicle/power-on",
        "/api/vehicle/power-off",
        "/api/vehicle/trunk",
        "/api/vehicle/window",
        "/api/vehicle/climate",
        "/api/vehicle/seat",
        "/api/vehicle/lights",
        "/api/vehicle/battery-heat",
        "/api/vehicle/start-charging",
        "/api/surveillance/enable",
        "/api/surveillance/disable",
    ):
        app.router.add_post(cmd_path, handle_generic_command)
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


async def test_vehicle_reads_commands_and_error_handling(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
) -> None:
    """Verify vehicle/surveillance reads, control payloads, HTTP 428, and success:false."""
    state, server = mock_overdrive
    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, "secret1234")

        vs = await client.async_get_vehicle_state()
        assert vs["doors"]["overall"] == 1
        surv = await client.async_get_surveillance_status()
        assert surv["status"]["totalEventsToday"] == 2
        cap = await client.async_get_charge_cap()
        assert cap["percent"] == 80
        ac_lim = await client.async_get_ac_charge_current_limit()
        assert ac_lim["state"] == 4
        rec = await client.async_get_recording_mode()
        assert rec["mode"] == "DRIVE_MODE"

        await client.async_lock()
        await client.async_unlock()
        await client.async_find_car()
        await client.async_flash_lights()
        await client.async_vehicle_power(True)
        await client.async_vehicle_power(False)
        await client.async_trunk("close")
        await client.async_window_vent()
        await client.async_window_command(0, 2)
        await client.async_window_position(5, 65)
        await client.async_climate_action("set_temp", zone=1, temp=21.5)
        await client.async_seat_control("heating", 1, 2)
        await client.async_seat_control("ventilation", 1, 3)
        await client.async_seat_memory("position", 1)
        await client.async_seat_memory("save", 2)
        await client.async_light_control("readingLight", True)
        await client.async_set_battery_heat(True)
        await client.async_start_charging()
        await client.async_set_charge_cap(percent=90, enabled=True)
        await client.async_set_ac_charge_current_limit(5)
        await client.async_set_surveillance(True)
        await client.async_set_surveillance(False)
        await client.async_set_recording_mode("proximity_guard")

        v2l = await client.async_get_v2l_status()
        assert v2l["supported"] is True
        assert v2l["adapterConnected"] is True
        await client.async_set_v2l(True)
        await client.async_set_v2l(False)

        assert ("/api/vehicle/window", {"action": "vent"}) in state.posted_commands
        assert ("/api/vehicle/window", {"area": 5, "targetPercent": 65}) in state.posted_commands
        assert (
            "/api/vehicle/climate",
            {"action": "set_temp", "zone": 1, "temp": 21.5},
        ) in state.posted_commands
        assert (
            "/api/vehicle/seat",
            {"action": "heating", "position": 1, "level": 2},
        ) in state.posted_commands
        assert (
            "/api/vehicle/seat",
            {"action": "ventilation", "position": 1, "level": 3},
        ) in state.posted_commands
        assert ("/api/vehicle/seat", {"action": "position", "position": 1}) in state.posted_commands
        assert ("/api/vehicle/seat", {"action": "save", "position": 2}) in state.posted_commands
        assert ("/api/vehicle/v2l", {"action": "start"}) in state.posted_commands
        assert ("/api/vehicle/v2l", {"action": "stop"}) in state.posted_commands
        assert (
            "/api/vehicle/charge-cap",
            {"percent": 90, "enabled": True},
        ) in state.posted_commands
        assert ("/api/recording/mode", {"mode": "PROXIMITY_GUARD"}) in state.posted_commands

        state.v2l_conflict = True
        with pytest.raises(OverdriveCommandError, match="V2L adapter") as v2l_err:
            await client.async_set_v2l(True)
        assert v2l_err.value.status == 409

        state.step_up_next_unlock = True
        with pytest.raises(OverdriveCommandError, match="biometric approval") as step_up_err:
            await client.async_unlock()
        assert step_up_err.value.status == 428

        state.fail_next_lock = True
        with pytest.raises(OverdriveCommandError, match="BLOCKED_DRIVING"):
            await client.async_lock()

        with pytest.raises(OverdriveCommandError, match="No mode specified"):
            await client.async_set_recording_mode("")


async def test_connection_close_header_and_get_retry_without_post_retry(
    mock_overdrive: tuple[MockOverdriveServerState, TestServer],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retry transient GET disconnects once, send Connection: close, never retry POST."""
    state, server = mock_overdrive

    async def fast_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("custom_components.overdrive.api.asyncio.sleep", fast_sleep)

    async with aiohttp.ClientSession() as session:
        client = OverdriveApiClient(session, server.host, server.port, "secret1234")
        await client.async_authenticate()

        state.drop_next_status = True
        status = await client.async_get_status()
        assert status["appVersion"] == "v66.0"
        assert state.status_calls == 2
        assert all(hdr.lower() == "close" for hdr in state.connection_headers)

        state.drop_next_post = True
        with pytest.raises(OverdriveConnectionError):
            await client.async_find_car()
        assert state.post_drop_attempts == 1
