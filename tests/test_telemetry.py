"""Unit tests for pure-Python OverDrive telemetry extraction helpers."""

from __future__ import annotations

import math

from custom_components.overdrive.const import (
    BATTERY_12V_LEVEL_OPTIONS,
    BATTERY_HEAT_STATUS_OPTIONS,
    GEAR_OPTIONS,
    NETWORK_TYPE_OPTIONS,
)
from custom_components.overdrive.telemetry import (
    ConnectionGraceTracker,
    extract_ac_charge_limit_key,
    extract_any_open,
    extract_charging_power_kw,
    extract_door_locked,
    extract_door_open,
    extract_gps_fix,
    extract_recording_mode,
    extract_seat_cool_max_level,
    extract_seat_level,
    extract_surveillance_active,
    extract_surveillance_enabled,
    extract_tyre_alert,
    extract_tyre_corner,
    extract_v2l_active,
    extract_v2l_state,
    extract_window_closed,
    extract_window_percent,
    get_dict,
    is_phev,
    is_seat_heat_supported,
    is_seat_memory_supported,
    is_seat_vent_supported,
    is_steering_heat_supported,
    is_v2l_fast_poll_needed,
    is_v2l_supported,
    safe_bool,
    safe_enum,
    safe_float,
    safe_int,
    safe_str,
)


def test_primitive_parsers_reject_sentinels_and_bad_types() -> None:
    """Validate safe numeric/bool/enum/string helpers against edge cases."""
    assert safe_float(42) == 42.0
    assert safe_float(True) is None
    assert safe_float(float("nan")) is None
    assert safe_float(float("inf")) is None
    assert safe_float(-1.0, min_val=0.0) is None
    assert safe_float(105.0, max_val=100.0) is None

    assert safe_int(12) == 12
    assert safe_int(12.0) == 12
    assert safe_int(12.5) is None
    assert safe_int(False) is None
    assert safe_int(-1, min_val=0) is None
    assert safe_int(math.nan) is None

    assert safe_bool(True) is True
    assert safe_bool(False) is False
    assert safe_bool(1) is None

    assert safe_str("  Home  ") == "Home"
    assert safe_str("   ") is None
    assert safe_str(123) is None

    assert safe_enum(" P ", GEAR_OPTIONS) == "p"
    assert safe_enum("Drive Mode", ("drive_mode",)) == "drive_mode"
    assert safe_enum("UNKNOWN", BATTERY_12V_LEVEL_OPTIONS) == "unknown"
    assert safe_enum("Completed", BATTERY_HEAT_STATUS_OPTIONS) == "completed"
    assert safe_enum("Wi-Fi", NETWORK_TYPE_OPTIONS) is None
    assert safe_enum("wifi", NETWORK_TYPE_OPTIONS) == "wifi"
    assert get_dict({"a": {"b": 1}}, "a", "b") == {}
    assert get_dict({"a": {"b": {"c": 2}}}, "a", "b") == {"c": 2}


def test_phev_and_charging_power() -> None:
    """Detect BEV vs PHEV and extract powerKw or chargingPowerKW."""
    assert is_phev({"range": {"isPhev": False}}) is False
    assert is_phev({"range": {"isPhev": True}}) is True
    assert is_phev({}) is False

    assert extract_charging_power_kw({"charging": {"powerKw": 7.2}}) == 7.2
    assert extract_charging_power_kw({"charging": {"chargingPowerKW": 11.0}}) == 11.0
    assert extract_charging_power_kw({"charging": {"powerKw": float("nan")}}) is None


def test_doors_and_closures() -> None:
    """Validate lock code mapping (1/2/-1), doorOpen flags, trunk fallback, and any-open."""
    assert extract_door_locked({"doors": {"overall": 1}}) is True
    assert extract_door_locked({"doors": {"overall": 2}}) is False
    assert extract_door_locked({"doors": {"overall": -1}}) is None
    assert extract_door_locked({}) is None

    state = {
        "doorOpen": {"lf": False, "rf": True},
        "trunk": {"open": False},
    }
    assert extract_door_open(state, "lf") is False
    assert extract_door_open(state, "rf") is True
    assert extract_door_open(state, "lr") is None
    assert extract_door_open(state, "trunk") is False
    assert extract_any_open(state, "doorOpen", ("lf", "rf", "trunk")) is True

    all_closed = {
        "doorOpen": {"lf": False, "rf": False},
        "trunk": {"open": False},
    }
    assert extract_any_open(all_closed, "doorOpen", ("lf", "rf", "trunk")) is False
    assert extract_any_open({}, "doorOpen", ("lf", "rf")) is None


