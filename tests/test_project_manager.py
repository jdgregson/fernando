import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.services import group_dashboard as dashboard, groups


class ManagerTest(unittest.TestCase):
    def test_manager_inbox_and_replacement(self):
        import asyncio
        import io
        import json
        from urllib.parse import urlsplit
        from flask import Flask
        from mcp_servers import subagents_mcp as tools
        from src.services import acp
        from src.routes import web

        app = Flask(__name__)
        app.register_blueprint(web.bp)
        client = app.test_client()
        manager, worker, replacement = "aaaaaaaa", "bbbbbbbb", "cccccccc"
        sessions = {}
        for sid in (manager, worker, replacement):
            session = acp.ACPSession(sid, on_event=Mock())
            session.ready = session._alive = session._is_prompting = True
            session._save_history = Mock()
            sessions[sid] = session

        def transport(req, timeout):
            result = client.post(urlsplit(req.full_url).path, json=json.loads(req.data))
            self.assertEqual(result.status_code, 200, result.data)
            return io.BytesIO(result.data)

        def invoke(actor, name, **fields):
            with patch.object(tools, "find_my_session_id", return_value=actor):
                return json.loads(asyncio.run(tools.call_tool(name, fields))[0].text)

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(groups, "GROUPS_FILE", tmp + "/groups.json"),
            patch.object(acp, "CHILD_MESSAGES_DIR", tmp),
            patch.object(acp, "_load_lineage", return_value={}),
            patch.object(web, "_check_api_key", return_value=True),
            patch.object(web, "acp_manager") as runtime,
            patch.object(tools, "read_api_key", return_value="test"),
            patch.object(tools.urllib.request, "urlopen", side_effect=transport),
        ):
            runtime.get_session.side_effect = sessions.get
            state = dict(
                groups=[dict(id="group", manager_id=manager)],
                session_groups={"chat:" + sid: "group" for sid in sessions},
            )
            groups._save(state)
            self.assertTrue(
                invoke(manager, "message_child", session_id=worker, message="status?")[
                    "queued"
                ]
            )
            self.assertEqual(
                invoke(worker, "read_parent_messages")["messages"][0]["text"], "status?"
            )
            self.assertEqual(invoke(worker, "read_parent_messages")["count"], 0)
            state["groups"][0]["manager_id"] = replacement
            groups._save(state)
            self.assertIn(
                "error",
                invoke(manager, "message_child", session_id=worker, message="old"),
            )
            self.assertTrue(
                invoke(replacement, "message_child", session_id=worker, message="new")[
                    "queued"
                ]
            )
            self.assertEqual(
                invoke(worker, "read_parent_messages")["messages"][0]["from"],
                replacement,
            )
            self.assertEqual(
                invoke(worker, "message_parent", message="done")["parent_session"],
                replacement,
            )
            self.assertEqual(
                invoke(replacement, "read_child_messages")["messages"][0]["message"],
                "done",
            )
            self.assertEqual(invoke(manager, "read_child_messages")["count"], 0)
            self.assertFalse(acp.is_child_of(worker, replacement))

    def test_group_delegation(self):
        from flask import Flask
        from src.routes import web

        app = Flask(__name__)
        app.register_blueprint(web.bp)
        client = app.test_client()
        state = dict(
            groups=[dict(id="review", manager_id="manager")],
            session_groups={
                "chat:manager": "review",
                "chat:worker": "review",
                "chat:outside": "other",
            },
        )

        def post(action, actor="manager", **fields):
            return client.post(
                "/api/acp/project_chat", json=dict(action=action, actor=actor, **fields)
            )

        with (
            patch.object(web, "_check_api_key", return_value=True),
            patch.object(groups, "get_all", return_value=state),
            patch.object(web, "acp_manager") as acp,
        ):
            acp.create_session.return_value = "new"
            acp.list_sessions.return_value = [
                dict(id=k[5:], name=k, status="idle", loaded=True)
                for k in state["session_groups"]
            ]
            self.assertEqual(
                [s["session_id"] for s in post("list_subagents").json], ["worker"]
            )
            self.assertEqual(post("spawn_subagent", task="review").json["kind"], "chat")
            self.assertEqual(acp.create_session.call_args.kwargs["group_id"], "review")
            self.assertEqual(
                post("spawn_subagent", task="review", group_id="other").status_code, 403
            )
            self.assertEqual(
                post(
                    "spawn_subagent", task="review", cron_schedule="* * * * *"
                ).status_code,
                400,
            )
            acp.create_session.assert_called_once()
            worker = acp.get_session.return_value
            worker.send_agent_message.return_value = False

            def send(sender, target):
                return client.post(
                    "/api/acp/agent_message",
                    json=dict(session_id=target, from_session=sender, message="hi"),
                )

            self.assertEqual(send("manager", "outside").status_code, 403)
            self.assertEqual(send("worker", "manager").status_code, 403)
            worker.send_agent_message.assert_not_called()
            self.assertTrue(send("manager", "worker").json["queued"])
            worker.send_agent_message.assert_called_once_with("manager", "hi")
            state["groups"][0]["manager_id"] = "replacement"
            state["session_groups"]["chat:replacement"] = "review"
            self.assertEqual(send("manager", "worker").status_code, 403)
            self.assertEqual(post("list_subagents").status_code, 403)
            self.assertTrue(send("replacement", "worker").json["queued"])
            worker.receive_child_message.return_value = "reply"
            response = client.post(
                "/api/acp/child_messages",
                json=dict(session_id="worker", message="done"),
            )
            self.assertEqual(response.json["parent_session"], "replacement")
            worker.receive_child_message.assert_called_once_with("worker", "done")
            state["session_groups"]["chat:worker"] = "other"
            self.assertEqual(send("replacement", "worker").status_code, 403)
            self.assertEqual(
                client.post(
                    "/api/acp/child_messages",
                    json=dict(session_id="worker", message="done"),
                ).status_code,
                403,
            )

    def test_manager_lifecycle(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(groups, "GROUPS_FILE", tmp + "/groups.json"),
            patch.object(dashboard, "directory", return_value=Path(tmp)),
        ):
            gid = "ab123456"
            groups._save(
                {"groups": [dict(id=gid, notebook="review")], "session_groups": {}}
            )
            sessions = {}
            acp = Mock()
            acp.get_session.side_effect = sessions.get

            def create(**options):
                sid = str(len(sessions))
                groups.move_session_to_group("chat:" + sid, gid)
                sessions[sid] = SimpleNamespace(
                    id=sid,
                    profile_id="test",
                    backend="test",
                    model="test",
                    get_status=lambda: "idle",
                )
                options["manager_ready"](
                    sessions[sid],
                    "original"
                    if not options["manager_prompt"]
                    else options["manager_prompt"],
                )

            acp.create_session.side_effect = create
            data = dict(group_id=gid, action="manager")
            for _ in range(2):
                self.assertEqual(dashboard.manager(data, acp, None)["manager_id"], "0")
            self.assertEqual(acp.create_session.call_count, 1)
            self.assertEqual(acp.create_session.call_args.kwargs["purpose"], "project")
            session = sessions["0"]
            self.assertIn("review", dashboard.manager_context(session))
            reminder = dashboard.manager_context(session)
            self.assertIn("chat:", reminder)
            self.assertNotIn("review", reminder)
            page = Path(tmp) / "Tasks.md"
            for change in (
                lambda: page.write_text("one"),
                lambda: page.write_text("two tasks"),
                page.unlink,
            ):
                change()
                self.assertIn("Tasks.md", dashboard.manager_context(session))
                self.assertEqual(dashboard.manager_context(session), reminder)
            data.update(action="reset", manager_id="0")
            groups.move_session_to_group("chat:worker", gid)
            self.assertEqual(groups.project_parent("worker"), "0")
            self.assertEqual(dashboard.manager(data, acp, None)["manager_id"], "1")
            self.assertEqual(groups.project_parent("worker"), "1")
            self.assertEqual(
                acp.create_session.call_args.kwargs["manager_prompt"], "original"
            )
            acp.archive_session.assert_called_once_with("0")
            with self.assertRaises(ValueError):
                dashboard.manager(data, acp, None)
