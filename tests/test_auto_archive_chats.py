import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from flask import Flask

from src.services import acp, settings


class AutoArchiveTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.manager = object.__new__(acp.ACPManager)
        self.manager._lock = threading.Lock()
        self.manager.sessions = {}
        self.manager._active_pane_sessions = set()
        self.manager._on_status_change = None
        self.manager._save = Mock()
        self.manager._save_pid_map = Mock()
        self.manager._broadcast_sessions_list = Mock()
        self.now = 2000000
        self.cutoff = self.now - 14 * 86400
        self.stack.enter_context(patch.object(acp.time, "time", return_value=self.now))
        self.enabled = self.stack.enter_context(
            patch.object(settings, "get", return_value=True)
        )
        self.groups = self.stack.enter_context(
            patch("src.services.groups.get_session_groups", return_value={})
        )
        self.group_list = self.stack.enter_context(
            patch("src.services.groups.list_groups", return_value=[])
        )
        self.cancel = self.stack.enter_context(
            patch("src.services.subagent_core.cancel_origin_schedule")
        )
        self.stack.enter_context(
            patch("src.services.chat_resumes.chat_resume_scheduler.cancel_session")
        )
        self.stack.enter_context(
            patch("src.services.subagent_schedules.resume_scheduler.cancel")
        )
        self.stack.enter_context(
            patch("src.services.jobs.store.agent_owner", return_value=None)
        )
        self.lineage = self.stack.enter_context(
            patch.object(acp, "_load_lineage", return_value={})
        )
        self.stack.enter_context(
            patch.object(acp, "_load_archived_map", return_value={})
        )
        self.archive_writer = acp._save_archived_map
        self.archived = self.stack.enter_context(
            patch.object(acp, "_save_archived_map")
        )

    def session(self, sid="aaaaaaaa", age=None):
        session = acp.ACPSession(sid)
        session.acp_session_id = "native-" + sid
        session.history = [{"type": "user_prompt", "text": "Hi"}]
        session.last_interaction = self.cutoff if age is None else self.now - age
        session.stop = Mock()
        self.manager.sessions[sid] = session
        return session

    def test_archive_discards_only_empty_chats(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(acp.chat_history, "HISTORY_DIR", Path(directory)),
            patch.object(acp.chat_history, "ROOT", Path(directory)),
            patch.object(acp.rag, "delete_session"),
        ):
            for sid, update in [
                ("aaaaaaaa", None),
                ("bbbbbbbb", "available_commands_update"),
                ("cccccccc", "agent_message_chunk"),
            ]:
                session = self.session(sid)
                session.publish_update = Mock()
                session.history = []
                path = acp.chat_history.path_for(sid)
                if update:
                    path.write_text(
                        json.dumps(
                            {
                                "method": "session/update",
                                "params": {
                                    "update": {
                                        "sessionUpdate": update,
                                        "content": {"type": "text", "text": "Hello"},
                                    }
                                },
                            }
                        )
                    )
                self.manager.archive_session(sid)
                kept = update == "agent_message_chunk"
                self.assertEqual(path.exists(), kept)
                self.assertEqual(sid in self.archived.call_args.args[0], kept)
                session.publish_update.assert_called_once_with(
                    {"type": "archived_preview" if kept else "session_deleted"}
                )

    def test_default_is_disabled_and_disabled_sweep_has_no_effect(self):
        self.assertIs(settings.DEFAULTS["auto_archive_sleeping_chats"], False)
        session = self.session()
        self.enabled.return_value = False
        self.manager._archive_old_sleeping_chats()
        self.assertIn(session.id, self.manager.sessions)
        self.cancel.assert_not_called()

    def test_exact_two_week_boundary_archives_with_native_context_and_history_intact(
        self,
    ):
        session = self.session()
        session.history = [{"type": "user_prompt", "text": "keep", "ts": self.cutoff}]
        self.manager._archive_old_sleeping_chats()
        self.assertNotIn(session.id, self.manager.sessions)
        self.assertEqual(
            self.archived.call_args.args[0][session.id]["acp_id"],
            session.acp_session_id,
        )
        self.assertEqual(session.history[0]["text"], "keep")
        session.stop.assert_called_once()
        self.manager._broadcast_sessions_list.assert_called_once()

    def test_recent_grouped_loaded_open_and_waking_chats_are_untouched(self):
        recent = self.session("aaaaaaa1", 14 * 86400 - 1)
        grouped = self.session("aaaaaaa2")
        loaded = self.session("aaaaaaa3")
        loaded.proc = Mock()
        loaded.proc.poll.return_value = None
        visible = self.session("aaaaaaa4")
        waking = self.session("aaaaaaa5")
        waking._reloading = True
        self.groups.return_value = {"chat:" + grouped.id: "archived-or-active-group"}
        self.manager._active_pane_sessions.add(visible.id)
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(len(self.manager.sessions), 5)
        self.cancel.assert_not_called()

    def test_pending_work_is_not_archived(self):
        for index, field in enumerate(
            (
                "_is_prompting",
                "_turn_finishing",
                "_retry_pending",
                "_agent_message_queue",
            )
        ):
            session = self.session(f"aaaaaaa{index}")
            setattr(session, field, [1] if field == "_agent_message_queue" else True)
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(len(self.manager.sessions), 4)

    def test_enabled_group_archives_even_when_ungrouped_setting_is_off(self):
        grouped = self.session("aaaaaaaa")
        ungrouped = self.session("bbbbbbbb")
        self.enabled.return_value = False
        self.groups.return_value = {"chat:" + grouped.id: "chosen"}
        self.group_list.return_value = [
            {"id": "chosen", "auto_archive_sleeping_chats": True}
        ]
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(set(self.manager.sessions), {ungrouped.id})

    def test_family_spanning_groups_needs_each_group_enabled(self):
        family = self.family()
        self.groups.return_value = {
            "chat:" + family[0].id: "chosen",
            "chat:" + family[2].id: "protected",
        }
        self.group_list.return_value = [
            {"id": "chosen", "auto_archive_sleeping_chats": True},
            {"id": "protected"},
        ]
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(len(self.manager.sessions), 4)
        self.group_list.return_value[1]["auto_archive_sleeping_chats"] = True
        self.manager._archive_old_sleeping_chats()
        self.assertFalse(self.manager.sessions)

    def test_disabled_ungrouped_relative_protects_enabled_group(self):
        family = self.family()
        self.enabled.return_value = False
        self.groups.return_value = {"chat:" + family[0].id: "chosen"}
        self.group_list.return_value = [
            {"id": "chosen", "auto_archive_sleeping_chats": True}
        ]
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(len(self.manager.sessions), 4)

    def test_viewing_a_read_chat_refreshes_and_persists_interaction(self):
        session = self.session()
        self.manager._wire_session_callbacks(session)
        session.mark_read()
        self.assertEqual(session.last_interaction, self.now)
        self.manager._save.assert_called_once()
        self.manager._archive_old_sleeping_chats()
        self.cancel.assert_not_called()

    def test_history_migrates_old_sessions_without_resetting_age(self):
        session = self.session()
        session.last_interaction = 0
        with patch.object(
            acp,
            "load_history_file",
            return_value=[{"ts": self.cutoff - 10, "type": "system_message"}],
        ):
            session._load_history()
        self.assertEqual(session.last_interaction, self.cutoff - 10)
        self.manager._archive_old_sleeping_chats()
        self.assertNotIn(session.id, self.manager.sessions)

    def test_persisted_view_time_takes_precedence_over_history(self):
        session = self.session(age=10)
        with patch.object(
            acp, "load_history_file", return_value=[{"ts": self.cutoff - 10}]
        ):
            session._load_history()
        with patch.object(acp, "_save_sessions_map") as save:
            acp.ACPManager._save(self.manager)
        self.assertEqual(
            save.call_args.args[0][session.id]["last_interaction"], self.now - 10
        )

    def test_empty_legacy_history_receives_a_known_start_time(self):
        session = self.session()
        session.last_interaction = 0
        with patch.object(acp, "load_history_file", return_value=[]):
            session._load_history()
        self.assertEqual(session.last_interaction, self.now)

    def test_recent_message_prevents_archival(self):
        session = self.session()
        session.history = [{"type": "user_prompt", "ts": self.now, "text": "recent"}]
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(acp, "HISTORY_DIR", directory),
        ):
            session._save_history()
            self.assertTrue(Path(session._history_path()).exists())
        self.manager._archive_old_sleeping_chats()
        self.cancel.assert_not_called()

    def family(self):
        child = self.session("bbbbbbbb")
        grandchild = self.session("cccccccc")
        parent = self.session("aaaaaaaa")
        sibling = self.session("dddddddd")
        self.lineage.return_value = {
            child.id: {"parent": parent.id, "kind": "subagent"},
            grandchild.id: {"parent": child.id, "kind": "subagent"},
            sibling.id: {"parent": parent.id, "kind": "subagent"},
        }
        return parent, child, grandchild, sibling

    def test_recent_grandchild_preserves_entire_family_but_not_unrelated_chat(self):
        family = self.family()
        family[2].last_interaction = self.now - 10
        unrelated = self.session("eeeeeeee")
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(set(self.manager.sessions), {s.id for s in family})
        self.assertEqual(set(self.archived.call_args.args[0]), {unrelated.id})

    def test_all_eligible_family_members_are_claimed_and_archived_together(self):
        family = self.family()
        self.cancel.side_effect = lambda *args: self.assertFalse(self.manager.sessions)
        self.manager._archive_old_sleeping_chats()
        self.archived.assert_called_once()
        records = self.archived.call_args.args[0]
        self.assertEqual(set(records), {s.id for s in family})
        self.assertEqual(records["cccccccc"]["parent_id"], "bbbbbbbb")
        for session in family:
            session.stop.assert_called_once()

    def test_family_records_and_active_registry_are_persisted(self):
        family = self.family()
        retained = self.session("eeeeeeee", age=1)
        self.archived.side_effect = self.archive_writer
        self.manager._save.side_effect = lambda: acp.ACPManager._save(self.manager)
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "archive.json"
            active_path = Path(directory) / "active.json"
            with (
                patch.object(acp, "ARCHIVED_FILE", str(archive_path)),
                patch.object(acp, "SESSIONS_FILE", str(active_path)),
            ):
                self.manager._archive_old_sleeping_chats()
            records = json.loads(archive_path.read_text())
            self.assertEqual(set(records), {s.id for s in family})
            self.assertEqual(set(json.loads(active_path.read_text())), {retained.id})
            for session in family:
                self.assertEqual(records[session.id]["acp_id"], session.acp_session_id)

    def test_any_ineligible_member_preserves_family(self):
        for member_index in range(4):
            for reason in ("recent", "group", "loaded", "waking", "open", "queued"):
                with self.subTest(member=member_index, reason=reason):
                    self.manager.sessions.clear()
                    self.manager._active_pane_sessions.clear()
                    self.groups.return_value = {}
                    family = self.family()
                    member = family[member_index]
                    if reason == "recent":
                        member.last_interaction = self.now
                    elif reason == "group":
                        self.groups.return_value = {"chat:" + member.id: "group"}
                    elif reason == "loaded":
                        member.proc = Mock()
                        member.proc.poll.return_value = None
                    elif reason == "waking":
                        member._reloading = True
                    elif reason == "open":
                        self.manager._active_pane_sessions.add(member.id)
                    elif reason == "queued":
                        member._agent_message_queue = [{"text": "pending"}]
                    self.manager._archive_old_sleeping_chats()
                    self.assertEqual(set(self.manager.sessions), {s.id for s in family})
        self.cancel.assert_not_called()

    def test_recent_source_protects_fork_and_its_subagents(self):
        parent = self.session("aaaaaaaa", age=10)
        fork = self.session("bbbbbbbb")
        child = self.session("cccccccc")
        self.lineage.return_value = {
            fork.id: {"parent": parent.id, "kind": "fork"},
            child.id: {"parent": fork.id, "kind": "subagent"},
        }
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(set(self.manager.sessions), {parent.id, fork.id, child.id})
        self.cancel.assert_not_called()

    def test_recent_nested_fork_protects_source_and_sibling_fork(self):
        parent, fork, nested, sibling = self.family()
        self.lineage.return_value = {
            fork.id: {"parent": parent.id, "kind": "fork"},
            nested.id: {"parent": fork.id, "kind": "fork"},
            sibling.id: {"parent": parent.id, "kind": "fork"},
        }
        nested.last_interaction = self.now
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(len(self.manager.sessions), 4)
        self.cancel.assert_not_called()

    def test_eligible_mixed_fork_and_subagent_family_archives_together(self):
        family = self.family()
        self.lineage.return_value["bbbbbbbb"]["kind"] = "fork"
        self.lineage.return_value["dddddddd"]["kind"] = "fork"
        self.manager._archive_old_sleeping_chats()
        self.assertFalse(self.manager.sessions)
        self.archived.assert_called_once()
        records = self.archived.call_args.args[0]
        self.assertEqual(set(records), {s.id for s in family})
        self.assertEqual(records["bbbbbbbb"]["session_kind"], "fork")
        self.assertEqual(records["cccccccc"]["session_kind"], "subagent")

    def test_archived_ancestor_still_connects_active_siblings(self):
        child = self.session("bbbbbbbb")
        sibling = self.session("cccccccc", age=10)
        self.lineage.return_value = {
            child.id: {"parent": "aaaaaaaa", "kind": "subagent"},
            sibling.id: {"parent": "aaaaaaaa", "kind": "subagent"},
        }
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(set(self.manager.sessions), {child.id, sibling.id})
        self.cancel.assert_not_called()

    def test_stale_children_lists_do_not_override_current_parent(self):
        parent = self.session("aaaaaaaa")
        detached = self.session("bbbbbbbb", age=10)
        self.lineage.return_value = {
            parent.id: {"children": [detached.id]},
            detached.id: {"parent": None, "kind": "subagent"},
        }
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(set(self.manager.sessions), {detached.id})

    def test_lineage_cycle_is_bounded_and_recent_member_protects_component(self):
        first = self.session("aaaaaaaa")
        second = self.session("bbbbbbbb", age=10)
        self.lineage.return_value = {
            first.id: {"parent": second.id, "kind": "subagent"},
            second.id: {"parent": first.id, "kind": "subagent"},
        }
        self.manager._archive_old_sleeping_chats()
        self.assertEqual(len(self.manager.sessions), 2)


class AutoArchiveSettingsTests(unittest.TestCase):
    def test_authenticated_boolean_setting_round_trip(self):
        from src.routes.web import bp

        app = Flask(__name__)
        app.register_blueprint(bp)
        client = app.test_client()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(
                settings, "_SETTINGS_FILE", str(Path(directory) / "settings.json")
            ),
        ):
            with patch("src.routes.web._check_api_key", return_value=False):
                self.assertEqual(
                    client.post(
                        "/api/settings",
                        json={"key": "auto_archive_sleeping_chats", "value": True},
                    ).status_code,
                    401,
                )
            with patch("src.routes.web._check_api_key", return_value=True):
                for value in ("true", 1, None):
                    self.assertEqual(
                        client.post(
                            "/api/settings",
                            json={"key": "auto_archive_sleeping_chats", "value": value},
                        ).status_code,
                        400,
                    )
                for value in (True, False):
                    self.assertEqual(
                        client.post(
                            "/api/settings",
                            json={"key": "auto_archive_sleeping_chats", "value": value},
                        ).status_code,
                        200,
                    )
                    self.assertIs(settings.get("auto_archive_sleeping_chats"), value)
