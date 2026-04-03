import base64
import time

from app.models.messages import InputAudioMessage, OutputTextMessage
from app.stt.base import SpeechToTextEngine
from app.stt.errors import (
    AudioDecodeError,
    EmptyAudioError,
    MissingAudioPayloadError,
    UnsupportedAudioFormatError,
)


class SpeechToTextService:
    def __init__(self, engine: SpeechToTextEngine) -> None:
        self.engine = engine

    async def preload(self) -> None:
        await self.engine.preload()

    async def shutdown(self) -> None:
        await self.engine.shutdown()

    async def process(self, message: InputAudioMessage) -> OutputTextMessage:
        started_at = time.perf_counter()

        if message.audio_format.strip().lower() != "wav":
            raise UnsupportedAudioFormatError("Only wav audio_format is supported.")

        if not message.audio_b64.strip():
            raise MissingAudioPayloadError("audio_b64 is required.")

        try:
            audio_bytes = base64.b64decode(message.audio_b64, validate=True)
        except ValueError as exc:
            raise AudioDecodeError("audio_b64 is not valid base64.") from exc

        if not audio_bytes:
            raise EmptyAudioError("Audio payload is empty or 0 bytes.")

        text = await self.engine.transcribe(
            audio_bytes=audio_bytes,
            audio_format=message.audio_format,
            sample_rate=message.sample_rate,
            language=message.language,
        )
        processing_ms = round((time.perf_counter() - started_at) * 1000, 3)

        return OutputTextMessage(
            session_id=message.session_id,
            chunk_index=message.chunk_index,
            text=text,
            is_partial=not message.is_final_chunk,
            is_final_chunk=message.is_final_chunk,
            processing_ms=processing_ms,
        )
