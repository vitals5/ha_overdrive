"""Camera platform for BYD OverDrive live streams and snapshots."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .api import OverdriveError
from .const import (
    SNAPSHOT_SUPPORTED_VIEWS,
    VIEW_MODE_ALL_WITH_DVR,
    VIEW_MODE_FRONT,
    VIEW_MODE_LEFT,
    VIEW_MODE_MOSAIC,
    VIEW_MODE_OEM_DASHCAM,
    VIEW_MODE_REAR,
    VIEW_MODE_RIGHT,
)
from .coordinator import OverdriveDataUpdateCoordinator
from .entity import OverdriveEntity
from .stream_bridge import OverdriveStreamBridge

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OverdriveCameraDescription:
    """Description of an OverDrive camera entity."""

    key: str
    translation_key: str
    view_mode: int | None
    snapshot_view_id: int | None
    enabled_by_default: bool = True


CAMERA_DESCRIPTIONS: tuple[OverdriveCameraDescription, ...] = (
    OverdriveCameraDescription(
        key="live_view",
        translation_key="live_view",
        view_mode=None,
        snapshot_view_id=None,
        enabled_by_default=True,
    ),
    OverdriveCameraDescription(
        key="mosaic",
        translation_key="mosaic",
        view_mode=VIEW_MODE_MOSAIC,
        snapshot_view_id=VIEW_MODE_MOSAIC,
        enabled_by_default=True,
    ),
    OverdriveCameraDescription(
        key="front",
        translation_key="front",
        view_mode=VIEW_MODE_FRONT,
        snapshot_view_id=VIEW_MODE_FRONT,
        enabled_by_default=True,
    ),
    OverdriveCameraDescription(
        key="right",
        translation_key="right",
        view_mode=VIEW_MODE_RIGHT,
        snapshot_view_id=VIEW_MODE_RIGHT,
        enabled_by_default=True,
    ),
    OverdriveCameraDescription(
        key="rear",
        translation_key="rear",
        view_mode=VIEW_MODE_REAR,
        snapshot_view_id=VIEW_MODE_REAR,
        enabled_by_default=True,
    ),
    OverdriveCameraDescription(
        key="left",
        translation_key="left",
        view_mode=VIEW_MODE_LEFT,
        snapshot_view_id=VIEW_MODE_LEFT,
        enabled_by_default=True,
    ),
    OverdriveCameraDescription(
        key="oem_dashcam",
        translation_key="oem_dashcam",
        view_mode=VIEW_MODE_OEM_DASHCAM,
        snapshot_view_id=None,
        enabled_by_default=True,
    ),
    OverdriveCameraDescription(
        key="all_with_dvr",
        translation_key="all_with_dvr",
        view_mode=VIEW_MODE_ALL_WITH_DVR,
        snapshot_view_id=None,
        enabled_by_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive camera entities."""
    runtime = entry.runtime_data
    async_add_entities(
        OverdriveCamera(
            coordinator=runtime.coordinator,
            stream_bridge=runtime.stream_bridge,
            description=description,
        )
        for description in CAMERA_DESCRIPTIONS
    )


class OverdriveCamera(OverdriveEntity, Camera):
    """Representation of a BYD OverDrive live camera feed."""

    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        stream_bridge: OverdriveStreamBridge,
        description: OverdriveCameraDescription,
    ) -> None:
        """Initialize the OverDrive camera entity."""
        OverdriveEntity.__init__(self, coordinator)
        Camera.__init__(self)

        self._stream_bridge = stream_bridge
        self._description = description
        self._attr_translation_key = description.translation_key
        self._attr_unique_id = f"{coordinator.data.device_id}_camera_{description.key}"

        if description.key == "all_with_dvr":
            self._attr_entity_registry_enabled_default = (
                coordinator.data.combined_avm_supported
            )
        else:
            self._attr_entity_registry_enabled_default = description.enabled_by_default

    @property
    def _effective_view_mode(self) -> int | None:
        """Return the view mode associated with this camera entity."""
        if self._description.view_mode is not None:
            return self._description.view_mode
        if self._stream_bridge.active_view_mode is not None:
            return self._stream_bridge.active_view_mode
        return self.coordinator.data.active_view_mode

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return live stream state attributes for diagnostics and dashboards."""
        stream_status = self.coordinator.data.stream_status
        return {
            "view_mode": self._effective_view_mode,
            "streaming_enabled": bool(stream_status.get("streamingEnabled", False)),
            "pipeline_running": bool(stream_status.get("pipelineRunning", False)),
            "stream_quality": self.coordinator.data.stream_quality,
        }

    async def stream_source(self) -> str | None:
        """Return the local loopback MPEG-TS stream URL for Home Assistant stream."""
        if not self.available:
            return None
        return self._stream_bridge.get_stream_url(self._description.view_mode)

    async def async_camera_image(
        self,
        width: int | None = None,
        height: int | None = None,
    ) -> bytes | None:
        """Return a JPEG snapshot without waking an idle GPU/camera pipeline."""
        del width, height
        if not self.available:
            return None

        snap_id: int | None = self._description.snapshot_view_id
        if snap_id is None and self._description.view_mode is None:
            active_view = self._effective_view_mode
            if active_view in SNAPSHOT_SUPPORTED_VIEWS:
                snap_id = active_view

        if snap_id is not None:
            try:
                image = await self.coordinator.client.async_get_snapshot(snap_id)
                if image:
                    return image
            except OverdriveError as err:
                _LOGGER.debug("Snapshot fetch failed for view %s: %s", snap_id, err)

        cache_view = (
            self._description.view_mode
            if self._description.view_mode is not None
            else (
                self._effective_view_mode
                if self._effective_view_mode is not None
                else VIEW_MODE_MOSAIC
            )
        )
        return await self._stream_bridge.async_get_cached_jpeg(
            cache_view, self.hass.loop
        )
