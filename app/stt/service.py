import time

from app.models.messages import AudioChunkMessage, TranscriptEventMessage
from app.stt.base import SpeechToTextEngine
from app.stt.errors import (
    EmptyAudioError,
    UnsupportedAudioFormatError,
)


class SpeechToTextService:
    def __init__(self, engine: SpeechToTextEngine, supported_audio_formats: set[str]) -> None:
        self.engine = engine
        self.supported_audio_formats = supported_audio_formats

    async def preload(self) -> None:
        await self.engine.preload()

    async def shutdown(self) -> None:
        await self.engine.shutdown()

    async def process_chunk(self, chunk: AudioChunkMessage) -> TranscriptEventMessage:
        started_at = time.perf_counter()

        if chunk.audio_format not in self.supported_audio_formats:
            supported = ", ".join(sorted(self.supported_audio_formats))
            raise UnsupportedAudioFormatError(
                f"Unsupported audio_format '{chunk.audio_format}'. Supported formats: {supported}."
            )

        if not chunk.audio_bytes:
            raise EmptyAudioError("Audio payload is empty or 0 bytes.")

        text = await self.engine.transcribe(
            audio_bytes=chunk.audio_bytes,
            audio_format=chunk.audio_format,
            sample_rate=chunk.sample_rate,
            language=chunk.language,
        )
        processing_ms = round((time.perf_counter() - started_at) * 1000, 3)

        return TranscriptEventMessage(
            session_id=chunk.session_id,
            chunk_index=chunk.chunk_index,
            text=text,
            is_partial=not chunk.is_final_chunk,
            is_final=chunk.is_final_chunk,
            processing_ms=processing_ms,
        )
