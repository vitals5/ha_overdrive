"""Constants for the BYD OverDrive integration."""

from __future__ import annotations

DOMAIN = "overdrive"

CONF_ACCESS_CODE = "access_code"
CONF_USE_SSL = "use_ssl"
CONF_VERIFY_SSL = "verify_ssl"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_STREAM_IDLE_TIMEOUT = "stream_idle_timeout"
CONF_NOTIFICATION_POLL_INTERVAL = "notification_poll_interval"
CONF_OFFLINE_GRACE_PERIOD = "offline_grace_period"

DEFAULT_PORT = 8080
DEFAULT_SCAN_INTERVAL = 30
DEFAULT_STREAM_IDLE_TIMEOUT = 5
DEFAULT_NOTIFICATION_POLL_INTERVAL = 10
DEFAULT_OFFLINE_GRACE_PERIOD = 300
DEFAULT_REQUEST_TIMEOUT = 15.0
SLOW_POLL_INTERVAL_SECONDS = 300.0

MIN_SCAN_INTERVAL = 10
MAX_SCAN_INTERVAL = 300
MIN_STREAM_IDLE_TIMEOUT = 2
MAX_STREAM_IDLE_TIMEOUT = 60
MIN_NOTIFICATION_POLL_INTERVAL = 5
MAX_NOTIFICATION_POLL_INTERVAL = 300
MIN_OFFLINE_GRACE_PERIOD = 0
MAX_OFFLINE_GRACE_PERIOD = 1800

EVENT_OVERDRIVE_NOTIFICATION = "overdrive_notification"
NOTIFICATION_EVENT_TYPE_OTHER = "other"

NOTIFICATION_CATEGORY_TO_EVENT_TYPE: dict[str, str] = {
    "surveillance.motion": "surveillance_motion",
    "surveillance.motion.notice": "surveillance_motion_notice",
    "surveillance.motion.alert": "surveillance_motion_alert",
    "surveillance.motion.critical": "surveillance_motion_critical",
    "surveillance.proximity": "surveillance_proximity",
    "surveillance.impact": "surveillance_impact",
    "vehicle.health.tyre.pressure": "vehicle_health_tyre_pressure",
    "vehicle.health.tyre.leak": "vehicle_health_tyre_leak",
    "vehicle.health.battery": "vehicle_health_battery",
    "vehicle.health.soh.frame_mismatch": "vehicle_health_soh_frame_mismatch",
    "vehicle.security.remote_access": "vehicle_security_remote_access",
    "vehicle.security.login.success": "vehicle_security_login_success",
    "vehicle.security.login.failed": "vehicle_security_login_failed",
    "vehicle.security.door.opened": "vehicle_security_door_opened",
    "vehicle.security.door.closed": "vehicle_security_door_closed",
    "vehicle.charging.started": "vehicle_charging_started",
    "vehicle.charging.stopped": "vehicle_charging_stopped",
    "vehicle.charging.full": "vehicle_charging_full",
    "vehicle.charging.fault": "vehicle_charging_fault",
    "automation.action": "automation_action",
    "genai.insight": "genai_insight",
    "parking.session.started": "parking_session_started",
    "parking.session.ended": "parking_session_ended",
    "driving_alerts": "driving_alerts",
    "driving_alerts_critical": "driving_alerts_critical",
    "network.hotspot.limit": "network_hotspot_limit",
    "storage.write.error": "storage_write_error",
}

NOTIFICATION_EVENT_TYPES: tuple[str, ...] = (
    *NOTIFICATION_CATEGORY_TO_EVENT_TYPE.values(),
    NOTIFICATION_EVENT_TYPE_OTHER,
)


def category_to_event_type(category: str) -> str:
    """Map an OverDrive dotted notification category to a Home Assistant event type."""
    return NOTIFICATION_CATEGORY_TO_EVENT_TYPE.get(
        category, NOTIFICATION_EVENT_TYPE_OTHER
    )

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

RECORDING_MODES: tuple[str, ...] = (
    "none",
    "continuous",
    "drive_mode",
    "proximity_guard",
)

RECORDING_MODE_TO_API: dict[str, str] = {
    "none": "NONE",
    "continuous": "CONTINUOUS",
    "drive_mode": "DRIVE_MODE",
    "proximity_guard": "PROXIMITY_GUARD",
}

API_TO_RECORDING_MODE: dict[str, str] = {
    api_mode: key for key, api_mode in RECORDING_MODE_TO_API.items()
}

AC_CHARGE_CURRENT_LIMIT_TO_KEY: dict[int, str] = {
    1: "6a",
    2: "8a",
    3: "10a",
    4: "16a",
    5: "max",
}

KEY_TO_AC_CHARGE_CURRENT_LIMIT: dict[str, int] = {
    key: state for state, key in AC_CHARGE_CURRENT_LIMIT_TO_KEY.items()
}

AC_CHARGE_CURRENT_LIMIT_OPTIONS: tuple[str, ...] = (
    "6a",
    "8a",
    "10a",
    "16a",
    "max",
)

CLIMATE_MIN_TEMP = 15.0
CLIMATE_MAX_TEMP = 33.0
CLIMATE_FAN_MODES: tuple[str, ...] = ("1", "2", "3", "4", "5", "6", "7")

GEAR_OPTIONS: tuple[str, ...] = ("p", "r", "n", "d", "m", "s")
BATTERY_12V_LEVEL_OPTIONS: tuple[str, ...] = ("low", "normal", "high", "unknown")
BATTERY_HEAT_STATUS_OPTIONS: tuple[str, ...] = ("off", "on", "completed", "unknown")
NETWORK_TYPE_OPTIONS: tuple[str, ...] = ("wifi", "cellular", "ethernet", "none")
V2L_STATE_OPTIONS: tuple[str, ...] = (
    "off",
    "starting",
    "running",
    "stopping",
    "unknown",
)

WINDOW_AREA_ALL = 0
WINDOW_AREA_LF = 1
WINDOW_AREA_RF = 2
WINDOW_AREA_LR = 3
WINDOW_AREA_RR = 4
WINDOW_AREA_SUNROOF = 5
WINDOW_AREA_SUNSHADE = 6

WINDOW_CMD_OPEN = 1
WINDOW_CMD_CLOSE = 2
WINDOW_CMD_STOP = 3

SEAT_DRIVER = 1
SEAT_PASSENGER = 2
