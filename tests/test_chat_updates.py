import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.services import acp


class ChatUpdateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.history = patch.object(acp, "HISTORY_DIR", str(self.root))
        self.history.start()
        self.addCleanup(self.history.stop)
        self.events = []
        self.session = acp.ACPSession(
            "abcd1234", on_event=lambda sid, event: self.events.append(event)
        )

    def test_opencode_steps_publish_context_during_prompt(self):
        from contextlib import nullcontext
        from unittest.mock import Mock

        session = self.session
        session.backend = "opencode"
        session.acp_session_id = "ses_active"
        session.proc = Mock()
        session._is_prompting = True

        def step(count, sid="ses_active", finish="tool-calls"):
            data = {
                "sessionID": sid,
                "finish": finish,
                "tokens": {
                    "input": count,
                    "output": 20,
                    "reasoning": 5,
                    "cache": {"read": 100, "write": 10},
                },
            }
            event = {"type": "session.step.ended", "data": data}
            return b"data: " + json.dumps(event).encode()

        def lines():
            yield b'data: {"type":"server.connected"}'
            yield step(100000)
            yield step(777, sid="ses_child")
            yield step(12000)
            yield step(12001, finish="stop")
            session._is_prompting = False
            yield step(12002)
            session._is_prompting = True
            session.proc = Mock()
            yield step(12003)

        response = Mock()
        response.iter_lines.return_value = lines()
        with patch.object(
            session.provider, "_server_get", return_value=nullcontext(response)
        ):
            session.provider._watch_usage(session, session.proc, session.acp_session_id)
        self.assertEqual(
            [event["params"]["update"]["used"] for event in self.events],
            [100135, 12135],
        )
        self.assertEqual(session._context_used, 12135)
        self.assertEqual(len(session.history), 2)

    def test_cancelled_usage_does_not_signal_compaction(self):
        from src.services.chat_cache import forecast

        def report(used, ts):
            update = {"sessionUpdate": "usage_update", "used": used}
            self.session.publish_update(
                {"method": "session/update", "ts": ts, "params": {"update": update}}
            )

        self.session._recording = True
        report(165437, 10)
        self.session._prompt_fields = {"pane": "active"}
        report(0, 20)
        self.assertEqual(self.session._prompt_fields, {"pane": "active"})
        prediction = forecast(self.session.history, self.session.model, 30)
        self.assertEqual(prediction["context"], 165437)
        self.assertEqual(prediction["age"], 20)
        report(42000, 30)
        self.assertEqual(self.session._prompt_fields, {})
        self.assertEqual(self.session._context_used, 42000)

    def test_publication_records_before_delivery_and_snapshot_has_same_watermark(self):
        def receive(sid, event):
            saved = json.loads((self.root / (sid + ".jsonl")).read_text())
            self.assertEqual(saved["event_id"], event["event_id"])
            self.events.append(event)

        self.session.on_event = receive
        self.session.publish_update({"type": "system_message", "text": "saved"})
        snapshot = self.session.subscribe(lambda: None)
        self.assertEqual(snapshot["history_length"], 1)
        self.assertEqual(snapshot["sync_seq"], self.events[0]["sequence"] + 1)
        self.assertEqual(self.events[0]["history_start"], 0)
        self.assertNotIn("sequence", snapshot["history"][0])

    def test_lifecycle_updates_do_not_add_history_and_survive_provider_replay_gate(
        self,
    ):
        self.session._recording = False
        self.session._broadcasting = False
        self.session.publish_update({"type": "session_loading"})
        self.assertEqual(self.session.history, [])
        self.assertEqual(self.events[0]["type"], "session_loading")
