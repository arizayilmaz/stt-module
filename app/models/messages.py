from datetime import datetime, timezone

from pydantic import BaseModel, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AudioChunkMessage(BaseModel):
    session_id: str = Field(..., min_length=1)
    chunk_index: int = Field(..., ge=0)
    is_final_chunk: bool = Field(default=False)
    audio_bytes: bytes = Field(...)
    audio_format: str = Field(default="wav", min_length=1)
    sample_rate: int = Field(default=16000, gt=0)
    language: str | None = Field(default=None, min_length=2)

    @field_validator("audio_format")
    @classmethod
    def normalize_audio_format(cls, value: str) -> str:
        return value.strip().lower()


class TranscriptEventMessage(BaseModel):
    session_id: str = Field(..., min_length=1)
    chunk_index: int = Field(..., ge=0)
    text: str = Field(default="")
    is_partial: bool = False
    is_final: bool = False
    processing_ms: float = Field(..., ge=0)
    error_code: str = ""
    error_message: str = ""
    created_at: datetime = Field(default_factory=utc_now)
