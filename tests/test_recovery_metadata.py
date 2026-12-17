from unittest.mock import Mock, patch

from src.services import acp, chat_history, rag


def test_session_maps_recover_without_logging_contents(tmp_path, monkeypatch, caplog):
    for field, read in [
        ("SESSIONS_FILE", acp._load_sessions_map),
        ("ARCHIVED_FILE", acp._load_archived_map),
    ]:
        path = tmp_path / field
        monkeypatch.setattr(acp, field, path)
        assert read() == {}
        path.write_text("private metadata")
        assert read() == {}
        assert field in caplog.text
        assert "private metadata" not in caplog.text
        path.write_text('{"abcdef01":"legacy"}')
        assert read() == {"abcdef01": "legacy"}


def test_orphan_identity_survives_index_failure(tmp_path, monkeypatch, caplog):
    manager = acp.ACPManager.__new__(acp.ACPManager)
    manager.sessions = {}
    monkeypatch.setattr(acp, "HISTORY_DIR", str(tmp_path))
    monkeypatch.setattr(chat_history, "HISTORY_DIR", tmp_path)
    monkeypatch.setattr(acp, "ARCHIVED_FILE", str(tmp_path / "archive.json"))
    monkeypatch.setattr(acp, "DATA_DIR", str(tmp_path))
    history = tmp_path / "aaaaaaaa.jsonl"
    history.write_text(
        'broken\n{"params":{"sessionId":"first"}}\n{"result":{"sessionId":"latest"},"model":"existing"}\n'
    )
    with patch.object(
        rag, "_get_collection", side_effect=RuntimeError("private payload")
    ):
        record = manager._recover_orphans()["aaaaaaaa"]
    assert record["acp_id"] == "latest"
    assert record["model"] == "existing"
    assert "RuntimeError" in caplog.text and "private payload" not in caplog.text
    collection = Mock()
    collection.get.return_value = {
        "metadatas": [
            {"session_id": "aaaaaaaa", "session_name": name}
            for name in ["first", "second"]
        ]
    }
    with patch.object(rag, "_get_collection", return_value=collection):
        assert rag.indexed_session_names() == {"aaaaaaaa": "first"}


def test_index_migration_reports_partial_failure(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(rag, "ACTIVE_COLLECTION_FILE", str(tmp_path / "active.json"))
    monkeypatch.setattr(rag, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(chat_history, "HISTORY_DIR", tmp_path)
    for name in ["aaaaaaaa", "bbbbbbbb"]:
        (tmp_path / f"{name}.jsonl").write_text("{}\n")
    caplog.set_level("INFO", logger=rag.logger.name)
    with (
        patch("chromadb.PersistentClient"),
        patch.object(
            rag, "index_session", side_effect=[RuntimeError("private text"), None]
        ) as index,
    ):
        rag._run_migration()
    assert index.call_count == 2
    assert "2 processed, 1 failed" in caplog.text
    assert "private text" not in caplog.text
