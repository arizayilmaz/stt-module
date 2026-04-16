import asyncio
import logging
from collections.abc import AsyncIterator

import grpc
from pydantic import ValidationError

from app.core.config import Settings
from app.core.debug_store import DebugEventStore
from app.core.logging import get_logger, log_structured
from app.models.messages import AudioChunkMessage, TranscriptEventMessage
from app.proto import ensure_generated_proto
from app.stt.errors import ProcessingError
from app.stt.service import SpeechToTextService

ensure_generated_proto()
from app.generated import stt_pb2, stt_pb2_grpc  # noqa: E402

logger = get_logger(__name__)


class SpeechToTextGrpcService(stt_pb2_grpc.SpeechToTextServicer):
    def __init__(
        self,
        stt_service: SpeechToTextService,
        debug_store: DebugEventStore,
        settings: Settings,
    ) -> None:
        self.stt_service = stt_service
        self.debug_store = debug_store
        self.settings = settings
        self._stream_slots = asyncio.Semaphore(settings.max_concurrent_streams)

    async def StreamRecognize(
        self,
        request_iterator: AsyncIterator[stt_pb2.AudioChunk],
        context: grpc.aio.ServicerContext,
    ) -> AsyncIterator[stt_pb2.TranscriptEvent]:
        acquired = await self._try_acquire_stream_slot()
        if not acquired:
            yield self._error_event(
                session_id="",
                chunk_index=0,
                error_code="RESOURCE_EXHAUSTED",
                error_message="Too many active recognition streams.",
            )
            return

        session_id: str | None = None
        last_chunk_index = -1
        close_reason = "completed"

        try:
            async for request in request_iterator:
                chunk = self._parse_chunk(request)
                if session_id is None:
                    session_id = chunk.session_id
                    self.debug_store.add_event("stream_started", session_id=session_id)
                    log_structured(logger, logging.INFO, "stream_started", session_id=session_id)
                elif chunk.session_id != session_id:
                    event = self._error_event(
                        session_id=chunk.session_id,
                        chunk_index=chunk.chunk_index,
                        error_code="SESSION_MISMATCH",
                        error_message="All chunks in one stream must use the same session_id.",
                    )
                    self.debug_store.add_event(
                        "invalid_chunk",
                        session_id=chunk.session_id,
                        chunk_index=chunk.chunk_index,
                        error_code=event.error_code,
                        error_message=event.error_message,
                    )
                    yield self._to_proto(event)
                    close_reason = "invalid_chunk"
                    return

                if chunk.chunk_index <= last_chunk_index:
                    event = self._error_event(
                        session_id=chunk.session_id,
                        chunk_index=chunk.chunk_index,
                        error_code="OUT_OF_ORDER_CHUNK",
                        error_message="chunk_index must increase within a stream.",
                    )
                    self.debug_store.add_event(
                        "invalid_chunk",
                        session_id=chunk.session_id,
                        chunk_index=chunk.chunk_index,
                        error_code=event.error_code,
                        error_message=event.error_message,
                    )
                    yield self._to_proto(event)
                    close_reason = "invalid_chunk"
                    return

                last_chunk_index = chunk.chunk_index
                self.debug_store.add_event(
                    "chunk_received",
                    session_id=chunk.session_id,
                    chunk_index=chunk.chunk_index,
                    bytes_count=len(chunk.audio_bytes),
                    is_final_chunk=chunk.is_final_chunk,
                )
                event = await self._process_chunk(chunk)
                yield self._to_proto(event)

                if event.error_code:
                    close_reason = "error"
                    return
                if chunk.is_final_chunk:
                    return
        except asyncio.CancelledError:
            close_reason = "cancelled"
            raise
        except (ValidationError, ValueError) as exc:
            close_reason = "invalid_chunk"
            event = self._error_event(
                session_id=session_id or "",
                chunk_index=max(last_chunk_index, 0),
                error_code="INVALID_CHUNK",
                error_message=self._validation_message(exc),
            )
            self.debug_store.add_event(
                "invalid_chunk",
                session_id=event.session_id,
                chunk_index=event.chunk_index,
                error_code=event.error_code,
                error_message=event.error_message,
            )
            yield self._to_proto(event)
        finally:
            self._stream_slots.release()
            self.debug_store.add_event(
                "stream_closed",
                session_id=session_id or "",
                reason=close_reason,
            )

    async def Recognize(
        self,
        request: stt_pb2.AudioChunk,
        context: grpc.aio.ServicerContext,
    ) -> stt_pb2.TranscriptEvent:
        try:
            chunk = self._parse_chunk(request, force_final=True)
        except (ValidationError, ValueError) as exc:
            return self._to_proto(
                self._error_event(
                    session_id=request.session_id,
                    chunk_index=request.chunk_index,
                    error_code="INVALID_CHUNK",
                    error_message=self._validation_message(exc),
                )
            )

        self.debug_store.add_event(
            "chunk_received",
            session_id=chunk.session_id,
            chunk_index=chunk.chunk_index,
            bytes_count=len(chunk.audio_bytes),
            unary=True,
        )
        return self._to_proto(await self._process_chunk(chunk))

    async def _try_acquire_stream_slot(self) -> bool:
        try:
            await asyncio.wait_for(
                self._stream_slots.acquire(),
                timeout=self.settings.stream_acquire_timeout_seconds,
            )
            return True
        except TimeoutError:
            return False

    def _parse_chunk(
        self,
        request: stt_pb2.AudioChunk,
        force_final: bool = False,
    ) -> AudioChunkMessage:
        if len(request.audio_bytes) > self.settings.max_chunk_bytes:
            raise ValueError("audio_bytes is larger than max_chunk_bytes.")
        return AudioChunkMessage(
            session_id=request.session_id,
            chunk_index=request.chunk_index,
            is_final_chunk=True if force_final else request.is_final_chunk,
            audio_bytes=request.audio_bytes,
            audio_format=request.audio_format or "wav",
            sample_rate=request.sample_rate or 16000,
            language=request.language or None,
        )

    async def _process_chunk(self, chunk: AudioChunkMessage) -> TranscriptEventMessage:
        try:
            event = await self.stt_service.process_chunk(chunk)
        except ProcessingError as exc:
            error_code = getattr(exc, "error_type", "processing_error").upper()
            event_type = getattr(exc, "event_type", "transcription_error")
            event = self._error_event(
                session_id=chunk.session_id,
                chunk_index=chunk.chunk_index,
                error_code=error_code,
                error_message=str(exc),
            )
            self.debug_store.add_event(
                event_type,
                session_id=chunk.session_id,
                chunk_index=chunk.chunk_index,
                error_code=event.error_code,
                error_message=event.error_message,
            )
            return event

        self.debug_store.add_event(
            "transcription_final" if event.is_final else "transcription_partial",
            session_id=event.session_id,
            chunk_index=event.chunk_index,
            processing_ms=event.processing_ms,
        )
        return event

    @staticmethod
    def _error_event(
        session_id: str,
        chunk_index: int,
        error_code: str,
        error_message: str,
    ) -> TranscriptEventMessage:
        return TranscriptEventMessage(
            session_id=session_id,
            chunk_index=max(chunk_index, 0),
            text="",
            is_partial=False,
            is_final=False,
            processing_ms=0,
            error_code=error_code,
            error_message=error_message,
        )

    @staticmethod
    def _to_proto(event: TranscriptEventMessage) -> stt_pb2.TranscriptEvent:
        return stt_pb2.TranscriptEvent(
            session_id=event.session_id,
            chunk_index=event.chunk_index,
            text=event.text,
            is_partial=event.is_partial,
            is_final=event.is_final,
            processing_ms=event.processing_ms,
            error_code=event.error_code,
            error_message=event.error_message,
        )

    @staticmethod
    def _validation_message(exc: ValidationError | ValueError) -> str:
        if isinstance(exc, ValidationError):
            return str(exc.errors()[0].get("msg", "Invalid audio chunk."))
        return str(exc)


def add_service_to_server(
    server: grpc.aio.Server,
    service: SpeechToTextGrpcService,
) -> None:
    stt_pb2_grpc.add_SpeechToTextServicer_to_server(service, server)
