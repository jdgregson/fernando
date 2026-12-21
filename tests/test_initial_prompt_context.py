import threading
import io
import json
import unittest
from unittest.mock import Mock, patch

from src.services import acp


class InitialPromptContextTests(unittest.TestCase):
    def test_pane_context_accepts_multiple_panes_and_rejects_invalid_keys(self):
        manager = object.__new__(acp.ACPManager)
        manager._lock = threading.Lock()
        manager._pane_contexts = {}
        manager.set_pane_context(
            "browser",
            ["chat"],
            {
                "pane1": "first",
                "pane3": "third",
                "pane4": "fourth",
                "pane17": "later",
                "pane0": "invalid",
                "pane01": "invalid",
                "pane1000000": "invalid",
                "pane5": 123,
                "pane6": "x" * 2049,
                "group_name": "invalid",
            },
        )
        self.assertEqual(
            manager._pane_contexts["browser"],
            (
                {"chat"},
                {
                    "pane1": "first",
                    "pane3": "third",
                    "pane4": "fourth",
                    "pane17": "later",
                },
            ),
        )

    def setUp(self):
        self.config = {
            "servers": {
                "web": {"description": "Do not inject descriptions"},
                "govee": {"global": False},
                "fernando-tools": {},
            }
        }
        patcher = patch(
            "src.services.context_templates.get_config", return_value=self.config
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_project_notebook_follows_membership_without_opening_it(self):
        manager = object.__new__(acp.ACPManager)
        manager._lock = threading.Lock()
        manager._pane_contexts = {}
        session = Mock(_prompt_fields={})
        group = {"id": "g", "name": "Project"}
        data = {"groups": [group], "session_groups": {"chat:self": "g"}}
        with patch("src.services.groups.get_all", return_value=data):
            context = manager._initial_prompt_context
            self.assertNotIn("group_notebook", context("self", session))
            group["notebook"] = "adopted"
            self.assertIn('group_notebook: "adopted"', context("self", session))
            manager.set_pane_context("browser", ["self"], {"pane2": "notebook:other"})
            self.assertNotIn("group_notebook", context("self", session))
            group["notebook"] = "replacement"
            self.assertIn('group_notebook: "replacement"', context("self", session))
            self.assertNotIn("group_notebook", context("self", session))
            data["session_groups"].clear()
            self.assertIn("group_notebook: removed", context("self", session))

    def test_initial_turn_includes_live_group_context_without_panes(self):
        manager = object.__new__(acp.ACPManager)
        manager._lock = threading.Lock()
        manager._pane_contexts = {}
        manager.list_sessions = Mock(
            return_value=[
                {"id": "self", "loaded": True},
                {"id": "asleep", "loaded": False},
            ]
        )
        manager._save = Mock()
        manager._save_pid_map = Mock()
        session = Mock(_prompt_fields={})
        manager.sessions = {"self": session}
        group_data = {
            "groups": [{"id": "group", "name": "Project", "color": "b8860b"}],
            "session_groups": {
                "chat:self": "group",
                "chat:asleep": "group",
                "notebook:project": "group",
                "notebook:stopped": "group",
                "jupyter:analysis": "group",
                "terminal": "group",
                "chat:archived": "group",
                "notebook:other": "elsewhere",
            },
        }
        with (
            patch("src.services.groups.get_all", return_value=group_data),
            patch.object(acp, "count_unread_child_messages", return_value=2),
            patch(
                "src.services.notebooks.list_notebooks",
                return_value=[
                    {"name": "project", "running": True},
                    {"name": "stopped", "running": False},
                    {"name": "other", "running": True},
                ],
            ),
            patch(
                "src.services.pty_service.pty_service.list_sessions",
                return_value=["terminal"],
            ),
            patch("src.routes.websocket._open_jupyter", {"analysis"}),
        ):
            manager._start_new("self", session, "Read the notebook.")
        session.send_prompt.assert_called_once_with(
            '[Pane context: chat_id: self, subagent_messages: 2 unread, group_name: "Project", '
            "group_id: group]\nRead the notebook.",
            initial_only=True,
        )

    def test_ungrouped_context_omits_group_and_zero_unread_count(self):
        manager = object.__new__(acp.ACPManager)
        manager._lock = threading.Lock()
        manager._pane_contexts = {}
        with (
            patch(
                "src.services.groups.get_all",
                return_value={"groups": [], "session_groups": {}},
            ),
            patch.object(acp, "count_unread_child_messages", return_value=0),
        ):
            self.assertEqual(
                manager._initial_prompt_context("self"), "[Pane context: chat_id: self]"
            )
            self.config["servers"]["notes"] = {
                "description": "Do not inject schemas or descriptions",
                "kiro": {"env": {"TOKEN": "not-for-context"}},
            }
            self.assertEqual(
                manager._initial_prompt_context("self"), "[Pane context: chat_id: self]"
            )

    def test_server_list_updates_only_after_names_change(self):
        session = acp.ACPSession("fixture")
        session.proc = Mock(stdin=io.BytesIO())
        session._mcp_server_names = ("govee", "web")
        prompt = {
            "method": "session/prompt",
            "params": {
                "sessionId": "native",
                "prompt": [{"type": "text", "text": "Hello"}],
            },
        }
        session._send(prompt)
        session._send(prompt)
        self.config["servers"]["notes"] = {"description": "not-for-context"}
        session._send(prompt)
        session._send(prompt)
        self.config["servers"]["govee"]["global"] = True
        session._send(prompt)
        del self.config["servers"]["notes"]
        session._send(prompt)
        session._send(prompt)
        sent = [
            json.loads(line)["params"]["prompt"]
            for line in session.proc.stdin.getvalue().splitlines()
        ]
        self.assertEqual([len(blocks) for blocks in sent], [1, 1, 2, 1, 1, 2, 1])
        self.assertEqual(
            sent[2][0]["text"],
            "[MCP server list updated]\nmcp_servers: govee, notes, web",
        )
        self.assertEqual(
            sent[5][0]["text"], "[MCP server list updated]\nmcp_servers: govee, web"
        )
        self.assertEqual(
            prompt["params"]["prompt"], [{"type": "text", "text": "Hello"}]
        )

    def test_failed_transport_does_not_acknowledge_context_update(self):
        session = acp.ACPSession("fixture")
        session._mcp_server_names = ("web",)
        session.proc = Mock()
        session.proc.stdin.flush.side_effect = BrokenPipeError("closed")
        with self.assertRaises(BrokenPipeError):
            session._send(
                {"method": "session/prompt", "params": {"prompt": []}}, strict=True
            )
        self.assertEqual(session._mcp_server_names, ("web",))
