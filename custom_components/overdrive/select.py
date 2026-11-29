"""Select platform for BYD OverDrive streaming quality and active camera view."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .const import KEY_TO_VIEW_MODE, VIEW_MODE_TO_KEY
from .coordinator import OverdriveDataUpdateCoordinator
from .entity import OverdriveEntity
from .stream_bridge import OverdriveStreamBridge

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
        await self.coordinator.client.async_set_stream_quality(option)
        await self.coordinator.async_request_refresh()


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
            raise ValueError(f"Unsupported camera view option: {option}")
        await self._stream_bridge.async_switch_view(mode, force=True)
        await self.coordinator.async_request_refresh()
