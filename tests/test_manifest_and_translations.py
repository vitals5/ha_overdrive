"""Validation tests for HACS/HA manifests, translations, and module isolation."""

from __future__ import annotations

import ast
import json
import py_compile
from pathlib import Path

from custom_components.overdrive.const import NOTIFICATION_EVENT_TYPES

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

    for lang_name, payload in (("strings", strings), ("en", en), ("de", de)):
        states = (
            payload["entity"]["event"]["notification"]["state_attributes"]["event_type"]["state"]
        )
        assert set(states.keys()) == set(NOTIFICATION_EVENT_TYPES), lang_name


def test_core_modules_have_no_homeassistant_imports() -> None:
    """Ensure pure protocol modules do not depend on Home Assistant."""
    for module_name in (
        "const.py",
        "api.py",
        "mpegts.py",
        "notifications.py",
        "stream_bridge.py",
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
    assert len(py_files) >= 10
    for py_file in py_files:
        py_compile.compile(str(py_file), doraise=True)
