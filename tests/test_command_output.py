import json
import unittest
from unittest.mock import patch

from mcp_servers import system_mcp


@patch.object(system_mcp, "find_my_session_id", return_value="test")
class CommandOutput(unittest.IsolatedAsyncioTestCase):
    async def test_streams(self, session):
        args = {"command": "printf 'a\\nb\\n'; printf warning >&2", "timeout": 5}
        streams = {"stdout": "a\nb\n", "stderr": "warning"}
        for quiet, code in [(False, 0), (True, 0), (True, 7)]:
            with self.subTest(quiet=quiet, code=code):
                response = await system_mcp.call_tool(
                    "run_command",
                    {
                        **args,
                        "command": f"{args['command']}; exit {code}",
                        "output_on_error": quiet,
                    },
                )
                expected = {"exit_code": code}
                if code or not quiet:
                    expected.update(streams)
                self.assertEqual(json.loads(response[0].text), expected)

    @patch.object(system_mcp, "read_api_key", return_value="test")
    @patch.object(system_mcp, "_step_progress_emit")
    async def test_stop_on_failure(self, progress, key, session):
        steps = [
            {"label": "First", "command": "printf one", "output_on_error": True},
            {"label": "Second", "command": "printf two"},
            {
                "label": "Third",
                "command": "printf three >&2; exit 3",
                "output_on_error": True,
            },
            {"label": "Last", "command": "printf four"},
        ]
        response = await system_mcp.call_tool("run_steps", {"steps": steps})
        self.assertEqual(
            json.loads(response[0].text)["steps"],
            [
                {"exit_code": 0},
                {"exit_code": 0, "stdout": "two"},
                {"exit_code": 3, "stderr": "three"},
                {"exit_code": None, "status": "skipped"},
            ],
        )
        self.assertEqual(progress.call_args.args[4][0]["stdout"], "one")

    async def test_timeout(self, session):
        response = await system_mcp.call_tool(
            "run_command", {"command": "sleep 1", "timeout": 0, "output_on_error": True}
        )
        result = json.loads(response[0].text)
        self.assertEqual(result["status"], "timeout")
        self.assertIn("timeout", result["stderr"])
