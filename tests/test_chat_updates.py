import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.services import acp, chat_authorization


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

    def test_permission_resolution_is_server_owned_and_stale_requests_cannot_override_it(
        self,
    ):
        config = self.root / "authorization.json"
        config.write_text(
            json.dumps(
                {
                    "authorizations": {
                        "commit": {"timeout_seconds": 300, "expire_on_use": True}
                    }
                }
            )
        )
        with (
            patch.object(chat_authorization, "CONFIG", config),
            patch.object(chat_authorization, "GRANTS", self.root / "grants"),
        ):
            authorization = self.session.authorization
            authorization.request({"action": "commit", "auth_id": "0000000000000001"})
            decision = {
                "action": "commit",
                "auth_id": "0000000000000001",
                "approved": True,
            }
            authorization.resolve(decision)
            self.assertEqual(
                authorization.resolve({**decision, "approved": False}),
                {"ok": True, "approved": True},
            )
            self.assertEqual(len(self.session.history), 1)
            self.assertEqual(self.session.history[0]["type"], "authorization_resolved")
            self.assertEqual(
                self.session.subscribe(lambda: None)["pending_authorizations"], []
            )
            authorization.request({"action": "commit", "auth_id": "0000000000000002"})
            authorization.resolve(decision)
            self.assertEqual(
                authorization.pending["commit"]["auth_id"], "0000000000000002"
            )
            authorization.consume("commit")
            self.assertFalse(
                (self.root / "grants" / self.session.id / "commit").exists()
            )
            self.assertEqual(self.events[-1]["type"], "authorization_state")
