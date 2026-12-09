"""Tests for OverDrive notification parsing, categorization, and tracking."""

from __future__ import annotations

from custom_components.overdrive.const import (
    NOTIFICATION_CATEGORY_TO_EVENT_TYPE,
    NOTIFICATION_EVENT_TYPE_OTHER,
    category_to_event_type,
)
from custom_components.overdrive.notifications import (
    NotificationTracker,
    OverdriveNotification,
)


def _make_row(
    row_id: int,
    ts: int,
    category: str = "surveillance.motion.alert",
    severity: str = "warn",
    title: str = "Alert",
    body: str = "Details",
) -> dict[str, object]:
    """Build a raw /api/notifications/log JSON row."""
    return {
        "id": row_id,
        "ts": ts,
        "category": category,
        "severity": severity,
        "title": title,
        "body": body,
        "tag": f"tag-{row_id}",
        "url": "/events.html",
        "data": {"row_id": row_id},
    }


def test_category_to_event_type_mapping() -> None:
    """Map all 27 known categories to snake_case event types and unknown to other."""
    assert len(NOTIFICATION_CATEGORY_TO_EVENT_TYPE) == 27
    assert category_to_event_type("driving_alerts") == "driving_alerts"
    assert category_to_event_type("driving_alerts_critical") == "driving_alerts_critical"
    for category, expected in NOTIFICATION_CATEGORY_TO_EVENT_TYPE.items():
        assert category_to_event_type(category) == expected
        assert "." not in expected

    assert category_to_event_type("custom.unknown.category") == NOTIFICATION_EVENT_TYPE_OTHER


def test_notification_parsing_and_payload_formats() -> None:
    """Parse API row and verify event-bus and EventEntity payload formats."""
    row = _make_row(7, 1_732_886_000_500, "vehicle.charging.full", "WARN", "Full", "100%")
    notif = OverdriveNotification.from_api_row(row)
    assert notif is not None
    assert notif.notification_id == 7
    assert notif.timestamp_ms == 1_732_886_000_500
    assert notif.timestamp_iso.endswith("+00:00")
    assert notif.group == "vehicle"
    assert notif.event_type == "vehicle_charging_full"
    assert notif.severity == "warn"
    assert notif.data == {"row_id": 7}

    bus_data = notif.to_event_data(
        device_id="byd-123",
        entry_id="entry-1",
        ha_device_id="ha-dev-1",
    )
    assert bus_data["device_id"] == "byd-123"
    assert bus_data["entry_id"] == "entry-1"
    assert bus_data["ha_device_id"] == "ha-dev-1"
    assert bus_data["category"] == "vehicle.charging.full"
    assert bus_data["event_type"] == "vehicle_charging_full"
    assert bus_data["notification_id"] == 7

    attrs = notif.to_entity_attributes()
    assert "event_type" not in attrs
    assert attrs["category"] == "vehicle.charging.full"
    assert attrs["severity"] == "warn"
    assert attrs["title"] == "Full"
    assert attrs["body"] == "100%"


def test_notification_malformed_rows_ignored() -> None:
    """Ignore malformed or incomplete rows safely."""
    assert OverdriveNotification.from_api_row(None) is None
    assert OverdriveNotification.from_api_row({"id": True, "ts": 1000, "category": "a"}) is None
    assert OverdriveNotification.from_api_row({"id": 1, "ts": -5, "category": "a"}) is None
    assert OverdriveNotification.from_api_row({"id": 1, "ts": 1000, "category": ""}) is None
    assert OverdriveNotification.from_api_row({"id": "bad", "ts": 1000, "category": "a"}) is None


def test_tracker_seeds_baseline_without_flooding() -> None:
    """First poll establishes watermark and returns zero events."""
    tracker = NotificationTracker()
    assert tracker.next_from_ms() is None

    # API returns newest-first
    first_batch = [
        _make_row(12, 20_000),
        _make_row(11, 15_000),
    ]
    assert tracker.process_rows(first_batch) == []
    assert tracker.initialized is True
    assert tracker.next_from_ms() == 19_000

    # Empty initial DB also marks tracker initialized
    empty_tracker = NotificationTracker()
    assert empty_tracker.process_rows([]) == []
    assert empty_tracker.initialized is True
    assert empty_tracker.next_from_ms() == 0
    new = empty_tracker.process_rows([_make_row(1, 5_000)])
    assert [n.notification_id for n in new] == [1]


def test_tracker_chronological_ordering_and_overlap_deduplication() -> None:
    """Emit unseen events oldest-first and ignore overlapping already-seen rows."""
    tracker = NotificationTracker()
    tracker.process_rows([_make_row(10, 10_000)])
    assert tracker.next_from_ms() == 9_000

    # Simulate newest-first response including overlapping old row id=10 and out-of-order id=11
    second_batch = [
        _make_row(13, 12_500, "vehicle.charging.started", "info"),
        _make_row(12, 12_500, "vehicle.security.door.opened", "warn"),
        _make_row(11, 9_500, "surveillance.proximity", "warn"),
        _make_row(10, 10_000),  # already seen
    ]
    emitted = tracker.process_rows(second_batch)
    assert [n.notification_id for n in emitted] == [11, 12, 13]
    assert tracker.next_from_ms() == 11_500

    # Re-polling the overlap window yields nothing
    assert tracker.process_rows([_make_row(13, 12_500), _make_row(12, 12_500)]) == []


def test_tracker_handles_db_clear_id_reset() -> None:
    """Recover automatically when OverDrive notification log is cleared and IDs restart."""
    tracker = NotificationTracker()
    tracker.process_rows([_make_row(100, 50_000)])

    # User cleared log -> new notification arrives with id=1 and newer timestamp
    emitted = tracker.process_rows([_make_row(1, 55_000, "surveillance.impact", "critical")])
    assert len(emitted) == 1
    assert emitted[0].notification_id == 1
    assert emitted[0].event_type == "surveillance_impact"
