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
    microsoft_auth.CONFIG_FILE = Path(directory) / 'config.json'
    microsoft_auth.TOKEN_FILE = Path(directory) / 'tokens.json'

    class Client:
        def acquire_token_by_refresh_token(self, token, scopes):
            time.sleep(0.05)
            return {'access_token': 'fixture', 'refresh_token': str(int(token) + 1)}

    with patch.object(microsoft_auth, 'get_msal_app', return_value=(Client(), None)):
        token, error = microsoft_auth.get_access_token()
        assert token == 'fixture' and error is None


class MicrosoftProfiles(unittest.TestCase):
    def test_profiles_partition_complete_inventory(self):
        from mcp.types import ListToolsRequest

        async def inspect():
            result = {}
            for profile in ('mail', 'extras'):
                app = await microsoft_mcp.create_app(profile)
                response = await app.request_handlers[ListToolsRequest](ListToolsRequest(method='tools/list'))
                result[profile] = {tool.name for tool in response.root.tools}
            all_names = {t.name for t in await microsoft_mcp.list_tools()}
            self.assertEqual(len(result['mail']), 9)
            self.assertEqual(len(result['extras']), 32)
            self.assertFalse(result['mail'] & result['extras'])
            self.assertEqual(result['mail'] | result['extras'], all_names)

        asyncio.run(inspect())

    def test_hidden_calls_do_not_dispatch(self):
        from mcp.types import CallToolRequest, CallToolRequestParams

        async def inspect():
            for profile, tool in (('mail', 'microsoft_calendar_list'), ('extras', 'microsoft_mail_list')):
                app = await microsoft_mcp.create_app(profile)
                request = CallToolRequest(method='tools/call', params=CallToolRequestParams(name=tool, arguments={}))
                with patch.object(microsoft_mcp, 'call_tool') as dispatch:
                    response = await app.request_handlers[CallToolRequest](request)
                    self.assertTrue(response.root.isError)
                    dispatch.assert_not_called()

        asyncio.run(inspect())

    def test_both_profiles_use_same_auth_implementation(self):
        self.assertIs(microsoft_mcp.get_access_token, microsoft_auth.get_access_token)
        self.assertIs(microsoft_mcp.get_msal_app, microsoft_auth.get_msal_app)
        self.assertEqual(microsoft_auth.TOKEN_FILE, context_templates.ROOT / 'data/microsoft/tokens.json')

    def test_invalid_profile_fails(self):
        with self.assertRaises(ValueError):
            asyncio.run(microsoft_mcp.create_app('all'))

    def test_concurrent_refresh_preserves_token_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'tokens.json'
            path.write_text(json.dumps({'refresh_token': '0'}))
            ctx = multiprocessing.get_context('fork')
            processes = [ctx.Process(target=refresh_fixture, args=(directory,)) for _ in range(4)]
            for process in processes:
                process.start()
            for process in processes:
                process.join(10)
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(json.loads(path.read_text())['refresh_token'], '4')
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_profile_migration_preserves_provider_config_and_template_selection(self):
        config = {'revision': 3, 'servers': {'microsoft': {
            'global': True,
            'kiro': {'command': 'python3', 'args': ['/repo/mcp_servers/microsoft_mcp.py'], 'env': {'TEST_PROFILE': 'yes'}},
            'opencode': {'type': 'local', 'command': ['python3', '/repo/mcp_servers/microsoft_mcp.py'], 'environment': {'TEST_PROFILE': 'yes'}},
        }}, 'templates': {'group': {'servers': ['web', 'microsoft']}}}
        self.assertTrue(context_templates.migrate_microsoft_profiles(config))
        self.assertNotIn('microsoft', config['servers'])
        self.assertTrue(config['servers']['microsoft-mail']['global'])
        self.assertFalse(config['servers']['microsoft-extras']['global'])
        self.assertEqual(config['templates']['group']['servers'], ['web', 'microsoft-mail', 'microsoft-extras'])
        for profile in ('mail', 'extras'):
            item = config['servers']['microsoft-' + profile]
            self.assertEqual(item['kiro']['args'][-2:], ['--profile', profile])
            self.assertEqual(item['opencode']['command'][-2:], ['--profile', profile])
            self.assertEqual(item['kiro']['env']['TEST_PROFILE'], 'yes')
            self.assertEqual(item['opencode']['environment']['TEST_PROFILE'], 'yes')
        saved = copy.deepcopy(config)
        self.assertFalse(context_templates.migrate_microsoft_profiles(config))
        self.assertEqual(config, saved)

    def test_saved_overrides_migrate_without_overwriting_new_choices(self):
        snapshot = {'servers': {}}
        overrides = {'microsoft': True, 'microsoft-extras': False}
        config = {'servers': {
            name: {'kiro': {'command': 'python3', 'args': ['server.py', '--profile', profile]}}
            for name, profile in [('microsoft-mail', 'mail'), ('microsoft-extras', 'extras')]
        }}
        with patch.object(context_templates, 'get_config', return_value=config):
            context_templates.apply_server_overrides(snapshot, 'kiro', overrides)
        self.assertEqual(overrides, {'microsoft-mail': True, 'microsoft-extras': False})
        self.assertEqual(set(snapshot['servers']), {'microsoft-mail'})
