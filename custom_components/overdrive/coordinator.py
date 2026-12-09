"""DataUpdateCoordinator for BYD OverDrive status and stream state."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    OverdriveApiClient,
    OverdriveAuthError,
    OverdriveConnectionError,
    OverdriveError,
)
from .const import (
    DEFAULT_OFFLINE_GRACE_PERIOD,
    DOMAIN,
    EVENT_OVERDRIVE_NOTIFICATION,
    SLOW_POLL_INTERVAL_SECONDS,
    STREAM_QUALITIES,
)
from .notifications import NotificationTracker, OverdriveNotification
from .telemetry import ConnectionGraceTracker, is_v2l_fast_poll_needed

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class OverdriveState:
    """Snapshot of OverDrive status, streaming state, and vehicle capabilities."""

    device_id: str
    app_version: str | None
    status: dict[str, Any]
    stream_status: dict[str, Any]
    stream_quality: str | None
    available_qualities: tuple[str, ...]
    combined_avm_supported: bool
    active_view_mode: int | None
    vehicle_state: dict[str, Any] = field(default_factory=dict)
    surveillance_status: dict[str, Any] = field(default_factory=dict)
    charge_cap: dict[str, Any] = field(default_factory=dict)
    ac_charge_limit: dict[str, Any] = field(default_factory=dict)
    v2l: dict[str, Any] = field(default_factory=dict)


class OverdriveDataUpdateCoordinator(DataUpdateCoordinator[OverdriveState]):
    """Coordinator polling OverDrive HTTP endpoints on a configurable interval."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: OverdriveApiClient,
        scan_interval: int,
        offline_grace_period: int = DEFAULT_OFFLINE_GRACE_PERIOD,
        config_entry: ConfigEntry | None = None,
    ) -> None:
        """Initialize the OverDrive coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{client.host}",
            update_interval=timedelta(seconds=scan_interval),
        )
        self.client = client
        self._combined_checked = False
        self._combined_avm_supported = False
        self._optional_logged: set[str] = set()
        self._grace = ConnectionGraceTracker(offline_grace_period)
        self._last_slow_poll: float | None = None

    @property
    def is_connected(self) -> bool:
        """Return True if the last OverDrive poll succeeded."""
        return self._grace.connected

    @property
    def consecutive_failures(self) -> int:
        """Return count of consecutive failed status polls."""
        return self._grace.consecutive_failures

    @property
    def last_error(self) -> str | None:
        """Return the last connection/poll error message while disconnected."""
        return self._grace.last_error

    async def async_request_full_refresh(self) -> None:
        """Force immediate refresh of both fast and slow OverDrive endpoints."""
        self._last_slow_poll = None
        await self.async_request_refresh()

    async def _async_fetch_optional(
        self,
        coro: Awaitable[dict[str, Any]],
        label: str,
        fallback: dict[str, Any],
    ) -> dict[str, Any]:
        """Fetch an optional endpoint, preserving cached data on transient errors."""
        try:
            return await coro
        except OverdriveAuthError:
            raise
        except OverdriveError as err:
            if label not in self._optional_logged:
                _LOGGER.debug("Optional OverDrive endpoint %s unavailable: %s", label, err)
                self._optional_logged.add(label)
            return fallback

    async def _async_update_data(self) -> OverdriveState:
        """Fetch latest OverDrive status, streaming config, and vehicle telemetry."""
        now = time.monotonic()
        try:
            status = await self.client.async_get_status()
        except OverdriveAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (OverdriveConnectionError, OverdriveError) as err:
            keep_cached = self._grace.record_failure(
                now,
                str(err),
                has_cached_data=(self.data is not None),
            )
            if keep_cached and self.data is not None:
                _LOGGER.debug(
                    "OverDrive poll failed (%d consecutive, %ds grace active); "
                    "keeping cached state: %s",
                    self._grace.consecutive_failures,
                    int(self._grace.grace_period_seconds),
                    err,
                )
                return self.data
            raise UpdateFailed(str(err)) from err

        self._grace.record_success(now)
        prev = self.data

        try:
            if not self._combined_checked:
                try:
                    combined = await self.client.async_get_combined_availability()
                    self._combined_avm_supported = bool(
                        combined.get("concurrentAvmSupported", False)
                    )
                    self._combined_checked = True
                except OverdriveAuthError:
                    raise
                except OverdriveError as err:
                    _LOGGER.debug(
                        "Combined AVM+DVR check skipped/unavailable: %s", err
                    )
                    if err.status is not None and err.status < 500:
                        self._combined_checked = True

            stream_status = await self._async_fetch_optional(
                self.client.async_get_stream_status(),
                "/api/stream/status",
                prev.stream_status if prev is not None else {},
            )
            vehicle_state = await self._async_fetch_optional(
                self.client.async_get_vehicle_state(),
                "/api/vehicle/state",
                prev.vehicle_state if prev is not None else {},
            )
            surveillance_status = await self._async_fetch_optional(
                self.client.async_get_surveillance_status(),
                "/api/surveillance/status",
                prev.surveillance_status if prev is not None else {},
            )

            slow_due = (
                prev is None
                or self._last_slow_poll is None
                or (now - self._last_slow_poll) >= SLOW_POLL_INTERVAL_SECONDS
            )
            if slow_due:
                quality_data = await self._async_fetch_optional(
                    self.client.async_get_stream_quality(),
                    "/api/stream/quality",
                    {},
                )
                charge_cap = await self._async_fetch_optional(
                    self.client.async_get_charge_cap(),
                    "/api/vehicle/charge-cap",
                    prev.charge_cap if prev is not None else {},
                )
                ac_charge_limit = await self._async_fetch_optional(
                    self.client.async_get_ac_charge_current_limit(),
                    "/api/vehicle/ac-charge-current-limit",
                    prev.ac_charge_limit if prev is not None else {},
                )
                self._last_slow_poll = now
            else:
                quality_data = {}
                charge_cap = prev.charge_cap if prev is not None else {}
                ac_charge_limit = prev.ac_charge_limit if prev is not None else {}

            v2l_due = slow_due or (prev is not None and is_v2l_fast_poll_needed(prev.v2l))
            if v2l_due:
                v2l = await self._async_fetch_optional(
                    self.client.async_get_v2l_status(),
                    "/api/vehicle/v2l",
                    prev.v2l if prev is not None else {},
                )
            else:
                v2l = prev.v2l if prev is not None else {}
        except OverdriveAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err

        device_id = str(
            status.get("deviceId") or self.client.device_id or self.client.host
        )
        raw_version = status.get("appVersion")
        app_version = str(raw_version) if raw_version is not None else None

        if quality_data:
            raw_quality = quality_data.get("current")
            stream_quality = (
                str(raw_quality).strip().lower()
                if isinstance(raw_quality, str) and raw_quality.strip()
                else (prev.stream_quality if prev is not None else None)
            )

            raw_options = quality_data.get("options")
            parsed_options: list[str] = []
            if isinstance(raw_options, list):
                for opt in raw_options:
                    if isinstance(opt, dict) and isinstance(opt.get("id"), str):
                        parsed_options.append(opt["id"].strip().lower())
            available_qualities = (
                tuple(parsed_options)
                if parsed_options
                else (prev.available_qualities if prev is not None else STREAM_QUALITIES)
            )
        else:
            stream_quality = prev.stream_quality if prev is not None else None
            available_qualities = (
                prev.available_qualities if prev is not None else STREAM_QUALITIES
            )

        raw_view_mode = stream_status.get("viewMode")
        active_view_mode = (
            int(raw_view_mode)
            if isinstance(raw_view_mode, int)
            else (prev.active_view_mode if prev is not None else None)
        )

        return OverdriveState(
            device_id=device_id,
            app_version=app_version,
            status=status,
            stream_status=stream_status,
            stream_quality=stream_quality,
            available_qualities=available_qualities,
            combined_avm_supported=self._combined_avm_supported,
            active_view_mode=active_view_mode,
            vehicle_state=vehicle_state,
            surveillance_status=surveillance_status,
            charge_cap=charge_cap,
            ac_charge_limit=ac_charge_limit,
            v2l=v2l,
        )


class OverdriveNotificationCoordinator(
    DataUpdateCoordinator[list[OverdriveNotification]]
):
    """Coordinator polling OverDrive /api/notifications/log and dispatching HA events."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: OverdriveApiClient,
        device_id: str,
        entry_id: str,
        poll_interval: int,
        config_entry: ConfigEntry | None = None,
    ) -> None:
        """Initialize the OverDrive notification coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{client.host}_notifications",
            update_interval=timedelta(seconds=poll_interval),
        )
        self.client = client
        self.device_id = device_id
        self.entry_id = entry_id
        self._tracker = NotificationTracker()
        self._callbacks: list[Callable[[OverdriveNotification], None]] = []
        self._unsupported_logged = False
        self._disconnected_logged = False
        self.last_notification: OverdriveNotification | None = None

    @callback
    def async_add_notification_callback(
        self,
        cb: Callable[[OverdriveNotification], None],
    ) -> Callable[[], None]:
        """Register a listener invoked for each newly arrived notification."""
        self._callbacks.append(cb)

        def _remove() -> None:
            if cb in self._callbacks:
                self._callbacks.remove(cb)

        return _remove

    async def _async_update_data(self) -> list[OverdriveNotification]:
        """Fetch incremental notifications and emit Home Assistant events."""
        try:
            payload = await self.client.async_get_notifications_log(
                from_ms=self._tracker.next_from_ms(),
                page=1,
                page_size=50,
            )
        except OverdriveAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except OverdriveConnectionError as err:
            if not self._disconnected_logged:
                _LOGGER.debug(
                    "OverDrive notifications poll paused while unreachable: %s",
                    err,
                )
                self._disconnected_logged = True
            return []
        except OverdriveError as err:
            if err.status in (404, 503):
                if not self._unsupported_logged:
                    _LOGGER.debug(
                        "OverDrive notifications endpoint unavailable (HTTP %s); skipping",
                        err.status,
                    )
                    self._unsupported_logged = True
                return []
            raise UpdateFailed(str(err)) from err

        self._disconnected_logged = False

        raw_rows = payload.get("notifications")
        if not isinstance(raw_rows, list):
            return []

        new_events = self._tracker.process_rows(raw_rows)
        if not new_events:
            return []

        device_registry = dr.async_get(self.hass)
        device_entry = device_registry.async_get_device(
            identifiers={(DOMAIN, self.device_id)}
        )
        ha_device_id = device_entry.id if device_entry is not None else None

        for notification in new_events:
            self.last_notification = notification
            self.hass.bus.async_fire(
                EVENT_OVERDRIVE_NOTIFICATION,
                notification.to_event_data(
                    device_id=self.device_id,
                    entry_id=self.entry_id,
                    ha_device_id=ha_device_id,
                ),
            )
            for cb in list(self._callbacks):
                cb(notification)

        return new_events
