import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class BackendUpdaterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        self.tmp = self.home / "tmp"
        self.tmp.mkdir()
        self.write_executable(
            self.bin / "kiro-cli", '#!/bin/sh\nprintf "kiro-cli 3.10.1\\n"\n'
        )
        self.write_executable(
            self.home / "candidate", '#!/bin/sh\nprintf "kiro-cli 3.10.1\\n"\n'
        )
        self.write_executable(
            self.bin / "curl",
            """#!/bin/bash
if [[ "$*" == *install.sh* ]]; then
    printf '#!/bin/bash\ncp "$HOME/candidate" "$HOME/.local/bin/kiro-cli"\nexit "${INSTALL_EXIT:-0}"\n' > install.sh
else
    printf archive > kirocli-x86_64-linux.zip
fi
""",
        )
        (self.home / "scripts").mkdir()
        (self.home / "agent_backends.py").write_text(
            (ROOT / "agent_backends.py").read_text()
        )
        self.script = self.home / "scripts/update.sh"
        self.script.write_text(
            (ROOT / "scripts/update-backends.sh")
            .read_text()
            .split('python3 - "$REPO_DIR/data/settings.json"')[0]
        )
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "PATH": "/usr/bin:/bin",
        }

    def write_executable(self, path, text):
        path.write_text(text)
        path.chmod(0o755)

    def test_cron_path_and_retention(self):
        backups = self.home / ".local/kiro-versions"
        for day in range(1, 6):
            (backups / f"kiro-cli-3.9.0_2026010{day}-230000").mkdir(parents=True)
        (backups / "unrelated").mkdir()
        result = subprocess.run(
            ["bash", str(self.script)], env=self.env, capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list(backups.glob("kiro-cli-*"))), 3)
        self.assertTrue((backups / "unrelated").exists())
        self.assertFalse(list(self.tmp.iterdir()))
        self.assertFalse((backups / "home").exists())

    def test_failed_install_cleans_download(self):
        result = subprocess.run(
            ["bash", str(self.script)],
            env={**self.env, "INSTALL_EXIT": "1"},
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(list(self.tmp.iterdir()))

    def test_invalid_version_stops_before_backup_or_download(self):
        self.write_executable(
            self.bin / "kiro-cli",
            '#!/bin/sh\nprintf "/home/error: command not found\\n"\n',
        )
        result = subprocess.run(
            ["bash", str(self.script)], env=self.env, capture_output=True, text=True
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(list(self.tmp.iterdir()))
        self.assertFalse((self.home / ".local/kiro-versions/home").exists())
