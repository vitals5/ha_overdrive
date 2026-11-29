"""Pure-Python OverDrive notification models and incremental log tracker."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .const import category_to_event_type

_MAX_DEDUPE_ENTRIES = 500
_POLL_OVERLAP_MS = 1000


@dataclass(frozen=True, slots=True)
class OverdriveNotification:
    """Normalized OverDrive notification entry from /api/notifications/log."""

    notification_id: int
    timestamp_ms: int
    timestamp_iso: str
    category: str
    group: str
    event_type: str
    severity: str
    title: str
    body: str
    tag: str | None
    url: str | None
    data: dict[str, Any]

    @classmethod
    def from_api_row(cls, row: Any) -> OverdriveNotification | None:
        """Parse one row from OverDrive's /api/notifications/log response."""
        if not isinstance(row, dict):
            return None

        raw_id = row.get("id")
        raw_ts = row.get("ts")
        raw_category = row.get("category")

        if isinstance(raw_id, bool) or raw_id is None:
            return None
        if isinstance(raw_ts, bool) or raw_ts is None:
            return None
        if not isinstance(raw_category, str) or not raw_category.strip():
            return None

        try:
            notification_id = int(raw_id)
            timestamp_ms = int(raw_ts)
        except (TypeError, ValueError):
            return None

        if timestamp_ms < 0:
            return None

        category = raw_category.strip()
        group = category.split(".", 1)[0]
        event_type = category_to_event_type(category)
        timestamp_iso = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=UTC).isoformat()

        raw_severity = row.get("severity")
        severity = (
            str(raw_severity).strip().lower()
            if isinstance(raw_severity, str) and raw_severity.strip()
            else "info"
        )
        title = str(row.get("title") or "")
        body = str(row.get("body") or "")
        raw_tag = row.get("tag")
        tag = raw_tag if isinstance(raw_tag, str) and raw_tag else None
        raw_url = row.get("url")
        url = raw_url if isinstance(raw_url, str) and raw_url else None
        raw_data = row.get("data")
        data = dict(raw_data) if isinstance(raw_data, dict) else {}

        return cls(
            notification_id=notification_id,
            timestamp_ms=timestamp_ms,
            timestamp_iso=timestamp_iso,
            category=category,
            group=group,
            event_type=event_type,
            severity=severity,
            title=title,
            body=body,
            tag=tag,
            url=url,
            data=data,
        )

    def to_event_data(
        self,
        *,
        device_id: str,
        entry_id: str,
        ha_device_id: str | None = None,
    ) -> dict[str, Any]:
        """Build payload dictionary for Home Assistant's event bus."""
        payload: dict[str, Any] = {
            "device_id": device_id,
            "entry_id": entry_id,
            "notification_id": self.notification_id,
            "timestamp": self.timestamp_iso,
            "timestamp_ms": self.timestamp_ms,
            "category": self.category,
            "group": self.group,
            "event_type": self.event_type,
            "severity": self.severity,
            "title": self.title,
            "body": self.body,
            "tag": self.tag,
            "url": self.url,
            "data": dict(self.data),
        }
        if ha_device_id is not None:
            payload["ha_device_id"] = ha_device_id
        return payload

    def to_entity_attributes(self) -> dict[str, Any]:
        """Build attribute dictionary for Home Assistant's EventEntity."""
        return {
            "notification_id": self.notification_id,
            "timestamp": self.timestamp_iso,
            "timestamp_ms": self.timestamp_ms,
            "category": self.category,
            "group": self.group,
            "severity": self.severity,
            "title": self.title,
            "body": self.body,
            "tag": self.tag,
            "url": self.url,
            "data": dict(self.data),
        }


class NotificationTracker:
    """Tracks notification watermarks and deduplicates overlapping log polls."""

    def __init__(self, max_dedupe: int = _MAX_DEDUPE_ENTRIES) -> None:
        """Initialize tracker state."""
        self._initialized = False
        self._last_seen_id = 0
        self._last_seen_ts = 0
        self._max_dedupe = max(16, max_dedupe)
        self._seen_queue: deque[tuple[int, int]] = deque()
        self._seen_set: set[tuple[int, int]] = set()

    @property
    def initialized(self) -> bool:
        """Return True once the initial baseline poll has completed."""
        return self._initialized

    def next_from_ms(self) -> int | None:
        """Return the `from` query timestamp (ms) for the next incremental poll."""
        if not self._initialized:
            return None
        if self._last_seen_ts > 0:
            return max(0, self._last_seen_ts - _POLL_OVERLAP_MS)
        return 0

    def _record_seen(self, key: tuple[int, int]) -> None:
        """Store `(id, ts)` in the bounded deduplication cache."""
        if key in self._seen_set:
            return
        if len(self._seen_queue) >= self._max_dedupe:
            oldest = self._seen_queue.popleft()
            self._seen_set.discard(oldest)
        self._seen_queue.append(key)
        self._seen_set.add(key)

    def process_rows(self, raw_rows: list[Any]) -> list[OverdriveNotification]:
        """Return newly seen notifications in chronological order."""
        parsed: list[OverdriveNotification] = []
        for row in raw_rows:
            item = OverdriveNotification.from_api_row(row)
            if item is not None:
                parsed.append(item)

        parsed.sort(key=lambda item: (item.timestamp_ms, item.notification_id))

        if not self._initialized:
            self._initialized = True
            for item in parsed:
                self._record_seen((item.notification_id, item.timestamp_ms))
                if item.notification_id > self._last_seen_id:
                    self._last_seen_id = item.notification_id
                if item.timestamp_ms > self._last_seen_ts:
                    self._last_seen_ts = item.timestamp_ms
            return []

        if not parsed:
            return []

        max_row_id = max(item.notification_id for item in parsed)
        max_row_ts = max(item.timestamp_ms for item in parsed)
        if max_row_id < self._last_seen_id and max_row_ts > self._last_seen_ts:
            # NotificationStore was cleared or recreated; reset ID watermark.
            self._seen_queue.clear()
            self._seen_set.clear()
            self._last_seen_id = 0

        new_events: list[OverdriveNotification] = []
        for item in parsed:
            key = (item.notification_id, item.timestamp_ms)
            if key in self._seen_set:
                continue
            if item.notification_id > self._last_seen_id or item.timestamp_ms > self._last_seen_ts:
                new_events.append(item)

        for item in new_events:
            self._record_seen((item.notification_id, item.timestamp_ms))
            if item.notification_id > self._last_seen_id:
                self._last_seen_id = item.notification_id
            if item.timestamp_ms > self._last_seen_ts:
                self._last_seen_ts = item.timestamp_ms

        return new_events
