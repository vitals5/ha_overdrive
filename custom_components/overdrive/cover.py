"""Cover platform for BYD OverDrive trunk, windows, sunroof, and sunshade."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .const import (
    WINDOW_AREA_LF,
    WINDOW_AREA_LR,
    WINDOW_AREA_RF,
    WINDOW_AREA_RR,
    WINDOW_AREA_SUNROOF,
    WINDOW_AREA_SUNSHADE,
    WINDOW_CMD_CLOSE,
    WINDOW_CMD_OPEN,
    WINDOW_CMD_STOP,
)
from .coordinator import OverdriveDataUpdateCoordinator
from .entity import OverdriveEntity
from .telemetry import (
    extract_door_open,
    extract_window_closed,
    extract_window_percent,
)


@dataclass(frozen=True, kw_only=True)
class OverdriveWindowCoverDescription:
    """Describe a BYD OverDrive window, sunroof, or sunshade cover."""

    key: str
    translation_key: str
    area: int
    state_key: str
    device_class: CoverDeviceClass


WINDOW_DESCRIPTIONS: tuple[OverdriveWindowCoverDescription, ...] = (
    OverdriveWindowCoverDescription(
        key="window_front_left",
        translation_key="window_front_left",
        area=WINDOW_AREA_LF,
        state_key="lf",
        device_class=CoverDeviceClass.WINDOW,
    ),
    OverdriveWindowCoverDescription(
        key="window_front_right",
        translation_key="window_front_right",
        area=WINDOW_AREA_RF,
        state_key="rf",
        device_class=CoverDeviceClass.WINDOW,
    ),
    OverdriveWindowCoverDescription(
        key="window_rear_left",
        translation_key="window_rear_left",
        area=WINDOW_AREA_LR,
        state_key="lr",
        device_class=CoverDeviceClass.WINDOW,
    ),
    OverdriveWindowCoverDescription(
        key="window_rear_right",
        translation_key="window_rear_right",
        area=WINDOW_AREA_RR,
        state_key="rr",
        device_class=CoverDeviceClass.WINDOW,
    ),
    OverdriveWindowCoverDescription(
        key="sunroof",
        translation_key="sunroof",
        area=WINDOW_AREA_SUNROOF,
        state_key="sunroof",
        device_class=CoverDeviceClass.WINDOW,
    ),
    OverdriveWindowCoverDescription(
        key="sunshade",
        translation_key="sunshade",
        area=WINDOW_AREA_SUNSHADE,
        state_key="sunshade",
        device_class=CoverDeviceClass.SHADE,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive cover entities."""
    coordinator = entry.runtime_data.coordinator
    entities: list[CoverEntity] = [OverdriveTrunkCover(coordinator)]
    entities.extend(
        OverdriveWindowCover(coordinator, desc) for desc in WINDOW_DESCRIPTIONS
    )
    async_add_entities(entities)


class OverdriveTrunkCover(OverdriveEntity, CoverEntity):
    """Power trunk cover entity for BYD OverDrive."""

    _attr_translation_key = "trunk"
    _attr_device_class = CoverDeviceClass.DOOR
    _attr_supported_features = (
        CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.STOP
    )

    def __init__(self, coordinator: OverdriveDataUpdateCoordinator) -> None:
        """Initialize the trunk cover entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.data.device_id}_trunk"

    @property
    def is_closed(self) -> bool | None:
        """Return True when the trunk is reported closed."""
        is_open = extract_door_open(self.coordinator.data.vehicle_state, "trunk")
        return None if is_open is None else not is_open

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the trunk."""
        del kwargs
        await self._async_execute_command(self.coordinator.client.async_trunk("open"))

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the trunk."""
        del kwargs
        await self._async_execute_command(self.coordinator.client.async_trunk("close"))

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop trunk movement."""
        del kwargs
        await self._async_execute_command(self.coordinator.client.async_trunk("stop"))


class OverdriveWindowCover(OverdriveEntity, CoverEntity):
    """Positional cover entity for an OverDrive window, sunroof, or sunshade."""

    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        description: OverdriveWindowCoverDescription,
    ) -> None:
        """Initialize the window/sunroof/sunshade cover entity."""
        super().__init__(coordinator)
        self._desc = description
        self._attr_translation_key = description.translation_key
        self._attr_device_class = description.device_class
        self._attr_unique_id = f"{coordinator.data.device_id}_{description.key}"

    @property
    def current_cover_position(self) -> int | None:
        """Return open percentage (`0` closed .. `100` open)."""
        return extract_window_percent(
            self.coordinator.data.vehicle_state,
            self._desc.state_key,
        )

    @property
    def is_closed(self) -> bool | None:
        """Return True if closed, False if open, else None."""
        return extract_window_closed(
            self.coordinator.data.vehicle_state,
            self._desc.state_key,
        )

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the window, sunroof, or sunshade."""
        del kwargs
        await self._async_execute_command(
            self.coordinator.client.async_window_command(
                self._desc.area, WINDOW_CMD_OPEN
            )
        )

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the window, sunroof, or sunshade."""
        del kwargs
        await self._async_execute_command(
            self.coordinator.client.async_window_command(
                self._desc.area, WINDOW_CMD_CLOSE
            )
        )

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop window, sunroof, or sunshade movement."""
        del kwargs
        await self._async_execute_command(
            self.coordinator.client.async_window_command(
                self._desc.area, WINDOW_CMD_STOP
            )
        )

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Move the window, sunroof, or sunshade to target percentage (`0..100`)."""
        pos = int(kwargs[ATTR_POSITION])
        await self._async_execute_command(
            self.coordinator.client.async_window_position(self._desc.area, pos)
        )
