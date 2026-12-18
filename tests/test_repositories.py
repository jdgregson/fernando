import asyncio
import base64
import os
from pathlib import Path
import shlex
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

import psutil
from flask import Flask, request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp_servers"))
import _mcp_common
import repository_tools
import system_mcp
from src.routes.repositories import bp
from src.services import repositories


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="fr-test-")
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(
            os.environ, {"FERNANDO_REPOSITORIES_DIR": str(self.root)}
        )
        self.environment.start()
        self.clone_root = self.root / "data" / "repositories"
        self.clone_path = patch.object(
            repositories, "clone_directory", return_value=self.clone_root
        )
        self.clone_path.start()
        self.agents = []
        self.original_run = subprocess.run
        self.runner = patch.object(
            repositories.subprocess, "run", side_effect=self.capture_run
        )
        self.runner.start()

    def capture_run(self, command, *args, **kwargs):
        result = self.original_run(command, *args, **kwargs)
        if command[0] == "ssh-agent" and "-s" in command:
            import re

            self.agents.append(
                psutil.Process(
                    int(re.search(r"SSH_AGENT_PID=(\d+);", result.stdout)[1])
                )
            )
        if command[0] == "systemctl" and "--property=MainPID" in command:
            self.agents.append(psutil.Process(int(result.stdout.strip())))
        return result

    def tearDown(self):
        self.runner.stop()
        for process in self.agents:
            if process.is_running():
                process.terminate()
                process.wait(timeout=5)
        self.clone_path.stop()
        self.environment.stop()
        self.temporary.cleanup()

    def create(self, password="native fixture password"):
        row = repositories.call(
            "create",
            {
                "remote": "git@github.com:example/" + str(time.time_ns()) + ".git",
                "chat_id": "requester",
            },
        )
        return repositories.call(
            "generate",
            {
                "repository_id": row["id"],
                "passphrase": password,
                "no_passphrase": not password,
            },
        )

    def unlock(self, row, password="native fixture password", duration=30, **extra):
        return repositories.call(
            "unlock",
            {
                "repository_id": row["id"],
                "passphrase": password,
                "duration_seconds": duration,
                **extra,
            },
        )

    def test_encrypted_key_and_native_expiry(self):
        row = self.create()
        key = self.root / row["id"] / "id_ed25519"
        encoded = "".join(key.read_text().splitlines()[1:-1])
        wire = base64.b64decode(encoded)
        offset = len(b"openssh-key-v1\x00")
        size = struct.unpack("!I", wire[offset : offset + 4])[0]
        self.assertNotEqual(wire[offset + 4 : offset + 4 + size], b"none")
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        self.assertEqual(key.stat().st_uid, os.getuid())
        request1 = repositories.call(
            "request_unlock", {"repository_id": row["id"], "chat_id": "one"}
        )
        repositories.call(
            "request_unlock", {"repository_id": row["id"], "chat_id": "two"}
        )
        unlocked = self.unlock(row, duration=2, request_id=request1["request_id"])
        self.assertTrue(unlocked["unlocked"])
        self.assertEqual(self.agents[0].uids().real, os.getuid())
        if sys.platform == "linux":
            cgroup = Path("/proc", str(self.agents[0].pid), "cgroup").read_text()
            self.assertIn("/user.slice/", cgroup)
            self.assertNotIn("fernando-web.service", cgroup)
            self.assertNotIn("fernando-runtime.service", cgroup)
        self.assertEqual(repositories.call("list")["requests"], [])
        self.assertEqual(repositories.agent_keys(row["id"]).returncode, 0)
        message = self.root / "message"
        message.write_text("Native OpenSSH signing proof\n")
        self.original_run(
            [
                "ssh-keygen",
                "-Y",
                "sign",
                "-f",
                str(key.with_suffix(".pub")),
                "-n",
                "fixture",
                str(message),
            ],
            env=repositories.agent_environment(row["id"]),
            capture_output=True,
            check=True,
        )
        self.assertTrue(message.with_suffix(".sig").exists())
        time.sleep(2.2)
        self.assertEqual(repositories.agent_keys(row["id"]).returncode, 1)
        self.assertTrue(self.agents[0].is_running())
        with self.assertRaises(repositories.RepositoryError):
            repositories.git_access(row["id"])
        with sqlite3.connect(self.root / "metadata.sqlite3") as database:
            self.assertEqual(
                database.execute(
                    "SELECT chat_id FROM audit WHERE action='unlocked'"
                ).fetchone()[0],
                "one",
            )

    def test_wrong_password_lock_and_reuse(self):
        row = self.create()
        self.unlock(row)
        pid = self.agents[0].pid
        repositories.call("lock", {"repository_id": row["id"]})
        self.assertEqual(repositories.agent_keys(row["id"]).returncode, 1)
        with self.assertRaisesRegex(repositories.RepositoryError, "Incorrect"):
            self.unlock(row, password="wrong")
        self.assertEqual(repositories.agent_keys(row["id"]).returncode, 1)
        self.assertTrue(self.unlock(row)["unlocked"])
        self.assertEqual(len(self.agents), 1)
        self.assertEqual(self.agents[0].pid, pid)

    def test_edit_preserves_key_and_locks_only_when_remote_changes(self):
        row = self.create()
        unlocked = self.unlock(row)
        key = self.root / row["id"] / "id_ed25519"
        before = key.read_bytes()
        renamed = repositories.call(
            "update",
            {"repository_id": row["id"], "name": "Renamed", "remote": row["remote"]},
        )
        self.assertEqual(renamed["name"], "Renamed")
        self.assertEqual(renamed["expires_at"], unlocked["expires_at"])
        self.assertTrue(renamed["unlocked"])
        with self.assertRaises(repositories.RepositoryError):
            repositories.call(
                "update",
                {"repository_id": row["id"], "remote": "https://invalid.example/repo"},
            )
        changed = repositories.call(
            "update",
            {
                "repository_id": row["id"],
                "name": "New remote",
                "remote": "git@github.com:example/changed.git",
            },
        )
        self.assertFalse(changed["unlocked"])
        self.assertEqual(changed["public_key"], row["public_key"])
        self.assertEqual(key.read_bytes(), before)
        self.assertEqual(repositories.agent_keys(row["id"]).returncode, 1)

    def test_passwordless_and_checkout_configuration(self):
        row = self.create(password="")
        self.assertFalse(row["encrypted"])
        self.unlock(row, password="")
        access = repositories.git_access(row["id"])
        command = shlex.split(access["git_ssh_command"])
        self.assertEqual(command[0], "ssh")
        self.assertIn(
            "IdentityAgent=" + str(self.root / row["id"] / "agent.sock"), command
        )
        self.assertIn(str(self.root / row["id"] / "id_ed25519.pub"), command)
        checkout = self.root / "checkout"
        self.original_run(["git", "init", "-q", str(checkout)], check=True)
        self.original_run(
            shlex.split(access["configure_command"]), cwd=checkout, check=True
        )
        self.assertEqual(repository_tools.checkout_grant(str(checkout)), row["id"])
        repositories.call("lock", {"repository_id": row["id"]})
        with self.assertRaises(repositories.RepositoryError):
            repository_tools.checkout_grant(str(checkout))

    def test_http_and_ui_no_pairing(self):
        app = Flask(__name__)
        app.config["ALLOWED_ORIGINS"] = ["https://repository.example"]
        app.register_blueprint(bp)
        web = types.ModuleType("src.routes.web")
        web._check_api_key = lambda: request.headers.get("X-API-Key") == "fixture"
        with patch.dict(sys.modules, {"src.routes.web": web}):
            client = app.test_client()
            self.assertEqual(client.get("/api/repositories").status_code, 401)
            self.assertEqual(
                client.post(
                    "/api/repositories/create",
                    json={},
                    headers={"X-API-Key": "fixture"},
                ).status_code,
                403,
            )
            self.assertEqual(
                client.post(
                    "/api/repositories/create",
                    json={},
                    headers={"X-API-Key": "fixture", "Origin": "https://evil.example"},
                ).status_code,
                403,
            )
            response = client.post(
                "/api/repositories/create",
                json={"remote": "git@github.com:example/browser.git"},
                headers={
                    "X-API-Key": "fixture",
                    "Origin": "https://repository.example",
                },
            )
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertEqual(
                client.post(
                    "/api/repositories/pair",
                    json={},
                    headers={
                        "X-API-Key": "fixture",
                        "Origin": "https://repository.example",
                    },
                ).status_code,
                404,
            )
            deleted = client.post(
                "/api/repositories/delete",
                json={"repository_id": response.get_json()["id"]},
                headers={
                    "X-API-Key": "fixture",
                    "Origin": "https://repository.example",
                },
            )
            self.assertEqual(deleted.status_code, 200)
            self.assertEqual(repositories.call("list")["repositories"], [])

    def test_clone_checkout_and_existing_directory_protection(self):
        row = self.create()
        self.unlock(row)
        source = self.root / "source"
        self.original_run(["git", "init", "-q", str(source)], check=True)
        (source / "proof.txt").write_text("Clone fixture content\n")
        self.original_run(["git", "-C", str(source), "add", "proof.txt"], check=True)
        self.original_run(
            [
                "git",
                "-C",
                str(source),
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "commit",
                "-qm",
                "Fixture",
            ],
            check=True,
        )
        with patch.object(Path, "home", return_value=self.root):
            with self.assertRaises(repositories.RepositoryError):
                repositories.call(
                    "prepare_clone",
                    {"repository_id": row["id"], "folder": "../outside"},
                )
            job = repositories.call(
                "prepare_clone", {"repository_id": row["id"], "folder": "cloned"}
            )
            self.assertEqual(job["remote"], row["remote"])
            self.assertEqual(Path(job["destination"]), self.clone_root / "cloned")
            with self.assertRaisesRegex(
                repositories.RepositoryError, "cloning to finish"
            ):
                repositories.call("delete", {"repository_id": row["id"]})
            with self.assertRaises(repositories.RepositoryError):
                repositories.call(
                    "prepare_clone", {"repository_id": row["id"], "folder": "second"}
                )
            repositories.run_clone({**job, "remote": str(source)})
            state = repositories.call("list")
            self.assertEqual(state["clones"][0]["status"], "completed")
            target = Path(job["destination"])
            self.assertEqual(
                (target / "proof.txt").read_text(), "Clone fixture content\n"
            )
            command = self.original_run(
                ["git", "-C", str(target), "config", "--get", "core.sshCommand"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            self.assertEqual(command, repositories.ssh_command(row["id"]))
            with self.assertRaises(repositories.RepositoryError):
                repositories.call(
                    "prepare_clone", {"repository_id": row["id"], "folder": "cloned"}
                )
            self.assertEqual(
                (target / "proof.txt").read_text(), "Clone fixture content\n"
            )
            repositories.call("lock", {"repository_id": row["id"]})
            with self.assertRaises(repositories.RepositoryError):
                repositories.call(
                    "prepare_clone", {"repository_id": row["id"], "folder": "locked"}
                )
            self.assertFalse((self.clone_root / "locked").exists())
            self.assertEqual(state["clone_root"], str(self.clone_root))
            self.unlock(row)
            repositories.call("request_unlock", {"repository_id": row["id"]})
            (target / "uncommitted.txt").write_text("Preserve unfinished work\n")
            config = (target / ".git/config").read_bytes()
            deleted = repositories.call("delete", {"repository_id": row["id"]})
            self.assertTrue(deleted["checkout_preserved"])
            self.assertFalse((self.root / row["id"]).exists())
            self.assertEqual(
                (target / "proof.txt").read_text(), "Clone fixture content\n"
            )
            self.assertEqual(
                (target / "uncommitted.txt").read_text(), "Preserve unfinished work\n"
            )
            self.assertEqual((target / ".git/config").read_bytes(), config)
            self.assertEqual(repositories.agent_keys(row["id"]).returncode, 2)
            after = repositories.call("list")
            self.assertEqual(after["repositories"], [])
            self.assertEqual(after["requests"], [])
            self.assertEqual(after["clones"], [])

    def test_failed_and_interrupted_clones_remain_visible(self):
        row = self.create()
        self.unlock(row)
        with patch.object(Path, "home", return_value=self.root):
            job = repositories.call(
                "prepare_clone", {"repository_id": row["id"], "folder": "failed"}
            )
            repositories.run_clone({**job, "remote": str(self.root / "missing-source")})
            state = repositories.call("list")
            self.assertEqual(state["clones"][0]["status"], "failed")
            self.assertIn("does not exist", state["clones"][0]["error"])
            pending = repositories.call(
                "prepare_clone", {"repository_id": row["id"], "folder": "interrupted"}
            )
            with sqlite3.connect(self.root / "metadata.sqlite3") as database:
                database.execute(
                    "UPDATE clones SET owner_pid=? WHERE id=?",
                    (2147483647, pending["id"]),
                )
            state = repositories.call("list")
            self.assertEqual(state["clones"][0]["status"], "interrupted")
            self.assertTrue(Path(pending["destination"]).is_dir())


class ToolTests(unittest.TestCase):
    def test_deleted_repository_resolves_waiting_tool(self):
        with (
            patch.object(repository_tools, "find_my_session_id", return_value="chat"),
            patch.object(
                repository_tools.repositories,
                "call",
                side_effect=[{"id": "repo"}, {"repositories": []}],
            ),
        ):
            self.assertEqual(
                repository_tools.call(
                    "repositories_create", {"remote": "git@github.com:owner/repo.git"}
                ),
                {"status": "deleted", "repository_id": "repo"},
            )

    def test_tools_wait_for_ui(self):
        pending = {"id": "repo", "public_key": None}
        ready = {"id": "repo", "public_key": "ssh-ed25519 fixture"}
        with (
            patch.object(repository_tools, "find_my_session_id", return_value="chat"),
            patch.object(
                repository_tools.repositories,
                "call",
                side_effect=[
                    pending,
                    {"repositories": [pending]},
                    {"repositories": [ready]},
                ],
            ),
            patch.object(repository_tools.time, "sleep"),
        ):
            self.assertEqual(
                repository_tools.call(
                    "repositories_create", {"remote": "git@github.com:owner/repo.git"}
                ),
                ready,
            )
        tools = asyncio.run(system_mcp.list_tools())
        exposed = [
            tool
            for tool in tools
            if tool.name.startswith("repositories_")
            or tool.name in {"list_access", "request_unlock"}
        ]
        self.assertEqual(
            {tool.name for tool in exposed},
            {
                "list_access",
                "request_unlock",
                "repositories_create",
                "repositories_access",
            },
        )
        self.assertTrue(
            all("passphrase" not in tool.inputSchema["properties"] for tool in exposed)
        )

    def test_registered_grant_replaces_legacy_approval(self):
        config = {"push": {"match_command": "git push", "expire_on_use": True}}
        with (
            patch.object(system_mcp, "_load_auth_config", return_value=config),
            patch.object(repository_tools, "checkout_grant", return_value="repo"),
            patch.object(system_mcp, "_authorization_state") as legacy,
        ):
            self.assertEqual(
                system_mcp._check_authorization("git push", "chat", "/work"),
                (True, None),
            )
            legacy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
