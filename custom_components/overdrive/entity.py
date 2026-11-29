"""Shared base entity for BYD OverDrive."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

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
