<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/overdrive/brand/dark_logo.png">
    <source media="(prefers-color-scheme: light)" srcset="custom_components/overdrive/brand/logo.png">
    <img alt="BYD OverDrive" src="custom_components/overdrive/brand/logo.png" width="380">
  </picture>

  <h1>BYD OverDrive for Home Assistant</h1>

  <p>
    Local Home Assistant integration for
    <a href="https://github.com/yash-srivastava/Overdrive-release">OverDrive</a>
    running on BYD DiLink infotainment head units — bringing live 360° &amp; dashcam H.264 camera streams, full vehicle telemetry, GPS tracking, push events, and remote vehicle controls into Home Assistant.
  </p>

  <p>
    <a href="https://github.com/vitals5/ha_overdrive/releases"><img src="https://img.shields.io/github/v/release/vitals5/ha_overdrive?style=flat-square" alt="GitHub Release"></a>
    <a href="https://github.com/vitals5/ha_overdrive/actions/workflows/validate.yml"><img src="https://github.com/vitals5/ha_overdrive/actions/workflows/validate.yml/badge.svg" alt="Validate"></a>
    <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg?style=flat-square" alt="Home Assistant Marketplace"></a>
    <a href="https://www.home-assistant.io/"><img src="https://img.shields.io/badge/Home%20Assistant-2024.11%2B-41BDF5.svg?style=flat-square" alt="Home Assistant 2024.11+"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green.svg?style=flat-square" alt="MIT License"></a>
  </p>
</div>

