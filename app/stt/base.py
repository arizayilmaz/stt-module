from typing import Protocol


class SpeechToTextEngine(Protocol):
    async def preload(self) -> None:
        ...

    async def shutdown(self) -> None:
        ...

    async def transcribe(
        self,
        audio_bytes: bytes,
        audio_format: str,
        sample_rate: int,
        language: str | None = None,
    ) -> str:
        ...
