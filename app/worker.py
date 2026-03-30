import asyncio

from app.core.config import Settings, get_settings
from app.core.debug_store import DebugEventStore
from app.core.logging import get_logger, setup_logging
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
    )
    return SpeechToTextService(engine=engine)


async def run_worker() -> None:
    setup_logging()
    settings = get_settings()

    rabbit_manager = RabbitConnectionManager(settings.rabbit_url)
    debug_store = DebugEventStore(
        max_records=settings.debug_max_records,
        storage_path=settings.debug_store_path,
    )
    stt_service = create_stt_service(settings)
    output_publisher = RabbitPublisher(rabbit_manager, settings.output_queue_name)
    consumer = RabbitConsumer(
        connection_manager=rabbit_manager,
        service=stt_service,
        publisher=output_publisher,
        debug_store=debug_store,
        input_queue_name=settings.input_queue_name,
        output_queue_name=settings.output_queue_name,
        prefetch_count=1,
    )

    startup_channel = None
    try:
        await rabbit_manager.connect()
        startup_channel = await rabbit_manager.create_channel(prefetch_count=1)
        await declare_topology(
            channel=startup_channel,
            input_queue_name=settings.input_queue_name,
            output_queue_name=settings.output_queue_name,
        )
        logger.info(
            "Worker is loading the whisper.cpp model."
        )
        await stt_service.preload()
        logger.info("STT model is loaded")
        await consumer.start()
        logger.info("WORKER READY - listening on %s", settings.input_queue_name)
        logger.info("STT worker startup completed")
        await asyncio.Event().wait()
    finally:
        await consumer.stop()
        if startup_channel and not startup_channel.is_closed:
            await startup_channel.close()
        await rabbit_manager.close()
        logger.info("STT worker shutdown completed")


def main() -> None:
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        logger.info("STT worker interrupted")
    except Exception:
        logger.exception("STT worker crashed during startup or runtime")
        raise


if __name__ == "__main__":
    main()