def test_windows_sunroof_and_seats() -> None:
    """Validate window percentages, sentinels, windowOpen fallback, and seat arrays."""
    state = {
        "windows": {"lf": 0, "rf": 35, "lr": -1, "sunshade": 100},
        "windowOpen": {"lr": True, "rr": False},
        "sunroof": {"position": 20},
        "seats": {"heat": [2, None], "cool": [0, 1]},
    }
    assert extract_window_percent(state, "lf") == 0
    assert extract_window_closed(state, "lf") is True
    assert extract_window_percent(state, "rf") == 35
    assert extract_window_closed(state, "rf") is False
    assert extract_window_percent(state, "lr") is None
    assert extract_window_closed(state, "lr") is False
    assert extract_window_closed(state, "rr") is True
    assert extract_window_percent(state, "sunroof") == 20
    assert extract_window_closed(state, "sunroof") is False
    assert extract_window_percent(state, "sunshade") == 100
    assert extract_window_closed(state, "sunshade") is False

    assert extract_seat_level(state, "heat", 0) == 2
    assert extract_seat_level(state, "heat", 1) is None
    assert extract_seat_level(state, "cool", 0) == 0
    assert extract_seat_level(state, "cool", 1) == 1
    assert extract_seat_level({"seats": {"heat": [99]}}, "heat", 0) is None


def test_tpms_tyres_and_alerts() -> None:
    """Handle TPMS availability flags and pressure/leak/signal fault detection."""
    unavailable = {"tyres": {"available": False, "fl": {"kPa": 250}}}
    assert extract_tyre_corner(unavailable, "fl") == {}
    assert extract_tyre_alert(unavailable) is None

    normal = {
        "tyres": {
            "available": True,
            "fl": {
                "available": True,
                "kPa": 250,
                "pressureState": 0,
                "airLeakState": 0,
                "signalState": 0,
            },
            "fr": {"available": False, "kPa": 0},
        }
    }
    assert extract_tyre_corner(normal, "fl")["kPa"] == 250
    assert extract_tyre_corner(normal, "fr") == {}
    assert extract_tyre_alert(normal) is False

    leak = {
        "tyres": {
            "available": True,
            "fl": {
                "available": True,
                "kPa": 190,
                "pressureState": 2,
                "airLeakState": 1,
                "signalState": 0,
            },
        }
    }
    assert extract_tyre_alert(leak) is True


def test_gps_fix_and_live_speed_staleness() -> None:
    """Validate GPS coordinates, (0,0) rejection, and isFixStale live speed gating."""
    assert extract_gps_fix({"gps": {"hasLocation": False, "lat": 52.5, "lng": 13.4}}) is None
    assert extract_gps_fix({"gps": {"hasLocation": True, "lat": 0.0, "lng": 0.0}}) is None

    fresh = extract_gps_fix(
        {
            "gps": {
                "hasLocation": True,
                "lat": 52.52,
                "lng": 13.405,
                "speed": 12.5,
                "heading": 180.0,
                "accuracy": 4.2,
                "altitude": 35.0,
                "isMoving": True,
                "isStale": False,
                "isCached": False,
                "loadedFromCache": False,
                "isFixStale": False,
                "lastUpdate": 1732886000000,
            }
        }
    )
    assert fresh is not None
    assert fresh["lat"] == 52.52
    assert fresh["accuracy"] == 4
    assert fresh["speed_ms"] == 12.5
    assert fresh["live_speed_ms"] == 12.5

    stale_fix = extract_gps_fix(
        {
            "gps": {
                "hasLocation": True,
                "lat": 52.52,
                "lng": 13.405,
                "speed": 10.0,
                "isFixStale": True,
            }
        }
    )
    assert stale_fix is not None
    assert stale_fix["speed_ms"] == 10.0
    assert stale_fix["live_speed_ms"] is None


