import subprocess
import unittest
from unittest.mock import patch

from src.routes.websocket import _git_status_event


class GitStatusTest(unittest.TestCase):
    def test_failure_and_recovery(self):
        clean = subprocess.CompletedProcess([], 0, b"")
        dirty = subprocess.CompletedProcess([], 0, b"?? file\n")
        failures = [
            subprocess.CalledProcessError(128, "git", output=b""),
            subprocess.TimeoutExpired("git", 5),
            FileNotFoundError(),
        ]
        with patch(
            "subprocess.run", side_effect=[clean, dirty, *failures, clean]
        ) as run:
            self.assertEqual(_git_status_event(), ("git_dirty", {"dirty": False}))
            self.assertTrue(run.call_args.kwargs["check"])
            self.assertEqual(_git_status_event(), ("git_dirty", {"dirty": True}))
            with self.assertLogs("fernando.websocket", "WARNING"):
                for _ in failures:
                    self.assertEqual(
                        _git_status_event(), ("git_status_unavailable", {})
                    )
            self.assertEqual(_git_status_event(), ("git_dirty", {"dirty": False}))
