from contextlib import ExitStack
import os
import runpy
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import psutil

from src.services.local_tools import local_tools
from src.services import tool_callers


class LocalToolsTests(unittest.TestCase):
    def test_entrypoints_only_supervise_tools_for_standalone_launches(self):
        for module, owns_tools in [("run_runtime", False), ("run_fernando", True)]:
            with self.subTest(module=module), ExitStack() as stack:
                stack.enter_context(patch.dict(os.environ))
                os.environ.pop("FERNANDO_ROLE", None)
                stack.enter_context(patch("src.create_app"))
                stack.enter_context(
                    patch("src.services.pty_service.pty_service.restore_all")
                )
                stack.enter_context(
                    patch("src.services.logging_config.configure_logging")
                )
                stack.enter_context(patch("signal.signal"))
                stack.enter_context(patch("threading.Thread"))
                tools = stack.enter_context(
                    patch("src.services.local_tools.local_tools")
                )
                serve = stack.enter_context(patch("src.socketio.run"))

                def check_ownership(*args, **kwargs):
                    self.assertEqual(tools.return_value.__enter__.called, owns_tools)

                serve.side_effect = check_ownership
                runpy.run_module(module, run_name="__main__")
                serve.assert_called_once()
                if owns_tools:
                    tools.assert_called_once_with()
                    tools.return_value.__exit__.assert_called_once()
                else:
                    tools.assert_not_called()

    def test_local_service_is_owned_and_stopped(self):
        failed = threading.Event()
        with local_tools(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            lambda code: failed.set(),
        ) as child:
            self.assertIsNone(child.poll())
        self.assertIsNotNone(child.poll())
        self.assertFalse(failed.is_set())

    def test_local_service_failure_is_reported(self):
        failed = threading.Event()
        with self.assertRaisesRegex(
            RuntimeError, "Shared tools service exited unexpectedly"
        ):
            with local_tools(
                [sys.executable, "-c", "raise SystemExit(7)"], lambda code: failed.set()
            ) as child:
                self.assertTrue(failed.wait(5))
                self.assertEqual(child.returncode, 7)

    def test_standalone_failure_overrides_successful_shutdown_exit(self):
        result = subprocess.run(
            [sys.executable, "tests/local_runtime_fixture.py"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Shared tools service exited unexpectedly", result.stderr)
        self.assertIn("runtime cleanup completed", result.stdout)

    def test_cli_identity_is_process_bound_and_cannot_claim_an_acp_chat(self):
        manager = SimpleNamespace(sessions={})
        peer = psutil.Process()
        with patch.dict(tool_callers._clients, {}, clear=True):
            first = tool_callers.resolve(manager, peer.pid, peer.create_time())
            second = tool_callers.resolve(manager, peer.pid, peer.create_time())
            self.assertEqual(first, second)
            self.assertEqual(first["kind"], "cli")
            self.assertIn(first["session_id"], tool_callers.live_sessions(manager))
            with self.assertRaises(PermissionError):
                tool_callers.resolve(manager, peer.pid, 0)
            manager.sessions["chat"] = SimpleNamespace(
                id="chat", proc=SimpleNamespace(pid=os.getpid(), poll=lambda: None)
            )
            self.assertEqual(
                tool_callers.resolve(manager, peer.pid, peer.create_time()),
                {"session_id": "chat", "kind": "acp"},
            )

    def test_exited_cli_is_removed_from_live_sessions(self):
        with patch.dict(tool_callers._clients, {}, clear=True):
            process = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(1)"]
            )
            identity = psutil.Process(process.pid)
            tool_callers._clients["cli-test"] = identity
            self.assertIn(
                "cli-test", tool_callers.live_sessions(SimpleNamespace(sessions={}))
            )
            process.wait(timeout=5)
            self.assertNotIn(
                "cli-test", tool_callers.live_sessions(SimpleNamespace(sessions={}))
            )
