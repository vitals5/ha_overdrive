"""Constants for the BYD OverDrive integration."""

from __future__ import annotations

DOMAIN = "overdrive"

CONF_ACCESS_CODE = "access_code"
CONF_USE_SSL = "use_ssl"
CONF_VERIFY_SSL = "verify_ssl"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_STREAM_IDLE_TIMEOUT = "stream_idle_timeout"

DEFAULT_PORT = 8080
DEFAULT_SCAN_INTERVAL = 30
DEFAULT_STREAM_IDLE_TIMEOUT = 5

MIN_SCAN_INTERVAL = 10
MAX_SCAN_INTERVAL = 300
MIN_STREAM_IDLE_TIMEOUT = 2
MAX_STREAM_IDLE_TIMEOUT = 60

VIEW_MODE_MOSAIC = 0
VIEW_MODE_FRONT = 1
VIEW_MODE_RIGHT = 2
VIEW_MODE_REAR = 3
VIEW_MODE_LEFT = 4
VIEW_MODE_OEM_DASHCAM = 6
VIEW_MODE_ALL_WITH_DVR = 9

VIEW_MODE_TO_KEY: dict[int, str] = {
    VIEW_MODE_MOSAIC: "mosaic",
    VIEW_MODE_FRONT: "front",
    VIEW_MODE_RIGHT: "right",
    VIEW_MODE_REAR: "rear",
    VIEW_MODE_LEFT: "left",
    VIEW_MODE_OEM_DASHCAM: "oem_dashcam",
    VIEW_MODE_ALL_WITH_DVR: "all_with_dvr",
}

KEY_TO_VIEW_MODE: dict[str, int] = {key: mode for mode, key in VIEW_MODE_TO_KEY.items()}

SNAPSHOT_SUPPORTED_VIEWS: frozenset[int] = frozenset(
    {
        VIEW_MODE_MOSAIC,
        VIEW_MODE_FRONT,
        VIEW_MODE_RIGHT,
        VIEW_MODE_REAR,
        VIEW_MODE_LEFT,
    }
)

STREAM_QUALITIES: tuple[str, ...] = (
    "ultra_low",
    "low",
    "medium",
    "high",
    "ultra_high",
    "smooth",
    "max",
)
