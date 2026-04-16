from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from pydantic import ValidationError

from app.models.messages import AudioChunkMessage, TranscriptEventMessage
from app.stt.errors import ProcessingError

router = APIRouter(prefix="/test", tags=["test"])


@router.post("/recognize-audio", response_model=TranscriptEventMessage)
async def recognize_audio_file(
    request: Request,
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    audio_format: str | None = Form(default=None),
    sample_rate: int = Form(default=16000),
    language: str | None = Form(default=None),
) -> TranscriptEventMessage:
    stt_service = getattr(request.app.state, "stt_service", None)
    if stt_service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="STT service is not available in this HTTP app.",
        )

    audio_bytes = await file.read()
    settings = request.app.state.settings
    if len(audio_bytes) > settings.max_chunk_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Audio file is larger than max_chunk_bytes ({settings.max_chunk_bytes}).",
        )

    detected_format = audio_format or _format_from_filename(file.filename) or "wav"

    effective_session_id = session_id or uuid4().hex

    try:
        chunk = AudioChunkMessage(
            session_id=effective_session_id,
            chunk_index=0,
            is_final_chunk=True,
            audio_bytes=audio_bytes,
            audio_format=detected_format,
            sample_rate=sample_rate,
            language=language,
        )
        event = await stt_service.process_chunk(chunk)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc
    except ProcessingError as exc:
        error_code = getattr(exc, "error_type", "processing_error").upper()
        return TranscriptEventMessage(
            session_id=effective_session_id,
            chunk_index=0,
            text="",
            is_partial=False,
            is_final=False,
            processing_ms=0,
            error_code=error_code,
            error_message=str(exc),
        )

    debug_store = request.app.state.debug_store
    debug_store.add_event(
        "transcription_final",
        session_id=event.session_id,
        chunk_index=event.chunk_index,
        processing_ms=event.processing_ms,
        via="http_upload",
    )
    return event


def _format_from_filename(filename: str | None) -> str | None:
    if not filename:
        return None
    suffix = Path(filename).suffix.strip(".").lower()
    return suffix or None
