"""Climate platform for BYD OverDrive cabin HVAC control."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .api import OverdriveCommandError
from .const import CLIMATE_FAN_MODES, CLIMATE_MAX_TEMP, CLIMATE_MIN_TEMP
from .coordinator import OverdriveDataUpdateCoordinator
from .entity import OverdriveEntity
from .telemetry import get_dict, safe_bool, safe_float, safe_int, safe_str


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive climate entity."""
    async_add_entities([OverdriveClimate(entry.runtime_data.coordinator)])


class OverdriveClimate(OverdriveEntity, ClimateEntity):
    """Cabin HVAC climate control entity for BYD OverDrive."""

    _attr_translation_key = "climate"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = CLIMATE_MIN_TEMP
    _attr_max_temp = CLIMATE_MAX_TEMP
    _attr_target_temperature_step = 1.0
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT_COOL, HVACMode.AUTO]
    _attr_fan_modes = list(CLIMATE_FAN_MODES)
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the OverDrive climate entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.device_id}_climate"

    @property
    def _climate(self) -> dict[str, Any]:
        return get_dict(self.coordinator.data.vehicle_state, "climate")

    @property
    def current_temperature(self) -> float | None:
        """Return the inside cabin temperature in °C."""
        return safe_float(
            self._climate.get("insideTempC"),
            min_val=-40.0,
            max_val=85.0,
        )

    @property
    def target_temperature(self) -> float | None:
        """Return the driver-zone target temperature in °C."""
        return safe_float(
            self._climate.get("setpointDriver"),
            min_val=CLIMATE_MIN_TEMP,
            max_val=CLIMATE_MAX_TEMP,
        )

    @property
    def fan_mode(self) -> str | None:
        """Return the current cabin fan speed level (`1`..`7`)."""
        level = safe_int(self._climate.get("fanLevel"), min_val=1, max_val=7)
        return str(level) if level is not None else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return the current HVAC mode."""
        ac_on = safe_bool(self._climate.get("acOn"))
        if ac_on is None:
            return None
        if not ac_on:
            return HVACMode.OFF
        if safe_bool(self._climate.get("auto")) is True:
            return HVACMode.AUTO
        return HVACMode.HEAT_COOL

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return additional OverDrive climate telemetry attributes."""
        climate = self._climate
        if not climate:
            return None
        attrs: dict[str, Any] = {}
        passenger_temp = safe_float(
            climate.get("setpointPassenger"),
            min_val=CLIMATE_MIN_TEMP,
            max_val=CLIMATE_MAX_TEMP,
        )
        if passenger_temp is not None:
            attrs["setpoint_passenger"] = passenger_temp
        wind_mode_name = safe_str(climate.get("windModeName"))
        if wind_mode_name is not None:
            attrs["wind_mode_name"] = wind_mode_name
        for api_key, attr_key in (
            ("remoteClimateActive", "remote_climate_active"),
            ("sync", "sync"),
            ("auto", "auto"),
            ("recirculation", "recirculation"),
            ("defrostFront", "defrost_front"),
            ("defrostRear", "defrost_rear"),
        ):
            val = safe_bool(climate.get(api_key))
            if val is not None:
                attrs[attr_key] = val
        return attrs or None

    async def _async_apply_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Apply HVAC mode transitions against OverDrive climate endpoints."""
        client = self.coordinator.client
        ac_on = safe_bool(self._climate.get("acOn"))
        if hvac_mode == HVACMode.OFF:
            await client.async_climate_action("power_off")
            return
        if hvac_mode == HVACMode.HEAT_COOL:
            if ac_on is not True:
                await client.async_climate_action(
                    "power_on",
                    temp=self.target_temperature or 22.0,
                )
            elif safe_bool(self._climate.get("auto")) is True:
                await client.async_climate_action("auto_off")
            return
        if hvac_mode == HVACMode.AUTO:
            if ac_on is not True:
                await client.async_climate_action(
                    "power_on",
                    temp=self.target_temperature or 22.0,
                )
            await client.async_climate_action("auto_on")
            return
        raise OverdriveCommandError(f"Unsupported HVAC mode: {hvac_mode}")

    async def async_turn_on(self) -> None:
        """Start remote climate control using current or default target temperature."""
        temp = self.target_temperature or 22.0
        await self._async_execute_command(
            self.coordinator.client.async_climate_action("power_on", temp=temp)
        )

    async def async_turn_off(self) -> None:
        """Turn off climate control."""
        await self._async_execute_command(
            self.coordinator.client.async_climate_action("power_off")
        )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set a new HVAC mode."""
        await self._async_execute_command(self._async_apply_hvac_mode(hvac_mode))

    async def _async_apply_temperature(self, kwargs: dict[str, Any]) -> None:
        """Apply optional HVAC mode change and/or setpoint update."""
        raw_mode = kwargs.get(ATTR_HVAC_MODE)
        raw_temp = kwargs.get(ATTR_TEMPERATURE)

        if raw_mode is not None:
            mode = HVACMode(raw_mode)
            if mode == HVACMode.OFF:
                await self.coordinator.client.async_climate_action("power_off")
                return
            await self._async_apply_hvac_mode(mode)

        if raw_temp is not None:
            zone = 1 if safe_bool(self._climate.get("sync")) is False else 0
            await self.coordinator.client.async_climate_action(
                "set_temp",
                zone=zone,
                temp=float(raw_temp),
            )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target cabin temperature."""
        await self._async_execute_command(self._async_apply_temperature(kwargs))

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set cabin fan speed level (`1`..`7`)."""
        try:
            level = int(fan_mode)
        except ValueError as err:
            raise HomeAssistantError(f"Unsupported fan mode: {fan_mode}") from err
        if level < 1 or level > 7:
            raise HomeAssistantError(f"Fan level must be 1..7, got {fan_mode}")
        await self._async_execute_command(
            self.coordinator.client.async_climate_action("set_fan", fan=level)
        )
