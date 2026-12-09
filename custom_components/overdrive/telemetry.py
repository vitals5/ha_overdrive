"""Pure-Python telemetry and vehicle-state extraction helpers for BYD OverDrive."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from .const import (
    AC_CHARGE_CURRENT_LIMIT_TO_KEY,
    API_TO_RECORDING_MODE,
    V2L_STATE_OPTIONS,
)

_TYRE_CORNERS: tuple[str, ...] = ("fl", "fr", "rl", "rr")


def get_dict(mapping: Any, *keys: str) -> dict[str, Any]:
    """Safely traverse nested dicts, returning `{}` if any hop is missing or non-dict."""
    current: Any = mapping
    for key in keys:
        if not isinstance(current, dict):
            return {}
        current = current.get(key)
    return current if isinstance(current, dict) else {}


def safe_float(
    val: Any,
    *,
    min_val: float | None = None,
    max_val: float | None = None,
) -> float | None:
    """Return a finite float within optional bounds, rejecting bool/None/NaN/inf."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    num = float(val)
    if not math.isfinite(num):
        return None
    if min_val is not None and num < min_val:
        return None
    if max_val is not None and num > max_val:
        return None
    return num


def safe_int(
    val: Any,
    *,
    min_val: int | None = None,
    max_val: int | None = None,
) -> int | None:
    """Return an int within optional bounds, rejecting bool/None and fractional floats."""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        num = val
    elif isinstance(val, float):
        if not math.isfinite(val) or not val.is_integer():
            return None
        num = int(val)
    else:
        return None

    if min_val is not None and num < min_val:
        return None
    if max_val is not None and num > max_val:
        return None
    return num


def safe_bool(val: Any) -> bool | None:
    """Return `val` if it is a strict bool, else `None`."""
    return val if isinstance(val, bool) else None


def safe_str(val: Any) -> str | None:
    """Return a non-empty stripped string or `None`."""
    if not isinstance(val, str):
        return None
    stripped = val.strip()
    return stripped or None


def safe_enum(val: Any, allowed: Iterable[str]) -> str | None:
    """Normalize an API string and return it only if present in `allowed`."""
    raw = safe_str(val)
    if raw is None:
        return None
    normalized = raw.lower().replace("-", "_").replace(" ", "_")
    return normalized if normalized in allowed else None


def is_phev(status: dict[str, Any]) -> bool:
    """Return True if OverDrive reports this vehicle as a plug-in hybrid (PHEV)."""
    return bool(get_dict(status, "range").get("isPhev", False))


def extract_charging_power_kw(status: dict[str, Any]) -> float | None:
    """Extract live charging power in kW from `/status`."""
    charging = get_dict(status, "charging")
    power = safe_float(charging.get("powerKw"))
    if power is not None:
        return power
    return safe_float(charging.get("chargingPowerKW"))


def extract_door_locked(vehicle_state: dict[str, Any]) -> bool | None:
    """Extract overall door lock state (`1` -> locked, `2` -> unlocked, `-1` -> unknown)."""
    overall = safe_int(get_dict(vehicle_state, "doors").get("overall"))
    if overall == 1:
        return True
    if overall == 2:
        return False
    return None


def extract_door_open(vehicle_state: dict[str, Any], key: str) -> bool | None:
    """Extract open state for a specific door/closure key from `doorOpen`."""
    val = safe_bool(get_dict(vehicle_state, "doorOpen").get(key))
    if val is not None:
        return val
    if key == "trunk":
        return safe_bool(get_dict(vehicle_state, "trunk").get("open"))
    return None


def extract_any_open(
    vehicle_state: dict[str, Any],
    section: str,
    keys: tuple[str, ...],
) -> bool | None:
    """Return True if any listed closure is open, False if known closed, else None."""
    section_dict = get_dict(vehicle_state, section)
    saw_known = False
    for key in keys:
        val = safe_bool(section_dict.get(key))
        if val is None and section == "doorOpen" and key == "trunk":
            val = safe_bool(get_dict(vehicle_state, "trunk").get("open"))
        if val is True:
            return True
        if val is False:
            saw_known = True
    return False if saw_known else None


def extract_window_percent(vehicle_state: dict[str, Any], key: str) -> int | None:
    """Extract window/sunroof/sunshade open percentage (0..100)."""
    pct = safe_int(get_dict(vehicle_state, "windows").get(key), min_val=0, max_val=100)
    if pct is not None:
        return pct
    if key == "sunroof":
        return safe_int(get_dict(vehicle_state, "sunroof").get("position"), min_val=0, max_val=100)
    return None


