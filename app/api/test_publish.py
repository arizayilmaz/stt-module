import base64
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import ValidationError

from app.core.logging import get_logger
from app.models.messages import InputAudioMessage

router = APIRouter(prefix="/test", tags=["test"])
logger = get_logger(__name__)


async def build_input_audio_message(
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

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    resolved_audio_format = audio_format or Path(file.filename).suffix.lstrip(".") or "wav"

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
        logger.exception(
            "Failed to publish test audio session_id=%s chunk_index=%s",
            message.session_id,
            message.chunk_index,
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to publish audio to input queue.",
        ) from exc

    return {
        "published": True,
        "session_id": message.session_id,
        "chunk_index": message.chunk_index,
        "queue_name": request.app.state.settings.input_queue_name,
        "file_size": file_size,
    }
