class ProcessingError(Exception):
    error_type = "processing_error"
    event_type = "invalid_message"


class NonRetryableProcessingError(ProcessingError):
    """Raised when the message payload is invalid for STT and should be dropped."""

    error_type = "non_retryable_processing_error"
    event_type = "invalid_message"


class UnsupportedAudioFormatError(NonRetryableProcessingError):
    error_type = "unsupported_media_type"
    event_type = "invalid_message"


class EmptyAudioError(NonRetryableProcessingError):
    error_type = "empty_audio"
    event_type = "empty_audio"


class MissingAudioPayloadError(NonRetryableProcessingError):
    error_type = "invalid_message"
    event_type = "invalid_message"


class AudioDecodeError(NonRetryableProcessingError):
    error_type = "decode_error"
    event_type = "invalid_message"


class TranscriptionError(NonRetryableProcessingError):
    error_type = "transcription_error"
    event_type = "transcription_error"


class TransientProcessingError(ProcessingError):
    error_type = "transient_processing_error"
    event_type = "transcription_error"


class StartupValidationError(RuntimeError):
    """Raised when whisper.cpp subprocess prerequisites are missing."""
