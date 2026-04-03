import json
from datetime import datetime, timezone
from typing import Any

from aio_pika import DeliveryMode, Message
from pydantic import BaseModel

from app.core.logging import get_logger, log_structured
from app.models.messages import OutputTextMessage
from app.rabbit.connection import RabbitConnectionManager
from app.rabbit.topology import declare_queue

logger = get_logger(__name__)


def build_json_message_body(payload: BaseModel | dict) -> bytes:
    if isinstance(payload, BaseModel):
        payload = payload.model_dump(mode="json")
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def build_output_message_body(message: OutputTextMessage) -> bytes:
    return build_json_message_body(message)


class RabbitPublisher:
    def __init__(self, connection_manager: RabbitConnectionManager, default_queue_name: str) -> None:
        self.connection_manager = connection_manager
        self.default_queue_name = default_queue_name

    async def publish_json(
        self,
        payload: BaseModel | dict,
        queue_name: str | None = None,
        headers: dict[str, Any] | None = None,
    ) -> None:
        target_queue = queue_name or self.default_queue_name
        channel = await self.connection_manager.create_channel()
        try:
            await declare_queue(channel, target_queue)
            message = Message(
                body=build_json_message_body(payload),
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
                headers=headers or {},
                timestamp=datetime.now(timezone.utc),
            )
            await channel.default_exchange.publish(message, routing_key=target_queue)
            log_structured(
                logger,
                level=20,
                event="message_published",
                queue_name=target_queue,
            )
        finally:
            await channel.close()

    async def publish_bytes(
        self,
        body: bytes,
        queue_name: str | None = None,
        headers: dict[str, Any] | None = None,
        content_type: str = "application/json",
    ) -> None:
        target_queue = queue_name or self.default_queue_name
        channel = await self.connection_manager.create_channel()
        try:
            await declare_queue(channel, target_queue)
            message = Message(
                body=body,
                content_type=content_type,
                delivery_mode=DeliveryMode.PERSISTENT,
                headers=headers or {},
                timestamp=datetime.now(timezone.utc),
            )
            await channel.default_exchange.publish(message, routing_key=target_queue)
            log_structured(
                logger,
                level=20,
                event="message_published",
                queue_name=target_queue,
                mode="raw_bytes",
            )
        finally:
            await channel.close()

    async def publish(self, payload: OutputTextMessage) -> OutputTextMessage:
        published_payload = payload.model_copy(
            update={"published_at": datetime.now(timezone.utc)}
        )
        await self.publish_json(published_payload)
        return published_payload
