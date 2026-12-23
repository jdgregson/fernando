import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from src.services import opencode_migration as migration, provider_profiles as profiles


class MigrationTests(unittest.TestCase):
    def test_conflicting_owners_stop_before_import(self):
        records = [
            dict(backend="opencode", acp_id="ses_test", current_account=i) for i in "ab"
        ]
        with patch.object(
            profiles, "current_account", side_effect=[{"id": i} for i in "ab"]
        ):
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                migration.assignments(records)

    @unittest.skipUnless(
        os.getenv("OPENCODE_MIGRATION_LAB"),
        "Requires isolated credential-free snapshot",
    )
    def test_native_migration(self):
        lab = Path(os.environ["OPENCODE_MIGRATION_LAB"]).resolve()
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="."))).resolve()
        accounts = [
            dict(id=i, backend="opencode", provider="openai", data_home=str(root / i))
            for i in "ab"
        ]
        registry = dict(profiles=accounts, database=str(lab / "baseline.db"))
        self.enterContext(patch.object(profiles, "ROOT", root))
        self.enterContext(patch.object(profiles, "registry", return_value=registry))
        self.enterContext(
            patch.object(
                profiles,
                "configured_environment",
                return_value={"HOME": str(root), "PATH": "/usr/bin:/bin"},
            )
        )
        provider = Mock(
            context_flags=[], context_paths=[], executable=str(lab / "opencode")
        )
        self.enterContext(
            patch("src.services.providers.get_provider", return_value=provider)
        )
        with closing(
            sqlite3.connect((lab / "baseline.db").as_uri() + "?mode=ro", uri=True)
        ) as db:
            self.assertEqual(
                db.execute("select count(*) from credential").fetchone()[0], 0
            )
            parents = dict(db.execute("select id,parent_id from session"))
            records = [
                dict(acp_id=sid, current_account="ab"[i % 2], backend="opencode")
                for i, (sid,) in enumerate(
                    db.execute("select id from session order by id")
                )
            ]
        for account in accounts:
            profiles._write(
                Path(account["data_home"]) / "opencode/auth.json",
                {"openai": {"type": "api", "key": "fake" + account["id"]}},
            )
        self.assertEqual(migration.prepare(records), len(records))
        for account in accounts:
            with closing(
                sqlite3.connect(profiles.environment(account["id"])["OPENCODE_DB"])
            ) as db:
                self.assertEqual(
                    db.execute("pragma integrity_check").fetchone(), ("ok",)
                )
                self.assertFalse(db.execute("pragma foreign_key_check").fetchall())
                expected = {
                    r["acp_id"]
                    for r in records
                    if r["current_account"] == account["id"]
                }
                dependencies = {parents[sid] for sid in expected if parents[sid]}
                self.assertEqual(
                    {sid for (sid,) in db.execute("select id from session_v2")},
                    expected | dependencies,
                )
        with self.assertRaises(FileExistsError):
            migration.prepare(records)
