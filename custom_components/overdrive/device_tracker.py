"""Device tracker platform for BYD OverDrive GPS telemetry."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .coordinator import OverdriveDataUpdateCoordinator
from .entity import OverdriveEntity
from .telemetry import extract_gps_fix, safe_str


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive GPS device tracker."""
    async_add_entities([OverdriveDeviceTracker(entry.runtime_data.coordinator)])


class OverdriveDeviceTracker(OverdriveEntity, TrackerEntity):
    """GPS tracker entity for the BYD vehicle running OverDrive."""

    _attr_translation_key = "location"
    _attr_icon = "mdi:car"

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the OverDrive device tracker."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.device_id}_location"

    @property
    def source_type(self) -> SourceType:
        """Return the tracker source type."""
        return SourceType.GPS

    @property
    def latitude(self) -> float | None:
        """Return latitude of the last valid GPS fix."""
        fix = extract_gps_fix(self.coordinator.data.status)
        return fix["lat"] if fix is not None else None

    @property
    def longitude(self) -> float | None:
        """Return longitude of the last valid GPS fix."""
        fix = extract_gps_fix(self.coordinator.data.status)
        return fix["lng"] if fix is not None else None

    @property
    def location_accuracy(self) -> int:
        """Return horizontal GPS accuracy in meters."""
        fix = extract_gps_fix(self.coordinator.data.status)
        if fix is not None and fix["accuracy"] is not None:
            return int(fix["accuracy"])
        return 0

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return GPS metadata and Safe Zone context attributes."""
        fix = extract_gps_fix(self.coordinator.data.status)
        attrs: dict[str, Any] = {}
        if fix is not None:
            for key in (
                "altitude",
                "heading",
                "speed_ms",
                "is_moving",
                "is_stale",
                "is_cached",
                "loaded_from_cache",
                "last_update",
            ):
                if fix[key] is not None:
                    attrs[key] = fix[key]
        safe_zone = safe_str(self.coordinator.data.status.get("safeZoneName"))
        if safe_zone is not None:
            attrs["safe_zone_name"] = safe_zone
        return attrs or None
