"""Select platform for BYD OverDrive streaming, recording, and charging limits."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .const import (
    AC_CHARGE_CURRENT_LIMIT_OPTIONS,
    KEY_TO_AC_CHARGE_CURRENT_LIMIT,
    KEY_TO_VIEW_MODE,
    RECORDING_MODE_TO_API,
    RECORDING_MODES,
    VIEW_MODE_TO_KEY,
)
from .coordinator import OverdriveDataUpdateCoordinator
from .entity import OverdriveEntity
from .stream_bridge import OverdriveStreamBridge
from .telemetry import extract_ac_charge_limit_key, extract_recording_mode

_BASE_VIEW_OPTIONS: tuple[str, ...] = (
    "mosaic",
    "front",
    "right",
    "rear",
    "left",
    "oem_dashcam",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive select entities."""
    runtime = entry.runtime_data
    async_add_entities(
        [
            OverdriveStreamQualitySelect(runtime.coordinator),
            OverdriveCameraViewSelect(runtime.coordinator, runtime.stream_bridge),
            OverdriveRecordingModeSelect(runtime.coordinator),
            OverdriveAcChargeCurrentLimitSelect(runtime.coordinator),
        ]
    )


class OverdriveStreamQualitySelect(OverdriveEntity, SelectEntity):
    """Select entity for changing OverDrive's H.264 stream quality preset."""

    _attr_translation_key = "stream_quality"

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the stream quality select entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.device_id}_stream_quality"

    @property
    def options(self) -> list[str]:
        """Return available streaming quality presets."""
        return list(self.coordinator.data.available_qualities)

    @property
    def current_option(self) -> str | None:
        """Return the currently configured quality preset."""
        return self.coordinator.data.stream_quality

    async def async_select_option(self, option: str) -> None:
        """Select a new streaming quality preset."""
        await self._async_execute_command(
            self.coordinator.client.async_set_stream_quality(option)
        )


class OverdriveCameraViewSelect(OverdriveEntity, SelectEntity):
    """Select entity for switching OverDrive's active camera view mode."""

    _attr_translation_key = "camera_view"

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        stream_bridge: OverdriveStreamBridge,
    ) -> None:
        """Initialize the camera view select entity."""
        super().__init__(coordinator)
        self._stream_bridge = stream_bridge
        self._attr_unique_id = f"{coordinator.data.device_id}_camera_view"

    @property
    def options(self) -> list[str]:
        """Return available camera view options."""
        opts = list(_BASE_VIEW_OPTIONS)
        if self.coordinator.data.combined_avm_supported:
            opts.append("all_with_dvr")
        return opts

    @property
    def current_option(self) -> str | None:
        """Return the active camera view option key."""
        mode = (
            self._stream_bridge.active_view_mode
            if self._stream_bridge.active_view_mode is not None
            else self.coordinator.data.active_view_mode
        )
        if mode is None:
            return None
        return VIEW_MODE_TO_KEY.get(mode)

    async def async_select_option(self, option: str) -> None:
        """Switch the active OverDrive camera view."""
        mode = KEY_TO_VIEW_MODE.get(option)
        if mode is None:
            raise HomeAssistantError(f"Unsupported camera view option: {option}")
        await self._async_execute_command(
            self._stream_bridge.async_switch_view(mode, force=True)
        )


class OverdriveRecordingModeSelect(OverdriveEntity, SelectEntity):
    """Select entity for configuring OverDrive's dashcam recording mode."""

    _attr_translation_key = "recording_mode"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:video-outline"
    _attr_options = list(RECORDING_MODES)

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the recording mode select entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.device_id}_recording_mode"

    @property
    def current_option(self) -> str | None:
        """Return the current OverDrive recording mode option."""
        return extract_recording_mode(self.coordinator.data.status)

    async def async_select_option(self, option: str) -> None:
        """Set a new dashcam recording mode in OverDrive."""
        api_mode = RECORDING_MODE_TO_API.get(option)
        if api_mode is None:
            raise HomeAssistantError(f"Unsupported recording mode option: {option}")
        await self._async_execute_command(
            self.coordinator.client.async_set_recording_mode(api_mode)
        )


class OverdriveAcChargeCurrentLimitSelect(OverdriveEntity, SelectEntity):
    """Select entity for configuring the BYD AC charging current limit."""

    _attr_translation_key = "ac_charge_current_limit"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:current-ac"
    _attr_options = list(AC_CHARGE_CURRENT_LIMIT_OPTIONS)

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the AC charge current limit select entity."""
        super().__init__(coordinator)
        self._attr_unique_id = (
            f"{coordinator.data.device_id}_ac_charge_current_limit"
        )
        self._attr_entity_registry_enabled_default = (
            coordinator.data.ac_charge_limit.get("supported") is not False
        )

    @property
    def current_option(self) -> str | None:
        """Return the current AC charge current limit option key."""
        return extract_ac_charge_limit_key(self.coordinator.data.ac_charge_limit)

    async def async_select_option(self, option: str) -> None:
        """Set a new AC charging current limit (`6a`, `8a`, `10a`, `16a`, `max`)."""
        state = KEY_TO_AC_CHARGE_CURRENT_LIMIT.get(option)
        if state is None:
            raise HomeAssistantError(
                f"Unsupported AC charge current limit option: {option}"
            )
        await self._async_execute_command(
            self.coordinator.client.async_set_ac_charge_current_limit(state)
        )
