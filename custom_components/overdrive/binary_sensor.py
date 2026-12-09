"""Binary sensor platform for BYD OverDrive vehicle and daemon states."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .coordinator import OverdriveDataUpdateCoordinator, OverdriveState
from .entity import OverdriveEntity
from .telemetry import (
    extract_any_open,
    extract_door_open,
    extract_surveillance_active,
    extract_tyre_alert,
    get_dict,
    is_phev,
    is_v2l_supported,
    safe_bool,
)


@dataclass(frozen=True, kw_only=True)
class OverdriveBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe a BYD OverDrive binary sensor entity."""

    value_fn: Callable[[OverdriveState], bool | None]
    enabled_fn: Callable[[OverdriveState], bool] | None = None


def _extract_ignition(state: OverdriveState) -> bool | None:
    acc = safe_bool(state.status.get("acc"))
    if acc is not None:
        return acc
    return safe_bool(get_dict(state.status, "recordingStatus").get("accOn"))


def _extract_charging_fault(state: OverdriveState) -> bool | None:
    charging = get_dict(state.status, "charging")
    fault = safe_bool(charging.get("fault"))
    if fault is not None:
        return fault
    return safe_bool(charging.get("isError"))


BINARY_SENSOR_DESCRIPTIONS: tuple[OverdriveBinarySensorEntityDescription, ...] = (
    OverdriveBinarySensorEntityDescription(
        key="ignition",
        translation_key="ignition",
        device_class=BinarySensorDeviceClass.POWER,
        value_fn=_extract_ignition,
    ),
    OverdriveBinarySensorEntityDescription(
        key="charging",
        translation_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        value_fn=lambda s: safe_bool(get_dict(s.status, "charging").get("charging")),
    ),
    OverdriveBinarySensorEntityDescription(
        key="plugged_in",
        translation_key="plugged_in",
        device_class=BinarySensorDeviceClass.PLUG,
        value_fn=lambda s: safe_bool(get_dict(s.status, "charging").get("plugged")),
    ),
    OverdriveBinarySensorEntityDescription(
        key="charging_full",
        translation_key="charging_full",
        icon="mdi:battery-check",
        value_fn=lambda s: safe_bool(get_dict(s.status, "charging").get("full")),
    ),
    OverdriveBinarySensorEntityDescription(
        key="charging_fault",
        translation_key="charging_fault",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=_extract_charging_fault,
    ),
    OverdriveBinarySensorEntityDescription(
        key="sentry_active",
        translation_key="sentry_active",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:cctv",
        value_fn=lambda s: extract_surveillance_active(s.surveillance_status),
    ),
    OverdriveBinarySensorEntityDescription(
        key="recording_active",
        translation_key="recording_active",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:record-rec",
        value_fn=lambda s: safe_bool(
            get_dict(s.status, "recordingStatus").get("isRecording")
        ),
    ),
    OverdriveBinarySensorEntityDescription(
        key="in_safe_zone",
        translation_key="in_safe_zone",
        device_class=BinarySensorDeviceClass.PRESENCE,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:shield-home",
        value_fn=lambda s: safe_bool(s.status.get("inSafeZone")),
    ),
    OverdriveBinarySensorEntityDescription(
        key="trip_active",
        translation_key="trip_active",
        device_class=BinarySensorDeviceClass.MOVING,
        value_fn=lambda s: safe_bool(get_dict(s.status, "tripStatus").get("tripActive")),
    ),
    OverdriveBinarySensorEntityDescription(
        key="any_door_open",
        translation_key="any_door_open",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda s: extract_any_open(
            s.vehicle_state,
            "doorOpen",
            ("lf", "rf", "lr", "rr", "hood", "trunk"),
        ),
    ),
    OverdriveBinarySensorEntityDescription(
        key="door_front_left",
        translation_key="door_front_left",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda s: extract_door_open(s.vehicle_state, "lf"),
    ),
    OverdriveBinarySensorEntityDescription(
        key="door_front_right",
        translation_key="door_front_right",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda s: extract_door_open(s.vehicle_state, "rf"),
    ),
    OverdriveBinarySensorEntityDescription(
        key="door_rear_left",
        translation_key="door_rear_left",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda s: extract_door_open(s.vehicle_state, "lr"),
    ),
    OverdriveBinarySensorEntityDescription(
        key="door_rear_right",
        translation_key="door_rear_right",
        device_class=BinarySensorDeviceClass.DOOR,
        value_fn=lambda s: extract_door_open(s.vehicle_state, "rr"),
    ),
    OverdriveBinarySensorEntityDescription(
        key="hood",
        translation_key="hood",
        device_class=BinarySensorDeviceClass.OPENING,
        value_fn=lambda s: extract_door_open(s.vehicle_state, "hood"),
    ),
    OverdriveBinarySensorEntityDescription(
        key="trunk_open",
        translation_key="trunk_open",
        device_class=BinarySensorDeviceClass.OPENING,
        value_fn=lambda s: extract_door_open(s.vehicle_state, "trunk"),
    ),
    OverdriveBinarySensorEntityDescription(
        key="fuel_cap",
        translation_key="fuel_cap",
        device_class=BinarySensorDeviceClass.OPENING,
        value_fn=lambda s: extract_door_open(s.vehicle_state, "fuelCap"),
        enabled_fn=lambda s: is_phev(s.status),
    ),
    OverdriveBinarySensorEntityDescription(
        key="tyre_alert",
        translation_key="tyre_alert",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value_fn=lambda s: extract_tyre_alert(s.vehicle_state),
    ),
    OverdriveBinarySensorEntityDescription(
        key="remote_start",
        translation_key="remote_start",
        device_class=BinarySensorDeviceClass.RUNNING,
        icon="mdi:car-key",
        value_fn=lambda s: safe_bool(s.status.get("remoteStart")),
    ),
    OverdriveBinarySensorEntityDescription(
        key="v2l_adapter_connected",
        translation_key="v2l_adapter_connected",
        device_class=BinarySensorDeviceClass.PLUG,
        icon="mdi:power-socket-eu",
        value_fn=lambda s: safe_bool(s.v2l.get("adapterConnected")),
        enabled_fn=lambda s: is_v2l_supported(s.v2l),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive binary sensor entities."""
    coordinator = entry.runtime_data.coordinator
    entities: list[BinarySensorEntity] = [
        OverdriveConnectivityBinarySensor(coordinator),
        *(
            OverdriveBinarySensor(coordinator, description)
            for description in BINARY_SENSOR_DESCRIPTIONS
        ),
    ]
    async_add_entities(entities)


class OverdriveConnectivityBinarySensor(OverdriveEntity, BinarySensorEntity):
    """Diagnostic connectivity sensor reflecting live OverDrive reachability."""

    _attr_translation_key = "connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the OverDrive diagnostic connectivity sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.device_id}_connected"

    @property
    def available(self) -> bool:
        """Keep connectivity state available even when cached telemetry expires."""
        return True

    @property
    def is_on(self) -> bool:
        """Return True if OverDrive responded on the last poll."""
        return self.coordinator.is_connected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return consecutive failure count and last error while disconnected."""
        attrs: dict[str, Any] = {
            "consecutive_failures": self.coordinator.consecutive_failures,
        }
        if self.coordinator.last_error is not None:
            attrs["last_error"] = self.coordinator.last_error
        return attrs


class OverdriveBinarySensor(OverdriveEntity, BinarySensorEntity):
    """Binary sensor entity backed by OverDrive status and vehicle telemetry."""

    entity_description: OverdriveBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        description: OverdriveBinarySensorEntityDescription,
    ) -> None:
        """Initialize the OverDrive binary sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.data.device_id}_{description.key}"
        if description.enabled_fn is not None:
            self._attr_entity_registry_enabled_default = description.enabled_fn(
                coordinator.data
            )

    @property
    def is_on(self) -> bool | None:
        """Return True if the binary sensor condition is active."""
        return self.entity_description.value_fn(self.coordinator.data)
