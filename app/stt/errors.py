class NonRetryableProcessingError(Exception):
    """Raised when the message payload is invalid for STT and should be dropped."""
