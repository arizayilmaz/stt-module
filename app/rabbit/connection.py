import asyncio

from aio_pika import Channel, RobustConnection, connect_robust

from app.core.logging import get_logger, log_structured

logger = get_logger(__name__)


class RabbitConnectionManager:
    def __init__(
        self,
        rabbit_url: str,
        connect_max_attempts: int = 20,
        connect_retry_delay_seconds: int = 3,
    ) -> None:
        self.rabbit_url = rabbit_url
        self.connect_max_attempts = connect_max_attempts
        self.connect_retry_delay_seconds = connect_retry_delay_seconds
        self._connection: RobustConnection | None = None

    @property
    def is_connected(self) -> bool:
        return bool(self._connection and not self._connection.is_closed)

    async def connect(self) -> RobustConnection:
        if self._connection and not self._connection.is_closed:
            return self._connection

        last_error: Exception | None = None
        for attempt in range(1, self.connect_max_attempts + 1):
            try:
                log_structured(
                    logger,
                    level=20,
                    event="rabbit_connect_attempt",
                    attempt=attempt,
                    max_attempts=self.connect_max_attempts,
                    rabbit_url=self.rabbit_url,
                )
                self._connection = await connect_robust(self.rabbit_url)
                log_structured(logger, level=20, event="rabbit_connected")
                return self._connection
            except Exception as exc:
                last_error = exc
                log_structured(
                    logger,
                    level=30,
                    event="rabbit_connect_retry",
                    attempt=attempt,
                    max_attempts=self.connect_max_attempts,
                    retry_delay_seconds=self.connect_retry_delay_seconds,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
                if attempt >= self.connect_max_attempts:
                    break
                await asyncio.sleep(self.connect_retry_delay_seconds)

        raise RuntimeError(
            "RabbitMQ connection could not be established within the configured retry window."
        ) from last_error

    async def create_channel(self, prefetch_count: int | None = None) -> Channel:
        connection = await self.connect()
        channel = await connection.channel()
        if prefetch_count is not None:
            await channel.set_qos(prefetch_count=prefetch_count)
        return channel

    async def close(self) -> None:
        if self._connection and not self._connection.is_closed:
            logger.info("Closing RabbitMQ connection")
            await self._connection.close()
