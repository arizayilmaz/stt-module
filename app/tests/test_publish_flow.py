import json

import pytest

from app.core.debug_store import DebugEventStore
from app.models.messages import InputAudioMessage, OutputTextMessage
from app.rabbit.publisher import build_json_message_body, build_output_message_body
from app.stt.base import SpeechToTextEngine
from app.stt.service import SpeechToTextService


class StubSpeechToTextEngine(SpeechToTextEngine):
    async def preload(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def transcribe(
        self,
        audio_bytes: bytes,
        audio_format: str,
        sample_rate: int,
        language: str | None = None,
    ) -> str:
        return (
            f"Transcript generated from {len(audio_bytes)} bytes "
            f"({audio_format}, {sample_rate}, {language})"
        )


@pytest.mark.asyncio
async def test_stt_service_builds_output_message() -> None:
    service = SpeechToTextService(StubSpeechToTextEngine())
    input_message = InputAudioMessage.model_validate(
        {
            "session_id": "session-42",
            "chunk_index": 3,
            "is_final_chunk": True,
            "audio_b64": "aGVsbG8=",
            "audio_format": "wav",
            "sample_rate": 16000,
            "language": "tr",
        }
    )

    output_message = await service.process(input_message)

    assert output_message.session_id == "session-42"
    assert output_message.chunk_index == 3
    assert output_message.is_partial is False
    assert "5 bytes" in output_message.text


def test_publish_body_contains_expected_json_payload() -> None:
    output_message = OutputTextMessage(
        session_id="session-42",
        chunk_index=3,
        text="Real transcript",
        is_partial=False,
        is_final_chunk=True,
        processing_ms=7.2,
    )

    body = build_output_message_body(output_message)
    payload = json.loads(body.decode("utf-8"))

    assert payload["session_id"] == "session-42"
    assert payload["text"] == "Real transcript"
    assert payload["published_at"]


def test_input_publish_body_contains_expected_json_payload() -> None:
    input_message = InputAudioMessage(
        session_id="session-input",
        chunk_index=0,
        is_final_chunk=False,
        audio_b64="aGVsbG8=",
        audio_format="wav",
        sample_rate=16000,
        language="tr",
    )

    body = build_json_message_body(input_message)
    payload = json.loads(body.decode("utf-8"))

    assert payload["session_id"] == "session-input"
    assert payload["audio_format"] == "wav"
    assert payload["audio_b64"] == "aGVsbG8="


def test_debug_store_keeps_recent_events(tmp_path) -> None:
    debug_store = DebugEventStore(
        max_records=3,
        storage_path=str(tmp_path / "debug_recent.json"),
    )

    debug_store.add_input_received(
        InputAudioMessage(
            session_id="session-1",
            chunk_index=0,
            is_final_chunk=False,
            audio_b64="aGVsbG8=",
            audio_format="wav",
            sample_rate=16000,
            language="tr",
        ),
        queue_name="stt.input",
    )
    debug_store.add_transcription_success(
        OutputTextMessage(
            session_id="session-2",
            chunk_index=1,
            text="two",
            is_partial=False,
            is_final_chunk=True,
            processing_ms=2.0,
        ),
        queue_name="stt.output",
    )
    debug_store.add_publish_success(
        OutputTextMessage(
            session_id="session-3",
            chunk_index=2,
            text="three",
            is_partial=False,
            is_final_chunk=True,
            processing_ms=3.0,
        ),
        queue_name="stt.output",
    )

    events = debug_store.recent()

    assert len(events) == 3
    assert events[0]["event_type"] == "publish_success"
    assert events[1]["event_type"] == "transcription_success"
    assert events[2]["event_type"] == "input_received"
