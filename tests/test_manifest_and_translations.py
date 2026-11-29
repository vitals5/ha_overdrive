"""Validation tests for HACS/HA manifests, translations, and module isolation."""

from __future__ import annotations

import ast
import json
import py_compile
from pathlib import Path

from custom_components.overdrive.const import (
    AC_CHARGE_CURRENT_LIMIT_OPTIONS,
    BATTERY_12V_LEVEL_OPTIONS,
    BATTERY_HEAT_STATUS_OPTIONS,
    GEAR_OPTIONS,
    NETWORK_TYPE_OPTIONS,
    NOTIFICATION_EVENT_TYPES,
    RECORDING_MODES,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
INTEGRATION_DIR = ROOT_DIR / "custom_components" / "overdrive"


def _collect_key_paths(obj: dict[str, object], prefix: str = "") -> set[str]:
    """Collect all nested key paths from a JSON translation object."""
    keys: set[str] = set()
    for key, val in obj.items():
        path = f"{prefix}.{key}" if prefix else key
        keys.add(path)
        if isinstance(val, dict):
            keys.update(_collect_key_paths(val, path))
    return keys


def _extract_literal_translation_keys(py_path: Path) -> set[str]:
    """Extract literal `_attr_translation_key` and `translation_key=` values via AST."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Name)
                    and target.id == "_attr_translation_key"
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    found.add(node.value.value)
        elif isinstance(node, ast.keyword) and node.arg == "translation_key":
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                found.add(node.value.value)
    return found


def test_hacs_and_manifest_json_valid() -> None:
    """Verify hacs.json and manifest.json satisfy Home Assistant / HACS rules."""
    hacs = json.loads((ROOT_DIR / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == "BYD OverDrive"
    assert hacs["render_readme"] is True

    manifest = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
    keys = list(manifest.keys())
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])
    assert manifest["domain"] == "overdrive"
    assert manifest["config_flow"] is True
    assert manifest["requirements"] == []


def test_strings_and_translations_have_identical_keys() -> None:
    """Verify strings.json, en.json, and de.json share an identical key tree."""
    strings = json.loads((INTEGRATION_DIR / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((INTEGRATION_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
    de = json.loads((INTEGRATION_DIR / "translations" / "de.json").read_text(encoding="utf-8"))

    string_keys = _collect_key_paths(strings)
    en_keys = _collect_key_paths(en)
    de_keys = _collect_key_paths(de)

    assert string_keys == en_keys
    assert string_keys == de_keys

    expected_enum_states = (
        ("event", "notification", "event_type", set(NOTIFICATION_EVENT_TYPES)),
        ("select", "recording_mode", None, set(RECORDING_MODES)),
        ("select", "ac_charge_current_limit", None, set(AC_CHARGE_CURRENT_LIMIT_OPTIONS)),
        ("sensor", "battery_12v_level", None, set(BATTERY_12V_LEVEL_OPTIONS)),
        ("sensor", "battery_heat_status", None, set(BATTERY_HEAT_STATUS_OPTIONS)),
        ("sensor", "gear", None, set(GEAR_OPTIONS)),
        ("sensor", "network_type", None, set(NETWORK_TYPE_OPTIONS)),
    )

    for lang_name, payload in (("strings", strings), ("en", en), ("de", de)):
        for platform, entity_key, attr_name, expected in expected_enum_states:
            entity_block = payload["entity"][platform][entity_key]
            states = (
                entity_block["state_attributes"][attr_name]["state"]
                if attr_name
                else entity_block["state"]
            )
            assert set(states.keys()) == expected, (lang_name, platform, entity_key)


def test_platform_translation_keys_exist_in_strings() -> None:
    """Ensure every translation key declared in platform modules exists in strings.json."""
    strings = json.loads((INTEGRATION_DIR / "strings.json").read_text(encoding="utf-8"))
    entity_translations = strings["entity"]

    platforms = (
        "binary_sensor",
        "button",
        "climate",
        "cover",
        "device_tracker",
        "event",
        "lock",
        "number",
        "select",
        "sensor",
        "switch",
    )
    for platform in platforms:
        literal_keys = _extract_literal_translation_keys(INTEGRATION_DIR / f"{platform}.py")
        if platform == "sensor":
            for corner in ("fl", "fr", "rl", "rr"):
                literal_keys.add(f"tyre_pressure_{corner}")
                literal_keys.add(f"tyre_temperature_{corner}")
        assert literal_keys, platform
        defined = set(entity_translations[platform].keys())
        missing = literal_keys - defined
        assert not missing, (platform, missing)


def test_core_modules_have_no_homeassistant_imports() -> None:
    """Ensure pure protocol modules do not depend on Home Assistant."""
    for module_name in (
        "const.py",
        "api.py",
        "mpegts.py",
        "notifications.py",
        "stream_bridge.py",
        "telemetry.py",
    ):
        tree = ast.parse((INTEGRATION_DIR / module_name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("homeassistant"), module_name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("homeassistant"), module_name


def test_all_integration_python_files_compile() -> None:
    """Verify every Python file in the integration compiles without syntax errors."""
    py_files = sorted(INTEGRATION_DIR.glob("*.py"))
    assert len(py_files) >= 18
    for py_file in py_files:
        py_compile.compile(str(py_file), doraise=True)
