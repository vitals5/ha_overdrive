"""The BYD OverDrive Home Assistant integration."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import OverdriveApiClient
from .const import (
    CONF_ACCESS_CODE,
    CONF_NOTIFICATION_POLL_INTERVAL,
    CONF_OFFLINE_GRACE_PERIOD,
    CONF_SCAN_INTERVAL,
    CONF_STREAM_IDLE_TIMEOUT,
    CONF_USE_SSL,
    CONF_VERIFY_SSL,
    DEFAULT_NOTIFICATION_POLL_INTERVAL,
    DEFAULT_OFFLINE_GRACE_PERIOD,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STREAM_IDLE_TIMEOUT,
)
from .coordinator import (
    OverdriveDataUpdateCoordinator,
    OverdriveNotificationCoordinator,
)
from .stream_bridge import OverdriveStreamBridge

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.CLIMATE,
    Platform.COVER,
    Platform.DEVICE_TRACKER,
    Platform.EVENT,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


@dataclass(slots=True)
class OverdriveRuntimeData:
    """Runtime objects stored on the OverDrive ConfigEntry."""

    client: OverdriveApiClient
    coordinator: OverdriveDataUpdateCoordinator
    notification_coordinator: OverdriveNotificationCoordinator
    stream_bridge: OverdriveStreamBridge


type OverdriveConfigEntry = ConfigEntry[OverdriveRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: OverdriveConfigEntry) -> bool:
    """Set up BYD OverDrive from a config entry."""
    host = str(entry.data[CONF_HOST])
    port = int(entry.data.get(CONF_PORT, DEFAULT_PORT))
    access_code = str(entry.data[CONF_ACCESS_CODE])
    use_ssl = bool(entry.data.get(CONF_USE_SSL, False))
    verify_ssl = bool(entry.data.get(CONF_VERIFY_SSL, True))

    scan_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    idle_timeout = float(
        entry.options.get(CONF_STREAM_IDLE_TIMEOUT, DEFAULT_STREAM_IDLE_TIMEOUT)
    )
    notification_poll_interval = int(
        entry.options.get(
            CONF_NOTIFICATION_POLL_INTERVAL, DEFAULT_NOTIFICATION_POLL_INTERVAL
        )
    )
    offline_grace_period = int(
        entry.options.get(CONF_OFFLINE_GRACE_PERIOD, DEFAULT_OFFLINE_GRACE_PERIOD)
    )

    session = async_get_clientsession(hass, verify_ssl=verify_ssl)
    client = OverdriveApiClient(
        session=session,
        host=host,
        port=port,
        access_code=access_code,
        use_ssl=use_ssl,
        verify_ssl=verify_ssl,
    )

    coordinator = OverdriveDataUpdateCoordinator(
        hass=hass,
        client=client,
        scan_interval=scan_interval,
        offline_grace_period=offline_grace_period,
        config_entry=entry,
    )
    await coordinator.async_config_entry_first_refresh()

    notification_coordinator = OverdriveNotificationCoordinator(
        hass=hass,
        client=client,
        device_id=coordinator.data.device_id,
        entry_id=entry.entry_id,
        poll_interval=notification_poll_interval,
        config_entry=entry,
    )
    await notification_coordinator.async_refresh()

    stream_bridge = OverdriveStreamBridge(
        client=client,
        session=session,
        idle_timeout=idle_timeout,
        verify_ssl=verify_ssl,
    )
    stream_bridge.set_observed_view_mode(coordinator.data.active_view_mode)
    await stream_bridge.async_start()

    try:
        entry.runtime_data = OverdriveRuntimeData(
            client=client,
            coordinator=coordinator,
            notification_coordinator=notification_coordinator,
            stream_bridge=stream_bridge,
        )
        # Keep the notification coordinator's periodic polling active even if
        # the EventEntity is disabled in the entity registry.
        entry.async_on_unload(notification_coordinator.async_add_listener(lambda: None))
        entry.async_on_unload(entry.add_update_listener(async_reload_entry))
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await stream_bridge.async_stop()
        raise

    return True


async def async_unload_entry(hass: HomeAssistant, entry: OverdriveConfigEntry) -> bool:
    """Unload a BYD OverDrive config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.stream_bridge.async_stop()
    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: OverdriveConfigEntry) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
