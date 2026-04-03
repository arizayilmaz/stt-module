from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.debug import router as debug_router
from app.api.health import router as health_router
from app.api.test_publish import router as test_publish_router
from app.core.config import get_settings
from app.core.debug_store import DebugEventStore
from app.core.logging import get_logger, log_structured, setup_logging
from app.rabbit.connection import RabbitConnectionManager
from app.rabbit.publisher import RabbitPublisher
from app.rabbit.topology import declare_topology

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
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
    input_publisher = RabbitPublisher(rabbit_manager, settings.input_queue_name)

    app.state.settings = settings
    app.state.rabbit_manager = rabbit_manager
    app.state.debug_store = debug_store
    app.state.input_publisher = input_publisher

    startup_channel = None
    try:
        await rabbit_manager.connect()
        startup_channel = await rabbit_manager.create_channel()
        await declare_topology(
            channel=startup_channel,
            input_queue_name=settings.input_queue_name,
            output_queue_name=settings.output_queue_name,
            error_queue_name=settings.error_queue_name,
        )
        log_structured(logger, level=20, event="api_startup_completed")
        yield
    finally:
        if startup_channel and not startup_channel.is_closed:
            await startup_channel.close()
        await rabbit_manager.close()
        log_structured(logger, level=20, event="api_shutdown_completed")


app = FastAPI(
    title=get_settings().app_name,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
)
app.include_router(health_router)
app.include_router(debug_router)
app.include_router(test_publish_router)
