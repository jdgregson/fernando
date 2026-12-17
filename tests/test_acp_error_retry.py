import os
import unittest
from unittest.mock import Mock, patch

from src.services import acp
from src.services.providers import providers


class ErrorRetryTests(unittest.TestCase):
    def setUp(self):
        self.session = acp.ACPSession("aaaaaaaa", on_event=Mock())
        self.session.acp_session_id = "native-session"
        self.session.ready = True
        self.session._alive = True
        self.session._save_history = Mock()
        self.session._send = Mock()

    def fail_turn(self):
        self.session._is_prompting = True
        self.session._dispatch({"id": 42, "error": {"message": "Response failed"}})

    def test_error_is_recorded_and_broadcast_before_user_retry(self):
        self.fail_turn()
        self.assertEqual(
            [e["type"] for e in self.session.history], ["acp_error", "user_prompt"]
        )
        self.assertEqual(self.session.history[-1]["text"], "Continue")
        events = [call.args[1]["type"] for call in self.session.on_event.call_args_list]
        self.assertEqual(
            events, ["session_status", "acp_error", "session_status", "user_prompt"]
        )
        self.assertEqual(
            self.session._send.call_args.args[0]["params"]["prompt"],
            [{"type": "text", "text": "Continue"}],
        )

    def test_rolling_limit_survives_success_and_allows_expired_retry(self):
        with patch.object(acp.time, "time", return_value=1000):
            for _ in range(4):
                self.fail_turn()
                self.session._dispatch({"id": 43, "result": {"stopReason": "end_turn"}})
        self.assertEqual(self.session._send.call_count, 3)
        with patch.object(acp.time, "time", return_value=1299):
            self.fail_turn()
        self.assertEqual(self.session._send.call_count, 3)
        with patch.object(acp.time, "time", return_value=1300):
            self.fail_turn()
        self.assertEqual(self.session._send.call_count, 4)

    def test_busy_or_unready_session_is_not_interrupted(self):
        self.session._is_prompting = True
        self.session.send_prompt("Continue", error_retry=True)
        self.session._is_prompting = False
        self.session.ready = False
        self.session.send_prompt("Continue", error_retry=True)
        self.session._send.assert_not_called()

    def test_pending_rpc_error_does_not_retry_prompt(self):
        event = Mock()
        self.session._pending[42] = {"event": event}
        self.fail_turn()
        event.set.assert_called_once()
        self.session._send.assert_not_called()

    def test_transport_error_is_visible_before_reload(self):
        with patch.object(acp.threading, "Thread") as thread:
            self.session._dispatch({"id": 42, "error": {"message": "Transport closed"}})
        self.assertEqual(self.session.history[-1]["type"], "acp_error")
        self.assertEqual(thread.call_args.kwargs["target"], self.session._auto_reload)
        thread.return_value.start.assert_called_once()
        self.session._send.assert_not_called()

    def test_policy_error_retries_only_once(self):
        self.session._dispatch(
            {
                "id": 42,
                "error": {
                    "message": "This request was blocked by our safety systems. Reason: Potentially unintended activity."
                },
            }
        )
        self.assertEqual(
            [e["type"] for e in self.session.history], ["acp_error", "user_prompt"]
        )
        self.assertEqual(self.session.history[-1]["text"], "Continue")
        self.session._dispatch(
            {"id": 43, "error": {"message": "blocked by our safety systems"}}
        )
        self.assertEqual(self.session._send.call_count, 1)

    def test_cyber_policy_acp_errors_never_retry(self):
        errors = [
            {
                "message": "Internal error: This content was flagged for possible cybersecurity risk."
            },
            {"message": "Internal error", "data": {"code": "cyber_policy"}},
            {"message": "Model is not available", "data": {"code": "cyber_policy"}},
        ]
        for error in errors:
            with self.subTest(error=error):
                self.session._dispatch({"id": 42, "error": error})
                self.assertEqual(self.session.history[-1]["type"], "acp_error")
        self.session._send.assert_not_called()

    def test_user_cancel_does_not_schedule_policy_retry(self):
        self.session.cancel()
        self.session._dispatch({"id": 42, "result": {"stopReason": "end_turn"}})
        self.assertFalse(any(e.get("error_retry") for e in self.session.history))

    def test_new_user_prompt_gets_one_new_policy_retry(self):
        self.session.history = [
            {"type": "user_prompt", "error_retry": True, "ts": 1},
            {"type": "user_prompt", "text": "New request", "ts": 2},
        ]
        self.session._dispatch(
            {"id": 42, "error": {"message": "blocked by our safety systems"}}
        )
        self.assertEqual(self.session.history[-1]["text"], "Continue")

    def drain_stderr(self, lines):
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, "rb") as stream:
            with os.fdopen(write_fd, "wb") as writer:
                writer.write(("\n".join(lines) + "\n").encode())
            process = Mock(stderr=stream)
            process.poll.return_value = None
            self.session.proc = process
            self.session._stderr_loop(process)

    def test_all_provider_stderr_is_diagnostic_only(self):
        lines = [
            'message="stream error" session.id=native-session error.error="AI_APICallError: The usage limit has been reached"',
            'message="stream error" session.id=native-session error.error.error.code=cyber_policy error.error.error.message="This content was flagged for possible cybersecurity risk."',
            'message="stream error" session.id=native-session error.error.error.message="blocked by our safety systems"',
            "Transport closed",
        ]
        for provider in providers():
            with self.subTest(provider=provider.id):
                self.session.backend = provider.id
                self.session._is_prompting = True
                with patch.object(acp.threading, "Thread") as thread:
                    with self.assertLogs(acp.logger, level="WARNING") as captured:
                        self.drain_stderr(lines)
                    thread.assert_not_called()
                self.assertEqual(len(captured.records), len(lines))
                self.assertTrue(self.session._is_prompting)
                self.assertEqual(self.session.history, [])
                self.session._send.assert_not_called()

    def test_original_quota_error_stops_every_provider(self):
        error = {
            "code": -32603,
            "message": "Internal error: The usage limit has been reached",
            "data": {"service": "session", "errorName": "APIError"},
        }
        for provider in providers():
            with self.subTest(provider=provider.id):
                self.session.backend = provider.id
                self.session.history = []
                self.session._is_prompting = True
                self.session._retry_pending = True
                self.session._retry_count = 2
                with patch.object(acp.threading, "Thread") as thread:
                    self.session._dispatch({"jsonrpc": "2.0", "id": 8, "error": error})
                    thread.assert_not_called()
                self.assertEqual(
                    [e["type"] for e in self.session.history], ["acp_error"]
                )
                self.assertEqual(self.session.history[0]["error"], error["message"])
                self.assertFalse(self.session._is_prompting)
                self.assertFalse(self.session._retry_pending)
                self.assertEqual(self.session._retry_count, 0)
                self.session._send.assert_not_called()

    def test_stderr_then_acp_has_one_error_and_one_recovery_decision(self):
        cases = [
            ("The usage limit has been reached", 0, 0),
            ("cyber_policy", 0, 0),
            ("blocked by our safety systems", 1, 0),
            ("Transport closed", 0, 1),
        ]
        for provider in providers():
            for message, prompts, reloads in cases:
                with self.subTest(provider=provider.id, message=message):
                    self.session.backend = provider.id
                    self.session.history = []
                    self.session._send.reset_mock()
                    self.session._is_prompting = True
                    with patch.object(acp.threading, "Thread") as thread:
                        self.drain_stderr(
                            [
                                f'message="stream error" session.id=native-session error.error.error.message="{message}"',
                                message,
                            ]
                        )
                        self.session._dispatch({"id": 8, "error": {"message": message}})
                        self.assertEqual(thread.call_count, reloads)
                    self.assertEqual(self.session._send.call_count, prompts)
                    self.assertEqual(
                        sum(e["type"] == "acp_error" for e in self.session.history), 1
                    )
                    self.assertFalse(
                        any(e["type"] == "system_message" for e in self.session.history)
                    )
