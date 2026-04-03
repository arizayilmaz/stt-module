import json
from pathlib import Path
from threading import Lock
from typing import Any

from app.models.messages import ErrorQueueMessage, InputAudioMessage, OutputTextMessage


class DebugEventStore:
    def __init__(self, max_records: int, storage_path: str) -> None:
        self.max_records = max_records
        self.storage_path = Path(storage_path)
        self._lock = Lock()
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.storage_path.exists():
            self.storage_path.write_text("[]", encoding="utf-8")

    def add_input_received(self, payload: InputAudioMessage, queue_name: str) -> None:
        self._add_event(
            event_type="input_received",
            payload={
                "queue_name": queue_name,
                "session_id": payload.session_id,
                "chunk_index": payload.chunk_index,
                "audio_format": payload.audio_format,
                "sample_rate": payload.sample_rate,
                "is_final_chunk": payload.is_final_chunk,
                "language": payload.language,
            },
        )

    def add_transcription_success(
        self,
        payload: OutputTextMessage,
        queue_name: str,
    ) -> None:
        self._add_event(
            event_type="transcription_success",
            payload={
                "queue_name": queue_name,
                "payload": payload.model_dump(mode="json"),
            },
        )

    def add_publish_success(self, payload: OutputTextMessage, queue_name: str) -> None:
        self._add_event(
            event_type="publish_success",
            payload={
                "queue_name": queue_name,
                "payload": payload.model_dump(mode="json"),
            },
        )

    def add_error_event(
        self,
        event_type: str,
        payload: ErrorQueueMessage | dict[str, Any],
    ) -> None:
        if isinstance(payload, ErrorQueueMessage):
            payload = payload.model_dump(mode="json")
        self._add_event(event_type=event_type, payload=payload)

    def recent(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._read_events()

    def _add_event(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {
            "event_type": event_type,
            "payload": payload,
        }
        with self._lock:
            events = self._read_events()
            events.insert(0, event)
            trimmed_events = events[: self.max_records]
            self.storage_path.write_text(
                json.dumps(trimmed_events, ensure_ascii=False),
                encoding="utf-8",
            )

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
