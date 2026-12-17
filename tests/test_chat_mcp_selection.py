import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.services import acp, context_templates


class ChatMcpSelectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        history = Path(directory.name)
        for target, value in ((acp, str(history)), (acp.chat_history, history)):
            patcher = patch.object(target, "HISTORY_DIR", value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = acp.ACPSession("deadbeef", backend="kiro")
        self.session.acp_session_id = "native-conversation"
        self.session.ready = True
        self.manager = object.__new__(acp.ACPManager)
        self.manager._lock = threading.Lock()
        self.manager.sessions = {self.session.id: self.session}
        self.manager._save = Mock()
        self.config = {
            "servers": {
                "extra": {
                    "global": True,
                    "description": "Shared capability",
                    "kiro": {"command": "test-server"},
                }
            }
        }

    def test_legacy_selection_metadata_is_not_written(self):
        self.session.mcp_overrides = {"extra": True}
        self.session.mcp_reload_pending = True
        with patch.object(acp, "_save_sessions_map") as save:
            acp.ACPManager._save(self.manager)
        record = save.call_args.args[0][self.session.id]
        self.assertNotIn("mcp_overrides", record)
        self.assertNotIn("mcp_reload_pending", record)

    def test_session_info_uses_shared_status_even_for_sleeping_chats(self):
        with patch.object(context_templates, "get_config", return_value=self.config):
            for status in ("starting", "failed", "connected"):
                with patch(
                    "src.services.tools_rpc.request",
                    return_value={
                        "backends": {
                            "extra": {
                                "status": status,
                                "error": "fixture" if status == "failed" else "",
                            }
                        }
                    },
                ):
                    server = self.manager.mcp_state(self.session.id)["mcp_servers"][0]
                self.assertEqual(server["loaded"], status == "connected")
                self.assertTrue(server["selected"])
                self.assertEqual(server["description"], "Shared capability")

    def test_api_auth_and_shared_status(self):
        from flask import Flask
        from src.routes import web

        app = Flask(__name__)
        app.register_blueprint(web.bp)
        client = app.test_client()
        with (
            patch.object(web, "acp_manager", self.manager),
            patch.object(context_templates, "get_config", return_value=self.config),
        ):
            with patch.object(web, "_check_api_key", return_value=False):
                self.assertEqual(
                    client.get("/api/chats/deadbeef/context").status_code, 401
                )
            with (
                patch.object(web, "_check_api_key", return_value=True),
                patch(
                    "src.services.tools_rpc.request",
                    return_value={"backends": {"extra": {"status": "connected"}}},
                ),
            ):
                self.assertEqual(
                    client.post(
                        "/api/chats/deadbeef/mcp/load", json={"servers": ["extra"]}
                    ).status_code,
                    404,
                )
                modal = client.get("/api/chats/deadbeef/context").get_json()
                self.assertTrue(modal["mcp_servers"][0]["loaded"])
                self.assertNotIn("mcp_reload_pending", modal)
