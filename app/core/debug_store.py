from collections import deque
from threading import Lock
from typing import Any


class DebugEventStore:
    def __init__(self, max_records: int) -> None:
        self.max_records = max_records
        self._lock = Lock()
        self._events: deque[dict[str, Any]] = deque(maxlen=max_records)

    def add_event(self, event_type: str, **payload: Any) -> None:
        self._add_event(event_type=event_type, payload=payload)

    def recent(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._events)

    def _add_event(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {
            "event_type": event_type,
            "payload": payload,
        }
        with self._lock:
            self._events.appendleft(event)
