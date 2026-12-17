import threading
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from src.services import acp


class RestartLifecycleTests(unittest.TestCase):
    def test_unexpected_exit_resumes_native_session_once(self):
        for cancel in (False, True):
            manager = acp.ACPManager.__new__(acp.ACPManager)
            manager._lock = threading.Lock()
            manager._save = Mock()
            manager._save_pid_map = Mock()
            manager._broadcast_sessions_list = Mock()
            session = acp.ACPSession("aaaaaaaa", on_event=Mock(), backend="opencode")
            manager.sessions = {session.id: session}
            session.acp_session_id = "native-session"
            session.history = [{"type": "user_prompt", "text": "run once"}]
            session._alive = session._is_prompting = session.ready = True
            session.proc = Mock()
            session.proc.poll.return_value = 1
            with (
                patch.object(acp, "acp_manager", manager),
                patch.object(acp, "_restart_sessions", return_value=set()),
                patch.object(acp.time, "sleep"),
                patch.object(session, "_save_history"),
                patch.object(session, "load") as load,
                patch.object(session, "send_continuation") as resume,
                patch.object(acp.threading, "Thread") as thread,
                patch(
                    "src.services.job_sessions.session_service.agent_owners",
                    return_value={},
                ),
            ):
                session._read_loop(session.proc)
                thread.return_value.start.assert_called_once()
                self.assertFalse(manager.reload_session(session.id))
                if cancel:
                    session.cancel()
                else:
                    load.side_effect = [acp.ACPInitializationError("busy"), None]
                worker = thread.call_args.kwargs
                worker["target"](*worker["args"], **worker["kwargs"])
                self.assertEqual(load.call_count, 1 if cancel else 2)
                load.assert_called_with("native-session")
                self.assertEqual(resume.call_count, int(not cancel))
                session.proc = Mock()
                session.proc.poll.return_value = 1
                session._alive = session._is_prompting = True
                session._read_loop(session.proc)
                thread.return_value.start.assert_called_once()

    def test_orphan_recovery_ignores_invalid_filenames_and_preserves_real_chats(self):
        manager = acp.ACPManager.__new__(acp.ACPManager)
        manager.sessions = {"aaaaaaaa": Mock()}
        archived = {"bbbbbbbb": {"name": "Existing archive"}}
        collection = Mock()
        collection.get.return_value = {"metadatas": []}
        with tempfile.TemporaryDirectory() as directory:
            history = Path(directory)
            invalid = ["mcp-test", "abcdefg1", "ABCDEF12", "abcdef1", "abcdef123"]
            for sid in ["aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd", *invalid]:
                (history / f"{sid}.jsonl").write_text("{}\n")
            (history / "dddddddd.deleted").touch()
            with (
                patch.object(acp, "HISTORY_DIR", directory),
                patch.object(acp.chat_history, "HISTORY_DIR", history),
                patch.object(acp, "_load_archived_map", return_value=archived),
                patch.object(acp, "_save_archived_map") as save,
                patch.object(acp.rag, "_get_collection", return_value=collection),
            ):
                recovered = manager._recover_orphans()
            self.assertEqual(set(recovered), {"bbbbbbbb", "cccccccc"})
            self.assertEqual(recovered["bbbbbbbb"], {"name": "Existing archive"})
            save.assert_called_once_with(recovered)
            self.assertEqual(set(manager.sessions), {"aaaaaaaa"})
            for sid in invalid:
                self.assertEqual((history / f"{sid}.jsonl").read_text(), "{}\n")

    def test_replacement_process_is_registered_before_initialize(self):
        manager = acp.ACPManager.__new__(acp.ACPManager)
        manager._lock = threading.Lock()
        manager._on_status_change = None
        session = acp.ACPSession("aaaaaaaa")
        manager.sessions = {session.id: session}
        manager._wire_session_callbacks(session)
        process = Mock(pid=202)
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as directory:
            mapping = Path(directory) / "pids.json"
            mapping.write_text('{"101": "aaaaaaaa"}')

            def initialize(*args, **kwargs):
                self.assertEqual(json.loads(mapping.read_text()), {"202": "aaaaaaaa"})
                return {"result": {}}

            with (
                patch.object(acp, "PID_MAP_FILE", str(mapping)),
                patch(
                    "src.services.context_templates.resolve",
                    return_value={"servers": {}, "mcp_server_names": []},
                ),
                patch("src.services.context_templates.prepare", return_value=({}, [])),
                patch("src.services.groups.get_session_groups", return_value={}),
                patch.object(acp.subprocess, "Popen", return_value=process),
                patch.object(acp.threading, "Thread"),
                patch.object(acp.threading, "Timer"),
                patch.object(session, "_request", side_effect=initialize),
            ):
                session._spawn_and_init()

    def test_startup_failure_updates_workspace_and_notifies_parent(self):
        from src.services import subagent_core

        manager = Mock()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(subagent_core, "SUBAGENT_DIR", directory),
        ):
            workspace = Path(directory) / "fixture"
            workspace.mkdir()
            status = workspace / "status.json"
            status.write_text('{"status": "pending", "start_time": null}')
            subagent_core.report_startup_failure(
                manager,
                "aaaaaaaa",
                "bbbbbbbb",
                "subagent-fixture",
                "initialize timeout",
            )
            result = json.loads(status.read_text())
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["error"], "initialize timeout")
            self.assertIsNone(result["start_time"])
            manager.get_session.return_value.receive_child_message.assert_called_once()
            self.assertIn(
                "initialize timeout",
                manager.get_session.return_value.receive_child_message.call_args.args[
                    1
                ],
            )

    def test_waking_is_announced_before_starting_reload(self):
        manager = acp.ACPManager.__new__(acp.ACPManager)
        manager._lock = threading.Lock()
        session = acp.ACPSession("aaaaaaaa", on_event=Mock())
        session.acp_session_id = "same-native-conversation"
        session.ready = True
        manager.sessions = {session.id: session}

        def verify_start():
            self.assertFalse(session.ready)
            self.assertTrue(session._reloading)
            session.on_event.assert_called_once_with(
                session.id,
                {
                    "type": "session_loading",
                    "waking": True,
                    "sequence": session._stream.sequence - 1,
                },
            )

        with patch.object(acp.threading, "Thread") as thread:
            thread.return_value.start.side_effect = verify_start
            self.assertTrue(manager.reload_session(session.id))
            self.assertFalse(manager.reload_session(session.id))
            thread.return_value.start.assert_called_once()

    def test_late_old_process_eof_does_not_end_replacement_session(self):
        session = acp.ACPSession("aaaaaaaa", on_event=Mock())
        old, replacement = Mock(), Mock()
        old.poll.return_value = None
        session.proc = old
        session._alive = True
        session._is_prompting = True

        def late_eof(_):
            session.proc = replacement
            return b""

        old.stdout.read1.side_effect = late_eof
        with patch.object(acp.select, "select", return_value=([old.stdout], [], [])):
            session._read_loop(old)
        self.assertIs(session.proc, replacement)
        self.assertTrue(session._alive)
        self.assertTrue(session._is_prompting)
        replacement.stdout.read1.assert_not_called()
        session.on_event.assert_not_called()

    def test_unload_detaches_and_joins_readers_before_reuse(self):
        session = acp.ACPSession("aaaaaaaa")
        process = Mock()
        session.proc = process
        session._reader_thread = Mock()
        session._stderr_thread = Mock()
        session._reader_thread.is_alive.return_value = False
        session._stderr_thread.is_alive.return_value = False
        process.terminate.side_effect = lambda: self.assertIsNone(session.proc)
        with patch.object(session, "_save_history"):
            session.unload()
        session._reader_thread.join.assert_called_once()
        session._stderr_thread.join.assert_called_once()
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close.assert_called_once()
        self.assertFalse(session._alive)

    def test_failed_reload_keeps_same_chat_and_history_available_for_retry(self):
        manager = acp.ACPManager.__new__(acp.ACPManager)
        manager._lock = threading.Lock()
        manager._save = Mock()
        manager._save_pid_map = Mock()
        manager._broadcast_sessions_list = Mock()
        session = acp.ACPSession("aaaaaaaa", on_event=Mock())
        session.acp_session_id = "same-native-conversation"
        session.history = [
            {"type": "user_prompt", "text": "preserve this conversation"}
        ]
        session._reloading = True
        session._recording = False
        session._broadcasting = False
        manager.sessions = {session.id: session}
        with (
            patch.object(session, "load", side_effect=RuntimeError("fixture timeout")),
            patch.object(session, "_save_history"),
            self.assertLogs(acp.logger, level="ERROR"),
        ):
            manager._load_existing(session.id, session, session.acp_session_id)
        self.assertIs(manager.get_session(session.id), session)
        self.assertEqual(session.acp_session_id, "same-native-conversation")
        self.assertEqual(session.history[0]["text"], "preserve this conversation")
        self.assertFalse(session._reloading)
        self.assertFalse(session.ready)
        self.assertTrue(session._recording)
        self.assertTrue(session._broadcasting)
        with patch.object(acp.threading, "Thread") as thread:
            self.assertTrue(manager.reload_session(session.id))
            thread.return_value.start.assert_called_once()
