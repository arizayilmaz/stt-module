import base64

import pytest
from pydantic import ValidationError

from app.models.messages import InputAudioMessage, OutputTextMessage
from app.stt.errors import (
    AudioDecodeError,
    EmptyAudioError,
    MissingAudioPayloadError,
    UnsupportedAudioFormatError,
)
from app.stt.service import SpeechToTextService


class SilentEngine:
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
        return "ok"


def test_input_audio_message_accepts_valid_payload() -> None:
    payload = InputAudioMessage(
        session_id="session-1",
        chunk_index=0,
        is_final_chunk=False,
        audio_b64=base64.b64encode(b"hello").decode("utf-8"),
        audio_format="wav",
        sample_rate=16000,
        language="tr",
    )

    assert payload.session_id == "session-1"
    assert payload.chunk_index == 0


def test_input_audio_message_rejects_invalid_base64() -> None:
    with pytest.raises(ValidationError):
        InputAudioMessage(
            session_id="session-1",
            chunk_index=0,
            is_final_chunk=False,
            audio_b64="not-base64",
            audio_format="wav",
            sample_rate=16000,
            language="tr",
        )


def test_output_text_message_contains_published_at() -> None:
    output = OutputTextMessage(
        session_id="session-1",
        chunk_index=1,
        text="real transcript",
        is_partial=True,
        is_final_chunk=False,
        processing_ms=12.5,
    )

    assert output.is_partial is True
    assert output.published_at.tzinfo is not None


@pytest.mark.asyncio
async def test_stt_service_rejects_blank_audio_b64_as_invalid_message() -> None:
    service = SpeechToTextService(SilentEngine())

    with pytest.raises(MissingAudioPayloadError):
        await service.process(
            InputAudioMessage.model_construct(
                session_id="session-empty",
                chunk_index=0,
                is_final_chunk=False,
                audio_b64="",
                audio_format="wav",
                sample_rate=16000,
                language="tr",
            )
        )


@pytest.mark.asyncio
async def test_stt_service_rejects_invalid_audio_b64() -> None:
    service = SpeechToTextService(SilentEngine())

    with pytest.raises(AudioDecodeError):
        await service.process(
            InputAudioMessage.model_construct(
                session_id="session-invalid",
                chunk_index=0,
                is_final_chunk=False,
                audio_b64="%%%invalid%%%",
                audio_format="wav",
                sample_rate=16000,
                language="tr",
            )
        )


@pytest.mark.asyncio
async def test_stt_service_rejects_non_wav_audio_format() -> None:
    service = SpeechToTextService(SilentEngine())

    with pytest.raises(UnsupportedAudioFormatError):
        await service.process(
            InputAudioMessage.model_construct(
                session_id="session-mp3",
                chunk_index=0,
                is_final_chunk=False,
                audio_b64=base64.b64encode(b"hello").decode("utf-8"),
                audio_format="mp3",
                sample_rate=16000,
                language="tr",
            )
        )


@pytest.mark.asyncio
async def test_stt_service_rejects_whitespace_audio_b64() -> None:
    service = SpeechToTextService(SilentEngine())

    with pytest.raises(MissingAudioPayloadError):
        await service.process(
            InputAudioMessage.model_construct(
                session_id="session-blank",
                chunk_index=0,
                is_final_chunk=False,
                audio_b64="   ",
                audio_format="wav",
                sample_rate=16000,
                language="tr",
            )
        )