def test_recording_surveillance_and_ac_limit() -> None:
    """Verify mode mappings for recording, surveillance, and AC charge limit."""
    assert (
        extract_recording_mode({"recordingStatus": {"configuredMode": "PROXIMITY_GUARD"}})
        == "proximity_guard"
    )
    assert extract_recording_mode({"recordingStatus": {"configuredMode": "UNKNOWN"}}) is None

    assert extract_surveillance_enabled({"gpuSurveillance": True}, {}) is True
    assert extract_surveillance_enabled(
        {"gpuSurveillance": False},
        {"status": {"enabled": True, "active": False}},
    ) is True
    assert extract_surveillance_active({"status": {"enabled": True, "active": False}}) is False
    assert extract_surveillance_active({"status": {"enabled": True}}) is True

    assert extract_ac_charge_limit_key({"supported": True, "available": True, "state": 4}) == "16a"
    assert extract_ac_charge_limit_key({"supported": False, "available": True, "state": 4}) is None
    assert extract_ac_charge_limit_key({"supported": True, "available": False, "state": 4}) is None


def test_connection_grace_tracker() -> None:
    """Verify connection grace window, failure counting, reset, and zero-grace mode."""
    tracker = ConnectionGraceTracker(grace_period_seconds=300.0)
    assert tracker.connected is True
    assert tracker.consecutive_failures == 0

    # Initial failure with no cached state must fail immediately.
    assert tracker.record_failure(100.0, "timeout", has_cached_data=False) is False
    assert tracker.connected is False
    assert tracker.consecutive_failures == 1
    assert tracker.last_error == "timeout"

    tracker.record_success(105.0)
    assert tracker.connected is True
    assert tracker.consecutive_failures == 0
    assert tracker.last_error is None
    assert tracker.last_success_monotonic == 105.0

    # Transient failures inside grace window keep cached data while flagging disconnected.
    assert tracker.record_failure(200.0, "err1", has_cached_data=True) is True
    assert tracker.record_failure(350.0, "err2", has_cached_data=True) is True
    assert tracker.record_failure(499.9, "err3", has_cached_data=True) is True
    assert tracker.consecutive_failures == 3
    assert tracker.connected is False
    assert tracker.last_error == "err3"

    # Once elapsed >= grace_period_seconds, grace expires.
    assert tracker.record_failure(500.0, "err4", has_cached_data=True) is False
    assert tracker.consecutive_failures == 4

    # Recovery resets everything.
    tracker.record_success(520.0)
    assert tracker.connected is True
    assert tracker.consecutive_failures == 0

    # grace_period_seconds=0 disables grace caching even with cached state.
    no_grace = ConnectionGraceTracker(grace_period_seconds=0.0)
    assert no_grace.record_failure(10.0, "down", has_cached_data=True) is False


def test_seat_max_cooling_capabilities_and_v2l() -> None:
    """Validate 3-level seat cooling, equipment support flags, and V2L helpers."""
    vehicle_state = {
        "seats": {
            "heat": [2, 1],
            "cool": [3, 2],
            "coolTopLevel": [3, 2],
            "heatSupportedBySeat": [True, False],
            "ventilatedSupported": True,
            "ventilatedSupportedBySeat": [True, False],
            "steeringHeatSupported": False,
            "memorySupported": False,
        }
    }
    assert extract_seat_level(vehicle_state, "cool", 0) == 3
    assert extract_seat_level(vehicle_state, "cool", 1) == 2
    assert extract_seat_level({"seats": {"heat": [3]}}, "heat", 0) is None
    assert extract_seat_cool_max_level(vehicle_state, 0) == 3
    assert extract_seat_cool_max_level(vehicle_state, 1) == 2

    assert is_seat_heat_supported(vehicle_state, 0) is True
    assert is_seat_heat_supported(vehicle_state, 1) is False
    assert is_seat_vent_supported(vehicle_state, 0) is True
    assert is_seat_vent_supported(vehicle_state, 1) is False
    assert is_steering_heat_supported(vehicle_state) is False
    assert is_seat_memory_supported(vehicle_state) is False
    assert is_seat_heat_supported({}, 0) is True
    assert is_seat_memory_supported({}) is True

    assert is_v2l_supported({"supported": True}) is True
    assert is_v2l_supported({"supported": False}) is False
    assert extract_v2l_state({"state": "RUNNING"}) == "running"
    assert extract_v2l_state({"state": "bogus"}) is None
    assert extract_v2l_active({"state": "starting"}) is True
    assert extract_v2l_active({"state": "running"}) is True
    assert extract_v2l_active({"state": "off"}) is False
    assert extract_v2l_active({"state": "stopping"}) is False
    assert extract_v2l_active({"state": "unknown"}) is None
    assert is_v2l_fast_poll_needed({"state": "off", "adapterConnected": False}) is False
    assert is_v2l_fast_poll_needed({"state": "off", "adapterConnected": True}) is True
    assert is_v2l_fast_poll_needed({"state": "running", "adapterConnected": False}) is True
