"""Async HTTP/WebSocket API client for BYD OverDrive (port 8080)."""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp

from .const import (
    DEFAULT_REQUEST_TIMEOUT,
    RECORDING_MODE_TO_API,
    VIEW_MODE_ALL_WITH_DVR,
    VIEW_MODE_OEM_DASHCAM,
)

_AVM_POLL_DELAYS = (0.5, 1.0, 2.0, 3.0, 4.0)
_DVR_POLL_DELAYS = (0.5, 1.0, 1.5, 2.0, 3.0, 3.0, 4.0)
_DVR_VIEW_MODES = frozenset({VIEW_MODE_OEM_DASHCAM, VIEW_MODE_ALL_WITH_DVR})
_VALID_TRUNK_ACTIONS = frozenset({"open", "close", "stop"})
_VALID_SEAT_ACTIONS = frozenset({"heating", "ventilation"})
_VALID_SEAT_MEMORY_ACTIONS = frozenset({"position", "save"})
_GET_RETRY_DELAY = 0.5


class OverdriveError(Exception):
    """Base exception for OverDrive API errors."""

    def __init__(self, message: str = "", *, status: int | None = None) -> None:
        """Initialize the error with an optional HTTP status code."""
        super().__init__(message)
        self.status = status


class OverdriveConnectionError(OverdriveError):
    """Raised when OverDrive cannot be reached or times out."""


class OverdriveAuthError(OverdriveError):
    """Raised when OverDrive authentication fails or session is rejected."""


class OverdriveRateLimitError(OverdriveAuthError):
    """Raised when OverDrive rejects login due to rate limiting."""


class OverdriveStreamError(OverdriveError):
    """Raised when a stream view or quality operation fails."""


class OverdriveCommandError(OverdriveError):
    """Raised when a vehicle or surveillance control command is rejected."""


def _format_host(host: str) -> str:
    """Clean host string and bracket bare IPv6 literals for URL construction."""
    cleaned = host.strip()
    if cleaned.startswith("http://"):
        cleaned = cleaned[7:]
    elif cleaned.startswith("https://"):
        cleaned = cleaned[8:]
    cleaned = cleaned.rstrip("/")
    if ":" in cleaned and not cleaned.startswith("["):
        return f"[{cleaned}]"
    return cleaned


