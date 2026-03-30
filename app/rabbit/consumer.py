import asyncio
import json

from aio_pika import IncomingMessage, Queue
from pydantic import ValidationError

from app.core.debug_store import DebugEventStore
from app.core.logging import get_logger
from app.models.messages import InputAudioMessage
from app.rabbit.connection import RabbitConnectionManager
from app.rabbit.publisher import RabbitPublisher
from app.rabbit.topology import declare_queue
from app.stt.errors import NonRetryableProcessingError
from app.stt.service import SpeechToTextService

logger = get_logger(__name__)


class RabbitConsumer:
    def __init__(
        self,
        connection_manager: RabbitConnectionManager,
        service: SpeechToTextService,
        publisher: RabbitPublisher,
        debug_store: DebugEventStore,
        input_queue_name: str,
        output_queue_name: str,
        prefetch_count: int,
    ) -> None:
        self.connection_manager = connection_manager
        self.service = service
        self.publisher = publisher
        self.debug_store = debug_store
        self.input_queue_name = input_queue_name
        self.output_queue_name = output_queue_name
        self.prefetch_count = prefetch_count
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
        logger.info("Worker consumer started queue=%s", self.input_queue_name)

    async def stop(self) -> None:
        if self._queue and self._consumer_tag:
            await self._queue.cancel(self._consumer_tag)
        if self._channel and not self._channel.is_closed:
            await self._channel.close()
        self._running = False
        logger.info("Worker consumer stopped")

    async def _handle_message(self, message: IncomingMessage) -> None:
        payload_text = message.body.decode("utf-8", "ignore")

        try:
            payload_dict = json.loads(payload_text)
            input_message = InputAudioMessage.model_validate(payload_dict)
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("Invalid input message dropped. error=%s", exc)
            await message.nack(requeue=False)
            return

        async with self._processing_lock:
            try:
                output_message = await self.service.process(input_message)
                published_output = await self.publisher.publish(output_message)
            except NonRetryableProcessingError as exc:
                logger.warning(
                    "Non-retryable processing error dropped. session_id=%s chunk_index=%s error=%s",
                    input_message.session_id,
                    input_message.chunk_index,
                    exc,
                )
                await message.nack(requeue=False)
                return
            except Exception:
                logger.warning(
                    "Transient processing error session_id=%s chunk_index=%s",
                    input_message.session_id,
                    input_message.chunk_index,
                    exc_info=True,
                )
                await message.nack(requeue=True)
                return

        self.debug_store.add_output_publish(
            payload=published_output,
            queue_name=self.output_queue_name,
        )
        await message.ack()
