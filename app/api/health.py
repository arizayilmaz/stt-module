from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/health")
async def get_health(request: Request) -> dict:
    settings = request.app.state.settings
    rabbit_manager = request.app.state.rabbit_manager

    return {
        "service": settings.app_name,
        "runtime": "api",
        "status": "ok",
        "rabbit_connected": rabbit_manager.is_connected,
        "input_queue": settings.input_queue_name,
        "output_queue": settings.output_queue_name,
        "prefetch_count": settings.prefetch_count,
        "debug_max_records": settings.debug_max_records,
    }
