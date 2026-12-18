import asyncio
import copy
import json
import multiprocessing
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp_servers import microsoft_mcp
from src.services import context_templates, microsoft_auth


def refresh_fixture(directory):
    microsoft_auth.CONFIG_DIR = Path(directory)
    microsoft_auth.CONFIG_FILE = Path(directory) / "config.json"
    microsoft_auth.TOKEN_FILE = Path(directory) / "tokens.json"

    class Client:
        def acquire_token_by_refresh_token(self, token, scopes):
            time.sleep(0.05)
            return {"access_token": "fixture", "refresh_token": str(int(token) + 1)}

    with patch.object(microsoft_auth, "get_msal_app", return_value=(Client(), None)):
        token, error = microsoft_auth.get_access_token()
        assert token == "fixture" and error is None


class MicrosoftProfiles(unittest.TestCase):
    def test_unified_inventory(self):
        from mcp.types import ListToolsRequest

        async def inspect():
            app = await microsoft_mcp.create_app()
            response = await app.request_handlers[ListToolsRequest](
                ListToolsRequest(method="tools/list")
            )
            all_names = {t.name for t in response.root.tools}
            self.assertEqual(len(all_names), 39)
            for tool in response.root.tools:
                self.assertIn("connector", tool.inputSchema["properties"])
                self.assertNotIn("connector", tool.inputSchema.get("required", []))
            self.assertFalse({"microsoft_configure", "microsoft_login"} & all_names)

        asyncio.run(inspect())

    def test_hidden_calls_do_not_dispatch(self):
        from mcp.types import CallToolRequest, CallToolRequestParams

        async def inspect():
            app = await microsoft_mcp.create_app()
            for tool in ("microsoft_configure", "microsoft_login"):
                request = CallToolRequest(
                    method="tools/call",
                    params=CallToolRequestParams(name=tool, arguments={}),
                )
                with patch.object(microsoft_mcp, "call_tool") as dispatch:
                    response = await app.request_handlers[CallToolRequest](request)
                    self.assertTrue(response.root.isError)
                    dispatch.assert_not_called()

        asyncio.run(inspect())

    def test_provider_auth(self):
        self.assertIs(
            microsoft_mcp.microsoft365.get_access_token, microsoft_auth.get_access_token
        )
        self.assertEqual(
            microsoft_auth.TOKEN_FILE,
            context_templates.ROOT / "data/microsoft/tokens.json",
        )

    def test_optional_connector(self):
        with (
            patch.object(
                microsoft_mcp.microsoft365, "execute", return_value={}
            ) as default,
            patch.object(
                microsoft_mcp, "named_request", return_value={"error": "locked"}
            ) as named,
        ):
            asyncio.run(microsoft_mcp.call_tool("microsoft_mail_list", {}))
            named.assert_called_once_with("microsoft_mail_list", {})
            named.reset_mock()
            args = {"connector": "work"}
            result = asyncio.run(
                microsoft_mcp.call_tool("microsoft_calendar_list", args)
            )
            named.assert_called_once_with("microsoft_calendar_list", args)
            self.assertEqual(json.loads(result[0].text), {"error": "locked"})
            default.assert_not_called()

    def test_concurrent_refresh_preserves_token_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tokens.json"
            path.write_text(json.dumps({"refresh_token": "0"}))
            ctx = multiprocessing.get_context("fork")
            processes = [
                ctx.Process(target=refresh_fixture, args=(directory,)) for _ in range(4)
            ]
            for process in processes:
                process.start()
            for process in processes:
                process.join(10)
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(json.loads(path.read_text())["refresh_token"], "4")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_profile_migration_preserves_provider_config(self):
        config = {
            "revision": 3,
            "servers": {
                "microsoft": {
                    "global": True,
                    "kiro": {
                        "command": "python3",
                        "args": ["/repo/mcp_servers/microsoft_mcp.py"],
                        "env": {"TEST_PROFILE": "yes"},
                    },
                    "opencode": {
                        "type": "local",
                        "enabled": True,
                        "command": ["python3", "/repo/mcp_servers/microsoft_mcp.py"],
                        "environment": {"TEST_PROFILE": "yes"},
                    },
                }
            },
            "templates": {"group": {"servers": ["web", "microsoft"]}},
        }
        original = config["servers"].pop("microsoft")
        for profile in ("mail", "extras"):
            item = copy.deepcopy(original)
            item["global"] = profile == "extras"
            item["kiro"]["args"].extend(["--profile", profile])
            item["opencode"]["command"].extend(["--profile", profile])
            config["servers"]["microsoft-" + profile] = item
        self.assertTrue(context_templates.migrate_microsoft_profiles(config))
        self.assertEqual(set(config["servers"]), {"microsoft"})
        for key, value in original.items():
            self.assertEqual(config["servers"]["microsoft"][key], value)
        saved = copy.deepcopy(config)
        self.assertFalse(context_templates.migrate_microsoft_profiles(config))
        self.assertEqual(config, saved)