def extract_window_closed(vehicle_state: dict[str, Any], key: str) -> bool | None:
    """Return True if window/sunroof/sunshade is closed, False if open, else None."""
    pct = extract_window_percent(vehicle_state, key)
    if pct is not None:
        return pct == 0
    is_open = safe_bool(get_dict(vehicle_state, "windowOpen").get(key))
    if is_open is not None:
        return not is_open
    return None


def extract_seat_level(
    vehicle_state: dict[str, Any],
    kind: str,
    index: int,
) -> int | None:
    """Extract seat heating (`0..2`) or ventilation (`0..3`) level by seat index."""
    if kind not in ("heat", "cool") or index < 0:
        return None
    levels = get_dict(vehicle_state, "seats").get(kind)
    if not isinstance(levels, list) or index >= len(levels):
        return None
    max_val = 3 if kind == "cool" else 2
    return safe_int(levels[index], min_val=0, max_val=max_val)


def extract_seat_cool_max_level(vehicle_state: dict[str, Any], index: int) -> int:
    """Return max seat cooling level (`3` if `coolTopLevel[index] == 3`, else `2`)."""
    top_levels = get_dict(vehicle_state, "seats").get("coolTopLevel")
    if isinstance(top_levels, list) and 0 <= index < len(top_levels):
        if safe_int(top_levels[index], min_val=2, max_val=3) == 3:
            return 3
    return 2


def is_seat_heat_supported(vehicle_state: dict[str, Any], index: int) -> bool:
    """Return False only if the car explicitly reports no heating for this seat."""
    support = get_dict(vehicle_state, "seats").get("heatSupportedBySeat")
    if isinstance(support, list) and 0 <= index < len(support):
        if support[index] is False:
            return False
    return True


def is_seat_vent_supported(vehicle_state: dict[str, Any], index: int) -> bool:
    """Return False if per-seat or global seat ventilation support is explicitly False."""
    seats = get_dict(vehicle_state, "seats")
    by_seat = seats.get("ventilatedSupportedBySeat")
    if isinstance(by_seat, list) and 0 <= index < len(by_seat):
        if isinstance(by_seat[index], bool):
            return by_seat[index]
    return seats.get("ventilatedSupported") is not False


def is_steering_heat_supported(vehicle_state: dict[str, Any]) -> bool:
    """Return False only if the car explicitly lacks steering wheel heating."""
    return get_dict(vehicle_state, "seats").get("steeringHeatSupported") is not False


def is_seat_memory_supported(vehicle_state: dict[str, Any]) -> bool:
    """Return False only if the car explicitly reports seat memory unsupported."""
    return get_dict(vehicle_state, "seats").get("memorySupported") is not False


def extract_tyre_corner(vehicle_state: dict[str, Any], corner: str) -> dict[str, Any]:
    """Return TPMS dict for a wheel corner when TPMS and that corner are available."""
    if corner not in _TYRE_CORNERS:
        return {}
    tyres = get_dict(vehicle_state, "tyres")
    if tyres.get("available") is False:
        return {}
    corner_data = get_dict(tyres, corner)
    if not corner_data or corner_data.get("available") is False:
        return {}
    return corner_data


def extract_tyre_alert(vehicle_state: dict[str, Any]) -> bool | None:
    """Return True if any available TPMS corner reports pressure/leak/signal fault."""
    tyres = get_dict(vehicle_state, "tyres")
    if tyres.get("available") is False:
        return None
    saw_corner = False
    for corner in _TYRE_CORNERS:
        corner_data = extract_tyre_corner(vehicle_state, corner)
        if not corner_data:
            continue
        saw_corner = True
        pressure_state = safe_int(corner_data.get("pressureState"))
        leak_state = safe_int(corner_data.get("airLeakState"))
        signal_state = safe_int(corner_data.get("signalState"))
        if pressure_state in (1, 2) or leak_state in (1, 2) or signal_state == 1:
            return True
    return False if saw_corner else None


def extract_gps_fix(status: dict[str, Any]) -> dict[str, Any] | None:
    """Extract validated GPS fix from `/status.gps`, or `None` when no valid fix exists."""
    gps = get_dict(status, "gps")
    if gps.get("hasLocation") is not True:
        return None
    lat = safe_float(gps.get("lat"), min_val=-90.0, max_val=90.0)
    lng = safe_float(gps.get("lng"), min_val=-180.0, max_val=180.0)
    if lat is None or lng is None or (lat == 0.0 and lng == 0.0):
        return None

    speed_ms = safe_float(gps.get("speed"), min_val=0.0)
    live_speed_ms = None if gps.get("isFixStale") is True else speed_ms
    accuracy = safe_float(gps.get("accuracy"), min_val=0.0)

    return {
        "lat": lat,
        "lng": lng,
        "accuracy": int(round(accuracy)) if accuracy is not None else None,
        "altitude": safe_float(gps.get("altitude")),
        "heading": safe_float(gps.get("heading"), min_val=0.0, max_val=360.0),
        "speed_ms": speed_ms,
        "live_speed_ms": live_speed_ms,
        "is_moving": safe_bool(gps.get("isMoving")),
        "is_stale": safe_bool(gps.get("isStale")),
        "is_cached": safe_bool(gps.get("isCached")),
        "loaded_from_cache": safe_bool(gps.get("loadedFromCache")),
        "last_update": safe_int(gps.get("lastUpdate"), min_val=0),
    }