class OverdriveApiClient:
    """Client for the OverDrive HTTP and WebSocket server on port 8080."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int = 8080,
        access_code: str = "",
        use_ssl: bool = False,
        verify_ssl: bool = True,
        timeout: float = DEFAULT_REQUEST_TIMEOUT,
    ) -> None:
        """Initialize the OverDrive API client."""
        self._session = session
        self._host = _format_host(host)
        self._port = int(port)
        self._access_code = access_code
        self._use_ssl = use_ssl
        self._verify_ssl = verify_ssl
        self._timeout = timeout

        self._device_id: str | None = None
        self._jwt: str | None = None
        self._jwt_expires_at: float = 0.0
        self._auth_lock = asyncio.Lock()
        self._client_id = f"ha_{secrets.token_hex(6)}"
        self._selection_seq = 0

    @property
    def host(self) -> str:
        """Return the formatted host."""
        return self._host

    @property
    def port(self) -> int:
        """Return the configured port."""
        return self._port

    @property
    def base_url(self) -> str:
        """Return the HTTP(S) base URL."""
        scheme = "https" if self._use_ssl else "http"
        return f"{scheme}://{self._host}:{self._port}"

    @property
    def ws_base_url(self) -> str:
        """Return the WS(S) base URL."""
        scheme = "wss" if self._use_ssl else "ws"
        return f"{scheme}://{self._host}:{self._port}"

    @property
    def device_id(self) -> str | None:
        """Return the last discovered OverDrive device ID."""
        return self._device_id

    @property
    def _ssl_option(self) -> bool:
        """Return the aiohttp ssl parameter matching verify_ssl."""
        return self._verify_ssl

    def set_access_code(self, access_code: str) -> None:
        """Update the configured access code and invalidate any cached JWT."""
        self._access_code = access_code
        self._jwt = None
        self._jwt_expires_at = 0.0

    def invalidate_token(self) -> None:
        """Clear the cached JWT so the next call re-authenticates."""
        self._jwt = None
        self._jwt_expires_at = 0.0

    async def async_get_auth_status(self) -> dict[str, Any]:
        """Fetch public device identity from GET /auth/status."""
        url = f"{self.base_url}/auth/status"
        data: dict[str, Any] = {}
        for retry in range(2):
            try:
                async with self._session.get(
                    url,
                    headers={"Connection": "close"},
                    timeout=aiohttp.ClientTimeout(total=self._timeout),
                    ssl=self._ssl_option,
                ) as resp:
                    if resp.status >= 400:
                        text = await resp.text()
                        raise OverdriveConnectionError(
                            f"GET /auth/status failed with HTTP {resp.status}: {text[:200]}"
                        )
                    data = await resp.json(content_type=None)
                    break
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                if retry == 0:
                    await asyncio.sleep(_GET_RETRY_DELAY)
                    continue
                raise OverdriveConnectionError(
                    f"Cannot reach OverDrive at {self.base_url}: {err}"
                ) from err

        device_id = data.get("deviceId")
        if isinstance(device_id, str) and device_id and device_id != "unknown":
            self._device_id = device_id
        return data

    def _build_login_token(self, device_id: str) -> str:
        """Build the full `<deviceId>-<accessCode>` credential OverDrive expects."""
        raw = self._access_code.strip().lower()
        if not raw:
            raise OverdriveAuthError("Access code is empty")
        prefix = f"{device_id.lower()}-"
        if raw.startswith(prefix):
            return f"{device_id}-{raw[len(prefix):]}"
        return f"{device_id}-{raw}"

    async def async_authenticate(self, force: bool = False) -> str:
        """Obtain or reuse a cached OverDrive JWT session token."""
        async with self._auth_lock:
            now = time.monotonic()
            if not force and self._jwt is not None and now < self._jwt_expires_at:
                return self._jwt

            auth_status = await self.async_get_auth_status()
            device_id = auth_status.get("deviceId")
            if not isinstance(device_id, str) or not device_id or device_id == "unknown":
                raise OverdriveAuthError("OverDrive returned an unknown deviceId")
            self._device_id = device_id

            full_token = self._build_login_token(device_id)
            url = f"{self.base_url}/auth/token"
            try:
                async with self._session.post(
                    url,
                    headers={"Connection": "close"},
                    json={"token": full_token},
                    timeout=aiohttp.ClientTimeout(total=self._timeout),
                    ssl=self._ssl_option,
                ) as resp:
                    status = resp.status
                    try:
                        data: dict[str, Any] = await resp.json(content_type=None)
                    except ValueError as err:
                        text = await resp.text()
                        if status == 429:
                            raise OverdriveRateLimitError(
                                f"Rate limited during authentication: {text[:200]}"
                            ) from err
                        raise OverdriveAuthError(
                            f"Invalid authentication response (HTTP {status}): {text[:200]}"
                        ) from err
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                raise OverdriveConnectionError(
                    f"Authentication request to {self.base_url} failed: {err}"
                ) from err

            if not data.get("success") or not data.get("jwt"):
                error_msg = str(data.get("error") or "Authentication failed")
                lowered = error_msg.lower()
                if status == 429 or any(
                    marker in lowered for marker in ("rate", "locked", "too many")
                ):
                    raise OverdriveRateLimitError(error_msg)
                raise OverdriveAuthError(error_msg)

            jwt = str(data["jwt"])
            expires_in = float(data.get("expiresIn", 2_592_000))
            refresh_margin = min(300.0, expires_in * 0.2)
            self._jwt = jwt
            self._jwt_expires_at = time.monotonic() + max(0.0, expires_in - refresh_margin)
            return jwt

    async def _async_request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout: float | None = None,
        expect_json: bool = True,
        allow_404: bool = False,
    ) -> Any:
        """Execute an authenticated HTTP request with 401 refresh and GET retry."""
        req_timeout = aiohttp.ClientTimeout(total=timeout or self._timeout)
        url = f"{self.base_url}{path}"
        is_idempotent_get = method.upper() == "GET"
        force_reauth = False
        auth_retries = 0
        transient_retries = 0

        while True:
            token = await self.async_authenticate(force=force_reauth)
            force_reauth = False
            headers = {
                "Authorization": f"Bearer {token}",
                "Connection": "close",
            }
            try:
                async with self._session.request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    timeout=req_timeout,
                    ssl=self._ssl_option,
                ) as resp:
                    if resp.status == 401:
                        self.invalidate_token()
                        if auth_retries == 0:
                            auth_retries += 1
                            force_reauth = True
                            continue
                        raise OverdriveAuthError("Session token rejected (HTTP 401)")
                    if resp.status == 404 and allow_404:
                        return None
                    if resp.status >= 400:
                        text = await resp.text()
                        detail = _extract_error_detail(text)
                        if resp.status == 428:
                            raise OverdriveCommandError(
                                detail
                                or "Biometric confirmation required in OverDrive (HTTP 428)",
                                status=428,
                            )
                        if resp.status == 409:
                            raise OverdriveCommandError(
                                detail or f"HTTP 409 for {method} {path}",
                                status=409,
                            )
                        raise OverdriveError(
                            f"HTTP {resp.status} for {method} {path}: {detail}",
                            status=resp.status,
                        )
                    if expect_json:
                        try:
                            return await resp.json(content_type=None)
                        except ValueError as err:
                            text = await resp.text()
                            raise OverdriveError(
                                f"Invalid JSON from {method} {path}: {text[:200]}"
                            ) from err
                    return await resp.read()
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                if is_idempotent_get and transient_retries == 0:
                    transient_retries += 1
                    await asyncio.sleep(_GET_RETRY_DELAY)
                    continue
                raise OverdriveConnectionError(
                    f"Request {method} {path} failed: {err}"
                ) from err

    async def _async_post_command(
        self,
        path: str,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """POST a vehicle or system control command and validate its JSON result."""
        payload = {} if json_body is None else json_body
        data = await self._async_request("POST", path, json_body=payload)
        if not isinstance(data, dict):
            raise OverdriveCommandError(f"Unexpected response payload from {path}")
        if data.get("success") is False or data.get("status") == "error":
            detail = data.get("error") or data.get("message") or f"Command {path} failed"
            raise OverdriveCommandError(str(detail))
        return data

    async def async_get_status(self) -> dict[str, Any]:
        """Fetch vehicle and daemon status from GET /status."""
        data = await self._async_request("GET", "/status")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /status payload type")
        return data

    async def async_get_vehicle_state(self) -> dict[str, Any]:
        """Fetch detailed BYD vehicle state from GET /api/vehicle/state."""
        data = await self._async_request("GET", "/api/vehicle/state")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/vehicle/state payload type")
        return data

    async def async_get_surveillance_status(self) -> dict[str, Any]:
        """Fetch sentry/surveillance state from GET /api/surveillance/status."""
        data = await self._async_request("GET", "/api/surveillance/status")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/surveillance/status payload type")
        return data

    async def async_get_charge_cap(self) -> dict[str, Any]:
        """Fetch charge limit status from GET /api/vehicle/charge-cap."""
        data = await self._async_request("GET", "/api/vehicle/charge-cap")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/vehicle/charge-cap payload type")
        return data

    async def async_get_ac_charge_current_limit(self) -> dict[str, Any]:
        """Fetch AC charge current limit from GET /api/vehicle/ac-charge-current-limit."""
        data = await self._async_request("GET", "/api/vehicle/ac-charge-current-limit")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/vehicle/ac-charge-current-limit payload type")
        return data

    async def async_get_recording_mode(self) -> dict[str, Any]:
        """Fetch configured dashcam recording mode from GET /api/recording/mode."""
        data = await self._async_request("GET", "/api/recording/mode")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/recording/mode payload type")
        return data

    async def async_get_v2l_status(self) -> dict[str, Any]:
        """Fetch V2L (Vehicle-to-Load) state and remaining timer from GET /api/vehicle/v2l."""
        data = await self._async_request("GET", "/api/vehicle/v2l")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/vehicle/v2l payload type")
        return data

    async def async_get_stream_status(self) -> dict[str, Any]:
        """Fetch stream pipeline state from GET /api/stream/status."""
        data = await self._async_request("GET", "/api/stream/status")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/stream/status payload type")
        return data

    async def async_get_stream_quality(self) -> dict[str, Any]:
        """Fetch current and available streaming quality presets."""
        data = await self._async_request("GET", "/api/stream/quality")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/stream/quality payload type")
        return data

    async def async_set_stream_quality(self, preset: str) -> dict[str, Any]:
        """Set the streaming quality preset via POST /api/stream/quality/{PRESET}."""
        normalized = preset.strip().upper()
        data = await self._async_request("POST", f"/api/stream/quality/{normalized}")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/stream/quality response")
        if data.get("success") is False:
            raise OverdriveStreamError(str(data.get("error") or "Failed to set stream quality"))
        return data

    async def async_get_combined_availability(self) -> dict[str, Any]:
        """Check whether simultaneous AVM + OEM DVR view (mode 9) is supported."""
        data = await self._async_request("GET", "/api/stream/combined-availability")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/stream/combined-availability payload")
        return data

    async def async_enable_stream(self) -> dict[str, Any]:
        """Enable WebSocket H.264 streaming via POST /api/stream/enable."""
        data = await self._async_request("POST", "/api/stream/enable", json_body={})
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/stream/enable response")
        return data

    async def async_disable_stream(self) -> dict[str, Any]:
        """Disable WebSocket H.264 streaming via POST /api/stream/disable."""
        data = await self._async_request("POST", "/api/stream/disable", json_body={})
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/stream/disable response")
        return data

    async def async_set_view_mode(self, view_mode: int, wait_ready: bool = True) -> dict[str, Any]:
        """Switch OverDrive stream view mode, handling cold-start pipeline warmup."""
        self._selection_seq += 1
        seq = self._selection_seq
        query = f"?client={quote(self._client_id, safe='')}&selection={seq}"
        route_path = f"/api/stream/view/{view_mode}{query}"
        status_path = f"/api/stream/view-status/{view_mode}{query}"

        data = await self._async_request("POST", route_path, json_body={})
        if not isinstance(data, dict):
            raise OverdriveStreamError(f"Unexpected response from {route_path}")

        if data.get("success") is True:
            return data

        if not data.get("starting"):
            raise OverdriveStreamError(
                str(data.get("error") or f"View mode {view_mode} unavailable")
            )

        if not wait_ready:
            return data

        is_dvr = view_mode in _DVR_VIEW_MODES
        delays = _DVR_POLL_DELAYS if is_dvr else _AVM_POLL_DELAYS
        for delay in delays:
            await asyncio.sleep(delay)
            error_code = data.get("errorCode")
            route_needed = (not is_dvr) or error_code in ("pano_starting", "stream_starting")
            if route_needed:
                data = await self._async_request("POST", route_path, json_body={})
            else:
                data = await self._async_request("GET", status_path)

            if not isinstance(data, dict):
                raise OverdriveStreamError(f"Unexpected view poll response for mode {view_mode}")

            if data.get("success") is True:
                return data
            if not data.get("starting"):
                raise OverdriveStreamError(
                    str(data.get("error") or f"View mode {view_mode} unavailable")
                )

        raise OverdriveStreamError(
            str(data.get("error") or f"Timed out waiting for view mode {view_mode} to start")
        )

    async def async_get_snapshot(self, view_id: int) -> bytes | None:
        """Fetch latest JPEG snapshot from GET /snapshot/{view_id}, or None if 404."""
        result = await self._async_request(
            "GET",
            f"/snapshot/{view_id}",
            expect_json=False,
            allow_404=True,
        )
        if result is None:
            return None
        return bytes(result)

    async def async_get_notifications_log(
        self,
        *,
        from_ms: int | None = None,
        page: int = 1,
        page_size: int = 50,
        group: str | None = None,
        severity: str | None = None,
    ) -> dict[str, Any]:
        """Fetch paginated notification history from GET /api/notifications/log."""
        params: dict[str, str | int] = {
            "page": max(1, int(page)),
            "pageSize": max(1, min(int(page_size), 200)),
        }
        if from_ms is not None:
            params["from"] = max(0, int(from_ms))
        if group:
            params["group"] = group
        if severity:
            params["severity"] = severity

        query = urlencode(params)
        data = await self._async_request("GET", f"/api/notifications/log?{query}")
        if not isinstance(data, dict):
            raise OverdriveError("Unexpected /api/notifications/log payload type")
        return data

    async def async_get_ws_connect_params(self) -> tuple[str, dict[str, str]]:
        """Return authenticated WebSocket URL and headers for `/ws`."""
        token = await self.async_authenticate()
        ws_url = f"{self.ws_base_url}/ws?token={quote(token, safe='')}"
        headers = {"Authorization": f"Bearer {token}"}
        return ws_url, headers

    async def async_lock(self) -> dict[str, Any]:
        """Lock vehicle doors via POST /api/vehicle/lock."""
        return await self._async_post_command("/api/vehicle/lock", {})

    async def async_unlock(self) -> dict[str, Any]:
        """Unlock vehicle doors via POST /api/vehicle/unlock."""
        return await self._async_post_command("/api/vehicle/unlock", {})

    async def async_find_car(self) -> dict[str, Any]:
        """Trigger car finder horn/lights via POST /api/vehicle/find-car."""
        return await self._async_post_command("/api/vehicle/find-car", {})

    async def async_flash_lights(self) -> dict[str, Any]:
        """Flash vehicle lights via POST /api/vehicle/flash."""
        return await self._async_post_command("/api/vehicle/flash", {})

    async def async_vehicle_power(self, on: bool) -> dict[str, Any]:
        """Turn vehicle ignition/power on or off."""
        path = "/api/vehicle/power-on" if on else "/api/vehicle/power-off"
        return await self._async_post_command(path, {})

    async def async_trunk(self, action: str) -> dict[str, Any]:
        """Control vehicle trunk (`open`, `close`, or `stop`)."""
        normalized = action.strip().lower()
        if normalized not in _VALID_TRUNK_ACTIONS:
            raise ValueError(f"Unsupported trunk action: {action}")
        return await self._async_post_command("/api/vehicle/trunk", {"action": normalized})

    async def async_window_vent(self) -> dict[str, Any]:
        """Open all windows to ventilation crack via POST /api/vehicle/window."""
        return await self._async_post_command("/api/vehicle/window", {"action": "vent"})

    async def async_window_command(self, area: int, command: int) -> dict[str, Any]:
        """Send an open/close/stop command to a window area (`0` = all)."""
        return await self._async_post_command(
            "/api/vehicle/window",
            {"area": int(area), "command": int(command)},
        )

    async def async_window_position(self, area: int, target_percent: int) -> dict[str, Any]:
        """Move a window, sunroof, or sunshade (`1..6`) to `targetPercent` (`0..100`)."""
        clamped = max(0, min(100, int(target_percent)))
        return await self._async_post_command(
            "/api/vehicle/window",
            {"area": int(area), "targetPercent": clamped},
        )

    async def async_climate_action(self, action: str, **params: Any) -> dict[str, Any]:
        """Execute a climate control action via POST /api/vehicle/climate."""
        body: dict[str, Any] = {"action": action}
        body.update(params)
        return await self._async_post_command("/api/vehicle/climate", body)

    async def async_seat_control(self, action: str, position: int, level: int) -> dict[str, Any]:
        """Set seat heating (`0..2`) or ventilation (`0..3`) level for driver/passenger."""
        normalized = action.strip().lower()
        if normalized not in _VALID_SEAT_ACTIONS:
            raise ValueError(f"Unsupported seat action: {action}")
        max_level = 3 if normalized == "ventilation" else 2
        return await self._async_post_command(
            "/api/vehicle/seat",
            {
                "action": normalized,
                "position": int(position),
                "level": max(0, min(max_level, int(level))),
            },
        )

    async def async_seat_memory(self, action: str, position: int) -> dict[str, Any]:
        """Recall (`position`) or save (`save`) driver seat memory slot `1` or `2`."""
        normalized = action.strip().lower()
        if normalized not in _VALID_SEAT_MEMORY_ACTIONS:
            raise ValueError(f"Unsupported seat memory action: {action}")
        pos = int(position)
        if pos not in (1, 2):
            raise ValueError(f"Seat memory position must be 1 or 2, got {position}")
        return await self._async_post_command(
            "/api/vehicle/seat",
            {"action": normalized, "position": pos},
        )

    async def async_set_v2l(self, start: bool) -> dict[str, Any]:
        """Start or stop V2L (Vehicle-to-Load) power export via POST /api/vehicle/v2l."""
        return await self._async_post_command(
            "/api/vehicle/v2l",
            {"action": "start" if start else "stop"},
        )

    async def async_light_control(self, target: str, enable: bool) -> dict[str, Any]:
        """Toggle a vehicle light target via POST /api/vehicle/lights."""
        return await self._async_post_command(
            "/api/vehicle/lights",
            {"target": target, "enable": bool(enable)},
        )

    async def async_set_battery_heat(self, enabled: bool) -> dict[str, Any]:
        """Enable or disable high-voltage battery preheating."""
        return await self._async_post_command(
            "/api/vehicle/battery-heat",
            {"enabled": bool(enabled)},
        )

    async def async_start_charging(self) -> dict[str, Any]:
        """Start vehicle charging immediately via POST /api/vehicle/start-charging."""
        return await self._async_post_command("/api/vehicle/start-charging", {})

    async def async_set_charge_cap(
        self,
        *,
        percent: int | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Configure OverDrive target charge percentage (`50..100`) and/or enable flag."""
        if percent is None and enabled is None:
            raise ValueError("At least one of percent or enabled must be specified")
        body: dict[str, Any] = {}
        if percent is not None:
            body["percent"] = max(50, min(100, int(percent)))
        if enabled is not None:
            body["enabled"] = bool(enabled)
        return await self._async_post_command("/api/vehicle/charge-cap", body)

    async def async_set_ac_charge_current_limit(self, state: int) -> dict[str, Any]:
        """Set AC charging current limit (`1=6A .. 5=Max`)."""
        val = int(state)
        if val < 1 or val > 5:
            raise ValueError(f"AC charge current limit state must be 1..5, got {state}")
        return await self._async_post_command(
            "/api/vehicle/ac-charge-current-limit",
            {"state": val},
        )

    async def async_set_surveillance(self, enabled: bool) -> dict[str, Any]:
        """Enable or disable Sentry surveillance monitoring."""
        path = "/api/surveillance/enable" if enabled else "/api/surveillance/disable"
        return await self._async_post_command(path, {})

    async def async_set_recording_mode(self, mode: str) -> dict[str, Any]:
        """Set dashcam recording mode via POST /api/recording/mode."""
        cleaned = mode.strip()
        api_mode = RECORDING_MODE_TO_API.get(cleaned.lower(), cleaned.upper())
        return await self._async_post_command("/api/recording/mode", {"mode": api_mode})


def _extract_error_detail(text: str) -> str:
    """Extract a concise `error` or `message` field from a JSON error response body."""
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            payload = json.loads(stripped)
        except ValueError:
            return stripped[:200]
        if isinstance(payload, dict):
            msg = payload.get("error") or payload.get("message")
            if isinstance(msg, str) and msg.strip():
                return msg.strip()[:200]
    return stripped[:200]
