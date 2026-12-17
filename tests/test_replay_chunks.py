from src.services.chat_history import collapse_replay


def chunk(text, start, **attrs):
    return {
        "method": "session/update",
        "params": {
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": text},
            }
        },
        "history_start": start,
        "history_end": start + 1,
        **attrs,
    }


def test_reconnect_ranges_and_metadata_stop_at_non_text_events():
    boundary = {
        "type": "user_prompt",
        "text": "next",
        "history_start": 54,
        "history_end": 55,
    }
    events = [
        chunk("hello", 51, ts=100),
        chunk(" world", 52, model="first", ts=101),
        chunk("", 53, model="other"),
        boundary,
        chunk("reply", 55),
    ]
    assert list(collapse_replay(iter(events))) == [
        chunk("hello world", 51, history_end=54, ts=100, model="first"),
        boundary,
        chunk("reply", 55),
    ]
