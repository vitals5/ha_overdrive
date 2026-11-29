# BYD OverDrive for Home Assistant

[![Validate](https://github.com/vitals5/ha_overdrive/actions/workflows/validate.yml/badge.svg)](https://github.com/vitals5/ha_overdrive/actions/workflows/validate.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)

Home Assistant custom integration for [OverDrive](https://github.com/yash-srivastava/Overdrive-release) running on BYD DiLink infotainment head units (port `8080`).

## Features

- **Live Camera Streams** (`camera`) via Home Assistant's native `stream` integration:
  - **Live View** (`camera.<device>_live_view`) — streams whichever view is currently active on OverDrive
  - **Mosaic (360°)** (`camera.<device>_mosaic`) — 2×2 surround-view mosaic of all four AVM cameras
  - **Front**, **Right**, **Rear**, **Left** (`camera.<device>_front`, `_right`, `_rear`, `_left`) — individual surround-view quadrants
  - **OEM Dashcam** (`camera.<device>_oem_dashcam`) — factory forward DVR camera (when supported/enabled in OverDrive)
  - **All Cameras + DVR** (`camera.<device>_all_with_dvr`) — combined 5-camera view (enabled automatically when concurrent AVM + DVR is supported)
- **Vehicle Telemetry Sensors** (`sensor`):
  - **Battery & Range**: HV Battery SOC (`%`), Battery Health SOH (`%` + kWh capacity attributes), 12V Voltage (`V`) & Level, Electric Range (`km`), Total Range (`km`), plus Fuel Range & Fuel Level (auto-enabled on PHEVs)
  - **Charging**: Charging Status, Charging Power (`kW`), Charging Session Energy (`kWh`), Charging Time Remaining (`min`), Battery Preheat Status
  - **Driving & Cabin**: Total / EV Odometer (`km`) (plus HEV Odometer on PHEVs), Gear (`P`/`R`/`N`/`D`/`M`/`S`), GPS Speed, Cabin Temperature (`°C`)
  - **TPMS (FL/FR/RL/RR)**: Tyre Pressure (`kPa`, suggested display unit `bar`, with PSI and pressure/leak/signal alert attributes) and Tyre Temperature (`°C`)
  - **Surveillance & Diagnostics**: Sentry Events Today, Safe Zone Name, Network Type, Wi-Fi SSID, Network Signal (`%` + RSSI attribute)
- **Binary Sensors** (`binary_sensor`):
  - Ignition (ACC), Charging, Plugged In, Battery Full, Charging Fault, Sentry Active, Recording Active, In Safe Zone, Trip Active, Tyre Pressure Alert
  - Closures: Any Door Open, Front Left/Right, Rear Left/Right, Hood, Trunk, Fuel Cap (auto-enabled on PHEVs)
- **GPS Location Tracking** (`device_tracker`):
  - Vehicle GPS coordinates, accuracy, altitude, heading, speed, movement state, and Safe Zone metadata
- **Remote Vehicle & OverDrive Controls**:
  - **Door Lock** (`lock`): Lock / unlock doors with per-door lock attributes
  - **Cabin Climate** (`climate`): Turn AC on/off, `heat_cool` & `auto` modes, driver target temperature (`15–33 °C`), fan levels (`1–7`), cabin temperature readout
  - **Closures** (`cover`): Power trunk (open/close/stop) and individual positional controls (`0–100%`, open/close/stop) for all four windows, sunroof, and sunshade
  - **Switches** (`switch`): Sentry Mode, Steering Wheel Heating, Front Defrost, Rear Defrost, Cabin Recirculation, Dual-Zone Sync, Battery Preheat, Charge Limit Active, Reading Light
  - **Numbers** (`number`): Charge Limit (`50–100%`), Passenger Target Temperature (`15–33 °C`), Driver & Passenger Seat Heating (`0–2`), Driver & Passenger Seat Ventilation (`0–2`)
  - **Selectors** (`select`): Camera View, Stream Quality (`ultra_low`..`max`), Recording Mode (`none`, `continuous`, `drive_mode`, `proximity_guard`), AC Charge Current Limit (`6a`, `8a`, `10a`, `16a`, `max`)
  - **Action Buttons** (`button`): Find Car (horn/lights), Flash Lights, Vent Windows, Close All Windows, Start Charging, plus optional Power On / Power Off buttons (disabled by default for safety)
- **Notifications & Events** (`event` + HA event bus):
  - **Notification Event Entity** (`event.<device>_notification`) — surfaces every OverDrive alert directly on the device page and Logbook
  - **Home Assistant Event Bus** (`overdrive_notification`) — fires structured events for automations across all 25+ OverDrive categories
- **Local & Efficient Architecture**:
  - Communicates directly over your local network (`http://<car-ip>:8080` or `https://...`) using OverDrive's JWT session authentication and `/ws` Annex-B H.264 WebSocket stream.
  - Zero external PyPI dependencies (`requirements: []`) and no video re-encoding.
  - Never wakes the vehicle's GPU/camera pipeline during background snapshot polling; closes `/ws` automatically after viewers disconnect.

---

## Security & Biometric Step-Up Lock (`HTTP 428`)

If you have enabled OverDrive's biometric confirmation lock (**StepUpGate** / Face ID / fingerprint) on sensitive actions, OverDrive rejects remote requests for **Unlock**, **Open Trunk**, **Power On/Off**, and **Remote Climate Start** with HTTP `428`. Home Assistant surfaces the exact OverDrive error message in the UI when an action requires biometric approval.

---

## Finding Your OverDrive Access Code

1. Open the **OverDrive** app on your BYD head unit (or open `http://<car-ip>:8080` in a browser on the car).
2. Go to **Dashboard → Access Code**.
3. Note the **Access Code** (8–20 alphanumeric characters). You can enter either the bare Access Code or the full `deviceId-accessCode` token during setup.

---

## Installation

### Option 1: HACS (Custom Repository)

1. Open **HACS** in Home Assistant.
2. Click the top-right menu (`⋮`) → **Custom repositories**.
3. Add `https://github.com/vitals5/ha_overdrive` with category **Integration**.
4. Search for **BYD OverDrive** and install it.
5. Restart Home Assistant.

### Option 2: Manual Installation

1. Copy `custom_components/overdrive` into `<config>/custom_components/overdrive`.
2. Restart Home Assistant.

---

## Configuration

1. Go to **Settings → Devices & Services → Add Integration**.
2. Search for **BYD OverDrive**.
3. Enter:
   - **Host**: IP address or hostname of your BYD vehicle (e.g. `192.168.1.50`)
   - **Port**: `8080` (default)
   - **Access Code**: Your OverDrive Access Code
   - **Use HTTPS**: Enable only if connecting through an HTTPS proxy/tunnel

### Options

Click **Configure** on the integration entry to adjust:
- **Status polling interval** (`10–300` seconds, default `30`)
- **Stream idle timeout** (`2–60` seconds, default `5`) — grace period before closing the upstream `/ws` connection when the last viewer stops watching
- **Notification polling interval** (`5–300` seconds, default `10`) — how often Home Assistant polls `/api/notifications/log` for new events

---

## Automations with OverDrive Notifications

Every new OverDrive notification updates `event.<device>_notification` and fires an `overdrive_notification` event on the Home Assistant event bus:

```yaml
automation:
  - alias: "BYD Sentry Alert to Phone"
    trigger:
      - platform: event
        event_type: overdrive_notification
        event_data:
          severity: critical
    action:
      - service: notify.mobile_app_phone
        data:
          title: "{{ trigger.event.data.title }}"
          message: "{{ trigger.event.data.body }}"
```

Supported `event_type` values include `surveillance_motion`, `surveillance_motion_notice`, `surveillance_motion_alert`, `surveillance_motion_critical`, `surveillance_proximity`, `surveillance_impact`, `vehicle_health_tyre_pressure`, `vehicle_health_tyre_leak`, `vehicle_health_battery`, `vehicle_health_soh_frame_mismatch`, `vehicle_security_remote_access`, `vehicle_security_login_success`, `vehicle_security_login_failed`, `vehicle_security_door_opened`, `vehicle_security_door_closed`, `vehicle_charging_started`, `vehicle_charging_stopped`, `vehicle_charging_full`, `vehicle_charging_fault`, `automation_action`, `genai_insight`, `parking_session_started`, `parking_session_ended`, `network_hotspot_limit`, `storage_write_error`, and `other`.

---

## Notes on OverDrive's Single Camera Encoder

OverDrive exposes **one** shared H.264 live stream encoder on `/ws`. Switching between camera entities (e.g. Front → Rear) switches the active OverDrive view mode.

> **Dashboard Tip:** For multi-tile dashboards, avoid opening several individual camera live streams simultaneously (as each stream requests a different view mode on the single encoder). Instead, either display **Mosaic (360°)**, or display **Live View** together with the **Camera View** `select` entity.
