from contextlib import ExitStack
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import agent_backends as backends
from steering_storage import (
    migrate_document_paths,
    migrate_steering,
    steering_directory,
)
from src.services import acp, context_templates, memory, settings, subagent_core


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "configure_providers", ROOT / "scripts/configure-providers.py"
)
configure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configure)


class PortabilityTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.home = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.stack.enter_context(
            patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.bin)})
        )
        self.config = {}
        self.stack.enter_context(
            patch.object(backends, "read_settings", side_effect=lambda: self.config)
        )

    def binary(self, name, version="1.2.3"):
        path = self.bin / name
        path.write_text('#!/bin/sh\nprintf "%s\\n" ' + repr(version) + "\n")
        path.chmod(0o700)
        return path

    def test_each_provider_can_be_the_only_installed_provider(self):
        for backend, definition in backends.PROVIDERS.items():
            with self.subTest(backend=backend):
                path = (
                    ROOT / "venv/bin/python"
                    if definition.get("builtin")
                    else self.binary(definition["command"])
                )
                cli = (
                    self.binary("claude", "2.1.328 (Claude Code)")
                    if backend == "claude-code"
                    else None
                )
                self.assertTrue(backends.installed(backend))
                self.assertEqual(backends.default_backend(), backend)
                session = acp.ACPSession("portable")
                self.assertEqual(session.backend, backend)
                self.assertEqual(session.provider.executable, str(path))
                if not definition.get("builtin"):
                    path.unlink()
                if cli:
                    cli.unlink()
        self.assertFalse((self.home / ".kiro").exists())

    def test_explicit_missing_path_does_not_switch_to_another_installation(self):
        self.binary("opencode")
        self.config.update(
            default_backend="opencode",
            providers_opencode=True,
            provider_installations={
                "opencode": {"executable": str(self.home / "missing"), "managed": False}
            },
        )
        self.assertFalse(backends.installed("opencode"))
        with self.assertRaisesRegex(ValueError, "not installed"):
            acp.get_provider("opencode").validate_start()

    def test_no_provider_does_not_default_to_kiro(self):
        self.config["providers_bedrock"] = False
        with self.assertRaisesRegex(ValueError, "No agent provider"):
            backends.default_backend()
        with (
            patch.object(settings, "get_all", return_value={}),
            patch(
                "src.services.provider_profiles.get",
                return_value={"backend": "opencode"},
            ),
        ):
            result = settings.get_provider_settings()
        self.assertEqual(result["default_backend"], "opencode")
        self.assertTrue(
            [p["id"] for p in result["providers"] if p["installed"]] == ["bedrock"]
        )

    def test_kiro_checkbox_is_editable_and_disable_persists(self):
        from flask import Flask, request
        from html.parser import HTMLParser
        from src.routes import web

        self.binary("kiro-cli")
        self.binary("opencode")
        self.config.update(
            default_backend="opencode", providers_kiro=True, providers_opencode=True
        )
        app = Flask(__name__, template_folder=str(ROOT / "src/templates"))
        app.register_blueprint(web.bp)
        attributes = []

        class Inputs(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag == "input" and dict(attrs).get("id") == "provider-kiro":
                    attributes.append(dict(attrs))

        with (
            patch.object(settings, "_SETTINGS_FILE", str(self.home / "settings.json")),
            patch.object(
                web,
                "_check_api_key",
                side_effect=lambda: request.headers.get("X-API-Key") == "fixture",
            ),
        ):
            settings._save(self.config)
            with app.app_context():
                page = app.jinja_env.get_template("index.html").render(
                    provider_settings=settings.get_provider_settings(),
                    launch_profiles={"accounts": [], "defaults": {"chat": None}},
                )
            Inputs().feed(page)
            self.assertEqual(len(attributes), 1)
            self.assertNotIn("disabled", attributes[0])
            self.assertEqual(attributes[0]["data-setting"], "providers_kiro")
            client = app.test_client()
            self.assertNotIn("data-opencode-tool", page)
            self.assertEqual(
                client.post(
                    "/api/settings",
                    json={"key": "opencode_tool_shell", "value": True},
                    headers={"X-API-Key": "fixture"},
                ).status_code,
                400,
            )
            self.assertEqual(
                client.post(
                    "/api/settings", json={"key": "providers_kiro", "value": False}
                ).status_code,
                401,
            )
            with patch(
                "src.services.provider_profiles.get", return_value={"backend": "kiro"}
            ):
                denied = client.post(
                    "/api/settings",
                    json={"key": "providers_kiro", "value": False},
                    headers={"X-API-Key": "fixture"},
                )
                self.assertEqual(denied.status_code, 400)
                self.assertTrue(settings.get("providers_kiro"))
            with patch(
                "src.services.provider_profiles.get",
                return_value={"backend": "opencode"},
            ):
                response = client.post(
                    "/api/settings",
                    json={"key": "providers_kiro", "value": False},
                    headers={"X-API-Key": "fixture"},
                )
            self.assertEqual(response.status_code, 200)
            self.assertFalse(settings.get("providers_kiro"))

    def test_detect_persists_external_installation_without_updater(self):
        binary = self.binary("opencode")
        with (
            patch.object(configure, "ROOT", self.home),
            patch.object(configure, "read_settings", return_value={}),
        ):
            configure.configure([], None, detect=True)
        data = json.loads((self.home / "data/settings.json").read_text())
        self.assertEqual(data["default_backend"], "opencode")
        self.assertFalse(data["providers_kiro"])
        self.assertEqual(
            data["provider_installations"]["opencode"],
            {"executable": str(binary), "managed": False},
        )
        self.assertFalse(backends.managed("opencode", data))

    def test_missing_selected_provider_is_the_only_managed_install(self):
        def install(command, **kwargs):
            if command[0] != "bash":
                return subprocess.CompletedProcess(command, 0, stdout="1.2.3")
            data = json.loads((self.home / "data/settings.json").read_text())
            self.assertFalse(data["providers_kiro"])
            self.assertFalse(data["providers_claude_code"])
            target = Path(data["provider_installations"]["opencode"]["executable"])
            target.parent.mkdir(parents=True)
            target.write_text('#!/bin/sh\nprintf "1.2.3\\n"\n')
            target.chmod(0o700)
            return subprocess.CompletedProcess(command, 0, stdout="1.2.3")

        with (
            patch.object(configure, "ROOT", self.home),
            patch.object(configure, "read_settings", return_value={}),
            patch.object(configure.subprocess, "run", side_effect=install) as run,
        ):
            configure.configure(["opencode"], "opencode")
        self.assertEqual(run.call_args_list[0].args[0][0], "bash")
        self.assertFalse((self.home / ".local/bin/kiro-cli").exists())

    def test_harness_sync_does_not_create_unselected_provider_configuration(self):
        self.binary("opencode")
        self.config.update(
            providers_opencode=True, providers_kiro=False, providers_claude_code=False
        )
        with patch.object(context_templates, "HOME", self.home):
            context_templates._push_to_harnesses({})
        self.assertTrue((self.home / ".config/opencode/opencode.jsonc").exists())
        self.assertFalse((self.home / ".kiro").exists())
        self.assertFalse((self.home / ".claude.json").exists())

    def test_scheduled_launcher_preserves_backend_and_quotes_payload(self):
        self.binary("opencode")
        self.config["default_backend"] = "opencode"
        workspace = self.home / "task with spaces"
        workspace.mkdir()
        account = {"id": "fixture", "backend": "opencode", "provider": "provider"}
        with patch(
            "src.services.provider_profiles.get", return_value=account
        ) as get_profile:
            script = subagent_core.write_spawn_script(
                str(workspace),
                "task-name",
                '/instructions with "quotes".md',
                model="provider/model",
            )
        get_profile.assert_called_once_with(None, purpose="subagent")
        self.assertNotIn("kiro", Path(script).read_text())
        payload = json.loads((workspace / "spawn.json").read_text())
        self.assertEqual(payload["backend"], "opencode")
        self.assertEqual(payload["model"], "provider/model")
        self.assertIn('"quotes"', payload["task"])
        self.assertEqual((workspace / "spawn.json").stat().st_mode & 0o777, 0o600)

    def test_updater_skips_disabled_and_external_providers_without_installing_kiro(
        self,
    ):
        root = self.home / "checkout"
        (root / "scripts").mkdir(parents=True)
        (root / "data").mkdir()
        for relative in (
            "agent_backends.py",
            "scripts/update-backends.sh",
            "scripts/update-claude-code.py",
        ):
            shutil.copy2(ROOT / relative, root / relative)
        data = {
            "providers_kiro": False,
            "providers_opencode": True,
            "providers_claude_code": False,
            "provider_installations": {
                "opencode": {"executable": "/external/opencode", "managed": False}
            },
        }
        (root / "data/settings.json").write_text(json.dumps(data))
        result = subprocess.run(
            ["/bin/bash", str(root / "scripts/update-backends.sh")],
            env={**os.environ, "PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        self.assertIn("externally managed", result.stdout)
        self.assertFalse((self.home / ".local").exists())

    def test_steering_and_memory_migration_preserves_ids_revisions_and_recovery(self):
        old = self.home / ".kiro/steering"
        old.mkdir(parents=True)
        entry = memory.record("Preserve this exact memory.", "original-source")
        content = memory.encode([entry])
        (old / "memory.md").write_bytes(content)
        (old / "rules.md").write_text("Keep this steering verbatim.\n")
        state = self.home / "state"
        history = state / "history" / memory.digest(str(old / "memory.md").encode())
        history.mkdir(parents=True)
        (history / "previous.md").write_text("old recovery bytes")
        store = memory.MemoryStore(home=self.home, state=state, repository=self.home)
        result = store.retrieve()
        self.assertEqual(result["entries"][0]["id"], entry["id"])
        self.assertEqual(
            result["entries"][0]["revision"], hashlib.sha256(content).hexdigest()
        )
        target = steering_directory(self.home)
        self.assertEqual((target / "memory.md").read_bytes(), content)
        self.assertEqual(
            (target / "rules.md").read_text(), "Keep this steering verbatim.\n"
        )
        self.assertTrue(old.is_symlink())
        self.assertFalse(history.exists())
        recovered = (
            state
            / "history"
            / memory.digest(str(target / "memory.md").encode())
            / "previous.md"
        )
        self.assertEqual(recovered.read_text(), "old recovery bytes")
        config = {
            "documents": {
                "stable-id": {"path": str(old / "memory.md"), "global": True}
            },
            "templates": {},
        }
        self.assertTrue(migrate_document_paths(config, self.home))
        self.assertEqual(
            config["documents"]["stable-id"]["path"], str(target / "memory.md")
        )
        self.assertFalse(migrate_document_paths(config, self.home))
        self.assertEqual(migrate_steering(self.home), target)

    def test_migration_refuses_conflicting_directories_without_overwriting(self):
        old = self.home / ".kiro/steering"
        old.mkdir(parents=True)
        target = steering_directory(self.home)
        target.mkdir(parents=True)
        (old / "memory.md").write_text("original")
        (target / "memory.md").write_text("different")
        with self.assertRaisesRegex(ValueError, "Both legacy"):
            migrate_steering(self.home)
        self.assertEqual((old / "memory.md").read_text(), "original")
        self.assertEqual((target / "memory.md").read_text(), "different")


if __name__ == "__main__":
    unittest.main()
