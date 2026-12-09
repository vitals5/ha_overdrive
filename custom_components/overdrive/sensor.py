"""Sensor platform for BYD OverDrive vehicle telemetry and diagnostics."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfLength,
    UnitOfPower,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import OverdriveConfigEntry
from .const import (
    BATTERY_12V_LEVEL_OPTIONS,
    BATTERY_HEAT_STATUS_OPTIONS,
    GEAR_OPTIONS,
    NETWORK_TYPE_OPTIONS,
    V2L_STATE_OPTIONS,
)
from .coordinator import OverdriveDataUpdateCoordinator, OverdriveState
from .entity import OverdriveEntity
from .telemetry import (
    extract_charging_power_kw,
    extract_gps_fix,
    extract_tyre_corner,
    extract_v2l_state,
    get_dict,
    is_phev,
    is_v2l_supported,
    safe_bool,
    safe_enum,
    safe_float,
    safe_int,
    safe_str,
)


@dataclass(frozen=True, kw_only=True)
class OverdriveSensorEntityDescription(SensorEntityDescription):
    """Describe a BYD OverDrive sensor entity."""

    value_fn: Callable[[OverdriveState], StateType]
    attrs_fn: Callable[[OverdriveState], dict[str, Any] | None] | None = None
    enabled_fn: Callable[[OverdriveState], bool] | None = None


def _extract_soc(state: OverdriveState) -> float | None:
    soc = safe_float(get_dict(state.status, "soc").get("percent"), min_val=0.0, max_val=100.0)
    if soc is not None:
        return soc
    return safe_float(
        get_dict(state.vehicle_state, "battery").get("soc"),
        min_val=0.0,
        max_val=100.0,
    )


def _extract_soh_attrs(state: OverdriveState) -> dict[str, Any] | None:
    soh = get_dict(state.status, "soh")
    est = safe_float(soh.get("estimatedCapacityKwh"), min_val=0.0)
    nom = safe_float(soh.get("nominalCapacityKwh"), min_val=0.0)
    attrs: dict[str, Any] = {}
    if est is not None:
        attrs["estimated_capacity_kwh"] = est
    if nom is not None:
        attrs["nominal_capacity_kwh"] = nom
    return attrs or None


def _extract_12v_voltage(state: OverdriveState) -> float | None:
    bat = get_dict(state.status, "battery")
    if bat.get("available") is False:
        return None
    return safe_float(bat.get("voltage"), min_val=0.0, max_val=30.0)


def _extract_12v_attrs(state: OverdriveState) -> dict[str, Any] | None:
    bat = get_dict(state.status, "battery")
    attrs: dict[str, Any] = {}
    is_stale = safe_bool(bat.get("isStale"))
    soc = safe_float(bat.get("soc"), min_val=0.0, max_val=100.0)
    if is_stale is not None:
        attrs["is_stale"] = is_stale
    if soc is not None:
        attrs["soc"] = soc
    return attrs or None


def _extract_electric_range(state: OverdriveState) -> float | None:
    km = safe_float(get_dict(state.status, "range").get("elecRangeKm"), min_val=0.0)
    if km is not None:
        return km
    return safe_float(get_dict(state.vehicle_state, "battery").get("rangeKm"), min_val=0.0)


def _extract_gps_speed_ms(state: OverdriveState) -> float | None:
    fix = extract_gps_fix(state.status)
    return fix["live_speed_ms"] if fix is not None else None


def _extract_wifi_signal_attrs(state: OverdriveState) -> dict[str, Any] | None:
    rssi = safe_int(get_dict(state.status, "network").get("rssiDbm"), min_val=-150, max_val=0)
    return {"rssi_dbm": rssi} if rssi is not None else None


def _make_tyre_pressure_desc(corner: str) -> OverdriveSensorEntityDescription:
    def _value(state: OverdriveState) -> float | None:
        return safe_float(
            extract_tyre_corner(state.vehicle_state, corner).get("kPa"),
            min_val=1.0,
            max_val=1000.0,
        )

    def _attrs(state: OverdriveState) -> dict[str, Any] | None:
        data = extract_tyre_corner(state.vehicle_state, corner)
        if not data:
            return None
        attrs: dict[str, Any] = {}
        psi = safe_float(data.get("psi"), min_val=0.0, max_val=150.0)
        if psi is not None:
            attrs["psi"] = psi
        for api_key, attr_key in (
            ("pressureState", "pressure_state"),
            ("airLeakState", "air_leak_state"),
            ("signalState", "signal_state"),
        ):
            val = safe_int(data.get(api_key))
            if val is not None:
                attrs[attr_key] = val
        return attrs or None

    return OverdriveSensorEntityDescription(
        key=f"tyre_pressure_{corner}",
        translation_key=f"tyre_pressure_{corner}",
        device_class=SensorDeviceClass.PRESSURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPressure.KPA,
        suggested_unit_of_measurement=UnitOfPressure.BAR,
        suggested_display_precision=2,
        value_fn=_value,
        attrs_fn=_attrs,
    )


def _make_tyre_temperature_desc(corner: str) -> OverdriveSensorEntityDescription:
    def _value(state: OverdriveState) -> float | None:
        return safe_float(
            extract_tyre_corner(state.vehicle_state, corner).get("temperatureC"),
            min_val=-40.0,
            max_val=150.0,
        )

    return OverdriveSensorEntityDescription(
        key=f"tyre_temperature_{corner}",
        translation_key=f"tyre_temperature_{corner}",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        value_fn=_value,
    )


SENSOR_DESCRIPTIONS: tuple[OverdriveSensorEntityDescription, ...] = (
    OverdriveSensorEntityDescription(
        key="battery_soc",
        translation_key="battery_soc",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=_extract_soc,
    ),
    OverdriveSensorEntityDescription(
        key="battery_soh",
        translation_key="battery_soh",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: safe_float(
            get_dict(s.status, "soh").get("percent"),
            min_val=0.0,
            max_val=120.0,
        ),
        attrs_fn=_extract_soh_attrs,
    ),
    OverdriveSensorEntityDescription(
        key="battery_12v_voltage",
        translation_key="battery_12v_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_extract_12v_voltage,
        attrs_fn=_extract_12v_attrs,
    ),
    OverdriveSensorEntityDescription(
        key="battery_12v_level",
        translation_key="battery_12v_level",
        device_class=SensorDeviceClass.ENUM,
        options=list(BATTERY_12V_LEVEL_OPTIONS),
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:car-battery",
        value_fn=lambda s: safe_enum(
            get_dict(s.status, "battery").get("level"),
            BATTERY_12V_LEVEL_OPTIONS,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="electric_range",
        translation_key="electric_range",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        icon="mdi:map-marker-distance",
        value_fn=_extract_electric_range,
    ),
    OverdriveSensorEntityDescription(
        key="fuel_range",
        translation_key="fuel_range",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        icon="mdi:gas-station",
        value_fn=lambda s: safe_float(
            get_dict(s.status, "range").get("fuelRangeKm"),
            min_val=0.0,
        ),
        enabled_fn=lambda s: is_phev(s.status),
    ),
    OverdriveSensorEntityDescription(
        key="total_range",
        translation_key="total_range",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        icon="mdi:map-marker-path",
        value_fn=lambda s: safe_float(
            get_dict(s.status, "range").get("totalRangeKm"),
            min_val=0.0,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="fuel_level",
        translation_key="fuel_level",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        icon="mdi:gas-station-outline",
        value_fn=lambda s: safe_float(
            get_dict(s.status, "range").get("fuelPercent"),
            min_val=0.0,
            max_val=100.0,
        ),
        enabled_fn=lambda s: is_phev(s.status),
    ),
    OverdriveSensorEntityDescription(
        key="charging_status",
        translation_key="charging_status",
        icon="mdi:ev-station",
        value_fn=lambda s: (
            safe_str(get_dict(s.status, "charging").get("stateName"))
            or safe_str(get_dict(s.status, "charging").get("status"))
        ),
    ),
    OverdriveSensorEntityDescription(
        key="charging_power",
        translation_key="charging_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value_fn=lambda s: extract_charging_power_kw(s.status),
    ),
    OverdriveSensorEntityDescription(
        key="charging_session_energy",
        translation_key="charging_session_energy",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda s: safe_float(
            get_dict(s.status, "charging").get("sessionKwh"),
            min_val=0.0,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="charging_time_remaining",
        translation_key="charging_time_remaining",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        icon="mdi:timer-outline",
        value_fn=lambda s: safe_int(
            get_dict(s.status, "charging").get("timeToFullMin"),
            min_val=0,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="battery_heat_status",
        translation_key="battery_heat_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(BATTERY_HEAT_STATUS_OPTIONS),
        icon="mdi:battery-charging-high",
        value_fn=lambda s: safe_enum(
            s.vehicle_state.get("batteryHeatStatus"),
            BATTERY_HEAT_STATUS_OPTIONS,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="odometer_total",
        translation_key="odometer_total",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        icon="mdi:counter",
        value_fn=lambda s: safe_float(
            get_dict(s.vehicle_state, "odometer").get("totalKm"),
            min_val=0.0,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="odometer_ev",
        translation_key="odometer_ev",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        icon="mdi:car-electric",
        value_fn=lambda s: safe_float(
            get_dict(s.vehicle_state, "odometer").get("evKm"),
            min_val=0.0,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="odometer_hev",
        translation_key="odometer_hev",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        icon="mdi:engine",
        value_fn=lambda s: safe_float(
            get_dict(s.vehicle_state, "odometer").get("hevKm"),
            min_val=0.0,
        ),
        enabled_fn=lambda s: is_phev(s.status),
    ),
    OverdriveSensorEntityDescription(
        key="gear",
        translation_key="gear",
        device_class=SensorDeviceClass.ENUM,
        options=list(GEAR_OPTIONS),
        icon="mdi:car-shift-pattern",
        value_fn=lambda s: safe_enum(
            get_dict(s.status, "recordingStatus").get("gear"),
            GEAR_OPTIONS,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="gps_speed",
        translation_key="gps_speed",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.METERS_PER_SECOND,
        suggested_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        suggested_display_precision=1,
        value_fn=_extract_gps_speed_ms,
    ),
    OverdriveSensorEntityDescription(
        key="cabin_temperature",
        translation_key="cabin_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda s: safe_float(
            get_dict(s.vehicle_state, "climate").get("insideTempC"),
            min_val=-40.0,
            max_val=85.0,
        ),
    ),
    *(_make_tyre_pressure_desc(c) for c in ("fl", "fr", "rl", "rr")),
    *(_make_tyre_temperature_desc(c) for c in ("fl", "fr", "rl", "rr")),
    OverdriveSensorEntityDescription(
        key="surveillance_events_today",
        translation_key="surveillance_events_today",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:shield-alert",
        value_fn=lambda s: safe_int(
            get_dict(s.surveillance_status, "status").get("totalEventsToday"),
            min_val=0,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="safe_zone_name",
        translation_key="safe_zone_name",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:map-marker-check",
        value_fn=lambda s: safe_str(s.status.get("safeZoneName")),
    ),
    OverdriveSensorEntityDescription(
        key="network_type",
        translation_key="network_type",
        device_class=SensorDeviceClass.ENUM,
        options=list(NETWORK_TYPE_OPTIONS),
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:access-point-network",
        value_fn=lambda s: safe_enum(
            get_dict(s.status, "network").get("type"),
            NETWORK_TYPE_OPTIONS,
        ),
    ),
    OverdriveSensorEntityDescription(
        key="wifi_ssid",
        translation_key="wifi_ssid",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:wifi",
        value_fn=lambda s: safe_str(get_dict(s.status, "network").get("ssid")),
    ),
    OverdriveSensorEntityDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:wifi-strength-2",
        value_fn=lambda s: safe_int(
            get_dict(s.status, "network").get("signal"),
            min_val=0,
            max_val=100,
        ),
        attrs_fn=_extract_wifi_signal_attrs,
    ),
    OverdriveSensorEntityDescription(
        key="v2l_status",
        translation_key="v2l_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(V2L_STATE_OPTIONS),
        icon="mdi:power-plug-battery",
        value_fn=lambda s: extract_v2l_state(s.v2l),
        enabled_fn=lambda s: is_v2l_supported(s.v2l),
    ),
    OverdriveSensorEntityDescription(
        key="v2l_time_remaining",
        translation_key="v2l_time_remaining",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        icon="mdi:timer-sand",
        value_fn=lambda s: safe_int(s.v2l.get("remainingMinutes"), min_val=0),
        enabled_fn=lambda s: is_v2l_supported(s.v2l),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive sensor entities."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        OverdriveSensor(coordinator, description) for description in SENSOR_DESCRIPTIONS
    )


class OverdriveSensor(OverdriveEntity, SensorEntity):
    """Sensor entity backed by OverDrive status and vehicle telemetry."""

    entity_description: OverdriveSensorEntityDescription

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        description: OverdriveSensorEntityDescription,
    ) -> None:
        """Initialize the OverDrive sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.data.device_id}_{description.key}"
        if description.enabled_fn is not None:
            self._attr_entity_registry_enabled_default = description.enabled_fn(
                coordinator.data
            )

    @property
    def native_value(self) -> StateType:
        """Return the current sensor state value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes for the sensor."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
