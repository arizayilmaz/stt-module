import asyncio
import audioop
import io
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
from threading import Lock
import wave

from app.core.logging import get_logger
from app.stt.base import SpeechToTextEngine
from app.stt.errors import NonRetryableProcessingError

logger = get_logger(__name__)


class WhisperCppSpeechToTextEngine(SpeechToTextEngine):
    def __init__(
        self,
        model_name: str = "tiny",
        model_path: str | None = None,
        threads: int = 4,
    ) -> None:
        self.model_name = model_name
        self.model_path = model_path
        self.threads = threads
        self._model = None
        self._model_lock = Lock()
        self._load_lock = asyncio.Lock()

    @property
    def model_source(self) -> str:
        return self.model_path or self.model_name

    async def preload(self) -> None:
        await self._ensure_model_loaded()

    async def _ensure_model_loaded(self) -> None:
        if self._model is not None:
            return

        async with self._load_lock:
            if self._model is not None:
                return
            await asyncio.to_thread(self._load_model_sync)

    def _load_model_sync(self) -> None:
        if self._model is not None:
            return

        with self._model_lock:
            if self._model is not None:
                return
            try:
                from pywhispercpp.model import Model
            except ImportError as exc:
                logger.exception(
                    "pywhispercpp import failed. Install dependencies with "
                    "'pip install -r requirements.txt'."
                )
                raise RuntimeError(
                    "STT engine dependency 'pywhispercpp' is missing. "
                    "Install it with 'pip install -r requirements.txt'."
                ) from exc

            logger.info(
                "Loading whisper.cpp model source=%s threads=%s",
                self.model_source,
                self.threads,
            )
            self._model = Model(
                self.model_source,
                n_threads=self.threads,
                redirect_whispercpp_logs_to=False,
            )

    async def transcribe(
        self,
        audio_bytes: bytes,
        audio_format: str,
        sample_rate: int,
        language: str | None = None,
    ) -> str:
        await self._ensure_model_loaded()
        return await asyncio.to_thread(
            self._transcribe_sync,
            audio_bytes,
            audio_format,
            language,
        )

    def _transcribe_sync(
        self,
        audio_bytes: bytes,
        audio_format: str,
        language: str | None,
    ) -> str:
        if self._model is None:
            raise RuntimeError("whisper.cpp model is not loaded.")

        normalized_audio_bytes, normalized_format = self._normalize_audio(
            audio_bytes=audio_bytes,
            audio_format=audio_format,
        )

        suffix = f".{normalized_format.lstrip('.') or 'wav'}"
        with NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(normalized_audio_bytes)
            temp_path = Path(temp_file.name)

        try:
            segments = self._model.transcribe(
                str(temp_path),
                language=language,
            )
            text = " ".join(segment.text.strip() for segment in segments if segment.text.strip())
            text = text.strip()
            if not text:
                raise RuntimeError("whisper.cpp returned empty transcript.")
            return text
        finally:
            temp_path.unlink(missing_ok=True)

    def _normalize_audio(self, audio_bytes: bytes, audio_format: str) -> tuple[bytes, str]:
        if audio_format.lower() != "wav":
            return self._convert_audio_with_ffmpeg(audio_bytes, audio_format), "wav"

        with wave.open(io.BytesIO(audio_bytes), "rb") as wav_reader:
            channels = wav_reader.getnchannels()
            sample_width = wav_reader.getsampwidth()
            frame_rate = wav_reader.getframerate()
            frame_count = wav_reader.getnframes()
            raw_frames = wav_reader.readframes(frame_count)

        if channels == 1 and sample_width == 2 and frame_rate == 16000:
            return audio_bytes, "wav"

        if sample_width != 2:
            raw_frames = audioop.lin2lin(raw_frames, sample_width, 2)
            sample_width = 2

        if channels == 2:
            raw_frames = audioop.tomono(raw_frames, sample_width, 0.5, 0.5)
            channels = 1
        elif channels > 2:
            raise RuntimeError("Only mono or stereo WAV files are supported.")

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

        logger.info("Normalized WAV audio to 16kHz mono PCM for transcription")
        return output_buffer.getvalue(), "wav"

    def _convert_audio_with_ffmpeg(self, audio_bytes: bytes, audio_format: str) -> bytes:
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            audio_format.lower(),
            "-i",
            "pipe:0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            "pipe:1",
        ]
        try:
            result = subprocess.run(
                command,
                input=audio_bytes,
                capture_output=True,
                check=True,
            )
        except FileNotFoundError as exc:
            raise NonRetryableProcessingError(
                "ffmpeg is required for non-WAV audio formats but was not found."
            ) from exc
        except subprocess.CalledProcessError as exc:
            stderr = exc.stderr.decode("utf-8", "ignore").strip()
            raise NonRetryableProcessingError(
                f"Failed to decode {audio_format} audio via ffmpeg: {stderr or 'unknown error'}"
            ) from exc

        logger.info("Converted %s audio to 16kHz mono WAV via ffmpeg", audio_format)
        return result.stdout
