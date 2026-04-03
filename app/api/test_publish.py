import base64
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import ValidationError

from app.core.logging import get_logger, log_structured
from app.models.messages import InputAudioMessage

router = APIRouter(prefix="/test", tags=["test"])
logger = get_logger(__name__)
SUPPORTED_WAV_CONTENT_TYPES = {
    "audio/wav",
    "audio/wave",
    "audio/x-wav",
    "audio/vnd.wave",
}


def _debug_store(request: Request):
    return getattr(request.app.state, "debug_store", None)


def _record_unsupported_media_type(
    request: Request,
    *,
    filename: str | None,
    content_type: str | None,
    provided_audio_format: str | None,
    detected_extension: str | None,
) -> None:
    debug_store = _debug_store(request)
    if debug_store is None:
        return
    debug_store.add_error_event(
        event_type="unsupported_media_type",
        payload={
            "error_type": "unsupported_media_type",
            "error_message": "Only wav uploads are supported.",
            "filename": filename,
            "content_type": content_type,
            "audio_format": provided_audio_format,
            "detected_extension": detected_extension,
        },
    )


def _validate_wav_upload(
    request: Request,
    *,
    file: UploadFile,
    audio_format: str | None,
) -> str:
    filename = file.filename or ""
    detected_extension = Path(filename).suffix.lstrip(".").lower() or None
    provided_audio_format = audio_format.strip().lower() if audio_format else None
    content_type = (file.content_type or "").lower() or None

    explicit_non_wav = any(
        candidate is not None and candidate != "wav"
        for candidate in (detected_extension, provided_audio_format)
    )
    has_wav_hint = (
        detected_extension == "wav"
        or provided_audio_format == "wav"
        or content_type in SUPPORTED_WAV_CONTENT_TYPES
    )
    unsupported_content_type = (
        content_type is not None
        and content_type not in SUPPORTED_WAV_CONTENT_TYPES
        and content_type != "application/octet-stream"
    )

    if explicit_non_wav or unsupported_content_type or not has_wav_hint:
        _record_unsupported_media_type(
            request,
            filename=filename or None,
            content_type=content_type,
            provided_audio_format=provided_audio_format,
            detected_extension=detected_extension,
        )
        raise HTTPException(status_code=415, detail="Only wav files are supported.")

    return "wav"


async def build_input_audio_message(
    request: Request,
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    chunk_index: int = Form(default=0),
    is_final_chunk: bool = Form(default=False),
    audio_format: str | None = Form(default=None),
    sample_rate: int = Form(default=16000),
    language: str | None = Form(default=None),
) -> tuple[InputAudioMessage, int]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="File name is required.")

    resolved_audio_format = _validate_wav_upload(
        request,
        file=file,
        audio_format=audio_format,
    )

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        message = InputAudioMessage(
            session_id=session_id or uuid4().hex,
            chunk_index=chunk_index,
            is_final_chunk=is_final_chunk,
            audio_b64=base64.b64encode(file_bytes).decode("utf-8"),
            audio_format=resolved_audio_format,
            sample_rate=sample_rate,
            language=language,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc

    return message, len(file_bytes)


@router.post("/publish-audio")
async def publish_audio_to_input_queue(
    request: Request,
    payload: tuple[InputAudioMessage, int] = Depends(build_input_audio_message),
) -> dict:
    message, file_size = payload

    try:
        await request.app.state.input_publisher.publish_json(message)
    except Exception as exc:
        log_structured(
            logger,
            level=40,
            event="publish_error",
            session_id=message.session_id,
            chunk_index=message.chunk_index,
            error_type="input_publish_error",
            error_message=str(exc),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to publish audio to input queue.",
        ) from exc

    log_structured(
        logger,
        level=20,
        event="input_published",
        session_id=message.session_id,
        chunk_index=message.chunk_index,
        queue_name=request.app.state.settings.input_queue_name,
        file_size=file_size,
    )

    return {
        "published": True,
        "session_id": message.session_id,
        "chunk_index": message.chunk_index,
        "queue_name": request.app.state.settings.input_queue_name,
        "file_size": file_size,
    }
