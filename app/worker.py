import asyncio
import logging

from app.core.config import Settings, get_settings
from app.core.debug_store import DebugEventStore
from app.core.logging import get_logger, log_structured, setup_logging
from app.rabbit.connection import RabbitConnectionManager
from app.rabbit.consumer import RabbitConsumer
from app.rabbit.publisher import RabbitPublisher
from app.rabbit.topology import declare_topology
from app.stt.service import SpeechToTextService
from app.stt.whisper_engine import WhisperCppSpeechToTextEngine

logger = get_logger(__name__)


def create_stt_service(settings: Settings) -> SpeechToTextService:
    engine = WhisperCppSpeechToTextEngine(
        model_name=settings.stt_model_name,
        model_path=settings.stt_model_path,
        threads=settings.whisper_cpp_threads,
        binary_path=settings.whisper_cpp_binary_path,
        server_host=settings.whisper_cpp_server_host,
        server_port=settings.whisper_cpp_server_port,
        inference_path=settings.whisper_cpp_inference_path,
        startup_timeout_seconds=settings.whisper_cpp_startup_timeout_seconds,
        request_timeout_seconds=settings.whisper_cpp_request_timeout_seconds,
    )
    return SpeechToTextService(engine=engine)


async def run_worker() -> None:
    setup_logging()
    settings = get_settings()

    rabbit_manager = RabbitConnectionManager(
        settings.rabbit_url,
        connect_max_attempts=settings.rabbit_connect_max_attempts,
        connect_retry_delay_seconds=settings.rabbit_connect_retry_delay_seconds,
    )
    debug_store = DebugEventStore(
        max_records=settings.debug_max_records,
        storage_path=settings.debug_store_path,
    )
    stt_service = create_stt_service(settings)
    output_publisher = RabbitPublisher(rabbit_manager, settings.output_queue_name)
    error_publisher = RabbitPublisher(rabbit_manager, settings.error_queue_name)
    consumer = RabbitConsumer(
        connection_manager=rabbit_manager,
        service=stt_service,
        publisher=output_publisher,
        error_publisher=error_publisher,
        debug_store=debug_store,
        input_queue_name=settings.input_queue_name,
        output_queue_name=settings.output_queue_name,
        error_queue_name=settings.error_queue_name,
        prefetch_count=settings.prefetch_count,
        max_transient_retries=settings.max_transient_retries,
    )

    startup_channel = None
    try:
        await rabbit_manager.connect()
        startup_channel = await rabbit_manager.create_channel(
            prefetch_count=settings.prefetch_count
        )
        await declare_topology(
            channel=startup_channel,
            input_queue_name=settings.input_queue_name,
            output_queue_name=settings.output_queue_name,
            error_queue_name=settings.error_queue_name,
        )
        log_structured(logger, level=logging.INFO, event="worker_model_loading")
        await stt_service.preload()
        log_structured(logger, level=logging.INFO, event="worker_model_loaded")
        await consumer.start()
        log_structured(
            logger,
            level=logging.INFO,
            event="worker_ready",
            queue_name=settings.input_queue_name,
        )
        await asyncio.Event().wait()
    finally:
        await consumer.stop()
        await stt_service.shutdown()
        if startup_channel and not startup_channel.is_closed:
            await startup_channel.close()
        await rabbit_manager.close()
        log_structured(logger, level=logging.INFO, event="worker_shutdown_completed")


def main() -> None:
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        log_structured(logger, level=logging.INFO, event="worker_interrupted")
    except Exception:
        logger.exception("STT worker crashed during startup or runtime")
        raise


if __name__ == "__main__":
    main()
