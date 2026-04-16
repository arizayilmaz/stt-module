import asyncio
import logging

import grpc
import uvicorn

from app.core.config import Settings, get_settings
from app.core.debug_store import DebugEventStore
from app.core.logging import get_logger, log_structured, setup_logging
from app.grpc_service import SpeechToTextGrpcService, add_service_to_server
from app.main import create_debug_app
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
    return SpeechToTextService(
        engine=engine,
        supported_audio_formats=settings.supported_audio_format_set,
    )


async def serve() -> None:
    setup_logging()
    settings = get_settings()
    debug_store = DebugEventStore(settings.debug_max_records)
    stt_service = create_stt_service(settings)

    log_structured(logger, logging.INFO, "stt_model_loading")
    await stt_service.preload()
    log_structured(logger, logging.INFO, "stt_model_loaded")

    grpc_server = grpc.aio.server()
    add_service_to_server(
        grpc_server,
        SpeechToTextGrpcService(stt_service, debug_store, settings),
    )
    listen_address = f"{settings.grpc_host}:{settings.grpc_port}"
    grpc_server.add_insecure_port(listen_address)

    http_app = create_debug_app(debug_store, stt_service)
    http_config = uvicorn.Config(
        http_app,
        host=settings.http_host,
        port=settings.http_port,
        log_level="info",
    )
    http_server = uvicorn.Server(http_config)

    await grpc_server.start()
    log_structured(logger, logging.INFO, "grpc_server_started", address=listen_address)

    http_task = asyncio.create_task(http_server.serve())
    try:
        await grpc_server.wait_for_termination()
    finally:
        http_server.should_exit = True
        await http_task
        await grpc_server.stop(grace=5)
        await stt_service.shutdown()
        log_structured(logger, logging.INFO, "server_shutdown_completed")


def main() -> None:
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        log_structured(logger, logging.INFO, "server_interrupted")


if __name__ == "__main__":
    main()
