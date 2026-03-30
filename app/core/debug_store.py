import json
from pathlib import Path
from threading import Lock
from typing import Any

from app.models.messages import OutputTextMessage


class DebugEventStore:
    def __init__(self, max_records: int, storage_path: str) -> None:
        self.max_records = max_records
        self.storage_path = Path(storage_path)
        self._lock = Lock()
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.storage_path.exists():
            self.storage_path.write_text("[]", encoding="utf-8")

    def add_output_publish(self, payload: OutputTextMessage, queue_name: str) -> None:
        event = {
            "queue_name": queue_name,
            "payload": payload.model_dump(mode="json"),
        }
        with self._lock:
            events = self._read_events()
            events.insert(0, event)
            trimmed_events = events[: self.max_records]
            self.storage_path.write_text(
                json.dumps(trimmed_events, ensure_ascii=False),
                encoding="utf-8",
            )

    def recent(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read_events()

    def _read_events(self) -> list[dict[str, Any]]:
        try:
            content = self.storage_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return []

        if not content:
            return []

        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return []

        if not isinstance(data, list):
            return []

        return [item for item in data if isinstance(item, dict)]
