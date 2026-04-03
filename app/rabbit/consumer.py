import asyncio
import json
import logging
from typing import Any

from aio_pika import IncomingMessage, Queue
from pydantic import ValidationError

from app.core.debug_store import DebugEventStore
from app.core.logging import get_logger, log_structured
from app.models.messages import ErrorQueueMessage, InputAudioMessage
from app.rabbit.connection import RabbitConnectionManager
from app.rabbit.publisher import RabbitPublisher
from app.rabbit.topology import declare_queue
from app.stt.errors import NonRetryableProcessingError, TransientProcessingError
from app.stt.service import SpeechToTextService

logger = get_logger(__name__)


class RabbitConsumer:
    def __init__(
        self,
        connection_manager: RabbitConnectionManager,
        service: SpeechToTextService,
        publisher: RabbitPublisher,
        error_publisher: RabbitPublisher,
        debug_store: DebugEventStore,
        input_queue_name: str,
        output_queue_name: str,
        error_queue_name: str,
        prefetch_count: int,
        max_transient_retries: int = 2,
    ) -> None:
        self.connection_manager = connection_manager
        self.service = service
        self.publisher = publisher
        self.error_publisher = error_publisher
        self.debug_store = debug_store
        self.input_queue_name = input_queue_name
        self.output_queue_name = output_queue_name
        self.error_queue_name = error_queue_name
        self.prefetch_count = prefetch_count
        self.max_transient_retries = max_transient_retries
        self._channel = None
        self._queue: Queue | None = None
        self._consumer_tag: str | None = None
        self._running = False
        self._processing_lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        return self._running

    async def start(self) -> None:
        if self._running:
            return

        self._channel = await self.connection_manager.create_channel(
            prefetch_count=self.prefetch_count
        )
        self._queue = await declare_queue(self._channel, self.input_queue_name)
        self._consumer_tag = await self._queue.consume(self._handle_message, no_ack=False)
        self._running = True
        log_structured(
            logger,
            level=logging.INFO,
            event="consumer_started",
            queue_name=self.input_queue_name,
            prefetch_count=self.prefetch_count,
        )

    async def stop(self) -> None:
        if self._queue and self._consumer_tag:
            await self._queue.cancel(self._consumer_tag)
        if self._channel and not self._channel.is_closed:
            await self._channel.close()
        self._running = False
        log_structured(logger, level=logging.INFO, event="consumer_stopped")

    async def _handle_message(self, message: IncomingMessage) -> None:
        payload_text = message.body.decode("utf-8", "ignore")
        payload_dict: dict[str, Any] | None = None
        input_message: InputAudioMessage | None = None

        try:
            try:
                payload_dict = json.loads(payload_text)
                if not isinstance(payload_dict, dict):
                    raise ValueError("Message body must be a JSON object.")
                input_message = InputAudioMessage.model_validate(payload_dict)
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                await self._reject_without_requeue(
                    message=message,
                    event_type="invalid_message",
                    error_type="invalid_message",
                    error_message=str(exc),
                    raw_body=payload_text,
                    payload_dict=payload_dict,
                )
                return

            self.debug_store.add_input_received(input_message, self.input_queue_name)
            log_structured(
                logger,
                level=logging.INFO,
                event="input_received",
                session_id=input_message.session_id,
                chunk_index=input_message.chunk_index,
                queue_name=self.input_queue_name,
            )

            async with self._processing_lock:
                try:
                    output_message = await self.service.process(input_message)
                    self.debug_store.add_transcription_success(
                        output_message,
                        self.output_queue_name,
                    )
                    log_structured(
                        logger,
                        level=logging.INFO,
                        event="transcription_success",
                        session_id=output_message.session_id,
                        chunk_index=output_message.chunk_index,
                        processing_ms=output_message.processing_ms,
                    )
                except NonRetryableProcessingError as exc:
                    await self._reject_without_requeue(
                        message=message,
                        event_type=getattr(exc, "event_type", "invalid_message"),
                        error_type=getattr(exc, "error_type", "non_retryable_processing_error"),
                        error_message=str(exc),
                        payload_dict=payload_dict,
                        input_message=input_message,
                    )
                    return
                except TransientProcessingError as exc:
                    await self._handle_transient_error(
                        message=message,
                        event_type=getattr(exc, "event_type", "publish_error"),
                        error_type=getattr(exc, "error_type", "transient_processing_error"),
                        error_message=str(exc),
                        payload_dict=payload_dict,
                        input_message=input_message,
                    )
                    return

                try:
                    published_output = await self.publisher.publish(output_message)
                except Exception as exc:
                    await self._handle_transient_error(
                        message=message,
                        event_type="publish_error",
                        error_type="publish_error",
                        error_message=f"Failed to publish to output queue: {exc}",
                        payload_dict=payload_dict,
                        input_message=input_message,
                    )
                    return

            self.debug_store.add_publish_success(
                payload=published_output,
                queue_name=self.output_queue_name,
            )
            log_structured(
                logger,
                level=logging.INFO,
                event="publish_success",
                session_id=published_output.session_id,
                chunk_index=published_output.chunk_index,
                queue_name=self.output_queue_name,
            )
            await message.ack()
        except Exception as exc:
            await self._handle_transient_error(
                message=message,
                event_type="publish_error",
                error_type=getattr(exc, "error_type", "unexpected_processing_error"),
                error_message=str(exc),
                payload_dict=payload_dict,
                input_message=input_message,
            )

    async def _handle_transient_error(
        self,
        message: IncomingMessage,
        event_type: str,
        error_type: str,
        error_message: str,
        payload_dict: dict[str, Any] | None = None,
        input_message: InputAudioMessage | None = None,
    ) -> None:
        current_retry_count = self._extract_retry_count(message)
        if current_retry_count < self.max_transient_retries:
            next_retry_count = current_retry_count + 1
            retry_headers = dict(message.headers or {})
            retry_headers["x-stt-retry-count"] = next_retry_count

            try:
                await self.publisher.publish_bytes(
                    body=message.body,
                    queue_name=self.input_queue_name,
                    headers=retry_headers,
                    content_type=message.content_type or "application/json",
                )
                self.debug_store.add_error_event(
                    event_type="publish_error",
                    payload={
                        "error_type": error_type,
                        "error_message": error_message,
                        "retry_count": next_retry_count,
                        "session_id": input_message.session_id if input_message else None,
                        "chunk_index": input_message.chunk_index if input_message else None,
                        "queue_name": self.input_queue_name,
                    },
                )
                log_structured(
                    logger,
                    level=logging.WARNING,
                    event="transient_retry_scheduled",
                    session_id=input_message.session_id if input_message else None,
                    chunk_index=input_message.chunk_index if input_message else None,
                    error_type=error_type,
                    error_message=error_message,
                    retry_count=next_retry_count,
                    queue_name=self.input_queue_name,
                )
                await message.ack()
                return
            except Exception as exc:
                error_message = (
                    f"{error_message}; retry republish failed: {exc}"
                )

        await self._reject_without_requeue(
            message=message,
            event_type=event_type,
            error_type=error_type,
            error_message=error_message,
            payload_dict=payload_dict,
            input_message=input_message,
        )

    async def _reject_without_requeue(
        self,
        message: IncomingMessage,
        event_type: str,
        error_type: str,
        error_message: str,
        payload_dict: dict[str, Any] | None = None,
        input_message: InputAudioMessage | None = None,
        raw_body: str | None = None,
    ) -> None:
        error_payload = ErrorQueueMessage(
            session_id=(
                input_message.session_id
                if input_message
                else self._safe_session_id(payload_dict)
            ),
            chunk_index=(
                input_message.chunk_index
                if input_message
                else self._safe_chunk_index(payload_dict)
            ),
            error_type=error_type,
            error_message=error_message,
            event_type=event_type,
            source_queue=self.input_queue_name,
            original_payload=payload_dict,
            raw_body=raw_body,
        )

        self.debug_store.add_error_event(event_type=event_type, payload=error_payload)
        log_structured(
            logger,
            level=logging.WARNING,
            event=event_type,
            session_id=error_payload.session_id,
            chunk_index=error_payload.chunk_index,
            error_type=error_payload.error_type,
            error_message=error_payload.error_message,
            queue_name=self.input_queue_name,
        )

        try:
            await self.error_publisher.publish_json(error_payload)
        except Exception as exc:
            fallback_payload = {
                "error_type": "error_queue_publish_failed",
                "error_message": str(exc),
                "failed_event_type": event_type,
                "source_queue": self.error_queue_name,
                "session_id": error_payload.session_id,
                "chunk_index": error_payload.chunk_index,
            }
            self.debug_store.add_error_event(event_type="publish_error", payload=fallback_payload)
            log_structured(
                logger,
                level=logging.ERROR,
                event="publish_error",
                session_id=error_payload.session_id,
                chunk_index=error_payload.chunk_index,
                error_type="error_queue_publish_failed",
                error_message=str(exc),
                queue_name=self.error_queue_name,
            )

        await message.reject(requeue=False)

    @staticmethod
    def _safe_session_id(payload_dict: dict[str, Any] | None) -> str | None:
        if not payload_dict:
            return None
        value = payload_dict.get("session_id")
        if value is None:
            return None
        return str(value)

    @staticmethod
    def _safe_chunk_index(payload_dict: dict[str, Any] | None) -> int | None:
        if not payload_dict:
            return None
        value = payload_dict.get("chunk_index")
        if isinstance(value, int) and value >= 0:
            return value
        return None

    @staticmethod
    def _extract_retry_count(message: IncomingMessage) -> int:
        raw_value = (message.headers or {}).get("x-stt-retry-count", 0)
        try:
            value = int(raw_value)
        except (TypeError, ValueError):
            return 0
        return max(value, 0)
