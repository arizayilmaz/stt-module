from aio_pika import Channel, Queue

from app.core.logging import get_logger, log_structured

logger = get_logger(__name__)


async def declare_queue(
    channel: Channel,
    queue_name: str,
    arguments: dict | None = None,
) -> Queue:
    queue = await channel.declare_queue(
        queue_name,
        durable=True,
        arguments=arguments or {},
    )
    log_structured(
        logger,
        level=20,
        event="queue_declared",
        queue_name=queue_name,
        durable=True,
        arguments=arguments or {},
    )
    return queue


async def declare_topology(
    channel: Channel,
    input_queue_name: str,
    output_queue_name: str,
    error_queue_name: str,
) -> tuple[Queue, Queue, Queue]:
    input_queue = await declare_queue(channel, input_queue_name)
    output_queue = await declare_queue(channel, output_queue_name)
    error_queue = await declare_queue(channel, error_queue_name)
    return input_queue, output_queue, error_queue
