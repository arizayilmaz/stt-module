import base64
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class InputAudioMessage(BaseModel):
    session_id: str = Field(..., min_length=1)
    chunk_index: int = Field(..., ge=0)
    is_final_chunk: bool = Field(default=False)
    audio_b64: str = Field(..., min_length=1)
    audio_format: str = Field(default="wav", min_length=1)
    sample_rate: int = Field(default=16000, gt=0)
    language: str | None = Field(default=None, min_length=2)

    @field_validator("audio_b64")
    @classmethod
    def validate_audio_b64(cls, value: str) -> str:
        base64.b64decode(value, validate=True)
        return value


class OutputTextMessage(BaseModel):
    session_id: str = Field(..., min_length=1)
    chunk_index: int = Field(..., ge=0)
    text: str = Field(..., min_length=1)
    is_partial: bool
    is_final_chunk: bool
    processing_ms: float = Field(..., ge=0)
    published_at: datetime = Field(default_factory=utc_now)


class ErrorQueueMessage(BaseModel):
    session_id: str | None = None
    chunk_index: int | None = Field(default=None, ge=0)
    error_type: str = Field(..., min_length=1)
    error_message: str = Field(..., min_length=1)
    event_type: str = Field(..., min_length=1)
    source_queue: str = Field(..., min_length=1)
    original_payload: dict[str, Any] | None = None
    raw_body: str | None = None
    failed_at: datetime = Field(default_factory=utc_now)
