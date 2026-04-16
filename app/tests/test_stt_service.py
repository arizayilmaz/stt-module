import pytest

from app.models.messages import AudioChunkMessage
from app.stt.errors import EmptyAudioError, UnsupportedAudioFormatError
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
        return f"transcript from {len(audio_bytes)} bytes"


def create_service() -> SpeechToTextService:
    return SpeechToTextService(
        engine=StubEngine(),
        supported_audio_formats={"wav", "mp3"},
    )


@pytest.mark.asyncio
async def test_process_chunk_returns_partial_event() -> None:
    event = await create_service().process_chunk(
        AudioChunkMessage(
            session_id="session-1",
            chunk_index=0,
            is_final_chunk=False,
            audio_bytes=b"audio",
            audio_format="wav",
            sample_rate=16000,
            language="tr",
        )
    )

    assert event.session_id == "session-1"
    assert event.chunk_index == 0
    assert event.is_partial is True
    assert event.is_final is False
    assert event.error_code == ""
    assert "5 bytes" in event.text


@pytest.mark.asyncio
async def test_process_chunk_returns_final_event() -> None:
    event = await create_service().process_chunk(
        AudioChunkMessage(
            session_id="session-1",
            chunk_index=1,
            is_final_chunk=True,
            audio_bytes=b"audio",
            audio_format="wav",
            sample_rate=16000,
            language=None,
        )
    )

    assert event.is_partial is False
    assert event.is_final is True


@pytest.mark.asyncio
async def test_process_chunk_rejects_empty_audio() -> None:
    with pytest.raises(EmptyAudioError):
        await create_service().process_chunk(
            AudioChunkMessage.model_construct(
                session_id="session-empty",
                chunk_index=0,
                is_final_chunk=False,
                audio_bytes=b"",
                audio_format="wav",
                sample_rate=16000,
                language="tr",
            )
        )


@pytest.mark.asyncio
async def test_process_chunk_rejects_unsupported_audio_format() -> None:
    with pytest.raises(UnsupportedAudioFormatError):
        await create_service().process_chunk(
            AudioChunkMessage(
                session_id="session-mp4",
                chunk_index=0,
                is_final_chunk=False,
                audio_bytes=b"audio",
                audio_format="mp4",
                sample_rate=16000,
                language="tr",
            )
        )
