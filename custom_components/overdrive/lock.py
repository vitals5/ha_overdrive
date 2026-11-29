"""Lock platform for BYD OverDrive vehicle door lock control."""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .coordinator import OverdriveDataUpdateCoordinator
from .entity import OverdriveEntity
from .telemetry import extract_door_locked, get_dict, safe_int, safe_str

_LOCK_INT_TO_STR: dict[int, str] = {1: "locked", 2: "unlocked"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive door lock entity."""
    async_add_entities([OverdriveDoorLock(entry.runtime_data.coordinator)])


class OverdriveDoorLock(OverdriveEntity, LockEntity):
    """Representation of the BYD vehicle central door lock."""

    _attr_translation_key = "doors"
    _attr_icon = "mdi:car-door-lock"

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the OverDrive door lock entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.device_id}_doors"

    @property
    def is_locked(self) -> bool | None:
        """Return True if all doors are reported locked."""
        return extract_door_locked(self.coordinator.data.vehicle_state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return per-door lock status and source metadata."""
        doors = get_dict(self.coordinator.data.vehicle_state, "doors")
        if not doors:
            return None
        attrs: dict[str, Any] = {}
        for meta_key in ("scope", "source"):
            val = safe_str(doors.get(meta_key))
            if val is not None:
                attrs[meta_key] = val
        for door_key in ("lf", "rf", "lr", "rr", "trunk", "hood"):
            raw = safe_int(doors.get(door_key))
            if raw in _LOCK_INT_TO_STR:
                attrs[door_key] = _LOCK_INT_TO_STR[raw]
        return attrs or None

    async def async_lock(self, **kwargs: Any) -> None:
        """Lock all vehicle doors."""
        del kwargs
        await self._async_execute_command(self.coordinator.client.async_lock())

    async def async_unlock(self, **kwargs: Any) -> None:
        """Unlock vehicle doors."""
        del kwargs
        await self._async_execute_command(self.coordinator.client.async_unlock())
