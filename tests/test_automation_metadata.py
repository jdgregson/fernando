import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.services import automation, subagent_core


class AutomationMetadataTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(subagent_core, "SUBAGENT_DIR", str(self.root)))

    def task(self, name, metadata, status):
        folder = self.root / name
        folder.mkdir()
        (folder / "task.json").write_text(json.dumps(metadata))
        if status is not None:
            (folder / "status.json").write_text(json.dumps(status))

    def test_inbound_visibility_and_legacy_records(self):
        inbound = {"source": "inbound", "schedule": "daily"}
        self.task("mail", inbound, {})
        self.task("legacy", {"schedule": "daily"}, inbound)
        self.task("pending", inbound, None)
        self.task(
            "scheduled", {"task": "report", "schedule": "daily"}, {"status": "waiting"}
        )
        self.assertEqual(len(subagent_core.list_subagents()), 4)
        self.assertEqual(
            automation.AutomationManager().list_subagents(),
            [
                dict(
                    task_id="scheduled",
                    task="report",
                    schedule="daily",
                    status="waiting",
                    created_at="",
                    progress=0,
                    current_step="",
                )
            ],
        )

    def test_chat_workers_remain_accessible_outside_automation(self):
        parent = {"parent_session_id": "1234abcd"}
        self.task("worker", parent, {"status": "running"})
        self.task("legacy-worker", {}, {})
        self.task("report", dict(parent, schedule="at noon"), {})
        self.assertEqual(
            subagent_core.get_subagent_status("worker")["status"], "running"
        )
        self.assertEqual(len(subagent_core.list_subagents()), 3)
        tasks = automation.AutomationManager().list_subagents()
        self.assertEqual([task["task_id"] for task in tasks], ["report"])

    def test_unreadable_metadata_and_recovery(self):
        self.task("scheduled", {}, {})
        metadata = self.root / "scheduled" / "task.json"
        metadata.write_text("{")
        manager = automation.AutomationManager()
        with self.assertRaises(json.JSONDecodeError):
            manager.list_subagents()
        metadata.write_text('{"source":"inbound"}')
        self.assertEqual(manager.list_subagents(), [])

    def test_corrupt_rules_diagnostic_and_recovery(self):
        rules = self.root / "rules.json"
        with patch.object(automation, "RULES_FILE", rules):
            rules.write_text("private content")
            with self.assertLogs(automation.logger, "ERROR") as logs:
                self.assertEqual(automation._load_rules(), [])
            self.assertNotIn("private content", str(logs.output))
            rules.write_text('[{"id":"ok"}]')
            self.assertEqual(automation._load_rules(), [{"id": "ok"}])
