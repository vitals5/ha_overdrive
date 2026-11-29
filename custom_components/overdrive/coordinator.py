"""DataUpdateCoordinator for BYD OverDrive status and stream state."""

from __future__ import annotations

import logging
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
from .const import DOMAIN, EVENT_OVERDRIVE_NOTIFICATION, STREAM_QUALITIES
from .notifications import NotificationTracker, OverdriveNotification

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


class OverdriveDataUpdateCoordinator(DataUpdateCoordinator[OverdriveState]):
    """Coordinator polling OverDrive HTTP endpoints on a configurable interval."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: OverdriveApiClient,
        scan_interval: int,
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

    async def _async_fetch_optional(
        self,
        coro: Awaitable[dict[str, Any]],
        label: str,
    ) -> dict[str, Any]:
        """Fetch an optional endpoint, letting auth/connection errors propagate."""
        try:
            return await coro
        except OverdriveError as err:
            if label not in self._optional_logged:
                _LOGGER.debug("Optional OverDrive endpoint %s unavailable: %s", label, err)
                self._optional_logged.add(label)
            return {}

    async def _async_update_data(self) -> OverdriveState:
        """Fetch latest OverDrive status, streaming config, and vehicle telemetry."""
        try:
            status = await self.client.async_get_status()
            stream_status = await self.client.async_get_stream_status()
            quality_data = await self.client.async_get_stream_quality()

            if not self._combined_checked:
                try:
                    combined = await self.client.async_get_combined_availability()
                    self._combined_avm_supported = bool(
                        combined.get("concurrentAvmSupported", False)
                    )
                except OverdriveError as err:
                    _LOGGER.debug(
                        "Combined AVM+DVR check skipped/unavailable: %s", err
                    )
                finally:
                    self._combined_checked = True

            vehicle_state = await self._async_fetch_optional(
                self.client.async_get_vehicle_state(),
                "/api/vehicle/state",
            )
            surveillance_status = await self._async_fetch_optional(
                self.client.async_get_surveillance_status(),
                "/api/surveillance/status",
            )
            charge_cap = await self._async_fetch_optional(
                self.client.async_get_charge_cap(),
                "/api/vehicle/charge-cap",
            )
            ac_charge_limit = await self._async_fetch_optional(
                self.client.async_get_ac_charge_current_limit(),
                "/api/vehicle/ac-charge-current-limit",
            )
        except OverdriveAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (OverdriveConnectionError, OverdriveError) as err:
            raise UpdateFailed(str(err)) from err

        device_id = str(
            status.get("deviceId") or self.client.device_id or self.client.host
        )
        raw_version = status.get("appVersion")
        app_version = str(raw_version) if raw_version is not None else None

        raw_quality = quality_data.get("current")
        stream_quality = (
            str(raw_quality).strip().lower()
            if isinstance(raw_quality, str) and raw_quality.strip()
            else None
        )

        raw_options = quality_data.get("options")
        parsed_options: list[str] = []
        if isinstance(raw_options, list):
            for opt in raw_options:
                if isinstance(opt, dict) and isinstance(opt.get("id"), str):
                    parsed_options.append(opt["id"].strip().lower())
        available_qualities = (
            tuple(parsed_options) if parsed_options else STREAM_QUALITIES
        )

        raw_view_mode = stream_status.get("viewMode")
        active_view_mode = (
            int(raw_view_mode) if isinstance(raw_view_mode, int) else None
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
