from fastapi import APIRouter, Request

router = APIRouter(prefix="/debug", tags=["debug"])


@router.get("/recent")
async def get_recent_events(request: Request) -> dict:
    debug_store = request.app.state.debug_store
    events = debug_store.recent()
    return {
        "count": len(events),
        "events": events,
    }
