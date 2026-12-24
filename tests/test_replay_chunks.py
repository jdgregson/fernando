from src.services.chat_history import collapse_replay


def test_replay_keeps_thought_and_message_ranges_separate():
    events = [chunk(text, i) for i, text in enumerate(["a", "b", "c", "d"])]
    for event in events[1:3]:
        event["params"]["update"]["sessionUpdate"] = "agent_thought_chunk"
    result = list(collapse_replay(events))
    assert result[0] == events[0]
    assert result[2] == events[3]
    assert result[1]["params"]["update"] == {
        "sessionUpdate": "agent_thought_chunk",
        "content": {"type": "text", "text": "bc"},
    }
    assert (result[1]["history_start"], result[1]["history_end"]) == (1, 3)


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
