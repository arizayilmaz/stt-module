import base64

import pytest
from pydantic import ValidationError

from app.models.messages import InputAudioMessage, OutputTextMessage


def test_input_audio_message_accepts_valid_payload() -> None:
    payload = InputAudioMessage(
        session_id="session-1",
        chunk_index=0,
        is_final_chunk=False,
        audio_b64=base64.b64encode(b"hello").decode("utf-8"),
        audio_format="wav",
        sample_rate=16000,
        language="tr",
    )

    assert payload.session_id == "session-1"
    assert payload.chunk_index == 0


def test_input_audio_message_rejects_invalid_base64() -> None:
    with pytest.raises(ValidationError):
        InputAudioMessage(
            session_id="session-1",
            chunk_index=0,
            is_final_chunk=False,
            audio_b64="not-base64",
            audio_format="wav",
            sample_rate=16000,
            language="tr",
        )


def test_output_text_message_contains_published_at() -> None:
    output = OutputTextMessage(
        session_id="session-1",
        chunk_index=1,
        text="real transcript",
        is_partial=True,
        is_final_chunk=False,
        processing_ms=12.5,
    )

    assert output.is_partial is True
    assert output.published_at.tzinfo is not None
