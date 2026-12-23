import json
import os
import re
import tempfile
import time
from copy import deepcopy
from contextlib import ExitStack
from pathlib import Path

from src.services import chat_history as history
from src.services.provider_profiles import require
from src.services.providers.kiro_sessions import SESSIONS_DIR


def replace_file(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def encode(events):
    return b"".join((json.dumps(e) + "\n").encode() for e in events)


def preserve_forks(session, changes):
    for path in history.HISTORY_DIR.glob("*.jsonl"):
        ref = history.reference(path.stem)
        if not ref or ref["session_id"] != session.id:
            continue
        frozen = ref.setdefault("overrides", {})
        additions = {
            str(i): session.history[i]
            for i in changes
            if i < ref["event_count"] and str(i) not in frozen
        }
        if additions:
            frozen.update(additions)
            local = history.read_local(path.stem)
            local[0] = ref
            replace_file(path, encode(local))


def output_slot(container, key):
    value = container[key]
    if isinstance(value, str):
        return container, key
    if isinstance(value, dict):
        if isinstance(value.get("output"), str):
            return value, "output"
        if "items" in value:
            value = value["items"]
        elif "content" in value:
            value = value["content"]
    if isinstance(value, list):
        blocks = [
            b
            for b in value
            if isinstance(b, dict)
            and any(k in b for k in ("Json", "Text", "text", "data"))
        ]
        if len(blocks) == 1:
            block = blocks[0]
            for field in ("Json", "Text", "text", "data"):
                if field in block:
                    return output_slot(block, field)
    raise ValueError("Expected a single text result")


def tool_plan(event, edit):
    updated = deepcopy(event)
    u = updated["params"]["update"]
    field = edit["field"]
    if u.get("sessionUpdate") not in ("tool_call", "tool_call_update") or not u.get(
        "toolCallId"
    ):
        raise ValueError("Invalid tool call")
    text = edit["text"]
    if field == "rawInput":
        parent, key = u, field
        value = json.loads(text)
        if not isinstance(value, dict) or not isinstance(u.get(field), dict):
            raise ValueError("Tool input must be a JSON object")
        original = json.loads(edit["original"])
    else:
        output = u.get(field)
        if (
            isinstance(output, dict)
            and output.keys() == {"metadata"}
            and u.get("status") == "completed"
        ):
            blocks = [
                block["content"]
                for block in u.get("content", [])
                if block.get("type") == "content"
                and block.get("content", {}).get("type") == "text"
            ]
            if len(blocks) != 1:
                raise ValueError("Expected a single text result")
            parent, key = blocks[0], "text"
        else:
            parent, key = output_slot(u, field)
        original = edit["original"]
        value = text
    if parent[key] != original:
        raise ValueError("Tool call changed. Reload before editing.")
    parent[key] = value
    if field == "rawOutput":
        for block in u.get("content") or []:
            content = block.get("content", {})
            if content.get("type") == "text" and content.get("text") == original:
                content["text"] = text
    return (u["toolCallId"], field), original, value, {edit["start"]: updated}


def plan(events, edit):
    start, end = edit.get("start"), edit.get("end")
    text = edit.get("text")
    if (
        type(start) is not int
        or type(end) is not int
        or not 0 <= start <= end < len(events)
        or not isinstance(text, str)
        or not text.strip()
    ):
        raise ValueError("Invalid edit")
    event = events[start]
    if start == end and edit.get("field") in ("rawInput", "rawOutput"):
        return tool_plan(event, edit)
    changes = {}
    if event.get("type") == "user_prompt" and start == end:
        role = "user"
        old = event["text"]
        prefix = re.match(r"^\[Pane context:.*\]\n", old)
        text = (prefix[0] if prefix else "") + text
        changes[start] = dict(event, text=text)
    else:
        role = "assistant"
        old = ""
        for i in range(start, end + 1):
            e = events[i]
            update = e.get("params", {}).get("update", {})
            if (
                update.get("sessionUpdate") != "agent_message_chunk"
                or update["content"]["type"] != "text"
            ):
                continue
            content = update["content"]
            old += content["text"]
            updated = dict(
                update, content=dict(content, text=text if i == start else "")
            )
            changes[i] = dict(e, params=dict(e["params"], update=updated))
        if start not in changes or end not in changes:
            raise ValueError("Invalid response")
    if not old or old != edit.get("original"):
        raise ValueError("Message changed. Reload before editing.")
    return role, old, text, changes


def native_file(session):
    sid = session.acp_session_id
    if not re.fullmatch("[a-zA-Z0-9_-]+", sid):
        raise ValueError("Invalid native session ID")
    if session.backend == "kiro":
        return Path(SESSIONS_DIR) / (sid + ".jsonl")
    if session.backend == "bedrock":
        from src.services.providers.bedrock import history_path

        return history_path(sid)
    if session.backend == "claude-code":
        home = Path(require(session.profile_id, session.backend)["data_home"])
        (path,) = (home / "projects").glob("*/" + sid + ".jsonl")
        return path
    raise ValueError("Unknown provider")


def parts(records, backend, role):
    for record in records:
        if backend == "bedrock":
            if record["role"] == role:
                for part in record["content"]:
                    if "text" in part:
                        yield part, "text"
        elif backend == "opencode":
            if record["type"] == role == "user":
                yield record, "text"
            elif record["type"] == role == "assistant":
                for part in record["content"]:
                    if part["type"] == "text":
                        yield part, "text"
        elif backend == "kiro":
            if record["kind"] == ("Prompt" if role == "user" else "AssistantMessage"):
                for part in record["data"]["content"]:
                    if part["kind"] == "text":
                        yield part, "data"
        elif record.get("type") == role and "message" in record:
            msg = record["message"]
            if isinstance(msg["content"], str):
                yield msg, "content"
            else:
                for part in msg["content"]:
                    if part["type"] == "text":
                        yield part, "text"


def tool_parts(records, backend, role):
    call_id, field = role
    incoming = field == "rawInput"
    for record in records:
        if backend == "bedrock":
            for part in record["content"]:
                block = part.get("toolUse" if incoming else "toolResult")
                if block and block["toolUseId"] == call_id:
                    yield None, block, "input" if incoming else "content"
        elif backend == "opencode":
            if record["type"] != "assistant":
                continue
            for part in record["content"]:
                if part["type"] == "tool" and part["id"] == call_id:
                    yield part, part["state"], "input" if incoming else "content"
        elif backend == "kiro":
            if record["kind"] != ("AssistantMessage" if incoming else "ToolResults"):
                continue
            for block in record["data"]["content"]:
                if block["kind"] != ("toolUse" if incoming else "toolResult"):
                    continue
                data = block["data"]
                if data["toolUseId"] == call_id:
                    yield None, data, "input" if incoming else "content"
        else:
            content = record.get("message", {}).get("content")
            if isinstance(content, list):
                for block in content:
                    if (
                        incoming
                        and block["type"] == "tool_use"
                        and block["id"] == call_id
                    ):
                        yield None, block, "input"
                    if (
                        not incoming
                        and block["type"] == "tool_result"
                        and block["tool_use_id"] == call_id
                    ):
                        yield None, block, "content"


def edit_record(session, records, role, old, text):
    if isinstance(role, tuple):
        matches = list(tool_parts(records, session.backend, role))
    else:
        matches = [
            (p, p, k) for p, k in parts(records, session.backend, role) if p[k] == old
        ]
    if len(matches) != 1:
        raise ValueError(
            "Could not uniquely match this message in the provider history."
        )
    _, parent, key = matches[0]
    if isinstance(role, tuple) and role[1] == "rawOutput":
        parent, key = output_slot(parent, key)
    if parent[key] != old:
        raise ValueError("Provider tool data differs from the transcript")
    parent[key] = text


def edit_native(session, plans, rollback):
    if session.backend == "opencode":
        from src.services.provider_profiles import environment
        from src.services.providers.opencode_history import patch_unloaded_history

        database = environment(session.profile_id)["OPENCODE_DB"]
        before = session.provider.messages(session)
        records = deepcopy(before)
    else:
        path = native_file(session)
        raw = path.read_bytes()
        records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    for plan in plans:
        edit_record(session, records, *plan)
    if session.backend == "opencode":
        patch_unloaded_history(database, session.acp_session_id, before, records)
        rollback.callback(
            patch_unloaded_history, database, session.acp_session_id, records, before
        )
    else:
        replace_file(path, encode(records))
        rollback.callback(replace_file, path, raw)


def save(session, edits):
    session._save_history()
    staged = session.history.copy()
    plans = []
    changes = {}
    seen = set()
    now = time.time()
    for edit in edits:
        role, old, text, updates = plan(staged, edit)
        for i, event in updates.items():
            if (i, role) in seen or (i in changes and not isinstance(role, tuple)):
                raise ValueError("Overlapping edits")
            seen.add((i, role))
            staged[i] = changes[i] = event
        plans.append((role, old, text))
        first = updates[min(updates)]
        first["revisions"] = [
            *first.get("revisions", []),
            {
                "ts": now,
                "previous": old,
                "session_id": session.id,
                **({"field": role[1]} if isinstance(role, tuple) else {}),
            },
        ]
    with ExitStack() as rollback:
        edit_native(session, plans, rollback)
        with history.lock:
            current = history.load(session.id)
            local = history.read_local(session.id)
            inherited = history.inherited_count(session.id)
            offset = int(local[0].get("type") == "history_reference")
            for i, event in changes.items():
                if current[i] != session.history[i]:
                    raise ValueError("Message changed. Reload before editing.")
                if i < inherited:
                    local[0].setdefault("overrides", {})[str(i)] = event
                else:
                    local[i - inherited + offset] = event
            preserve_forks(session, changes)
            replace_file(history.path_for(session.id), encode(local))
            rollback.pop_all()
            for i, event in changes.items():
                session.history[i] = event
