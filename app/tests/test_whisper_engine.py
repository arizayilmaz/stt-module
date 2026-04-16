import pytest

from app.stt.whisper_engine import WhisperCppSpeechToTextEngine


class FakeProcess:
    def poll(self):
        return None


class CountingWhisperEngine(WhisperCppSpeechToTextEngine):
    def __init__(self) -> None:
        super().__init__(
            model_path="/tmp/model.bin",
            binary_path="/tmp/whisper-server",
        )
        self.start_count = 0

    def _start_server_sync(self) -> None:
        self.start_count += 1
        self._server_process = FakeProcess()

    async def _wait_until_ready(self) -> None:
        return None


@pytest.mark.asyncio
async def test_whisper_server_is_started_once_and_reused() -> None:
    engine = CountingWhisperEngine()

    await engine._ensure_server_started()
    await engine._ensure_server_started()

    assert engine.start_count == 1
