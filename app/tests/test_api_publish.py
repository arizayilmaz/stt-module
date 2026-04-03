from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.test_publish import router as publish_router
from app.core.debug_store import DebugEventStore


class StubPublisher:
    def __init__(self) -> None:
        self.published_messages = []

    async def publish_json(self, payload) -> None:
        self.published_messages.append(payload)


class StubSettings:
    input_queue_name = "stt.input"


def create_test_client(tmp_path):
    app = FastAPI()
    app.include_router(publish_router)
    app.state.input_publisher = StubPublisher()
    app.state.settings = StubSettings()
    app.state.debug_store = DebugEventStore(
        max_records=10,
        storage_path=str(tmp_path / "debug_recent.json"),
    )
    return TestClient(app), app.state.input_publisher, app.state.debug_store


def test_publish_audio_rejects_unsupported_media_type(tmp_path) -> None:
    client, publisher, debug_store = create_test_client(tmp_path)

    response = client.post(
        "/test/publish-audio",
        files={"file": ("sample.mp3", b"fake-mp3", "audio/mpeg")},
    )

    assert response.status_code == 415
    assert publisher.published_messages == []
    assert debug_store.recent()[0]["event_type"] == "unsupported_media_type"


def test_publish_audio_rejects_empty_file(tmp_path) -> None:
    client, publisher, _ = create_test_client(tmp_path)

    response = client.post(
        "/test/publish-audio",
        files={"file": ("empty.wav", b"", "audio/wav")},
    )

    assert response.status_code == 400
    assert publisher.published_messages == []


def test_publish_audio_accepts_wav_file(tmp_path) -> None:
    client, publisher, _ = create_test_client(tmp_path)

    response = client.post(
        "/test/publish-audio",
        files={"file": ("sample.wav", b"RIFF....WAVE", "audio/wav")},
    )

    assert response.status_code == 200
    assert response.json()["published"] is True
    assert len(publisher.published_messages) == 1
    assert publisher.published_messages[0].audio_format == "wav"
