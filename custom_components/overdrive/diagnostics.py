"""Diagnostics support for BYD OverDrive."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import OverdriveConfigEntry
from .const import CONF_ACCESS_CODE

TO_REDACT = {
    CONF_ACCESS_CODE,
    "access_code",
    "jwt",
    "token",
    "deviceSecret",
    "lat",
    "lng",
    "latitude",
    "longitude",
    "ip",
    "ssid",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: OverdriveConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for an OverDrive config entry."""
    del hass
    coordinator_data = (
        asdict(entry.runtime_data.coordinator.data)
        if entry.runtime_data.coordinator.data is not None
        else None
    )
    last_notification = (
        asdict(entry.runtime_data.notification_coordinator.last_notification)
        if entry.runtime_data.notification_coordinator.last_notification is not None
        else None
    )
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "coordinator_data": async_redact_data(coordinator_data, TO_REDACT),
        "last_notification": async_redact_data(last_notification, TO_REDACT),
    }
