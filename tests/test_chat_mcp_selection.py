import copy
import threading
import unittest
from unittest.mock import Mock, patch

from src.services import acp, context_templates


class ChatMcpSelectionTests(unittest.TestCase):
    def setUp(self):
        self.session = acp.ACPSession('mcp-test', backend='kiro')
        self.session.acp_session_id = 'native-conversation'
        self.session.ready = True
        self.manager = object.__new__(acp.ACPManager)
        self.manager._lock = threading.Lock()
        self.manager.sessions = {self.session.id: self.session}
        self.manager._save = Mock()
        self.config = {'servers': {'extra': {'kiro': {'command': 'test-server'}}}}

    def select(self, enabled):
        with patch.object(context_templates, 'get_config', return_value=self.config):
            return self.manager.set_mcp_server(self.session.id, 'extra', enabled)

    def test_active_turn_defers_reload_and_coalesces_selection(self):
        self.session._is_prompting = True
        with patch.object(acp.threading, 'Thread') as thread:
            self.assertTrue(self.select(True)['queued'])
            self.assertTrue(self.select(False)['queued'])
            thread.assert_not_called()
        self.assertEqual(self.session.mcp_overrides, {'extra': False})
        self.assertTrue(self.session.mcp_reload_pending)
        self.assertEqual(self.manager._save.call_count, 2)

    def test_turn_end_reloads_before_queued_messages(self):
        self.session.mcp_reload_pending = True
        self.session._agent_message_queue = [{'id': 'next', 'type': 'user_message_queued', 'text': 'next'}]
        with patch.object(acp, 'acp_manager', self.manager), patch.object(acp.threading, 'Thread') as thread:
            self.session._drain_agent_messages()
            thread.assert_called_once()
            self.assertTrue(self.session._reloading)
            self.assertEqual(len(self.session._agent_message_queue), 1)

    def test_idle_selection_starts_reload(self):
        with patch.object(acp.threading, 'Thread') as thread:
            self.assertFalse(self.select(True)['queued'])
            thread.return_value.start.assert_called_once()
        self.assertFalse(self.session.ready)

    def test_retry_and_finishing_are_not_interrupted(self):
        for field in ('_retry_pending', '_turn_finishing', '_is_prompting'):
            setattr(self.session, field, True)
            self.session.mcp_reload_pending = True
            with patch.object(acp.threading, 'Thread') as thread:
                self.assertFalse(self.manager.reload_mcp_context(self.session.id))
                thread.assert_not_called()
            setattr(self.session, field, False)

    def test_overrides_preserve_documents_and_other_servers(self):
        snapshot = {'documents': [{'content': 'keep'}], 'servers': {'base': {}, 'remove': {}}}
        original = copy.deepcopy(self.config)
        with patch.object(context_templates, 'get_config', return_value=self.config):
            context_templates.apply_server_overrides(snapshot, 'kiro', {'extra': True, 'remove': False})
        self.assertEqual(set(snapshot['servers']), {'base', 'extra'})
        self.assertEqual(snapshot['documents'], [{'content': 'keep'}])
        self.assertEqual(self.config, original)

    def test_invalid_server_or_value_rejected(self):
        with patch.object(context_templates, 'get_config', return_value=self.config):
            for name, value in [('unknown', True), ('extra', 'true')]:
                with self.assertRaises(ValueError):
                    self.manager.set_mcp_server(self.session.id, name, value)
        self.manager._save.assert_not_called()

    def test_reload_resumes_same_native_conversation(self):
        self.session.unload = Mock()
        self.manager._load_existing = Mock()
        self.manager._reload_mcp_context(self.session)
        self.session.unload.assert_called_once()
        self.manager._load_existing.assert_called_once_with(self.session.id, self.session, 'native-conversation')

    def test_pending_selection_is_in_durable_session_record(self):
        self.session.mcp_overrides = {'extra': True}
        self.session.mcp_reload_pending = True
        with patch.object(acp, '_save_sessions_map') as save:
            acp.ACPManager._save(self.manager)
        record = save.call_args.args[0][self.session.id]
        self.assertEqual(record['mcp_overrides'], {'extra': True})
        self.assertTrue(record['mcp_reload_pending'])
