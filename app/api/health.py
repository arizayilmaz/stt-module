from fastapi import APIRouter, Request

router = APIRouter(tags=["health"])


@router.get("/health")
async def get_health(request: Request) -> dict:
    settings = request.app.state.settings

    return {
        "service": settings.app_name,
        "runtime": "grpc-with-debug-http",
        "status": "ok",
        "grpc_host": settings.grpc_host,
        "grpc_port": settings.grpc_port,
        "max_concurrent_streams": settings.max_concurrent_streams,
        "supported_audio_formats": sorted(settings.supported_audio_format_set),
        "debug_max_records": settings.debug_max_records,
    }
