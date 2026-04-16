from app.core.debug_store import DebugEventStore


def test_debug_store_keeps_recent_events_in_memory() -> None:
    debug_store = DebugEventStore(max_records=2)

    debug_store.add_event("stream_started", session_id="s1")
    debug_store.add_event("chunk_received", session_id="s1", chunk_index=0)
    debug_store.add_event("transcription_partial", session_id="s1", chunk_index=0)

    events = debug_store.recent()

    assert len(events) == 2
    assert events[0]["event_type"] == "transcription_partial"
    assert events[1]["event_type"] == "chunk_received"
