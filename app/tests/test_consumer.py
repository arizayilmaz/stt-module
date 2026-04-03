import json

import pytest

from app.core.debug_store import DebugEventStore
from app.models.messages import ErrorQueueMessage, OutputTextMessage
from app.rabbit.consumer import RabbitConsumer
from app.stt.errors import EmptyAudioError, NonRetryableProcessingError, TransientProcessingError


class StubConnectionManager:
    async def create_channel(self, prefetch_count: int | None = None):
        raise AssertionError("create_channel should not be called in this test")


class StubPublisher:
    def __init__(self) -> None:
        self.published_messages = []

    async def publish(self, output_message: OutputTextMessage) -> OutputTextMessage:
        self.published_messages.append(output_message)
        return output_message

    async def publish_json(self, payload: ErrorQueueMessage) -> None:
        self.published_messages.append(payload)

    async def publish_bytes(
        self,
        body: bytes,
        queue_name: str | None = None,
        headers: dict | None = None,
        content_type: str = "application/json",
    ) -> None:
        self.published_messages.append(
            {
                "body": body,
                "queue_name": queue_name,
                "headers": headers or {},
                "content_type": content_type,
            }
        )


class NonRetryableService:
    async def process(self, message):
        raise NonRetryableProcessingError("unsupported audio")


class EmptyAudioService:
    async def process(self, message):
        raise EmptyAudioError("Audio payload is empty or 0 bytes.")


class TransientService:
    async def process(self, message):
        raise TransientProcessingError("temporary whisper server timeout")


class StubIncomingMessage:
    def __init__(self, payload: dict) -> None:
        self.body = json.dumps(payload).encode("utf-8")
        self.ack_calls = 0
        self.reject_calls: list[bool] = []
        self.headers: dict = {}
        self.content_type = "application/json"

    async def ack(self) -> None:
        self.ack_calls += 1

    async def reject(self, requeue: bool) -> None:
        self.reject_calls.append(requeue)


@pytest.mark.asyncio
async def test_consumer_rejects_non_retryable_processing_error_without_requeue(tmp_path) -> None:
    error_publisher = StubPublisher()
    consumer = RabbitConsumer(
        connection_manager=StubConnectionManager(),
        service=NonRetryableService(),
        publisher=StubPublisher(),
        error_publisher=error_publisher,
        debug_store=DebugEventStore(
            max_records=5,
            storage_path=str(tmp_path / "debug_recent.json"),
        ),
        input_queue_name="stt.input",
        output_queue_name="stt.output",
        error_queue_name="stt.error",
        prefetch_count=1,
        max_transient_retries=2,
    )
    message = StubIncomingMessage(
        {
            "session_id": "session-1",
            "chunk_index": 0,
            "is_final_chunk": True,
            "audio_b64": "aGVsbG8=",
            "audio_format": "mp3",
            "sample_rate": 16000,
            "language": "tr",
        }
    )

    await consumer._handle_message(message)

    assert message.ack_calls == 0
    assert message.reject_calls == [False]
    assert len(error_publisher.published_messages) == 1
    assert error_publisher.published_messages[0].error_type == "non_retryable_processing_error"
    assert error_publisher.published_messages[0].event_type == "invalid_message"


@pytest.mark.asyncio
async def test_consumer_records_empty_audio_event(tmp_path) -> None:
    error_publisher = StubPublisher()
    debug_store = DebugEventStore(
        max_records=5,
        storage_path=str(tmp_path / "debug_recent.json"),
    )
    consumer = RabbitConsumer(
        connection_manager=StubConnectionManager(),
        service=EmptyAudioService(),
        publisher=StubPublisher(),
        error_publisher=error_publisher,
        debug_store=debug_store,
        input_queue_name="stt.input",
        output_queue_name="stt.output",
        error_queue_name="stt.error",
        prefetch_count=1,
        max_transient_retries=2,
    )
    message = StubIncomingMessage(
        {
            "session_id": "session-2",
            "chunk_index": 1,
            "is_final_chunk": True,
            "audio_b64": "aGVsbG8=",
            "audio_format": "wav",
            "sample_rate": 16000,
            "language": "tr",
        }
    )

    await consumer._handle_message(message)

    events = debug_store.recent()

    assert message.reject_calls == [False]
    assert events[0]["event_type"] == "empty_audio"
    assert events[0]["payload"]["error_type"] == "empty_audio"
    assert error_publisher.published_messages[0].event_type == "empty_audio"


@pytest.mark.asyncio
async def test_consumer_rejects_invalid_payload_without_requeue(tmp_path) -> None:
    error_publisher = StubPublisher()
    debug_store = DebugEventStore(
        max_records=5,
        storage_path=str(tmp_path / "debug_recent.json"),
    )
    consumer = RabbitConsumer(
        connection_manager=StubConnectionManager(),
        service=NonRetryableService(),
        publisher=StubPublisher(),
        error_publisher=error_publisher,
        debug_store=debug_store,
        input_queue_name="stt.input",
        output_queue_name="stt.output",
        error_queue_name="stt.error",
        prefetch_count=1,
        max_transient_retries=2,
    )
    message = StubIncomingMessage(
        {
            "session_id": "session-invalid",
            "chunk_index": 9,
            "is_final_chunk": True,
            "audio_b64": "",
            "audio_format": "wav",
            "sample_rate": 16000,
            "language": "tr",
        }
    )

    await consumer._handle_message(message)

    events = debug_store.recent()

    assert message.ack_calls == 0
    assert message.reject_calls == [False]
    assert error_publisher.published_messages[0].event_type == "invalid_message"
    assert events[0]["event_type"] == "invalid_message"


@pytest.mark.asyncio
async def test_consumer_republishes_transient_errors_with_retry_header(tmp_path) -> None:
    retry_publisher = StubPublisher()
    consumer = RabbitConsumer(
        connection_manager=StubConnectionManager(),
        service=TransientService(),
        publisher=retry_publisher,
        error_publisher=StubPublisher(),
        debug_store=DebugEventStore(
            max_records=5,
            storage_path=str(tmp_path / "debug_recent.json"),
        ),
        input_queue_name="stt.input",
        output_queue_name="stt.output",
        error_queue_name="stt.error",
        prefetch_count=1,
        max_transient_retries=2,
    )
    message = StubIncomingMessage(
        {
            "session_id": "session-3",
            "chunk_index": 2,
            "is_final_chunk": True,
            "audio_b64": "aGVsbG8=",
            "audio_format": "wav",
            "sample_rate": 16000,
            "language": "tr",
        }
    )

    await consumer._handle_message(message)

    assert message.ack_calls == 1
    assert message.reject_calls == []
    assert retry_publisher.published_messages[0]["headers"]["x-stt-retry-count"] == 1
