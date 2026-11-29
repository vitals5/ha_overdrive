"""DataUpdateCoordinator for BYD OverDrive status and stream state."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    OverdriveApiClient,
    OverdriveAuthError,
    OverdriveConnectionError,
    OverdriveError,
)
from .const import DOMAIN, STREAM_QUALITIES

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

    async def _async_update_data(self) -> OverdriveState:
        """Fetch latest OverDrive status and streaming configuration."""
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
        )