def extract_recording_mode(status: dict[str, Any]) -> str | None:
    """Map `status.recordingStatus.configuredMode` to a Home Assistant select option key."""
    mode = safe_str(get_dict(status, "recordingStatus").get("configuredMode"))
    if mode is None:
        return None
    return API_TO_RECORDING_MODE.get(mode.upper())


def extract_surveillance_enabled(
    status: dict[str, Any],
    surveillance_status: dict[str, Any],
) -> bool | None:
    """Extract Sentry/surveillance enabled switch state."""
    enabled = safe_bool(get_dict(surveillance_status, "status").get("enabled"))
    if enabled is not None:
        return enabled
    return safe_bool(status.get("gpuSurveillance"))


def extract_surveillance_active(surveillance_status: dict[str, Any]) -> bool | None:
    """Extract active Sentry surveillance state from `/api/surveillance/status`."""
    inner = get_dict(surveillance_status, "status")
    active = safe_bool(inner.get("active"))
    if active is not None:
        return active
    return safe_bool(inner.get("enabled"))


def extract_ac_charge_limit_key(ac_charge_limit: dict[str, Any]) -> str | None:
    """Map AC charging current limit integer state (`1..5`) to option key."""
    if not isinstance(ac_charge_limit, dict):
        return None
    if ac_charge_limit.get("supported") is False or ac_charge_limit.get("available") is False:
        return None
    state = safe_int(ac_charge_limit.get("state"), min_val=1, max_val=5)
    if state is None:
        return None
    return AC_CHARGE_CURRENT_LIMIT_TO_KEY.get(state)


def is_v2l_supported(v2l: dict[str, Any]) -> bool:
    """Return True if V2L is explicitly reported as supported by the vehicle."""
    return isinstance(v2l, dict) and v2l.get("supported") is True


def extract_v2l_state(v2l: dict[str, Any]) -> str | None:
    """Extract normalized V2L state (`off`, `starting`, `running`, `stopping`, `unknown`)."""
    if not isinstance(v2l, dict):
        return None
    return safe_enum(v2l.get("state"), V2L_STATE_OPTIONS)


def extract_v2l_active(v2l: dict[str, Any]) -> bool | None:
    """Return True while V2L is starting/running, False when off/stopping, else None."""
    state = extract_v2l_state(v2l)
    if state in ("starting", "running"):
        return True
    if state in ("off", "stopping"):
        return False
    return None


def is_v2l_fast_poll_needed(v2l: dict[str, Any]) -> bool:
    """Return True when a V2L adapter is connected or discharging is active/transitioning."""
    if not isinstance(v2l, dict):
        return False
    return (
        extract_v2l_state(v2l) in ("starting", "running", "stopping")
        or safe_bool(v2l.get("adapterConnected")) is True
    )


class ConnectionGraceTracker:
    """Track transient connection failures and decide when cached state expires."""

    def __init__(self, grace_period_seconds: float = 300.0) -> None:
        """Initialize the tracker with the configured grace window in seconds."""
        self.grace_period_seconds = max(0.0, float(grace_period_seconds))
        self.connected: bool = True
        self.consecutive_failures: int = 0
        self.first_failure_monotonic: float | None = None
        self.last_success_monotonic: float | None = None
        self.last_error: str | None = None

    def record_success(self, now: float) -> None:
        """Reset failure counters after a successful OverDrive poll."""
        self.connected = True
        self.consecutive_failures = 0
        self.first_failure_monotonic = None
        self.last_success_monotonic = now
        self.last_error = None

    def record_failure(self, now: float, error: str, *, has_cached_data: bool) -> bool:
        """Record a poll failure and return True if cached data is still within grace."""
        self.connected = False
        self.consecutive_failures += 1
        self.last_error = error
        if self.first_failure_monotonic is None:
            self.first_failure_monotonic = now
        if not has_cached_data or self.grace_period_seconds <= 0.0:
            return False
        elapsed = now - self.first_failure_monotonic
        return elapsed < self.grace_period_seconds
