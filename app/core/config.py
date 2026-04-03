from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    app_name: str = Field(default="stt-worker-module")
    rabbit_url: str = Field(default="amqp://guest:guest@localhost:5672/")
    rabbit_management_url: str = Field(default="http://localhost:15672")
    rabbit_connect_max_attempts: int = Field(default=20, ge=1, le=120)
    rabbit_connect_retry_delay_seconds: int = Field(default=3, ge=1, le=30)
    input_queue_name: str = Field(default="stt.input")
    output_queue_name: str = Field(default="stt.output")
    error_queue_name: str = Field(default="stt.error")
    prefetch_count: int = Field(default=1, ge=1)
    debug_max_records: int = Field(default=100, ge=1, le=1000)
    debug_store_path: str = Field(default=str(PROJECT_ROOT / "debug_recent.json"))
    stt_model_name: str = Field(default="tiny")
    stt_model_path: str = Field(default="/opt/whisper.cpp/models/ggml-tiny.bin")
    whisper_cpp_binary_path: str = Field(default="/opt/whisper.cpp/bin/whisper-server")
    whisper_cpp_threads: int = Field(default=4, ge=1)
    whisper_cpp_server_host: str = Field(default="127.0.0.1")
    whisper_cpp_server_port: int = Field(default=8090, ge=1, le=65535)
    whisper_cpp_inference_path: str = Field(default="/inference")
    whisper_cpp_startup_timeout_seconds: int = Field(default=30, ge=1, le=300)
    whisper_cpp_request_timeout_seconds: int = Field(default=120, ge=1, le=900)
    max_transient_retries: int = Field(default=2, ge=0, le=10)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
