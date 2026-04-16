from fastapi.testclient import TestClient

from app.core.debug_store import DebugEventStore
from app.main import create_debug_app
from app.stt.service import SpeechToTextService


class StubEngine:
    async def preload(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def transcribe(
        self,
        audio_bytes: bytes,
        audio_format: str,
        sample_rate: int,
        language: str | None = None,
    ) -> str:
        return f"http transcript from {len(audio_bytes)} bytes"


def create_client() -> TestClient:
    stt_service = SpeechToTextService(
        engine=StubEngine(),
        supported_audio_formats={"wav"},
    )
    app = create_debug_app(
        debug_store=DebugEventStore(max_records=10),
        stt_service=stt_service,
    )
    return TestClient(app)


def test_recognize_audio_file_returns_final_transcript() -> None:
    client = create_client()

    response = client.post(
        "/test/recognize-audio",
        files={"file": ("sample.wav", b"audio", "audio/wav")},
        data={"language": "en"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "http transcript from 5 bytes"
    assert body["is_final"] is True
    assert body["error_code"] == ""


def test_recognize_audio_file_rejects_unsupported_format() -> None:
    client = create_client()

    response = client.post(
        "/test/recognize-audio",
        files={"file": ("sample.mp4", b"audio", "video/mp4")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["error_code"] == "UNSUPPORTED_MEDIA_TYPE"
