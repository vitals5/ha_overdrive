"""Switch platform for BYD OverDrive surveillance and vehicle toggles."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .api import OverdriveApiClient
from .coordinator import OverdriveDataUpdateCoordinator, OverdriveState
from .entity import OverdriveEntity
from .telemetry import (
    extract_surveillance_enabled,
    extract_v2l_active,
    get_dict,
    is_steering_heat_supported,
    is_v2l_supported,
    safe_bool,
    safe_str,
)


@dataclass(frozen=True, kw_only=True)
class OverdriveSwitchEntityDescription(SwitchEntityDescription):
    """Describe a BYD OverDrive switch entity."""

    is_on_fn: Callable[[OverdriveState], bool | None]
    turn_on_fn: Callable[[OverdriveApiClient], Awaitable[Any]]
    turn_off_fn: Callable[[OverdriveApiClient], Awaitable[Any]]
    enabled_fn: Callable[[OverdriveState], bool] | None = None


def _extract_battery_heat_on(state: OverdriveState) -> bool | None:
    direct = safe_bool(state.vehicle_state.get("batteryHeat"))
    if direct is not None:
        return direct
    status = safe_str(state.vehicle_state.get("batteryHeatStatus"))
    if status is None:
        return None
    lowered = status.lower()
    if lowered == "on":
        return True
    if lowered in ("off", "completed"):
        return False
    return None


SWITCH_DESCRIPTIONS: tuple[OverdriveSwitchEntityDescription, ...] = (
    OverdriveSwitchEntityDescription(
        key="sentry_mode",
        translation_key="sentry_mode",
        icon="mdi:shield-car",
        is_on_fn=lambda s: extract_surveillance_enabled(
            s.status, s.surveillance_status
        ),
        turn_on_fn=lambda c: c.async_set_surveillance(True),
        turn_off_fn=lambda c: c.async_set_surveillance(False),
    ),
    OverdriveSwitchEntityDescription(
        key="steering_wheel_heat",
        translation_key="steering_wheel_heat",
        icon="mdi:steering",
        is_on_fn=lambda s: safe_bool(
            get_dict(s.vehicle_state, "seats").get("steeringHeat")
        ),
        turn_on_fn=lambda c: c.async_climate_action("steering_heat_on"),
        turn_off_fn=lambda c: c.async_climate_action("steering_heat_off"),
        enabled_fn=lambda s: is_steering_heat_supported(s.vehicle_state),
    ),
    OverdriveSwitchEntityDescription(
        key="defrost_front",
        translation_key="defrost_front",
        icon="mdi:car-defrost-front",
        is_on_fn=lambda s: safe_bool(
            get_dict(s.vehicle_state, "climate").get("defrostFront")
        ),
        turn_on_fn=lambda c: c.async_climate_action("defrost_front_on"),
        turn_off_fn=lambda c: c.async_climate_action("defrost_front_off"),
    ),
    OverdriveSwitchEntityDescription(
        key="defrost_rear",
        translation_key="defrost_rear",
        icon="mdi:car-defrost-rear",
        is_on_fn=lambda s: safe_bool(
            get_dict(s.vehicle_state, "climate").get("defrostRear")
        ),
        turn_on_fn=lambda c: c.async_climate_action("defrost_rear_on"),
        turn_off_fn=lambda c: c.async_climate_action("defrost_rear_off"),
    ),
    OverdriveSwitchEntityDescription(
        key="climate_recirculation",
        translation_key="climate_recirculation",
        icon="mdi:air-filter",
        is_on_fn=lambda s: safe_bool(
            get_dict(s.vehicle_state, "climate").get("recirculation")
        ),
        turn_on_fn=lambda c: c.async_climate_action("recirculate_on"),
        turn_off_fn=lambda c: c.async_climate_action("recirculate_off"),
    ),
    OverdriveSwitchEntityDescription(
        key="climate_sync",
        translation_key="climate_sync",
        icon="mdi:sync",
        is_on_fn=lambda s: safe_bool(get_dict(s.vehicle_state, "climate").get("sync")),
        turn_on_fn=lambda c: c.async_climate_action("sync_on"),
        turn_off_fn=lambda c: c.async_climate_action("sync_off"),
    ),
    OverdriveSwitchEntityDescription(
        key="battery_preheat",
        translation_key="battery_preheat",
        icon="mdi:battery-charging-high",
        is_on_fn=_extract_battery_heat_on,
        turn_on_fn=lambda c: c.async_set_battery_heat(True),
        turn_off_fn=lambda c: c.async_set_battery_heat(False),
    ),
    OverdriveSwitchEntityDescription(
        key="charge_limit_enabled",
        translation_key="charge_limit_enabled",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:battery-lock",
        is_on_fn=lambda s: safe_bool(s.charge_cap.get("enabled")),
        turn_on_fn=lambda c: c.async_set_charge_cap(enabled=True),
        turn_off_fn=lambda c: c.async_set_charge_cap(enabled=False),
        enabled_fn=lambda s: s.charge_cap.get("supported") is not False,
    ),
    OverdriveSwitchEntityDescription(
        key="reading_light",
        translation_key="reading_light",
        icon="mdi:ceiling-light",
        is_on_fn=lambda s: safe_bool(
            get_dict(s.vehicle_state, "lights").get("readingLight")
        ),
        turn_on_fn=lambda c: c.async_light_control("readingLight", True),
        turn_off_fn=lambda c: c.async_light_control("readingLight", False),
    ),
    OverdriveSwitchEntityDescription(
        key="v2l",
        translation_key="v2l",
        icon="mdi:power-plug-battery",
        is_on_fn=lambda s: extract_v2l_active(s.v2l),
        turn_on_fn=lambda c: c.async_set_v2l(True),
        turn_off_fn=lambda c: c.async_set_v2l(False),
        enabled_fn=lambda s: is_v2l_supported(s.v2l),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive switch entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        OverdriveSwitch(coordinator, description) for description in SWITCH_DESCRIPTIONS
    )


class OverdriveSwitch(OverdriveEntity, SwitchEntity):
    """Switch entity backed by OverDrive vehicle/surveillance control endpoints."""

    entity_description: OverdriveSwitchEntityDescription

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        description: OverdriveSwitchEntityDescription,
    ) -> None:
        """Initialize the OverDrive switch entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.data.device_id}_{description.key}"
        if description.enabled_fn is not None:
            self._attr_entity_registry_enabled_default = description.enabled_fn(
                coordinator.data
            )

    @property
    def is_on(self) -> bool | None:
        """Return True if the switch state is active."""
        return self.entity_description.is_on_fn(self.coordinator.data)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the switch on."""
        del kwargs
        await self._async_execute_command(
            self.entity_description.turn_on_fn(self.coordinator.client)
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the switch off."""
        del kwargs
        await self._async_execute_command(
            self.entity_description.turn_off_fn(self.coordinator.client)
        )
