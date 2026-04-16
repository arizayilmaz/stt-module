from fastapi import FastAPI

from app.api.debug import router as debug_router
from app.api.health import router as health_router
from app.api.test_recognize import router as test_recognize_router
from app.core.config import get_settings
from app.core.debug_store import DebugEventStore
from app.stt.service import SpeechToTextService


def create_debug_app(
    debug_store: DebugEventStore | None = None,
    stt_service: SpeechToTextService | None = None,
) -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name)
    app.state.settings = settings
    app.state.debug_store = debug_store or DebugEventStore(settings.debug_max_records)
    app.state.stt_service = stt_service
    app.include_router(health_router)
    app.include_router(debug_router)
    app.include_router(test_recognize_router)
    return app


app = create_debug_app()
