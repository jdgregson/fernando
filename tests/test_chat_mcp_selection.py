import copy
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
            patcher = patch.object(target, 'HISTORY_DIR', value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.session = acp.ACPSession('deadbeef', backend='kiro')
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

    def test_agent_batch_load_is_atomic_and_waits_for_turn_end(self):
        self.config['servers']['other'] = {'kiro': {'command': 'other-server'}}
        self.session._is_prompting = True
        with patch.object(context_templates, 'get_config', return_value=self.config), patch.object(acp.threading, 'Thread') as thread:
            result = self.manager.load_mcp_servers(self.session.id, ['extra', 'other'])
        thread.assert_not_called()
        self.assertTrue(result['queued'])
        self.assertEqual(self.session.mcp_overrides, {'extra': True, 'other': True})
        self.assertEqual(len(self.session._agent_message_queue), 1)
        self.assertTrue(self.session._agent_message_queue[0]['mcp_load_resume'])
        self.manager._save.assert_called_once()

    def test_invalid_batch_does_not_partially_select_servers(self):
        self.session._is_prompting = True
        with patch.object(context_templates, 'get_config', return_value=self.config):
            for names in ([], 'extra', ['extra', 'missing'], ['extra', {}]):
                with self.assertRaises(ValueError):
                    self.manager.load_mcp_servers(self.session.id, names)
        self.assertEqual(self.session.mcp_overrides, {})
        self.assertEqual(self.session._agent_message_queue, [])
        self.manager._save.assert_not_called()

    def test_agent_load_cannot_interrupt_an_idle_tool_response(self):
        with patch.object(context_templates, 'get_config', return_value=self.config):
            with self.assertRaisesRegex(ValueError, 'active chat turn'):
                self.manager.load_mcp_servers(self.session.id, ['extra'])

    def test_already_connected_is_noop(self):
        self.session._is_prompting = True
        self.session.proc = Mock()
        self.session.proc.poll.return_value = None
        self.session.context_snapshot = {'servers': {'extra': {}}}
        self.session.mcp_startup.servers = {'extra': {'status': 'connected'}}
        with patch.object(context_templates, 'get_config', return_value=self.config):
            result = self.manager.load_mcp_servers(self.session.id, ['extra'])
        self.assertTrue(result['already_loaded'])
        self.assertFalse(result['queued'])
        self.assertFalse(self.session.mcp_reload_pending)
        self.assertEqual(self.session._agent_message_queue, [])
        self.manager._save.assert_not_called()

    def test_repeated_load_coalesces_continuation_and_survives_history_restore(self):
        self.session._is_prompting = True
        with patch.object(context_templates, 'get_config', return_value=self.config):
            self.manager.load_mcp_servers(self.session.id, ['extra'])
            self.manager.load_mcp_servers(self.session.id, ['extra'])
        queued = list(self.session._agent_message_queue)
        self.assertEqual(len(queued), 1)
        recorded = acp.chat_history.read_local(self.session.id)
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0]['id'], queued[0]['id'])
        self.session._agent_message_queue = []
        self.session._load_history()
        self.assertEqual(self.session._agent_message_queue, recorded)
        with patch.object(acp, 'acp_manager', self.manager), patch.object(acp.threading, 'Thread') as thread:
            self.session._is_prompting = False
            self.session._drain_agent_messages()
            thread.assert_called_once()
        self.assertEqual(self.session._agent_message_queue, recorded)

    def test_state_distinguishes_selection_connection_and_failure(self):
        self.config['servers']['extra']['description'] = 'Optional capability'
        self.session.proc = Mock()
        self.session.proc.poll.return_value = None
        self.session.mcp_overrides = {'extra': True}
        with patch.object(context_templates, 'get_config', return_value=self.config):
            for status in ('pending', 'failed', 'unconfirmed', 'connected'):
                self.session.mcp_startup.servers = {'extra': {'status': status, 'error': 'fixture' if status == 'failed' else ''}}
                server = self.manager.mcp_state(self.session.id)['mcp_servers'][0]
                self.assertEqual(server['loaded'], status == 'connected')
                self.assertTrue(server['selected'])
                self.assertEqual(server['description'], 'Optional capability')
            self.session.proc = None
            self.assertFalse(self.manager.mcp_state(self.session.id)['mcp_servers'][0]['loaded'])

    def test_api_auth_and_info_panel_share_loader_state(self):
        from flask import Flask
        from src.routes import web
        from src.services.service_boundary import RUNTIME_ENDPOINTS

        app = Flask(__name__)
        app.register_blueprint(web.bp)
        client = app.test_client()
        self.session._is_prompting = True
        with patch.object(web, 'acp_manager', self.manager), patch.object(context_templates, 'get_config', return_value=self.config):
            with patch.object(web, '_check_api_key', return_value=False):
                self.assertEqual(client.post('/api/chats/deadbeef/mcp/load', json={'servers': ['extra']}).status_code, 401)
                self.assertEqual(client.get('/api/chats/deadbeef/context').status_code, 401)
            with patch.object(web, '_check_api_key', return_value=True):
                loaded = client.post('/api/chats/deadbeef/mcp/load', json={'servers': ['extra']})
                self.assertEqual(loaded.status_code, 200)
                modal = client.get('/api/chats/deadbeef/context').get_json()
                self.assertEqual(modal['mcp_servers'], loaded.get_json()['mcp_servers'])
                self.assertTrue(modal['mcp_reload_pending'])
                self.assertEqual(client.post('/api/chats/deadbeef/mcp/load', json={'servers': ['missing']}).status_code, 400)
        self.assertIn('web.api_chat_mcp_load', RUNTIME_ENDPOINTS)
