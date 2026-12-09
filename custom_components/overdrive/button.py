"""Button platform for BYD OverDrive one-shot vehicle actions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .api import OverdriveApiClient
from .const import WINDOW_AREA_ALL, WINDOW_CMD_CLOSE
from .coordinator import OverdriveDataUpdateCoordinator, OverdriveState
from .entity import OverdriveEntity
from .telemetry import is_seat_memory_supported


@dataclass(frozen=True, kw_only=True)
class OverdriveButtonEntityDescription(ButtonEntityDescription):
    """Describe a BYD OverDrive action button entity."""

    press_fn: Callable[[OverdriveApiClient], Awaitable[Any]]
    enabled_fn: Callable[[OverdriveState], bool] | None = None


BUTTON_DESCRIPTIONS: tuple[OverdriveButtonEntityDescription, ...] = (
    OverdriveButtonEntityDescription(
        key="find_car",
        translation_key="find_car",
        icon="mdi:car-search",
        press_fn=lambda c: c.async_find_car(),
    ),
    OverdriveButtonEntityDescription(
        key="flash_lights",
        translation_key="flash_lights",
        icon="mdi:car-light-high",
        press_fn=lambda c: c.async_flash_lights(),
    ),
    OverdriveButtonEntityDescription(
        key="vent_windows",
        translation_key="vent_windows",
        icon="mdi:window-open-variant",
        press_fn=lambda c: c.async_window_vent(),
    ),
    OverdriveButtonEntityDescription(
        key="close_all_windows",
        translation_key="close_all_windows",
        icon="mdi:window-closed-variant",
        press_fn=lambda c: c.async_window_command(
            WINDOW_AREA_ALL, WINDOW_CMD_CLOSE
        ),
    ),
    OverdriveButtonEntityDescription(
        key="start_charging",
        translation_key="start_charging",
        icon="mdi:ev-plug-type2",
        press_fn=lambda c: c.async_start_charging(),
    ),
    OverdriveButtonEntityDescription(
        key="power_on",
        translation_key="power_on",
        icon="mdi:car-key",
        entity_registry_enabled_default=False,
        press_fn=lambda c: c.async_vehicle_power(True),
    ),
    OverdriveButtonEntityDescription(
        key="power_off",
        translation_key="power_off",
        icon="mdi:power-standby",
        entity_registry_enabled_default=False,
        press_fn=lambda c: c.async_vehicle_power(False),
    ),
    OverdriveButtonEntityDescription(
        key="seat_memory_1",
        translation_key="seat_memory_1",
        icon="mdi:car-seat",
        press_fn=lambda c: c.async_seat_memory("position", 1),
        enabled_fn=lambda s: is_seat_memory_supported(s.vehicle_state),
    ),
    OverdriveButtonEntityDescription(
        key="seat_memory_2",
        translation_key="seat_memory_2",
        icon="mdi:car-seat",
        press_fn=lambda c: c.async_seat_memory("position", 2),
        enabled_fn=lambda s: is_seat_memory_supported(s.vehicle_state),
    ),
    OverdriveButtonEntityDescription(
        key="seat_memory_save_1",
        translation_key="seat_memory_save_1",
        icon="mdi:content-save-outline",
        entity_registry_enabled_default=False,
        press_fn=lambda c: c.async_seat_memory("save", 1),
    ),
    OverdriveButtonEntityDescription(
        key="seat_memory_save_2",
        translation_key="seat_memory_save_2",
        icon="mdi:content-save-outline",
        entity_registry_enabled_default=False,
        press_fn=lambda c: c.async_seat_memory("save", 2),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive button entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        OverdriveButton(coordinator, description) for description in BUTTON_DESCRIPTIONS
    )


class OverdriveButton(OverdriveEntity, ButtonEntity):
    """Button entity triggering an OverDrive remote vehicle action."""

    entity_description: OverdriveButtonEntityDescription

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        description: OverdriveButtonEntityDescription,
    ) -> None:
        """Initialize the OverDrive button entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.data.device_id}_{description.key}"
        if description.enabled_fn is not None:
            self._attr_entity_registry_enabled_default = description.enabled_fn(
                coordinator.data
            )

    async def async_press(self) -> None:
        """Execute the button's OverDrive action."""
        await self._async_execute_command(
            self.entity_description.press_fn(self.coordinator.client)
        )
