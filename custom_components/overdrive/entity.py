"""Shared base entity for BYD OverDrive."""

from __future__ import annotations

from collections.abc import Coroutine
from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import OverdriveError
from .const import DOMAIN
from .coordinator import OverdriveDataUpdateCoordinator


class OverdriveEntity(CoordinatorEntity[OverdriveDataUpdateCoordinator]):
    """Base class for all BYD OverDrive entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the OverDrive entity and attach shared device info."""
        super().__init__(coordinator)
        device_id = coordinator.data.device_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=f"BYD OverDrive ({device_id})",
            manufacturer="BYD / OverDrive",
            model="BYD DiLink (OverDrive)",
            sw_version=coordinator.data.app_version,
            configuration_url=coordinator.client.base_url,
        )

    async def _async_execute_command(self, coro: Coroutine[Any, Any, Any]) -> Any:
        """Run an OverDrive command coroutine, wrapping errors for Home Assistant."""
        try:
            result = await coro
        except OverdriveError as err:
            raise HomeAssistantError(str(err)) from err
        await self.coordinator.async_request_full_refresh()
        return result
