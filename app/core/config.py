from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    app_name: str = Field(default="stt-grpc-module")
    grpc_host: str = Field(default="0.0.0.0")
    grpc_port: int = Field(default=50051, ge=1, le=65535)
    http_host: str = Field(default="0.0.0.0")
    http_port: int = Field(default=8000, ge=1, le=65535)
    max_concurrent_streams: int = Field(default=8, ge=1, le=100)
    stream_acquire_timeout_seconds: float = Field(default=1.0, gt=0, le=30)
    max_chunk_bytes: int = Field(default=1024 * 1024, ge=1)
    supported_audio_formats: str = Field(default="wav,mp3,m4a,webm,ogg,flac")
    debug_max_records: int = Field(default=100, ge=1, le=1000)
    stt_model_name: str = Field(default="tiny")
    stt_model_path: str = Field(default="/opt/whisper.cpp/models/ggml-tiny.bin")
    whisper_cpp_binary_path: str = Field(default="/opt/whisper.cpp/bin/whisper-server")
    whisper_cpp_threads: int = Field(default=4, ge=1)
    whisper_cpp_server_host: str = Field(default="127.0.0.1")
    whisper_cpp_server_port: int = Field(default=8090, ge=1, le=65535)
    whisper_cpp_inference_path: str = Field(default="/inference")
    whisper_cpp_startup_timeout_seconds: int = Field(default=30, ge=1, le=300)
    whisper_cpp_request_timeout_seconds: int = Field(default=120, ge=1, le=900)

    @property
    def supported_audio_format_set(self) -> set[str]:
        return {
            item.strip().lower()
            for item in self.supported_audio_formats.split(",")
            if item.strip()
        }

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
