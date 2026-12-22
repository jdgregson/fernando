from unittest.mock import patch

from src.services import conversation_index as index


def test_incremental_dialogue_and_rewrite():
    turns = [{"user": "old prompt", "assistant": "old answer"}]
    with (
        patch.object(index.rag, "get_conversation", return_value=turns),
        patch.object(
            index, "_generate", return_value=("Prior summary", ["topic"])
        ) as generate,
    ):
        state = index._advance({}, "aaaaaaaa", {}, [1, 2])
        state = index._advance({}, "aaaaaaaa", state, [2, 3])
        assert generate.call_count == 1
        turns.append({"user": "new prompt", "assistant": "new answer"})
        state = index._advance({}, "aaaaaaaa", state, [3, 4])
        prompt = generate.call_args.args[1]
        assert "Prior summary" in prompt and "new prompt" in prompt
        assert "old prompt" not in prompt
        turns.pop(0)
        index._advance({}, "aaaaaaaa", state, [4, 5])
        assert "Prior summary" not in generate.call_args.args[1]


def test_manager_scope_and_archive_backfill(tmp_path, monkeypatch):
    from src.services import acp

    monkeypatch.setattr(index, "ROOT", tmp_path / "index")
    monkeypatch.setattr(index.chat_history, "HISTORY_DIR", tmp_path)
    monkeypatch.setattr(index, "IDLE", 0)
    index.chat_history.path_for("aaaaaaaa").touch()
    group = dict(id="project", notebook="book", manager_id="manager")
    monkeypatch.setattr(index.groups, "list_groups", lambda: [group])
    monkeypatch.setattr(
        index.groups,
        "get_session_groups",
        lambda: {"chat:aaaaaaaa": "project", "chat:bbbbbbbb": "other"},
    )
    monkeypatch.setattr(
        acp, "_load_archived_map", lambda: {"aaaaaaaa": {"name": "Old work"}}
    )
    monkeypatch.setattr(
        acp, "_load_sessions_map", lambda: {"bbbbbbbb": {"name": "Other work"}}
    )
    monkeypatch.setattr(
        index.profiles, "get", lambda purpose: {"default_model": "model"}
    )
    monkeypatch.setattr(
        index.rag,
        "get_conversation",
        lambda sid: [dict(user="question", assistant="answer")],
    )
    with patch.object(
        index, "_generate", return_value=("Discussion", ["secondary topic"])
    ) as generate:
        index._tick()
        index._tick()
        generate.assert_called_once()
    assert index.search("manager")["total"] == 1
    assert index.search("manager", "SECONDARY old")["results"][0]["archived"]
    group["manager_id"] = "replacement"
    assert "error" in index.search("manager")
