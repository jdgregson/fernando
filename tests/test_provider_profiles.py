import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from flask import Flask

from src.routes.provider_profiles import bp
from src.services import provider_profiles as profiles
from src.services import acp


class ProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.data = self.root / "original"
        (self.data / "opencode").mkdir(parents=True)
        self.auth = self.data / "opencode/auth.json"
        self.auth.write_text(
            json.dumps(
                {
                    "openai": {
                        "type": "oauth",
                        "access": "fixture-access",
                        "refresh": "fixture-refresh",
                        "expires": 1,
                        "accountId": "fixture-account",
                    }
                }
            )
        )
        settings = patch(
            "src.services.settings.get_all",
            return_value={
                "default_backend": "opencode",
                "providers_opencode": True,
                "opencode_model": "openai/test",
            },
        )
        settings.start()
        self.addCleanup(settings.stop)
        for target, replacement in [
            ("ROOT", self.root / "profiles"),
            (
                "configured_environment",
                lambda: {
                    "XDG_DATA_HOME": str(self.data),
                    "CLAUDE_CONFIG_DIR": str(self.root / "claude"),
                },
            ),
            ("_servers", {}),
        ]:
            context = patch.object(profiles, target, replacement)
            context.start()
            self.addCleanup(context.stop)

    def test_adoption_preserves_bytes_and_only_exposes_metadata(self):
        before = self.auth.read_bytes()
        original_status = profiles.account_status
        current = Mock()
        current.request.return_value = {
            "data": [
                {
                    "integrationID": "openai",
                    "active": True,
                    "value": {
                        "type": "oauth",
                        "access": "fixture-access",
                        "refresh": "fixture-refresh",
                        "metadata": {"accountID": "fixture-account"},
                    },
                }
            ]
        }
        self.enterContext(patch.object(profiles, "server", return_value=current))
        with patch.object(
            profiles,
            "account_status",
            side_effect=lambda account: original_status(account)
            if account["backend"] == "opencode"
            else {"connected": False},
        ):
            result = profiles.public_profiles()
        self.assertEqual(before, self.auth.read_bytes())
        serialized = json.dumps(result)
        self.assertNotIn("fixture-access", serialized)
        self.assertNotIn("fixture-refresh", serialized)
        self.assertEqual(result["accounts"][0]["account_id"], "fixture-account")
        self.assertNotIn("connections", result["accounts"][0])
        self.assertEqual(
            (profiles.ROOT / "profiles.json").stat().st_mode & 0o777, 0o600
        )
        self.assertEqual(profiles.ROOT.stat().st_mode & 0o777, 0o700)

    def test_purpose_defaults_are_independent_and_use_account_models(self):
        profiles.registry()
        with patch.object(
            profiles, "models", return_value={"models": [{"id": "kiro-model"}]}
        ):
            profiles.set_default_model("existing-kiro", "kiro-model")
        profiles.set_default("existing-kiro", "subagent")
        profiles.set_default("existing-claude-code", "job")
        self.assertEqual(profiles.launch_selection()["profile_id"], "existing")
        self.assertEqual(
            profiles.launch_selection(purpose="subagent"),
            {"profile_id": "existing-kiro", "backend": "kiro", "model": "kiro-model"},
        )
        self.assertEqual(
            profiles.launch_selection(purpose="job")["profile_id"],
            "existing-claude-code",
        )
        self.assertEqual(
            profiles.launch_selection("existing", "openai/override", purpose="job")[
                "model"
            ],
            "openai/override",
        )
        self.assertEqual(profiles.require("existing")["default_model"], "openai/test")
        self.assertNotIn("defaults", profiles.registry())
        self.assertEqual(
            profiles.registry()["launch_defaults"]["subagent"], "existing-kiro"
        )

    def test_defaults_reject_invalid_purpose_runtime_and_model_without_writing(self):
        profiles.registry()
        before = (profiles.ROOT / "profiles.json").read_bytes()
        with self.assertRaises(ValueError):
            profiles.set_default("existing", "unknown")
        with self.assertRaises(ValueError):
            profiles.launch_selection(backend="kiro")
        with patch.object(
            profiles, "models", return_value={"models": [{"id": "openai/test"}]}
        ):
            with self.assertRaises(ValueError):
                profiles.set_default_model("existing", "openai/missing")
        self.assertEqual((profiles.ROOT / "profiles.json").read_bytes(), before)

    def test_legacy_selection_is_pinned_despite_later_defaults(self):
        selection = profiles.migrate_selection(
            {"backend": "opencode", "model": "openai/test"}
        )
        profiles.set_default("existing-kiro", "job")
        self.assertEqual(selection["profile_id"], "existing")
        self.assertEqual(profiles.migrate_selection(selection), selection)
        self.assertEqual(
            profiles.launch_selection(**selection, purpose="job"), selection
        )

    def test_legacy_missing_model_is_pinned_to_migration_settings(self):
        profiles.registry()
        with patch.object(
            profiles, "models", return_value={"models": [{"id": "openai/new"}]}
        ):
            profiles.set_default_model("existing", "openai/new")
        selected = profiles.migrate_selection({"backend": "opencode", "model": None})
        self.assertEqual(
            selected,
            {"backend": "opencode", "profile_id": "existing", "model": "openai/test"},
        )

    def test_provider_catalog_does_not_depend_on_chat_default_runtime(self):
        profiles.set_default("existing-kiro")
        current = Mock()
        current.request.side_effect = [
            {"data": [{"id": "opencode.provider.openai"}]},
            {
                "data": [
                    {"id": "openai", "name": "OpenAI", "methods": [{"type": "key"}]}
                ]
            },
        ]
        with (
            patch("agent_backends.enabled", return_value=True),
            patch("agent_backends.installed", return_value=True),
            patch.object(profiles, "server", return_value=current) as server,
        ):
            result = profiles.providers()
        server.assert_called_once_with("existing")
        self.assertEqual(len(result["providers"]), 5)
        self.assertIn("bedrock", [p["id"] for p in result["providers"]])
        self.assertIn("custom-inference", [p["id"] for p in result["providers"]])

    def test_provider_list_does_not_render_login_forms(self):
        current = Mock()
        current.request.return_value = {
            "data": [
                {
                    "id": "opencode",
                    "name": "OpenCode",
                    "connections": [],
                    "methods": [
                        {
                            "type": "oauth",
                            "form": [
                                {
                                    "key": "server",
                                    "hidden": True,
                                    "default": "https://example.test",
                                }
                            ],
                        }
                    ],
                }
            ]
        }
        with (
            patch("agent_backends.enabled", return_value=True),
            patch("agent_backends.installed", return_value=True),
            patch.object(profiles, "server", return_value=current),
            patch.object(profiles, "login_methods") as render,
        ):
            ids = [item["id"] for item in profiles.providers()["providers"]]
        render.assert_not_called()
        self.assertIn("bedrock", ids)
        self.assertIn("opencode", ids)

    def test_hidden_login_fields_remain_with_opencode(self):
        methods = profiles.login_methods(
            {
                "methods": [
                    {
                        "type": "oauth",
                        "form": [
                            {
                                "key": "server",
                                "type": "string",
                                "hidden": True,
                                "default": "https://example.test",
                            },
                            {"key": "tenant", "type": "string", "title": "Tenant"},
                        ],
                    }
                ]
            }
        )
        self.assertEqual(
            methods[0]["prompts"],
            [{"key": "tenant", "message": "Tenant", "type": "text"}],
        )

    @patch("requests.Session.get")
    def test_custom_inference_account(self, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"data": [{"id": "org/model"}]}
        data = dict(
            url="https://example.org/v1/",
            headers={
                "X-Project": "fixture-id",
                "Authorization": "Bearer fixture-token",
            },
        )
        with self.assertRaisesRegex(ValueError, "context"):
            profiles.create("Local", provider_id="custom-inference", setup=data)
        get.assert_not_called()
        account = profiles.create(
            "Local", provider_id="custom-inference", setup=dict(data, context=32000)
        )
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        self.assertEqual(get.call_args.args[0], "https://example.org/v1/models")
        pid = account["id"]
        self.assertEqual(get.call_args.kwargs["headers"], data["headers"])
        model = "custom-inference/org/model"
        profiles.set_default_model(pid, model)
        self.assertEqual(profiles.launch_selection(pid)["model"], model)
        profiles.update_inference(pid, dict(url="https://other.org", context=16384))
        provider = profiles.inference.provider(account, model)
        self.assertEqual(provider["models"]["org/model"]["limit"]["context"], 16384)
        self.assertEqual(provider["models"]["org/model"]["limit"]["output"], 4096)
        self.assertEqual(provider["options"]["baseURL"], "https://example.org/v1")
        self.assertEqual(provider["options"]["headers"], data["headers"])
        public = json.dumps(
            [
                profiles.account_status(account),
                profiles.registry(),
                profiles.models(pid),
            ]
        )
        self.assertNotIn("fixture-token", public)
        self.assertNotIn("fixture-id", public)
        profiles.update_inference(
            pid,
            dict(
                context=16384, headers={"Authorization": None, "X-Project": "changed"}
            ),
        )
        self.assertEqual(
            get.call_args.kwargs["headers"],
            {"Authorization": "Bearer fixture-token", "X-Project": "changed"},
        )
        profiles.update_inference(pid, dict(context=16384, headers={}))
        self.assertEqual(
            profiles.inference.provider(account, model)["options"]["headers"], {}
        )
        profiles.delete(pid)
        self.assertFalse(profiles.inference.path(account).exists())

    def test_custom_header_validation(self):
        for headers in (
            {"Host": "example.org"},
            {"X-Test": "a\nb"},
            {"x": "a", "X": "b"},
            {"New": None},
        ):
            with self.assertRaises(ValueError):
                profiles.inference.request_headers(headers, {})

    def test_job_migration_preserves_worker_reviewer_and_draft_bindings(self):
        from src.services.jobs import JobStore

        store = JobStore(self.root / "jobs.sqlite3")
        worker = {"backend": "opencode", "model": "openai/test"}
        reviewer = {"backend": "kiro", "model": "kiro/test"}
        job = store.create("Migration", "Preserve account choices", worker, reviewer)
        with store.connect() as db:
            db.execute(
                "UPDATE jobs SET draft=? WHERE id=?",
                (json.dumps({"worker": worker, "reviewer": reviewer}), job["id"]),
            )
        profiles.set_default("existing-claude-code", "job")
        store.migrate_accounts()
        saved = store.get(job["id"])
        self.assertEqual(saved["worker"], {**worker, "profile_id": "existing"})
        self.assertEqual(saved["reviewer"], {**reviewer, "profile_id": "existing-kiro"})
        for role in ("worker", "reviewer"):
            self.assertEqual(saved["draft"][role], saved[role])
        store.migrate_accounts()
        self.assertEqual(store.get(job["id"]), saved)

    def test_automation_migration_pins_explicit_runtime_and_keeps_default_rules_dynamic(
        self,
    ):
        from src.services import automation

        rules = self.root / "rules.json"
        rules.write_text(
            json.dumps([{"id": "explicit", "backend": "opencode"}, {"id": "default"}])
        )
        with patch.object(automation, "RULES_FILE", str(rules)):
            migrated = automation._load_rules()
            self.assertEqual(
                migrated[0],
                {
                    "id": "explicit",
                    "backend": "opencode",
                    "profile_id": "existing",
                    "model": "openai/test",
                },
            )
            self.assertEqual(migrated[1], {"id": "default"})
            profiles.set_default("existing-kiro", "subagent")
            self.assertEqual(automation._load_rules(), migrated)

    def test_acp_creation_uses_the_requested_purpose_and_preserves_saved_defaults(self):
        profiles.registry()
        profiles.set_default("existing-kiro", "subagent")
        with (
            patch.object(acp.threading, "Thread"),
            patch(
                "src.services.context_templates.resolve",
                return_value={"initial_prompt": ""},
            ),
            patch.object(acp.get_provider("kiro"), "validate_start"),
        ):
            manager = acp.ACPManager()
            session_id = manager.create_session(
                purpose="subagent", model="chosen-model"
            )
        session = manager.sessions[session_id]
        self.assertEqual(session.backend, "kiro")
        self.assertEqual(session.profile_id, "existing-kiro")
        self.assertEqual(session.model, "chosen-model")
        self.assertNotEqual(
            profiles.require("existing-kiro")["default_model"], "chosen-model"
        )

    def test_accounts_have_distinct_credential_databases(self):
        first = profiles.environment("existing")
        second = profiles.create("Second account")
        other = profiles.environment(second["id"])
        self.assertNotEqual(first["XDG_DATA_HOME"], other["XDG_DATA_HOME"])
        self.assertNotEqual(first["OPENCODE_DB"], other["OPENCODE_DB"])
        with patch.object(profiles, "server") as server:
            server.return_value.request.return_value = {"data": []}
            self.assertEqual(profiles.credentials(second["id"]), {})
        self.assertNotIn(
            "fixture-refresh", (profiles.ROOT / "profiles.json").read_text()
        )
        with self.assertRaises(ValueError):
            profiles.environment("../../original")

    def test_default_changes_account_selection_without_changing_current_chats(self):
        second = profiles.create("Second")
        session = acp.ACPSession("a1234567", backend="opencode")
        session.profile_id = profiles.current_account()["id"]
        original_model = session.model
        profiles.set_default(second["id"])
        self.assertEqual(profiles.require(None)["id"], second["id"])
        self.assertEqual(session.profile_id, "existing")
        self.assertEqual(session.model, original_model)
        self.assertEqual(profiles.current_account(session.profile_id)["id"], "existing")

    def test_legacy_accounts_keep_migration_binding_and_missing_accounts_fail(self):
        second = profiles.create("Second")
        profiles.set_default(second["id"])
        for record in ({}, {"profile_id": "existing"}, {"current_account": None}):
            with self.subTest(record=record):
                self.assertEqual(
                    profiles.current_account(profiles.stored_account(record))["id"],
                    "existing",
                )
        with self.assertRaisesRegex(ValueError, "unavailable"):
            profiles.current_account("deleted")
        self.assertEqual(
            profiles.current_account(
                profiles.stored_account({"current_account": "existing"})
            )["id"],
            "existing",
        )
        self.assertEqual(
            profiles.stored_account({"profile_id": second["id"]}), second["id"]
        )

    def test_new_chat_uses_default_unless_an_account_is_selected(self):
        second = profiles.create("Second")
        with (
            patch.object(acp.threading, "Thread"),
            patch(
                "src.services.context_templates.resolve",
                return_value={"initial_prompt": ""},
            ),
            patch.object(acp.get_provider("opencode"), "validate_start"),
            patch.object(
                profiles, "models", return_value={"models": [{"id": "openai/test"}]}
            ),
        ):
            manager = acp.ACPManager()
            original_id = manager.create_session(backend="opencode")
            profiles.set_default_model(second["id"], "openai/test")
            profiles.set_default(second["id"])
            default_id = manager.create_session(backend="opencode")
            explicit_id = manager.create_session(
                backend="opencode", profile_id="existing"
            )
        self.assertEqual(manager.sessions[original_id].profile_id, "existing")
        self.assertEqual(manager.sessions[default_id].profile_id, second["id"])
        self.assertEqual(manager.sessions[explicit_id].profile_id, "existing")

    def test_archived_chat_restoration_keeps_current_account_or_uses_default(self):
        second = profiles.create("Second")
        profiles.set_default(second["id"])
        for saved, expected in [
            ({}, "existing"),
            ({"profile_id": "existing"}, "existing"),
            ({"current_account": "existing"}, "existing"),
        ]:
            with self.subTest(saved=saved), patch.object(acp.threading, "Thread"):
                manager = acp.ACPManager()
                record = {
                    "acp_id": "ses_archive",
                    "backend": "opencode",
                    "model": "openai/test",
                    **saved,
                }
                with (
                    patch.object(manager, "_recover_orphans"),
                    patch.object(
                        acp, "_load_archived_map", return_value={"a7654321": record}
                    ),
                    patch.object(acp, "_save_archived_map"),
                    patch.object(manager, "_save"),
                ):
                    self.assertTrue(manager.restore_session("a7654321", sleeping=True))
                session = manager.sessions["a7654321"]
                launch = session.provider.launch(session, {}, [])
                self.assertEqual(session.profile_id, expected)
                self.assertEqual(session.acp_session_id, "ses_archive")
                self.assertEqual(session.model, "openai/test")
                self.assertEqual(
                    launch.environment["XDG_DATA_HOME"],
                    str(profiles.ROOT / "opencode-v2" / expected / "data"),
                )

    def test_launch_rejects_missing_account_without_changing_native_history_or_model(
        self,
    ):
        second = profiles.create("Second")
        profiles.set_default(second["id"])
        session = acp.ACPSession("d1234567", backend="opencode")
        session.acp_session_id = "ses_native_history"
        session.profile_id = "removed-account"
        model = session.model
        with self.assertRaisesRegex(ValueError, "unavailable"):
            session.provider.launch(session, {}, [])
        self.assertEqual(session.profile_id, "removed-account")
        self.assertEqual(session.acp_session_id, "ses_native_history")
        self.assertEqual(session.model, model)

    def test_only_current_account_is_persisted_and_switches_do_not_record_account_history(
        self,
    ):
        manager = acp.ACPManager()
        session = acp.ACPSession("e1234567", backend="opencode")
        session.acp_session_id = "ses_current"
        session.profile_id = "existing"
        manager.sessions[session.id] = session
        with patch.object(acp, "_save_sessions_map") as save:
            manager._save()
        record = save.call_args.args[0][session.id]
        self.assertEqual(record["current_account"], "existing")
        self.assertNotIn("profile_id", record)
        with patch.object(session, "_save_history"):
            session.publish_update({"type": "profile_changed", "profile_id": "other"})
        self.assertEqual(session.history, [])

    def test_openai_device_login_uses_native_headless_method(self):
        integration = {
            "id": "openai",
            "name": "OpenAI",
            "connections": [],
            "methods": [
                {"type": "key"},
                {"type": "env", "names": ["OPENAI_API_KEY"]},
                {
                    "type": "oauth",
                    "id": "chatgpt-token-sharing",
                    "label": "Sign in with ChatGPT",
                },
                {
                    "type": "oauth",
                    "id": "chatgpt-browser",
                    "label": "Codex browser (legacy)",
                },
                {
                    "type": "oauth",
                    "id": "chatgpt-headless",
                    "label": "Codex device code (legacy)",
                },
            ],
        }
        current = Mock(lock=threading.RLock(), flow=None)
        catalog = [
            {"data": [{"id": "opencode.provider.openai"}]},
            {"data": [integration]},
            {"data": []},
        ]
        current.request.side_effect = catalog * 2 + [
            {
                "data": {
                    "mode": "auto",
                    "url": "https://example.test/device",
                    "instructions": "Enter code: TEST",
                    "attemptID": "attempt",
                }
            },
        ]
        with patch.object(profiles, "server", return_value=current):
            methods = profiles.catalog("existing")["providers"][0]["methods"]
            self.assertEqual(
                [m["id"] for m in methods],
                [None, "chatgpt-token-sharing", "chatgpt-browser", "chatgpt-headless"],
            )
            flow = profiles.authenticate("existing", "openai", 3, {})
        self.assertEqual(
            [call.args[1] for call in current.request.call_args_list[:-1]],
            ["/api/plugin", "/api/integration", "/api/model"] * 2,
        )
        current.request.assert_called_with(
            "POST",
            "/api/integration/openai/connect/oauth",
            {"methodID": "chatgpt-headless"},
        )
        self.assertEqual(flow["method"], "auto")
        self.assertEqual(flow["instructions"], "Enter code: TEST")

    def test_catalog_redacts_runtime_provider_options(self):
        current = Mock()
        current.request.side_effect = [
            {"data": [{"id": "opencode.provider.openai"}]},
            {
                "data": [
                    {
                        "id": "openai",
                        "name": "OpenAI",
                        "options": {"apiKey": "secret"},
                        "connections": [{"type": "credential"}],
                        "methods": [
                            {"type": "oauth", "id": "device", "label": "Device login"}
                        ],
                    }
                ],
            },
            {
                "data": [
                    {
                        "providerID": "openai",
                        "id": "test",
                        "name": "Test",
                        "settings": {"key": "secret"},
                    }
                ]
            },
        ]
        with patch.object(profiles, "server", return_value=current):
            result = profiles.catalog("existing")
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(result["providers"][0]["models"][0]["id"], "openai/test")

    def test_native_tools_reload_only_changed_opencode_account(self):
        app = Flask(__name__)
        app.register_blueprint(bp)
        client = app.test_client()
        self.enterContext(patch("src.routes.web._check_api_key", return_value=True))
        self.enterContext(patch.object(profiles, "account_status", return_value={}))
        reload = self.enterContext(patch.object(acp.acp_manager, "reload_provider"))
        other = profiles.create("Other OpenCode")
        url = "/api/provider-profiles/existing/native-tool"
        data = {"name": "shell", "enabled": True}
        for invalid in (
            {"name": "execute", "enabled": True},
            {"name": "shell", "enabled": "true"},
        ):
            self.assertEqual(client.post(url, json=invalid).status_code, 400)
        self.assertEqual(
            client.post(
                url.replace("existing", "existing-kiro"), json=data
            ).status_code,
            400,
        )
        for _ in range(2):
            self.assertEqual(client.post(url, json=data).status_code, 200)
        reload.assert_called_once_with("existing")
        accounts = {a["id"]: a for a in profiles.public_profiles()["accounts"]}
        self.assertEqual(
            [t["name"] for t in accounts["existing"]["native_tools"] if t["enabled"]],
            ["shell"],
        )
        self.assertFalse(
            any(t["enabled"] for t in accounts[other["id"]]["native_tools"])
        )
        self.assertNotIn("native_tools", accounts["existing-kiro"])
        self.assertEqual(
            client.post(url, json={**data, "enabled": False}).status_code, 200
        )
        self.assertEqual(profiles.get("existing")["native_tools"], [])
        self.assertEqual(reload.call_count, 2)

    def test_compaction_is_scoped_to_opencode_account_launch(self):
        app = Flask(__name__)
        app.register_blueprint(bp)
        client = app.test_client()
        self.enterContext(patch("src.routes.web._check_api_key", return_value=True))
        url = "/api/provider-profiles/existing/compaction"
        session = acp.ACPSession("d1234567", backend="opencode")
        session.profile_id = "existing"
        session.model = "openai/test"

        def config():
            launch = session.provider.launch(session, {}, [])
            return json.loads(launch.environment["OPENCODE_CONFIG_CONTENT"])

        self.assertNotIn("compaction", config())
        models = [
            {
                "providerID": "openai",
                "id": "test",
                "limit": {"context": 400000, "input": 272000},
            },
            {"providerID": "openai", "id": "other", "limit": {"context": 1000000}},
        ]
        current = self.enterContext(patch.object(profiles, "server")).return_value
        plugins = [[], [{"id": "opencode.models.dev"}]]

        def snapshot(method, path):
            if path == "/api/plugin":
                return {"data": plugins.pop(0) if len(plugins) > 1 else plugins[0]}
            self.assertEqual(path, "/api/model")
            self.assertEqual(len(plugins), 1)
            return {"data": models}

        current.request.side_effect = snapshot
        reload_provider = self.enterContext(
            patch.object(acp.acp_manager, "reload_provider")
        )
        self.assertEqual(client.post(url, json={"compact_at": 230000}).status_code, 200)
        reload_provider.assert_called_once_with("existing")
        self.assertEqual(client.post(url, json={"compact_at": 230000}).status_code, 200)
        with patch.object(profiles, "account_status", return_value={}):
            accounts = profiles.public_profiles()["accounts"]
            self.assertEqual(
                [a["id"] for a in accounts if a.get("compact_at") == 230000],
                ["existing"],
            )
        for invalid in (0, 272000, 400000, 1.5, True, "230000"):
            self.assertEqual(
                client.post(url, json={"compact_at": invalid}).status_code, 400
            )
        self.assertEqual(client.post(url, json={}).status_code, 400)
        self.assertEqual(
            client.post(
                url.replace("existing", "existing-kiro"), json={"compact_at": 230000}
            ).status_code,
            400,
        )
        self.assertEqual(config()["compaction"], {"buffer": 42000})
        session.model = "openai/other"
        self.assertEqual(config()["compaction"], {"buffer": 770000})
        reload_provider.assert_called_once_with("existing")
        reload_provider.reset_mock()
        self.assertEqual(client.post(url, json={"compact_at": None}).status_code, 200)
        reload_provider.assert_called_once_with("existing")
        self.assertNotIn("compaction", config())

    def test_profile_endpoints_require_authentication(self):
        app = Flask(__name__)
        app.register_blueprint(bp)
        client = app.test_client()
        routes = [
            ("GET", ""),
            ("POST", ""),
            ("POST", "/existing/default"),
            ("GET", "/existing/catalog"),
            ("GET", "/existing/models"),
            ("POST", "/existing/default-model"),
            ("POST", "/existing/compaction"),
            ("POST", "/existing/native-tool"),
            ("POST", "/existing/authenticate"),
            ("GET", "/existing/authentication/test"),
            ("POST", "/existing/authentication/test"),
            ("POST", "/existing/authentication/test/cancel"),
            ("POST", "/chat/a1234567"),
        ]
        with patch("src.routes.web._check_api_key", return_value=False):
            for method, path in routes:
                with self.subTest(path=path, method=method):
                    self.assertEqual(
                        client.open(
                            "/api/provider-profiles" + path, method=method, json={}
                        ).status_code,
                        401,
                    )

    def test_switch_rejects_busy_chat_before_stopping_it(self):
        manager = acp.ACPManager()
        session = acp.ACPSession("b1234567", backend="opencode")
        session.acp_session_id = "ses_fixture"
        session._is_prompting = True
        manager.sessions[session.id] = session
        with (
            patch.object(
                profiles, "models", return_value={"models": [{"id": "openai/test"}]}
            ),
            patch.object(session, "stop") as stop,
        ):
            with self.assertRaisesRegex(ValueError, "Wait for the chat"):
                manager.switch_profile(session.id, "existing", "openai/test")
            stop.assert_not_called()

    def test_switch_resumes_native_session_and_persists_profile(self):
        manager = acp.ACPManager()
        session = acp.ACPSession("c1234567", backend="opencode")
        session.acp_session_id = "ses_fixture"
        manager.sessions[session.id] = session
        profile = profiles.create("Destination")
        session.profile_id = "existing"
        source, target = Mock(), Mock()
        source.session_tree.return_value = {"ses_fixture": None}
        target.session_tree.side_effect = [{}, {"ses_fixture": None}]
        exported = {"data": {"messages": [{"text": "hello"}]}}
        source.request.side_effect = [exported, None]
        target.request.side_effect = [{"data": {"id": "ses_fixture"}}, exported]
        with (
            patch.object(profiles, "server", side_effect=[source, target]),
            patch.object(
                profiles, "models", return_value={"models": [{"id": "openai/test"}]}
            ),
            patch.object(session, "stop"),
            patch.object(session, "publish_update"),
            patch.object(manager, "_save") as save,
            patch.object(acp.threading, "Thread") as thread,
        ):
            manager.switch_profile(session.id, profile["id"], "openai/test")
        self.assertEqual(session.profile_id, profile["id"])
        source.request.assert_called_with("DELETE", "/api/session/ses_fixture")
        self.assertEqual(session.acp_session_id, "ses_fixture")
        self.assertEqual(session.model, "openai/test")
        save.assert_called_once()
        self.assertEqual(thread.call_args.kwargs["target"], manager._load_existing)
        self.assertEqual(thread.call_args.kwargs["args"][2], "ses_fixture")

    def test_browser_callback_rejects_unrelated_urls_and_states(self):
        current = Mock()
        current.flow = {
            "id": "flow",
            "status": "pending",
            "url": "https://auth.example/authorize?redirect_uri=http%3A%2F%2Flocalhost%3A1455%2Fauth%2Fcallback&state=expected",
        }
        with (
            patch.object(profiles, "server", return_value=current),
            patch.object(profiles.requests, "Session") as client,
        ):
            for callback in [
                "http://example.com:1455/auth/callback?state=expected",
                "http://localhost:1455/private?state=expected",
                "http://localhost:1455/auth/callback?state=wrong",
                "http://localhost:1455/auth/callback?state=expected#fragment",
            ]:
                with self.subTest(callback=callback), self.assertRaises(ValueError):
                    profiles.relay_callback("existing", "flow", callback)
            client.assert_not_called()

    def test_cancellation_deletes_only_matching_pending_attempt(self):
        profiles.registry()
        current = Mock()
        current.lock = threading.RLock()
        current.flow = {"id": "flow", "status": "pending", "attempt": "/attempt"}
        profiles._servers["existing"] = current
        profiles.cancel("existing", "other")
        current.request.assert_not_called()
        profiles.cancel("existing", "flow")
        current.request.assert_called_once_with("DELETE", "/attempt")
        current.close.assert_not_called()

    def test_login_cannot_add_another_provider_to_an_account(self):
        with patch.object(profiles, "server") as server:
            with self.assertRaisesRegex(ValueError, "exactly one"):
                profiles.authenticate("existing", "anthropic", 0, {})
        server.assert_not_called()

    def test_collection_migration_retains_credentials_and_maps_chat_models(self):
        self.auth.write_text(
            json.dumps(
                {
                    "openai": {"type": "oauth", "refresh": "first"},
                    "anthropic": {"type": "api", "key": "second"},
                }
            )
        )
        before = self.auth.read_bytes()
        accounts = profiles.registry()["profiles"]
        upstream = [a for a in accounts if a["backend"] == "opencode"]
        self.assertEqual(len(upstream), 2)
        anthropic = profiles.current_account("existing", "opencode", "anthropic/test")
        self.assertEqual(anthropic["provider"], "anthropic")
        self.assertNotEqual(anthropic["id"], "existing")
        self.assertEqual(self.auth.read_bytes(), before)
        self.assertEqual(profiles.registry()["profiles"], accounts)

    def test_defaults_and_credential_directories_are_independent_for_all_runtimes(self):
        for backend in ("kiro", "claude-code", "opencode"):
            provider = "openai" if backend == "opencode" else backend
            previous = profiles.current_account(None, backend)
            second = profiles.create("Second " + backend, backend, provider)
            self.assertNotEqual(previous["data_home"], second["data_home"])
            profiles.set_default(second["id"])
            self.assertEqual(profiles.require(None, backend)["id"], second["id"])
            self.assertEqual(
                profiles.current_account(previous["id"], backend)["id"], previous["id"]
            )
            with self.assertRaises(ValueError):
                profiles.require(
                    second["id"], "claude-code" if backend != "claude-code" else "kiro"
                )
        self.assertTrue((Path(second["data_home"]).parent).is_dir())

    def test_kiro_and_claude_switch_preserve_native_conversations(self):
        for backend in ("kiro", "claude-code"):
            with self.subTest(backend=backend):
                account = profiles.create("Second", backend, backend)
                manager = acp.ACPManager()
                session = acp.ACPSession("c1234567", backend=backend)
                session.acp_session_id = "native-conversation"
                manager.sessions[session.id] = session
                with (
                    patch.object(
                        profiles,
                        "models",
                        return_value={"models": [{"id": "test-model"}]},
                    ),
                    patch.object(session, "stop"),
                    patch.object(session, "publish_update"),
                    patch.object(manager, "_save"),
                    patch.object(acp.threading, "Thread"),
                ):
                    manager.switch_profile(session.id, account["id"], "test-model")
                self.assertEqual(session.profile_id, account["id"])
                self.assertEqual(session.acp_session_id, "native-conversation")
                if backend == "kiro":
                    launch = session.provider.launch(
                        session, {"KIRO_HOME": "/context"}, []
                    )
                    self.assertEqual(launch.environment["KIRO_HOME"], "/context")
                    self.assertEqual(
                        launch.environment["XDG_DATA_HOME"], account["data_home"]
                    )
                else:
                    with patch.object(session.provider, "validate_start"):
                        launch = session.provider.launch(session, {}, [])
                    self.assertEqual(
                        launch.environment["CLAUDE_CONFIG_DIR"], account["data_home"]
                    )
                    self.assertTrue(
                        (Path(account["data_home"]) / "projects").is_symlink()
                    )


if __name__ == "__main__":
    unittest.main()
