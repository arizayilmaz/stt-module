import json

import pytest

from app.core.debug_store import DebugEventStore
from app.models.messages import OutputTextMessage
from app.rabbit.consumer import RabbitConsumer
from app.stt.errors import NonRetryableProcessingError


class StubConnectionManager:
    async def create_channel(self, prefetch_count: int | None = None):
        raise AssertionError("create_channel should not be called in this test")


class StubPublisher:
    async def publish(self, output_message: OutputTextMessage) -> OutputTextMessage:
        return output_message


class NonRetryableService:
    async def process(self, message):
        raise NonRetryableProcessingError("unsupported audio")


class StubIncomingMessage:
    def __init__(self, payload: dict) -> None:
        self.body = json.dumps(payload).encode("utf-8")
        self.ack_calls = 0
        self.nack_calls: list[bool] = []

    async def ack(self) -> None:
        self.ack_calls += 1

    async def nack(self, requeue: bool) -> None:
        self.nack_calls.append(requeue)


@pytest.mark.asyncio
async def test_consumer_drops_non_retryable_processing_error(tmp_path) -> None:
    consumer = RabbitConsumer(
        connection_manager=StubConnectionManager(),
        service=NonRetryableService(),
        publisher=StubPublisher(),
        debug_store=DebugEventStore(
            max_records=5,
            storage_path=str(tmp_path / "debug_recent.json"),
        ),
        input_queue_name="stt.input",
        output_queue_name="stt.output",
        prefetch_count=1,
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
    assert message.nack_calls == [False]
