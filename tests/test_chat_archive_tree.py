import ast
import threading
import os
from pathlib import Path
from types import SimpleNamespace


def archive_manager():
    source = ast.parse(Path("src/services/acp.py").read_text())
    method = next(
        node
        for node in ast.walk(source)
        if isinstance(node, ast.FunctionDef) and node.name == "archive_session"
    )
    lineage = {
        "fork": {"parent": "root", "kind": "fork"},
        "archived": {"parent": "fork", "kind": "fork"},
        "deep": {"parent": "archived", "kind": "subagent"},
        "helper": {"parent": "root", "kind": "subagent"},
        "other": {"parent": None},
    }
    namespace = {"_lineage_lock": threading.RLock(), "_load_lineage": lambda: lineage}
    exec(
        compile(ast.Module(body=[method], type_ignores=[]), "archive_session", "exec"),
        namespace,
    )
    finished = []
    manager = SimpleNamespace(
        _lock=threading.RLock(),
        sessions={
            sid: SimpleNamespace(id=sid)
            for sid in ["root", "fork", "deep", "helper", "other"]
        },
        _finish_archiving=lambda sessions, **kwargs: finished.extend(
            session.id for session in sessions
        ),
    )
    return namespace["archive_session"], manager, finished, lineage


def test_archive_parent_preserves_all_descendants_and_lineage():
    archive, manager, finished, lineage = archive_manager()
    assert archive(manager, "root")
    assert finished == ["root"]
    assert set(manager.sessions) == {"fork", "deep", "helper", "other"}
    assert lineage["fork"]["parent"] == "root"


def test_archive_all_traverses_forks_subagents_and_archived_intermediates():
    archive, manager, finished, lineage = archive_manager()
    assert archive(manager, "root", archive_all=True)
    assert set(finished) == {"root", "fork", "deep", "helper"}
    assert set(manager.sessions) == {"other"}
    assert lineage["deep"]["parent"] == "archived"


def test_archive_listing_cache_invalidates_and_does_not_share_mutable_rows(tmp_path):
    source = ast.parse(Path("src/services/acp.py").read_text())
    method = next(
        node
        for node in ast.walk(source)
        if isinstance(node, ast.FunctionDef) and node.name == "list_archived"
    )
    archive = tmp_path / "archive.json"
    lineage = tmp_path / "lineage.json"
    history = tmp_path / "history"
    archive.write_text("{}")
    lineage.write_text("{}")
    history.mkdir()
    records = {"a": {"name": "root", "archived_at": 1}}
    calls = []

    def recover():
        calls.append(True)
        return records

    namespace = {
        "os": os,
        "ARCHIVED_FILE": str(archive),
        "LINEAGE_FILE": str(lineage),
        "HISTORY_DIR": str(history),
        "_lineage_lock": threading.RLock(),
        "_load_lineage": lambda: {},
        "_load_archived_map": recover,
    }
    exec(
        compile(ast.Module(body=[method], type_ignores=[]), "list_archived", "exec"),
        namespace,
    )
    manager = SimpleNamespace(
        _lock=threading.RLock(), sessions={}, _recover_orphans=recover
    )
    listing = lambda: namespace["list_archived"](manager)
    listing()[0]["name"] = "mutated"
    assert listing()[0]["name"] == "root"
    assert len(calls) == 1
    for path in [archive, lineage, history / "new.jsonl"]:
        path.write_text("changed")
        listing()
    manager.sessions["active"] = object()
    listing()
    assert len(calls) == 3