> **Disclaimer:** This is an independent community integration for [OverDrive](https://github.com/yash-srivastava/Overdrive-release). It is not affiliated with, endorsed by, or supported by BYD Co., Ltd. Use remote vehicle controls responsibly and in accordance with local regulations.

---

## Table of Contents

- [Highlights](#highlights)
- [Prerequisites & Compatibility](#prerequisites--compatibility)
- [Installation](#installation)
  - [Home Assistant Marketplace (Recommended)](#home-assistant-marketplace-recommended)
  - [Manual Installation](#manual-installation)
- [Configuration](#configuration)
  - [Finding Your OverDrive Access Code](#finding-your-overdrive-access-code)
  - [Setup Parameters](#setup-parameters)
  - [Options](#options)
  - [Remote Access Outside Your Home LAN](#remote-access-outside-your-home-lan)
- [Entities & Platforms Reference](#entities--platforms-reference)
  - [Cameras (`camera`)](#cameras-camera)
  - [Sensors (`sensor`)](#sensors-sensor)
  - [Binary Sensors (`binary_sensor`)](#binary-sensors-binary_sensor)
  - [Device Tracker (`device_tracker`)](#device-tracker-device_tracker)
  - [Locks (`lock`)](#locks-lock)
  - [Climate (`climate`)](#climate-climate)
  - [Covers (`cover`)](#covers-cover)
  - [Switches (`switch`)](#switches-switch)
  - [Numbers (`number`)](#numbers-number)
  - [Selects (`select`)](#selects-select)
  - [Buttons (`button`)](#buttons-button)
  - [Notifications & Events (`event` &amp; Event Bus)](#notifications--events-event--event-bus)
- [Automations & Dashboards](#automations--dashboards)
- [Security, Biometric Lock (`StepUpGate`) & Privacy](#security-biometric-lock-stepupgate--privacy)
- [Troubleshooting & Debug Logging](#troubleshooting--debug-logging)
- [Development & Testing](#development--testing)
- [License](#license)

---

## Highlights

- **Local-First Architecture (`iot_class: local_polling`)**: Communicates directly with OverDrive on your BYD head unit (default port `8080`) using JWT session authentication with automatic token refresh.
- **Zero External PyPI Dependencies (`requirements: []`)**: Ships a pure-Python ISO/IEC 13818-1 MPEG-TS muxer over an isolated local loopback HTTP bridge — no transcoding and no extra packages required.
- **Battery- & GPU-Friendly Streaming**: Background snapshot refreshes never wake the camera encoder pipeline, and the upstream `/ws` H.264 stream automatically closes after a configurable idle timeout once the last Home Assistant viewer disconnects.
- **Complete Vehicle Telemetry & Controls**: Exposes **105 entities across 12 Home Assistant platforms** (`camera`, `sensor`, `binary_sensor`, `device_tracker`, `lock`, `climate`, `cover`, `switch`, `number`, `select`, `button`, and `event`).
- **BEV, PHEV & Trim Equipment Aware**: Hybrid-only entities (fuel range, fuel level, fuel cap, HEV odometer) are enabled automatically on PHEVs. Trim-dependent controls (V2L, charge cap, AC current limit, per-seat heating/ventilation, max seat cooling level `3`, heated steering wheel, seat memory) adapt automatically based on vehicle capability flags.
- **Full Localization**: Complete English (`en`) and German (`de`) translations for config flow, options, entity names, enum sensor states, selects, and notification event types.

---

## Prerequisites & Compatibility

| Component | Requirement |
| --- | --- |
| **Vehicle App** | [OverDrive](https://github.com/yash-srivastava/Overdrive-release) running on a BYD DiLink head unit with HTTP/WebSocket API enabled (default port `8080`) |
| **Home Assistant** | `2024.11.0` or newer (`stream` integration recommended for live camera playback) |
| **Marketplace** | Built into Home Assistant `2026.11+` (replaces HACS); older versions can install via legacy HACS or manually |
| **Brand Icons in UI** | Bundled locally under `custom_components/overdrive/brand/` (served natively by Home Assistant `2026.3.0+`) |
| **Network** | Reachable from Home Assistant over LAN, Wi-Fi hotspot, VPN (Tailscale / WireGuard), or HTTPS reverse proxy |

---

## Installation

### Home Assistant Marketplace (Recommended)

<a href="https://my.home-assistant.io/redirect/marketplace_repository/?owner=vitals5&repository=ha_overdrive&category=integration" target="_blank" rel="noreferrer noopener"><img src="https://my.home-assistant.io/badges/marketplace_repository.svg" alt="Open your Home Assistant instance and open a repository in the Marketplace." /></a>

1. Open **Settings → Marketplace** in Home Assistant (`2026.11+`). *(Accept the initial community content notice if opening Marketplace for the first time.)*
2. Click **Add from link** in the top-right corner.
3. Enter `https://github.com/vitals5/ha_overdrive` (or `vitals5/ha_overdrive`) and select **Add** *(connect your GitHub account if prompted; choose **Integration** if asked to confirm the type)*.
4. Open **BYD OverDrive** from your Marketplace list and click **Install**.
5. **Restart Home Assistant** to load the integration.

> **Using Home Assistant `< 2026.11` with legacy HACS?** Add `https://github.com/vitals5/ha_overdrive` in **HACS → ⋮ → Custom repositories** (category **Integration**), download **BYD OverDrive**, and restart Home Assistant.

### Manual Installation

1. Download the latest release archive from [GitHub Releases](https://github.com/vitals5/ha_overdrive/releases).
2. Copy the `custom_components/overdrive` directory into `<your-ha-config>/custom_components/overdrive`.
3. **Restart Home Assistant**.

---

## Configuration

<a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=overdrive" target="_blank" rel="noreferrer noopener"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Open your Home Assistant instance and start setting up a new integration." /></a>

### Finding Your OverDrive Access Code

1. Open the **OverDrive** app on your BYD head unit (or open `http://<car-ip>:8080` in a browser on the car).
2. Navigate to **Dashboard → Access Code**.
3. Copy the **Access Code**. Both the short code and the full `deviceId-code` token format are accepted — the integration resolves the vehicle's `deviceId` automatically from `/auth/status`.

### Setup Parameters

Go to **Settings → Devices & Services → Add Integration**, search for **BYD OverDrive**, and provide:

| Field | Default | Description |
| --- | --- | --- |
| **Host or IP address** | — | Local IP address, hostname, or VPN/tunnel hostname of your BYD head unit |
| **Port** | `8080` | OverDrive HTTP/WebSocket port (`443` if behind a standard HTTPS proxy) |
| **Access Code** | — | OverDrive Access Code (bare code or `deviceId-code`) |
| **Use HTTPS** | `false` | Enable only when connecting via TLS/HTTPS |

If your Access Code is rotated in OverDrive, Home Assistant automatically triggers the **reauthentication flow** so you can enter the new code without recreating entities.

### Options

Select **Configure** on the **BYD OverDrive** integration card to tune polling and stream behavior:

| Option | Range | Default | Description |
| --- | --- | --- | --- |
| **Status polling interval** | `10–300 s` | `30 s` | Interval for polling `/status`, `/api/vehicle/state`, surveillance, and charge settings |
| **Stream idle timeout** | `2–60 s` | `5 s` | Grace period before closing `/ws` after the last camera viewer disconnects |
| **Notification polling interval** | `5–300 s` | `10 s` | Interval for incremental polling of `/api/notifications/log` |
| **Offline grace period** | `0–1800 s` | `300 s` | How long cached telemetry stays available during brief parked Wi-Fi or head-unit drops (`0` disables grace caching) |

### Remote Access Outside Your Home LAN

OverDrive listens locally on your vehicle's network interface. To access your car away from home without exposing port `8080` to the public internet:

- **Mesh VPN (Recommended):** Run Tailscale, ZeroTier, or WireGuard on both your BYD head unit (connected via cellular/eSIM) and Home Assistant, then configure the integration with the car's VPN IP (`use_ssl: false`).
- **HTTPS Tunnel / Reverse Proxy:** Expose OverDrive through an authenticated reverse proxy or Cloudflare/Zrok tunnel with TLS enabled (`use_ssl: true`, `port: 443`).

---

## Entities & Platforms Reference

All entities are grouped under a single device: **`BYD OverDrive (<device_id>)`**.

### Cameras (`camera`)

| Entity | Description | Notes |
| --- | --- | --- |
| `Live View` | Streams whichever camera view is currently active on OverDrive | Ideal paired with `Camera View` selector |
| `Mosaic (360°)` | 2×2 surround-view AVM composite stream | Recommended for multi-camera overview |
| `Front` / `Right` / `Rear` / `Left` | Individual surround-view camera streams | Switching switches OverDrive's active view |
| `OEM Dashcam` | Factory forward DVR camera | Requires OEM DVR support in OverDrive |
| `All Cameras + DVR` | Combined AVM + OEM DVR stream | Auto-enabled when `concurrentAvmSupported` is reported |

> **Single-Encoder Tip:** OverDrive operates **one** shared H.264 encoder on `/ws`. Avoid placing multiple individual angle streams live on the same dashboard view simultaneously, as each stream switches the shared encoder to its angle. Prefer **Mosaic (360°)** or **Live View** + the **Camera View** `select` entity.

### Sensors (`sensor`)

| Category | Entity | Unit / Values | Notes & Attributes |
| --- | --- | --- | --- |
| **Battery & Range** | `Battery` | `%` | HV battery SOC (`BATTERY`) |
| | `Battery Health (SOH)` | `%` | Diagnostic; attrs: `estimated_capacity_kwh`, `nominal_capacity_kwh` |
| | `12V Battery Voltage` | `V` | Diagnostic; attrs: `is_stale`, `soc` |
| | `12V Battery Level` | `low` / `normal` / `high` / `unknown` | Diagnostic enum |
| | `Electric Range` | `km` | Remaining electric driving range |
| | `Fuel Range` | `km` | Auto-enabled on PHEVs |
| | `Total Range` | `km` | Combined EV + fuel range |
| | `Fuel Level` | `%` | Auto-enabled on PHEVs |
| **Charging & Thermal** | `Charging Status` | string | Raw state label from OverDrive |
| | `Charging Power` | `kW` | Instantaneous charge/discharge power |
| | `Charging Session Energy` | `kWh` | Current session energy (`TOTAL_INCREASING`) |
| | `Charging Time Remaining` | `min` | Estimated minutes until full |
| | `Battery Preheat Status` | `off` / `on` / `completed` / `unknown` | HV battery thermal preconditioning state |
| **Driving & Cabin** | `Odometer Total` | `km` | Vehicle total odometer |
| | `Odometer EV` | `km` | Electric-only distance driven |
| | `Odometer HEV` | `km` | Auto-enabled on PHEVs |
| | `Gear` | `p` / `r` / `n` / `d` / `m` / `s` | Current transmission selector |
| | `GPS Speed` | `m/s` (displays `km/h`) | Gated to `None` when GPS fix is marked stale |
| | `Cabin Temperature` | `°C` | Interior cabin temperature |
| **TPMS (4 Wheels)** | `Tyre Pressure Front Left / Front Right / Rear Left / Rear Right` | `kPa` (displays `bar`) | Attrs: `psi`, `pressure_state`, `air_leak_state`, `signal_state` |
| | `Tyre Temperature Front Left / Front Right / Rear Left / Rear Right` | `°C` | Per-wheel tyre temperature |
| **Surveillance & Diagnostics** | `Sentry Events Today` | count | Daily surveillance trigger counter (Diagnostic) |
| | `Safe Zone` | string | Active Safe Zone geofence name (Diagnostic) |
| | `Network Type` | `wifi` / `cellular` / `ethernet` / `none` | Diagnostic enum |
| | `Wi-Fi SSID` | string | Connected Wi-Fi SSID (Diagnostic) |
| | `Network Signal` | `%` | Diagnostic; attr: `rssi_dbm` |
| **V2L Power Export** | `V2L Status` | `off` / `starting` / `running` / `stopping` / `unknown` | Auto-enabled when V2L is supported |
| | `V2L Time Remaining` | `min` | Remaining car V2L discharge timer (auto-enabled when supported) |

### Binary Sensors (`binary_sensor`)

| Entity | Device Class | Description |
| --- | --- | --- |
| `Connection` | `connectivity` | Live OverDrive reachability (Diagnostic; always available, updates immediately when grace period holds cached state) |
| `Ignition (ACC)` | `power` | Vehicle ACC / ignition state |
| `Charging` | `battery_charging` | Active HV battery charging |
| `Plugged In` | `plug` | Charge cable connected |
| `Battery Full` | — | Charging reached full target |
| `Charging Fault` | `problem` | Charging error or fault detected |
| `Sentry Active` | `running` | Surveillance daemon actively armed |
| `Recording Active` | `running` | Dashcam video pipeline actively recording |
| `In Safe Zone` | `presence` | Vehicle parked inside a configured Safe Zone (Diagnostic) |
| `Trip Active` | `moving` | OverDrive trip tracking active |
| `Any Door Open` | `door` | Aggregate indicator across doors, hood, and trunk |
| `Door Front Left` / `Door Front Right` / `Door Rear Left` / `Door Rear Right` | `door` | Individual door open states |
| `Hood` | `opening` | Front hood open state |
| `Trunk` | `opening` | Rear trunk open state |
| `Fuel Cap` | `opening` | Fuel filler door open state (auto-enabled on PHEVs) |
| `Tyre Pressure Alert` | `problem` | True if any wheel reports over/underpressure, leak, or TPMS signal error |
| `Remote Start` | `running` | True while vehicle was started via remote preconditioning (`status.remoteStart`) |
| `V2L Adapter Connected` | `plug` | True when V2L discharge adapter is plugged in (auto-enabled when V2L is supported) |

### Device Tracker (`device_tracker`)

| Entity | Description | Attributes |
| --- | --- | --- |
| `Location` | GPS coordinates & accuracy from OverDrive | `altitude`, `heading`, `speed_ms`, `is_moving`, `is_stale`, `is_cached`, `loaded_from_cache`, `last_update`, `safe_zone_name` |

### Locks (`lock`)

| Entity | Actions | Attributes |
| --- | --- | --- |
| `Doors` | `lock`, `unlock` (unlock may require OverDrive StepUpGate approval) | `scope`, `source`, `lf`, `rf`, `lr`, `rr`, `trunk`, `hood` |

### Climate (`climate`)

| Entity | HVAC Modes | Controls & Attributes |
| --- | --- | --- |
| `Cabin Climate` | `off`, `heat_cool`, `auto` | Driver target temperature (`15–33 °C`, step `1 °C`), fan speeds `1–7`, cabin temp readout; attrs: `setpoint_passenger`, `wind_mode_name`, `remote_climate_active`, `sync`, `auto`, `recirculation`, `defrost_front`, `defrost_rear` |

### Covers (`cover`)

| Entity | Device Class | Features |
| --- | --- | --- |
| `Trunk` | `door` | Open / Close / Stop |
| `Window Front Left` / `Window Front Right` / `Window Rear Left` / `Window Rear Right` | `window` | Open / Close / Stop / Set Position (`0–100%`) |
| `Sunroof` | `window` | Open / Close / Stop / Set Position (`0–100%`) |
| `Sunshade` | `shade` | Open / Close / Stop / Set Position (`0–100%`) |

### Switches (`switch`)

| Entity | Category | Description |
| --- | --- | --- |
| `Sentry Mode` | — | Enable / disable OverDrive surveillance mode |
| `Steering Wheel Heating` | — | Toggle heated steering wheel |
| `Front Defrost` | — | Toggle front windshield defrost |
| `Rear Defrost` | — | Toggle rear window defrost |
| `Cabin Recirculation` | — | Toggle cabin air recirculation vs. fresh air |
| `Dual-Zone Sync` | — | Toggle driver/passenger climate temperature sync |
| `Battery Preheat` | — | Toggle HV battery preheating |
| `Charge Limit Active` | `config` | Toggle target charge percentage cap (auto-enabled if supported) |
| `Reading Light` | — | Toggle interior reading light |
| `V2L Power Export` | — | Start / stop V2L external power discharge (auto-enabled when supported; StepUpGate & parked-only) |

### Numbers (`number`)

| Entity | Range / Step | Category | Description |
| --- | --- | --- | --- |
| `Charge Limit` | `50–100%` (step `1`) | `config` | Target SOC charge cap |
| `Passenger Target Temperature` | `15–33 °C` (step `1`) | — | Independent passenger climate setpoint |
| `Driver Seat Heating` | `0–2` (step `1`) | — | Driver seat heater level (`0` off .. `2` high, disabled if unsupported) |
| `Passenger Seat Heating` | `0–2` (step `1`) | — | Passenger seat heater level (disabled if unsupported) |
| `Driver Seat Ventilation` | `0–2` or `0–3` (step `1`) | — | Driver seat cooling level (max `3` on trims reporting `coolTopLevel = 3`, auto-enabled when supported) |
| `Passenger Seat Ventilation` | `0–2` or `0–3` (step `1`) | — | Passenger seat cooling level (max `3` on trims reporting `coolTopLevel = 3`, auto-enabled when supported) |

### Selects (`select`)

| Entity | Options | Category | Description |
| --- | --- | --- | --- |
| `Camera View` | `mosaic`, `front`, `right`, `rear`, `left`, `oem_dashcam`, `all_with_dvr` | — | Switch active camera view mode |
| `Stream Quality` | `ultra_low`, `low`, `medium`, `high`, `ultra_high`, `smooth`, `max` | — | Switch H.264 stream bitrate/resolution preset |
| `Recording Mode` | `none`, `continuous`, `drive_mode`, `proximity_guard` | `config` | Configure OverDrive dashcam recording mode |
| `AC Charge Current Limit` | `6a`, `8a`, `10a`, `16a`, `max` | `config` | Configure AC charging current limit (when supported) |

### Buttons (`button`)

| Entity | Default | Description |
| --- | --- | --- |
| `Find Car` | Enabled | Trigger horn & lights finder signal |
| `Flash Lights` | Enabled | Flash vehicle headlights |
| `Vent Windows` | Enabled | Crack all windows slightly for ventilation |
| `Close All Windows` | Enabled | Close all four windows |
| `Start Charging` | Enabled | Start HV battery charging immediately |
| `Power On` | Disabled by default | Remote vehicle ignition power-on (StepUpGate gated) |
| `Power Off` | Disabled by default | Remote vehicle power-off (StepUpGate gated) |
| `Seat Memory 1` / `Seat Memory 2` | Enabled (if supported) | Recall driver seat memory slot `1` or `2` |
| `Save Seat Memory 1` / `Save Seat Memory 2` | Disabled by default | Save current driver seat position into memory slot `1` or `2` |

### Notifications & Events (`event` & Event Bus)

Every new entry logged in OverDrive (`/api/notifications/log`) updates the **`Notification` (`event.<device>_notification`)** entity and fires an **`overdrive_notification`** event on the Home Assistant event bus.

<details>
<summary><strong>Event Bus Payload Schema &amp; All 28 Supported Event Types</strong></summary>

#### Event Data Fields (`overdrive_notification`)

- `device_id`: OverDrive device identifier
- `config_entry_id`: Home Assistant config entry ID
- `ha_device_id`: Home Assistant device registry ID
- `notification_id`: Monotonic notification ID from OverDrive
- `timestamp_ms` / `timestamp`: Event timestamp (ms and ISO-8601 UTC)
- `category`: Raw OverDrive category string (e.g. `surveillance.motion.alert`)
- `event_type`: Normalized Home Assistant `EventEntity` type (snake_case)
- `group`: Notification group (e.g. `surveillance`, `vehicle`, `charging`, `security`, `parking`)
- `severity`: `info`, `warn`, `critical`, etc.
- `title`: Notification title
- `body`: Notification body text
- `tag`: Optional OverDrive tag
- `url`: Optional OverDrive web UI path
- `data`: Raw JSON payload object attached by OverDrive

#### Supported `event_type` Values

- **Surveillance:** `surveillance_motion`, `surveillance_motion_notice`, `surveillance_motion_alert`, `surveillance_motion_critical`, `surveillance_proximity`, `surveillance_impact`
- **Vehicle Health:** `vehicle_health_tyre_pressure`, `vehicle_health_tyre_leak`, `vehicle_health_battery`, `vehicle_health_soh_frame_mismatch`
- **Security:** `vehicle_security_remote_access`, `vehicle_security_login_success`, `vehicle_security_login_failed`, `vehicle_security_door_opened`, `vehicle_security_door_closed`
- **Charging:** `vehicle_charging_started`, `vehicle_charging_stopped`, `vehicle_charging_full`, `vehicle_charging_fault`
- **System & Trips:** `automation_action`, `genai_insight`, `parking_session_started`, `parking_session_ended`, `driving_alerts`, `driving_alerts_critical`, `network_hotspot_limit`, `storage_write_error`, `other`

</details>

---

## Automations & Dashboards

### Mobile Alert on Critical Sentry Event

```yaml
automation:
  - alias: "BYD Sentry Critical Alert"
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

### Notify When Vehicle Battery Finishes Charging

```yaml
automation:
  - alias: "BYD Charging Complete"
    trigger:
      - platform: event
        event_type: overdrive_notification
        event_data:
          event_type: vehicle_charging_full
    action:
      - service: notify.mobile_app_phone
        data:
          title: "BYD Charging Complete"
          message: "Battery is at {{ states('sensor.byd_overdrive_battery') }}%."
```

### Dashboard Live View + Angle Selector Card

```yaml
type: vertical-stack
cards:
  - type: picture-entity
    entity: camera.byd_overdrive_live_view
    camera_view: live
    show_state: false
  - type: entities
    entities:
      - entity: select.byd_overdrive_camera_view
      - entity: select.byd_overdrive_stream_quality
```

---

## Security, Biometric Lock (`StepUpGate`) & Privacy

- **OverDrive Step-Up Confirmation (`HTTP 428`):** If OverDrive's biometric Face ID / fingerprint gate (**StepUpGate**) is enabled on the head unit, remote commands for **Unlock**, **Open Trunk**, **Power On/Off**, **Remote Climate Start**, and **V2L Start/Stop** return `HTTP 428`. The integration catches this cleanly and displays the exact OverDrive prompt/error in the Home Assistant UI.
- **Driving Safety Interlocks (`BLOCKED_DRIVING`):** Commands blocked by OverDrive while driving fail gracefully with the OverDrive error reason surfaced as a Home Assistant error toast.
- **Diagnostics Redaction:** Downloading integration diagnostics automatically redacts `access_code`, `jwt`, `token`, `deviceSecret`, GPS coordinates (`lat`, `lng`, `latitude`, `longitude`), IP addresses (`ip`), and Wi-Fi SSIDs (`ssid`).

---

## Troubleshooting & Debug Logging

| Symptom | Cause & Fix |
| --- | --- |
| **Unavailable while parked** | Head unit deep-slept or briefly dropped/cycled Wi-Fi; increase **Offline grace period** (default `300 s`) or **Status polling interval** in integration Options, verify OverDrive keep-alive, and monitor `binary_sensor.<device>_connection`. |
| **Rate limited during login (`429`)** | Too many wrong Access Code attempts; wait 30 seconds and verify the code in OverDrive → Dashboard. |
| **Action fails with `HTTP 428`** | OverDrive's biometric StepUpGate blocked the remote sensitive action; disable or adjust the gate inside OverDrive if unattended remote control is desired. |
| **Multiple streams stutter or switch angles** | OverDrive has a single shared H.264 encoder; show `Mosaic (360°)` or a single `Live View` entity on dashboards. |

To capture detailed debug logs in `configuration.yaml`:

```yaml
logger:
  default: warning
  logs:
    custom_components.overdrive: debug
```

When reporting an issue on [GitHub Issues](https://github.com/vitals5/ha_overdrive/issues), please include Home Assistant version, OverDrive app version, and redacted diagnostics (**Settings → Devices & Services → BYD OverDrive → ⋮ → Download diagnostics**).

---

## Development & Testing

```bash
python -m pip install pytest pytest-asyncio aiohttp av pillow ruff
ruff check custom_components tests
python -m compileall -q custom_components
pytest -v
```

CI runs `pytest`, `ruff`, `compileall`, Home Assistant `hassfest`, and Marketplace/HACS validation (`hacs/action`) automatically on every push and pull request.

---

## License

Licensed under the [MIT License](LICENSE). Built for the [OverDrive](https://github.com/yash-srivastava/Overdrive-release) BYD community.
