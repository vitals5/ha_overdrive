"""Event platform for BYD OverDrive notifications."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import OverdriveConfigEntry
from .const import NOTIFICATION_EVENT_TYPES
from .coordinator import (
    OverdriveDataUpdateCoordinator,
    OverdriveNotificationCoordinator,
)
from .entity import OverdriveEntity
from .notifications import OverdriveNotification


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD OverDrive event entities."""
    del hass
    runtime = entry.runtime_data
    async_add_entities(
        [
            OverdriveNotificationEventEntity(
                coordinator=runtime.coordinator,
                notification_coordinator=runtime.notification_coordinator,
            )
        ]
    )


class OverdriveNotificationEventEntity(OverdriveEntity, EventEntity):
    """Event entity emitting every OverDrive notification."""

    _attr_translation_key = "notification"
    _attr_event_types = list(NOTIFICATION_EVENT_TYPES)

    def __init__(
        self,
        coordinator: OverdriveDataUpdateCoordinator,
        notification_coordinator: OverdriveNotificationCoordinator,
    ) -> None:
        """Initialize the OverDrive notification event entity."""
        OverdriveEntity.__init__(self, coordinator)
        EventEntity.__init__(self)
        self._notification_coordinator = notification_coordinator
        self._attr_unique_id = f"{coordinator.data.device_id}_notification"

    async def async_added_to_hass(self) -> None:
        """Subscribe to incoming OverDrive notifications when added to Home Assistant."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._notification_coordinator.async_add_notification_callback(
                self._handle_notification
            )
        )

    @callback
    def _handle_notification(self, notification: OverdriveNotification) -> None:
        """Trigger a Home Assistant EventEntity update for a new notification."""
        self._trigger_event(notification.event_type, notification.to_entity_attributes())
        self.async_write_ha_state()
