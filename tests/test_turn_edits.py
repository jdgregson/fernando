from types import SimpleNamespace

from src.services import chat_history as history, turn_edits, history_search_worker


def test_tool_edit_preserves_provider_state_and_fork(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_DIR", tmp_path)
    sid = "aaaaaaaa"
    state = dict(input={"n": 1}, output="old", status="completed")
    part = dict(type="tool", callID="c", messageID="m", id="p", state=state)
    events = [
        {
            "params": {
                "update": dict(
                    sessionUpdate="tool_call_update",
                    toolCallId="c",
                    rawInput={"n": 1},
                    rawOutput={"output": "old"},
                    content=[{"content": {"type": "text", "text": "old"}}],
                )
            }
        }
    ]
    history.path_for(sid).write_bytes(turn_edits.encode(events))
    history.fork(sid, "bbbbbbbb", 1)

    def request(session, method, url, body=None):
        if method == "GET":
            return [{"parts": [part]}]
        assert method == "PATCH" and url.endswith("/m/part/p")
        part.update(body)

    session = SimpleNamespace(
        id=sid,
        acp_session_id="s",
        backend="opencode",
        provider=SimpleNamespace(request=request),
        history=history.load(sid),
        _save_history=lambda: None,
    )
    turn_edits.save(
        session,
        [
            dict(start=0, end=0, field="rawInput", original='{"n":1}', text='{"n":2}'),
            dict(start=0, end=0, field="rawOutput", original="old", text="new"),
        ],
    )
    assert part["state"] == dict(input={"n": 2}, output="new", status="completed")
    assert history.load("bbbbbbbb") == events
    saved = history.load(sid)[0]
    assert saved["params"]["update"]["content"][0]["content"]["text"] == "new"
    assert [r["previous"] for r in saved["revisions"]] == [{"n": 1}, "old"]


def test_local_edits_across_nested_forks(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_DIR", tmp_path)
    native = tmp_path / "native"
    native.mkdir()
    monkeypatch.setattr(turn_edits, "SESSIONS_DIR", str(native))
    root, child, grand, after = ("aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd")
    prefix = "[Pane context: test]\n"
    events = [{"type": "user_prompt", "text": prefix + "original"}]
    for word in ["one", "two"]:
        events.append(
            {
                "params": {
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": word},
                    }
                }
            }
        )
    history.path_for(root).write_bytes(turn_edits.encode(events))
    history.fork(root, child, 3)
    history.fork(child, grand, 3)

    def edit(sid, old, text, start=0):
        session = SimpleNamespace(
            id=sid,
            acp_session_id=sid,
            backend="kiro",
            history=history.load(sid),
            _save_history=lambda: None,
        )
        path = turn_edits.native_file(session)
        path.write_bytes(
            turn_edits.encode(
                [
                    {
                        "kind": "AssistantMessage" if start else "Prompt",
                        "data": {"content": [{"kind": "text", "data": old}]},
                    }
                ]
            )
        )
        turn_edits.save(
            session, [dict(start=start, end=2 if start else 0, original=old, text=text)]
        )
        assert (
            session.history
            == history.load(sid)
            == list(history_search_worker.events(tmp_path, sid))
        )
        assert text in path.read_text()

    edit(root, prefix + "original", "first")
    history.fork(root, after, 3)
    edit(root, prefix + "first", "second")
    edit(child, prefix + "original", "child")
    edit(child, "onetwo", "revised", 1)
    assert history.load(grand) == events
    assert history.load(after)[0]["text"] == prefix + "first"
    assert history.load(root)[0]["text"] == prefix + "second"
    assert [r["previous"] for r in history.load(root)[0]["revisions"]] == [
        prefix + "original",
        prefix + "first",
    ]
    replay = list(
        history.collapse_replay(
            history.replay_events(child, history.load(child), indexed=True)
        )
    )
    assert replay[0]["text"] == prefix + "child"
    assert replay[1]["revisions"][0]["previous"] == "onetwo"
    assert replay[1]["params"]["update"]["content"]["text"] == "revised"
