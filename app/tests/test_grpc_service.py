import pytest
import grpc

from app.core.config import Settings
from app.core.debug_store import DebugEventStore
from app.grpc_service import SpeechToTextGrpcService, add_service_to_server, stt_pb2, stt_pb2_grpc
from app.stt.service import SpeechToTextService


class StubEngine:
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
        return f"text:{len(audio_bytes)}"


def create_grpc_service() -> SpeechToTextGrpcService:
    settings = Settings(
        max_concurrent_streams=1,
        supported_audio_formats="wav",
        stt_model_path="/tmp/model.bin",
    )
    stt_service = SpeechToTextService(
        engine=StubEngine(),
        supported_audio_formats=settings.supported_audio_format_set,
    )
    return SpeechToTextGrpcService(
        stt_service=stt_service,
        debug_store=DebugEventStore(max_records=10),
        settings=settings,
    )


@pytest.mark.asyncio
async def test_bidirectional_streaming_grpc_returns_partial_and_final_events() -> None:
    server = grpc.aio.server()
    add_service_to_server(server, create_grpc_service())
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()

    async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
        stub = stt_pb2_grpc.SpeechToTextStub(channel)

        async def requests():
            yield stt_pb2.AudioChunk(
                session_id="mobile-session",
                chunk_index=0,
                is_final_chunk=False,
                audio_bytes=b"abc",
                audio_format="wav",
                sample_rate=16000,
                language="tr",
            )
            yield stt_pb2.AudioChunk(
                session_id="mobile-session",
                chunk_index=1,
                is_final_chunk=True,
                audio_bytes=b"defg",
                audio_format="wav",
                sample_rate=16000,
                language="tr",
            )

        events = [event async for event in stub.StreamRecognize(requests())]

    await server.stop(grace=0)

    assert len(events) == 2
    assert events[0].session_id == "mobile-session"
    assert events[0].text == "text:3"
    assert events[0].is_partial is True
    assert events[0].is_final is False
    assert events[1].text == "text:4"
    assert events[1].is_partial is False
    assert events[1].is_final is True


@pytest.mark.asyncio
async def test_unary_recognize_returns_final_transcript_event() -> None:
    service = create_grpc_service()
    request = stt_pb2.AudioChunk(
        session_id="session-1",
        chunk_index=0,
        is_final_chunk=False,
        audio_bytes=b"abc",
        audio_format="wav",
        sample_rate=16000,
        language="tr",
    )

    event = await service.Recognize(request, context=None)

    assert event.session_id == "session-1"
    assert event.text == "text:3"
    assert event.is_final is True
    assert event.error_code == ""


@pytest.mark.asyncio
async def test_stream_recognize_rejects_out_of_order_chunk() -> None:
    service = create_grpc_service()

    async def requests():
        yield stt_pb2.AudioChunk(
            session_id="session-1",
            chunk_index=1,
            audio_bytes=b"abc",
            audio_format="wav",
            sample_rate=16000,
        )
        yield stt_pb2.AudioChunk(
            session_id="session-1",
            chunk_index=1,
            audio_bytes=b"def",
            audio_format="wav",
            sample_rate=16000,
        )

    events = [event async for event in service.StreamRecognize(requests(), context=None)]

    assert events[0].text == "text:3"
    assert events[0].is_partial is True
    assert events[1].error_code == "OUT_OF_ORDER_CHUNK"


@pytest.mark.asyncio
async def test_stream_recognize_returns_empty_audio_error() -> None:
    service = create_grpc_service()

    async def requests():
        yield stt_pb2.AudioChunk(
            session_id="session-empty",
            chunk_index=0,
            audio_bytes=b"",
            audio_format="wav",
            sample_rate=16000,
        )

    events = [event async for event in service.StreamRecognize(requests(), context=None)]

    assert len(events) == 1
    assert events[0].error_code == "EMPTY_AUDIO"
    assert "empty" in events[0].error_message.lower()


@pytest.mark.asyncio
async def test_stream_recognize_returns_invalid_format_error() -> None:
    service = create_grpc_service()

    async def requests():
        yield stt_pb2.AudioChunk(
            session_id="session-format",
            chunk_index=0,
            audio_bytes=b"abc",
            audio_format="mp4",
            sample_rate=16000,
        )

    events = [event async for event in service.StreamRecognize(requests(), context=None)]

    assert len(events) == 1
    assert events[0].error_code == "UNSUPPORTED_MEDIA_TYPE"
    assert "unsupported audio_format" in events[0].error_message.lower()
