import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from src.services import disk_cleanup, settings


class DiskCleanupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name) / "state.json"
        self.enterContext(patch.object(disk_cleanup, "STATE", self.state))
        self.run = self.enterContext(patch.object(disk_cleanup.subprocess, "run"))
        self.run.return_value = subprocess.CompletedProcess([], 0, "reclaimed", "")

    def test_default_does_not_delete(self):
        with patch.object(settings, "get_all", return_value=settings.DEFAULTS):
            disk_cleanup.run_due()
        self.run.assert_not_called()

    def test_opt_in_and_persistent_daily_retention(self):
        with patch.object(
            settings, "get_all", return_value={"cleanup_docker_build_cache": True}
        ):
            disk_cleanup.run_due()
            disk_cleanup.run_due()
        self.assertEqual(self.run.call_count, 1)
        self.assertEqual(
            self.run.call_args.args[0],
            ["docker", "builder", "prune", "--all", "--force"],
        )
        self.assertEqual(
            json.loads(self.state.read_text())["cleanup_docker_build_cache"]["status"],
            "completed",
        )

    def test_failed_task_does_not_block_other_opted_in_tasks(self):
        self.run.side_effect = [
            subprocess.CompletedProcess([], 1, "", "failure"),
            self.run.return_value,
        ]
        with patch.object(
            settings,
            "get_all",
            return_value={key: True for key in list(disk_cleanup.COMMANDS)[:2]},
        ):
            with self.assertLogs(disk_cleanup.logger, level="ERROR"):
                disk_cleanup.run_due()
        self.assertEqual(self.run.call_count, 2)
        self.assertEqual(
            json.loads(self.state.read_text())["cleanup_docker_build_cache"]["status"],
            "failed",
        )

    def test_timeout_does_not_retry_every_minute(self):
        self.run.side_effect = subprocess.TimeoutExpired("docker", 1800)
        with patch.object(
            settings, "get_all", return_value={"cleanup_docker_build_cache": True}
        ):
            with self.assertLogs(disk_cleanup.logger, level="ERROR"):
                disk_cleanup.run_due()
            disk_cleanup.run_due()
        self.assertEqual(self.run.call_count, 1)
        self.assertEqual(
            json.loads(self.state.read_text())["cleanup_docker_build_cache"]["status"],
            "failed",
        )

    def test_settings_authentication_validation_and_persistence(self):
        from flask import Flask
        from src.routes.web import bp

        app = Flask(__name__)
        app.register_blueprint(bp)
        client = app.test_client()
        with patch.object(
            settings, "_SETTINGS_FILE", str(self.state.parent / "settings.json")
        ):
            for key in disk_cleanup.COMMANDS:
                with patch("src.routes.web._check_api_key", return_value=False):
                    self.assertEqual(
                        client.post(
                            "/api/settings", json={"key": key, "value": True}
                        ).status_code,
                        401,
                    )
                with patch("src.routes.web._check_api_key", return_value=True):
                    for value in ("true", 1, None, []):
                        self.assertEqual(
                            client.post(
                                "/api/settings", json={"key": key, "value": value}
                            ).status_code,
                            400,
                        )
                    for value in (True, False):
                        self.assertEqual(
                            client.post(
                                "/api/settings", json={"key": key, "value": value}
                            ).status_code,
                            200,
                        )
                        self.assertIs(settings.get(key), value)
            with patch("src.routes.web._check_api_key", return_value=True):
                self.assertEqual(
                    client.post(
                        "/api/settings",
                        json={"key": "cleanup_everything", "value": True},
                    ).status_code,
                    400,
                )
