import unittest

from src.services.turn_edits import tool_plan


class OpenCodeToolEdits(unittest.TestCase):
    def test_metadata_only_output(self):
        update = {
            "sessionUpdate": "tool_call_update",
            "toolCallId": "call_test",
            "status": "completed",
            "rawOutput": {"metadata": {"truncated": False}},
            "content": [
                {"type": "content", "content": {"type": "text", "text": "old"}}
            ],
        }
        event = {"params": {"update": update}}
        edit = {"start": 6, "field": "rawOutput", "original": "old", "text": "new"}
        role, old, new, changes = tool_plan(event, edit)
        self.assertEqual((role, old, new), (("call_test", "rawOutput"), "old", "new"))
        result = changes[6]["params"]["update"]
        self.assertEqual(result["content"][0]["content"]["text"], "new")
        self.assertEqual(result["rawOutput"], update["rawOutput"])
        with self.assertRaisesRegex(ValueError, "changed"):
            tool_plan(changes[6], edit)
