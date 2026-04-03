import asyncio
import audioop
import io
import json
import os
from pathlib import Path
import subprocess
import wave
from urllib import error as urllib_error
from urllib import request as urllib_request

from app.core.logging import get_logger, log_structured
from app.stt.base import SpeechToTextEngine
from app.stt.errors import (
    AudioDecodeError,
    EmptyAudioError,
    StartupValidationError,
    TranscriptionError,
    TransientProcessingError,
)

logger = get_logger(__name__)


class WhisperCppSpeechToTextEngine(SpeechToTextEngine):
    def __init__(
        self,
        model_name: str = "tiny",
        model_path: str | None = None,
        threads: int = 4,
        binary_path: str = "/opt/whisper.cpp/bin/whisper-server",
        server_host: str = "127.0.0.1",
        server_port: int = 8090,
        inference_path: str = "/inference",
        startup_timeout_seconds: int = 30,
        request_timeout_seconds: int = 120,
    ) -> None:
        self.model_name = model_name
        self.model_path = model_path or ""
        self.threads = threads
        self.binary_path = Path(binary_path)
        self.server_host = server_host
        self.server_port = server_port
        self.inference_path = inference_path
        self.startup_timeout_seconds = startup_timeout_seconds
        self.request_timeout_seconds = request_timeout_seconds
        self._server_process: subprocess.Popen[str] | None = None
        self._load_lock = asyncio.Lock()
        self._request_lock = asyncio.Lock()

    @property
    def model_source(self) -> str:
        return self.model_path or self.model_name

    @property
    def base_url(self) -> str:
        return f"http://{self.server_host}:{self.server_port}"

    async def preload(self) -> None:
        await self._ensure_server_started()

    async def shutdown(self) -> None:
        process = self._server_process
        if process is None:
            return

        if process.poll() is None:
            process.terminate()
            try:
                await asyncio.to_thread(process.wait, 10)
            except subprocess.TimeoutExpired:
                process.kill()
                await asyncio.to_thread(process.wait, 10)

        self._server_process = None
        log_structured(logger, level=20, event="whisper_server_stopped")

    async def transcribe(
        self,
        audio_bytes: bytes,
        audio_format: str,
        sample_rate: int,
        language: str | None = None,
    ) -> str:
        await self._ensure_server_started()

        normalized_audio_bytes, normalized_format = self._normalize_audio(
            audio_bytes=audio_bytes,
            audio_format=audio_format,
        )
        if not normalized_audio_bytes:
            raise EmptyAudioError("Audio payload became empty after normalization.")

        async with self._request_lock:
            response_payload = await asyncio.to_thread(
                self._post_inference_request,
                normalized_audio_bytes,
                normalized_format,
                language,
            )

        text = (response_payload.get("text") or "").strip()
        if not text:
            raise TranscriptionError("whisper.cpp returned an empty transcript.")
        return text

    async def _ensure_server_started(self) -> None:
        if self._server_process and self._server_process.poll() is None:
            return

        async with self._load_lock:
            if self._server_process and self._server_process.poll() is None:
                return
            await asyncio.to_thread(self._start_server_sync)
            await self._wait_until_ready()

    def _start_server_sync(self) -> None:
        self._validate_startup_requirements()

        command = [
            str(self.binary_path),
            "--host",
            self.server_host,
            "--port",
            str(self.server_port),
            "--inference-path",
            self.inference_path,
            "-m",
            self.model_path,
            "-t",
            str(self.threads),
            "-nt",
            "--convert",
        ]

        log_structured(
            logger,
            level=20,
            event="whisper_server_starting",
            binary_path=str(self.binary_path),
            model_path=self.model_path,
            host=self.server_host,
            port=self.server_port,
        )
        self._server_process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    async def _wait_until_ready(self) -> None:
        deadline = asyncio.get_running_loop().time() + self.startup_timeout_seconds

        while asyncio.get_running_loop().time() < deadline:
            process = self._server_process
            if process is None:
                break

            if process.poll() is not None:
                raise StartupValidationError(
                    "whisper.cpp server process exited during startup. "
                    f"binary={self.binary_path} model={self.model_path}"
                )

            try:
                await asyncio.to_thread(self._probe_server)
                log_structured(
                    logger,
                    level=20,
                    event="whisper_server_ready",
                    base_url=self.base_url,
                    inference_path=self.inference_path,
                )
                return
            except OSError:
                await asyncio.sleep(0.5)

        raise StartupValidationError(
            "whisper.cpp server did not become ready before timeout. "
            f"base_url={self.base_url} timeout_seconds={self.startup_timeout_seconds}"
        )

    def _probe_server(self) -> None:
        with urllib_request.urlopen(self.base_url, timeout=3) as response:
            if response.status >= 400:
                raise OSError(f"whisper.cpp server probe failed with status={response.status}")

    def _validate_startup_requirements(self) -> None:
        if not self.binary_path.exists():
            raise StartupValidationError(
                f"whisper.cpp binary not found at '{self.binary_path}'."
            )
        if not self.binary_path.is_file():
            raise StartupValidationError(
                f"whisper.cpp binary path '{self.binary_path}' is not a file."
            )
        if not os.access(self.binary_path, os.X_OK):
            raise StartupValidationError(
                f"whisper.cpp binary at '{self.binary_path}' is not executable."
            )
        if not self.model_path:
            raise StartupValidationError("STT model path is empty.")

        model_path = Path(self.model_path)
        if not model_path.exists():
            raise StartupValidationError(
                f"whisper.cpp model file not found at '{model_path}'."
            )
        if not model_path.is_file():
            raise StartupValidationError(
                f"whisper.cpp model path '{model_path}' is not a file."
            )

    def _post_inference_request(
        self,
        audio_bytes: bytes,
        audio_format: str,
        language: str | None,
    ) -> dict:
        boundary = "----stt-module-boundary"
        body = self._build_multipart_body(
            boundary=boundary,
            audio_bytes=audio_bytes,
            audio_format=audio_format,
            language=language,
        )
        request = urllib_request.Request(
            url=f"{self.base_url}{self.inference_path}",
            data=body,
            method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Accept": "application/json",
            },
        )

        try:
            with urllib_request.urlopen(
                request,
                timeout=self.request_timeout_seconds,
            ) as response:
                response_text = response.read().decode("utf-8")
        except urllib_error.HTTPError as exc:
            response_text = exc.read().decode("utf-8", "ignore")
            if 400 <= exc.code < 500:
                raise TranscriptionError(
                    f"whisper.cpp inference rejected the request: status={exc.code} body={response_text}"
                ) from exc
            raise TransientProcessingError(
                f"whisper.cpp inference request failed: status={exc.code} body={response_text}"
            ) from exc
        except urllib_error.URLError as exc:
            raise TransientProcessingError(
                f"whisper.cpp server is unavailable: {exc.reason}"
            ) from exc

        try:
            payload = json.loads(response_text)
        except json.JSONDecodeError as exc:
            raise TranscriptionError("whisper.cpp returned invalid JSON.") from exc

        return payload

    @staticmethod
    def _build_multipart_body(
        boundary: str,
        audio_bytes: bytes,
        audio_format: str,
        language: str | None,
    ) -> bytes:
        parts: list[bytes] = []

        def add_text_field(name: str, value: str) -> None:
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                    f"{value}\r\n"
                ).encode("utf-8")
            )

        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="audio.{audio_format}"\r\n'
                f"Content-Type: audio/{audio_format}\r\n\r\n"
            ).encode("utf-8")
            + audio_bytes
            + b"\r\n"
        )
        add_text_field("response_format", "json")
        if language:
            add_text_field("language", language)

        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        return b"".join(parts)

    def _normalize_audio(self, audio_bytes: bytes, audio_format: str) -> tuple[bytes, str]:
        if not audio_bytes:
            raise EmptyAudioError("Audio payload is empty or 0 bytes.")

        if audio_format.lower() != "wav":
            return audio_bytes, audio_format.lower()

        try:
            with wave.open(io.BytesIO(audio_bytes), "rb") as wav_reader:
                channels = wav_reader.getnchannels()
                sample_width = wav_reader.getsampwidth()
                frame_rate = wav_reader.getframerate()
                frame_count = wav_reader.getnframes()
                raw_frames = wav_reader.readframes(frame_count)
        except wave.Error as exc:
            raise AudioDecodeError(f"Failed to decode WAV audio: {exc}") from exc

        if frame_count == 0 or not raw_frames:
            raise EmptyAudioError("WAV audio contains no frames.")

        if sample_width != 2:
            raw_frames = audioop.lin2lin(raw_frames, sample_width, 2)
            sample_width = 2

        if channels == 2:
            raw_frames = audioop.tomono(raw_frames, sample_width, 0.5, 0.5)
            channels = 1
        elif channels > 2:
            raise AudioDecodeError("Only mono or stereo WAV files are supported.")

        if frame_rate != 16000:
            raw_frames, _ = audioop.ratecv(
                raw_frames,
                sample_width,
                channels,
                frame_rate,
                16000,
                None,
            )
            frame_rate = 16000

        output_buffer = io.BytesIO()
        with wave.open(output_buffer, "wb") as wav_writer:
            wav_writer.setnchannels(channels)
            wav_writer.setsampwidth(sample_width)
            wav_writer.setframerate(frame_rate)
            wav_writer.writeframes(raw_frames)

        return output_buffer.getvalue(), "wav"
