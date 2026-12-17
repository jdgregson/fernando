import hashlib
import json

from src.services import chat_history


def _serialize(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _integer(value, name, minimum, maximum=None):
    if (
        type(value) is not int
        or value < minimum
        or (maximum is not None and value > maximum)
    ):
        raise ValueError(f"Invalid {name}")
    return value


def _calls(session_id):
    session_id = session_id.removeprefix("chat:")
    if (
        chat_history.is_deleted(session_id)
        or not chat_history.path_for(session_id).is_file()
    ):
        raise ValueError("Session history not found")
    calls = {}
    active = {}
    turn = -1
    for index, event in enumerate(chat_history.load(session_id)):
        if event.get("type") in ("user_prompt", "continuation"):
            turn += 1
            active = {}
        if event.get("method") != "session/update":
            continue
        update = event.get("params", {}).get("update") or {}
        if update.get("sessionUpdate") not in ("tool_call", "tool_call_update"):
            continue
        call_id = update.get("toolCallId")
        if not call_id:
            continue
        if call_id not in active:
            active[call_id] = index
            calls[index] = {
                "event_id": index,
                "turn_index": turn,
                "tool_call_id": call_id,
                "state": {},
                "events": [],
            }
        call = calls[active[call_id]]
        call["state"].update(update)
        call["events"].append({"event_index": index, "event": event})
    return session_id, calls


def _payload(call, part):
    state = call["state"]
    inputs = {key: state[key] for key in ("rawInput",) if key in state}
    outputs = {key: state[key] for key in ("rawOutput", "content") if key in state}
    return {
        "inputs": inputs,
        "outputs": outputs,
        "both": {"inputs": inputs, "outputs": outputs},
        "events": call["events"],
    }[part]


def list_tools(
    session_id,
    turn_start=0,
    turn_end=None,
    tool_name=None,
    query=None,
    status=None,
    offset=0,
    limit=20,
):
    _integer(turn_start, "turn_start", 0)
    if turn_end is not None:
        _integer(turn_end, "turn_end", turn_start)
    _integer(offset, "offset", 0)
    _integer(limit, "limit", 1, 100)
    session_id, calls = _calls(session_id)
    matches = []
    for call in calls.values():
        if call["turn_index"] < turn_start or (
            turn_end is not None and call["turn_index"] > turn_end
        ):
            continue
        state = call["state"]
        raw_input = state.get("rawInput")
        invoked_name = raw_input.get("name") if isinstance(raw_input, dict) else None
        if tool_name is not None and tool_name not in (
            state.get("title"),
            invoked_name,
        ):
            continue
        if status is not None and state.get("status") != status:
            continue
        if (
            query is not None
            and query.casefold() not in _serialize(call["events"]).casefold()
        ):
            continue
        matches.append(
            {
                "event_id": call["event_id"],
                "turn_index": call["turn_index"],
                "tool_call_id": call["tool_call_id"],
                "tool_name": state.get("title"),
                "invoked_name": invoked_name,
                "status": state.get("status"),
                "input_chars": len(_serialize(_payload(call, "inputs"))),
                "output_chars": len(_serialize(_payload(call, "outputs"))),
                "event_count": len(call["events"]),
            }
        )
    end = offset + limit
    return {
        "session_id": session_id,
        "calls": matches[offset:end],
        "total": len(matches),
        "next_offset": end if end < len(matches) else None,
    }


def get_tool(session_id, event_id, part="both", offset=0, limit=12000, revision=None):
    _integer(event_id, "event_id", 0)
    _integer(offset, "offset", 0)
    _integer(limit, "limit", 1, 50000)
    if part not in ("inputs", "outputs", "both", "events"):
        raise ValueError("Invalid part")
    if offset and not revision:
        raise ValueError("Pagination requires the revision returned by the first page")
    session_id, calls = _calls(session_id)
    if event_id not in calls:
        raise ValueError("Tool event ID not found; use list_conversation_tools")
    call = calls[event_id]
    text = _serialize(_payload(call, part))
    current_revision = hashlib.sha256(text.encode()).hexdigest()
    if revision is not None and revision != current_revision:
        raise ValueError(
            "Tool content changed; restart retrieval at offset 0 without a revision"
        )
    if offset > len(text):
        raise ValueError("Offset exceeds content length")
    end = min(offset + limit, len(text))
    return {
        "session_id": session_id,
        "event_id": event_id,
        "turn_index": call["turn_index"],
        "tool_call_id": call["tool_call_id"],
        "part": part,
        "revision": current_revision,
        "encoding": "json",
        "offset": offset,
        "total_chars": len(text),
        "content": text[offset:end],
        "next_offset": end if end < len(text) else None,
    }
