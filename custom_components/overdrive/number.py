"""Number platform for BYD OverDrive charge cap, seat comfort, and passenger temp."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .api import OverdriveApiClient
from .const import (
    CLIMATE_MAX_TEMP,
    CLIMATE_MIN_TEMP,
    SEAT_DRIVER,
    SEAT_PASSENGER,
)
from .coordinator import OverdriveDataUpdateCoordinator, OverdriveState
from .entity import OverdriveEntity
from .telemetry import (
    extract_seat_cool_max_level,
    extract_seat_level,
    get_dict,
    is_seat_heat_supported,
    is_seat_vent_supported,
    safe_float,
    safe_int,
)


@dataclass(frozen=True, kw_only=True)
class OverdriveNumberEntityDescription(NumberEntityDescription):
    """Describe a BYD OverDrive number entity."""

    value_fn: Callable[[OverdriveState], float | None]
    set_value_fn: Callable[[OverdriveApiClient, float], Awaitable[Any]]
    enabled_fn: Callable[[OverdriveState], bool] | None = None
    max_value_fn: Callable[[OverdriveState], float] | None = None


def _as_float(val: int | None) -> float | None:
    return float(val) if val is not None else None


NUMBER_DESCRIPTIONS: tuple[OverdriveNumberEntityDescription, ...] = (
    OverdriveNumberEntityDescription(
        key="charge_limit",
        translation_key="charge_limit",
        native_min_value=50.0,
        native_max_value=100.0,
        native_step=1.0,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        icon="mdi:battery-charging-80",
        value_fn=lambda s: _as_float(
            safe_int(s.charge_cap.get("percent"), min_val=50, max_val=100)
        ),
        set_value_fn=lambda c, v: c.async_set_charge_cap(percent=int(round(v))),
        enabled_fn=lambda s: s.charge_cap.get("supported") is not False,
    ),
    OverdriveNumberEntityDescription(
        key="passenger_target_temperature",
        translation_key="passenger_target_temperature",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=CLIMATE_MIN_TEMP,
        native_max_value=CLIMATE_MAX_TEMP,
        native_step=1.0,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        icon="mdi:thermometer",
        value_fn=lambda s: safe_float(
            get_dict(s.vehicle_state, "climate").get("setpointPassenger"),
            min_val=CLIMATE_MIN_TEMP,
            max_val=CLIMATE_MAX_TEMP,
        ),
        set_value_fn=lambda c, v: c.async_climate_action(
            "set_temp",
            zone=2,
            temp=float(v),
        ),
    ),
    OverdriveNumberEntityDescription(
        key="seat_heat_driver",
        translation_key="seat_heat_driver",
        native_min_value=0.0,
        native_max_value=2.0,
        native_step=1.0,
        mode=NumberMode.SLIDER,
        icon="mdi:car-seat-heater",
        value_fn=lambda s: _as_float(extract_seat_level(s.vehicle_state, "heat", 0)),
        set_value_fn=lambda c, v: c.async_seat_control(
            "heating", SEAT_DRIVER, int(round(v))
        ),
        enabled_fn=lambda s: is_seat_heat_supported(s.vehicle_state, 0),
    ),
    OverdriveNumberEntityDescription(
        key="seat_heat_passenger",
        translation_key="seat_heat_passenger",
        native_min_value=0.0,
        native_max_value=2.0,
        native_step=1.0,
        mode=NumberMode.SLIDER,
        icon="mdi:car-seat-heater",
        value_fn=lambda s: _as_float(extract_seat_level(s.vehicle_state, "heat", 1)),
        set_value_fn=lambda c, v: c.async_seat_control(
            "heating", SEAT_PASSENGER, int(round(v))
        ),
        enabled_fn=lambda s: is_seat_heat_supported(s.vehicle_state, 1),
    ),
    OverdriveNumberEntityDescription(
        key="seat_vent_driver",
        translation_key="seat_vent_driver",
        native_min_value=0.0,
        native_max_value=2.0,
        native_step=1.0,
        mode=NumberMode.SLIDER,
        icon="mdi:car-seat-cooler",
        value_fn=lambda s: _as_float(extract_seat_level(s.vehicle_state, "cool", 0)),
        set_value_fn=lambda c, v: c.async_seat_control(
            "ventilation", SEAT_DRIVER, int(round(v))
        ),
        enabled_fn=lambda s: is_seat_vent_supported(s.vehicle_state, 0),
        max_value_fn=lambda s: float(extract_seat_cool_max_level(s.vehicle_state, 0)),
    ),
    OverdriveNumberEntityDescription(
        key="seat_vent_passenger",
        translation_key="seat_vent_passenger",
        native_min_value=0.0,
        native_max_value=2.0,
        native_step=1.0,
        mode=NumberMode.SLIDER,
        icon="mdi:car-seat-cooler",
        value_fn=lambda s: _as_float(extract_seat_level(s.vehicle_state, "cool", 1)),
        set_value_fn=lambda c, v: c.async_seat_control(
            "ventilation", SEAT_PASSENGER, int(round(v))
        ),
        enabled_fn=lambda s: is_seat_vent_supported(s.vehicle_state, 1),
        max_value_fn=lambda s: float(extract_seat_cool_max_level(s.vehicle_state, 1)),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive number entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        OverdriveNumber(coordinator, description)
        for description in NUMBER_DESCRIPTIONS
    )


class OverdriveNumber(OverdriveEntity, NumberEntity):
    """Number entity backed by OverDrive vehicle control endpoints."""

    entity_description: OverdriveNumberEntityDescription

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        description: OverdriveNumberEntityDescription,
    ) -> None:
        """Initialize the OverDrive number entity."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.data.device_id}_{description.key}"
        if description.enabled_fn is not None:
            self._attr_entity_registry_enabled_default = description.enabled_fn(
                coordinator.data
            )

    @property
    def native_max_value(self) -> float:
        """Return dynamic max level (e.g., 3 on seats with max cooling) or static max."""
        if self.entity_description.max_value_fn is not None:
            return self.entity_description.max_value_fn(self.coordinator.data)
        return super().native_max_value

    @property
    def native_value(self) -> float | None:
        """Return the current numeric value."""
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_set_native_value(self, value: float) -> None:
        """Send updated numeric value to OverDrive."""
        await self._async_execute_command(
            self.entity_description.set_value_fn(self.coordinator.client, value)
        )
