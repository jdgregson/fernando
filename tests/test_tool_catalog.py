import unittest
from unittest.mock import Mock, patch
from src.services import mcp_client


class ToolCatalogTests(unittest.TestCase):
    def test_discovery_never_returns_a_previous_schema(self):
        discover = Mock(
            side_effect=[
                [{"server": "fixture", "description": "old"}],
                [{"server": "fixture", "description": "new"}],
            ]
        )
        with patch("src.services.tools_rpc.request", discover):
            self.assertEqual(
                mcp_client.list_tools("fixture"),
                [{"server": "fixture", "description": "old"}],
            )
            self.assertEqual(
                mcp_client.list_tools("fixture"),
                [{"server": "fixture", "description": "new"}],
            )
            self.assertEqual(discover.call_count, 2)

    def test_failure_is_not_replaced_with_cached_tools(self):
        with patch(
            "src.services.tools_rpc.request", side_effect=RuntimeError("offline")
        ):
            with self.assertRaisesRegex(RuntimeError, "offline"):
                mcp_client.list_tools("fixture")

    def test_registry_includes_non_global_servers(self):
        config = {
            "servers": {"enabled": {"global": True}, "disabled": {"global": False}}
        }
        with (
            patch("src.services.context_templates.get_config", return_value=config),
            patch(
                "src.services.context_templates.server_config",
                return_value={"command": "fixture"},
            ),
        ):
            self.assertEqual(mcp_client.list_servers(), ["disabled", "enabled"])
