from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.services.memory import MemoryStore, context_text, decode, encode, record


def concurrent_save(arguments):
    home, state, repository, value = arguments
    return MemoryStore(home, state, repository).save(value, project="shared")


class MemoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.repository = self.home / "fernando"
        self.repository.mkdir()
        self.state = self.home / "state"
        self.store = MemoryStore(self.home, self.state, self.repository)

    def test_exact_round_trip_arbitrary_markdown_and_whitespace(self):
        value = "  first\n\n## fake header\nMetadata: {}\n- nested\n  indented\n\n"
        saved = self.store.save(value, project="demo")
        loaded = self.store.retrieve(project="demo")["entries"][0]
        self.assertEqual(loaded["text"], value)
        self.assertEqual(loaded["id"], saved["entry"]["id"])
        self.assertEqual(decode(encode([saved["entry"]]))[0]["text"], value)

    def test_concurrent_initialization_and_retry_are_lossless(self):
        values = [f"writer {index}" for index in range(20)] + ["same retry"] * 8
        arguments = [
            (str(self.home), str(self.state), str(self.repository), value)
            for value in values
        ]
        with ProcessPoolExecutor(
            max_workers=6, mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            results = list(pool.map(concurrent_save, arguments))
        retrieved = self.store.retrieve(project="shared", limit=50)
        self.assertEqual({row["text"] for row in retrieved["entries"]}, set(values))
        self.assertEqual(retrieved["total"], 21)
        self.assertEqual(sum(row["status"] == "already_saved" for row in results), 7)

    def test_case_alias_and_unknown_project(self):
        saved = self.store.save("First", project="Example")
        self.store.register(
            "Example", self.home / "projects/Example", ["example-alias"]
        )
        self.assertEqual(
            self.store.save("First", project="EXAMPLE")["status"], "already_saved"
        )
        self.assertEqual(
            self.store.retrieve(project="EXAMPLE-ALIAS")["entries"][0]["id"],
            saved["entry"]["id"],
        )
        with self.assertRaisesRegex(ValueError, "Unknown project"):
            self.store.retrieve(project="typo")
        with self.assertRaises(ValueError):
            self.store.register("different", self.repository, ["EXAMPLE"])

    def test_case_existing_unregistered_directory(self):
        (self.home / "projects/Existing").mkdir(parents=True)
        result = self.store.save("memory", project="existing")
        self.assertEqual(result["project"], "Existing")
        self.assertFalse((self.home / "projects/existing").exists())

    def test_invalid_names_text_and_reserved_name(self):
        for project in (
            "",
            " ",
            "Example\n",
            "../outside",
            "/outside",
            "global",
            "a.b",
        ):
            with self.subTest(project=project), self.assertRaises(ValueError):
                self.store.save("valid", project=project)
        for value in ("", "  ", "\n", "a\x00b", "a\rb", "a" * 16001, "\u754c" * 6000):
            with self.subTest(value=value[:10]), self.assertRaises(ValueError):
                self.store.save(value)

    def test_symlinks_and_hardlinks_are_rejected(self):
        outside = self.home / "outside"
        outside.mkdir()
        sentinel = outside / "MEMORY.md"
        sentinel.write_text("external sentinel")
        projects = self.home / "projects"
        projects.mkdir()
        (projects / "linked").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            self.store.save("escaped", project="linked")
        (projects / "filelink").mkdir()
        (projects / "filelink/MEMORY.md").symlink_to(sentinel)
        with self.assertRaises(OSError):
            self.store.save("escaped", project="filelink")
        (projects / "hardlink").mkdir()
        (projects / "hardlink/MEMORY.md").hardlink_to(sentinel)
        with self.assertRaises(ValueError):
            self.store.save("escaped", project="hardlink")
        self.assertEqual(sentinel.read_text(), "external sentinel")

    def test_explicit_nested_and_external_repository_registration(self):
        self.store.list_projects()
        nested = self.home / "workspace/group/repository"
        nested.mkdir(parents=True)
        self.store.register("nested", nested)
        self.store.save("nested needle", project="nested")
        self.store.save("fernando needle", project="fernando")
        result = self.store.retrieve(query="needle", search=True)
        self.assertEqual(
            {row["project"] for row in result["entries"]}, {"nested", "fernando"}
        )

    def test_legacy_import_preserves_multiline_and_nonterminated_text(self):
        path = self.home / ".kiro/steering/memory.md"
        path.parent.mkdir(parents=True)
        original = "# Memories\n\n- First\n  continuation\n\n- Last without newline"
        path.write_text(original)
        saved = self.store.save("Next")
        retrieved = self.store.retrieve()
        self.assertEqual(
            [row["text"] for row in retrieved["entries"]],
            [
                "# Memories\n\n",
                "First\n  continuation\n\n",
                "Last without newline",
                "Next",
            ],
        )
        backups = list((self.state / "history").glob("*/*.md"))
        self.assertIn(original, [item.read_text() for item in backups])
        self.assertEqual(saved["revision"], retrieved["revisions"]["global"])

    def test_search_returns_complete_entries_and_paginated_snapshot(self):
        for index in range(7):
            self.store.save(
                f"Header {index}\nNeedle continuation\nContext after", project="example"
            )
        first = self.store.retrieve(query="NEEDLE", search=True, limit=2)
        second = self.store.retrieve(
            query="NEEDLE", search=True, limit=2, cursor=first["next_cursor"]
        )
        self.assertEqual(first["total"], 7)
        self.assertEqual(len(first["entries"]), 2)
        self.assertIn("Context after", first["entries"][0]["text"])
        self.assertNotEqual(first["entries"][0]["id"], second["entries"][0]["id"])
        self.store.save("New Needle", project="example")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.store.retrieve(
                query="NEEDLE", search=True, limit=2, cursor=second["next_cursor"]
            )
        with self.assertRaises(ValueError):
            self.store.retrieve(query="", search=True)

    def test_byte_limit_and_all_pages_have_no_omissions(self):
        for index in range(8):
            self.store.save(str(index) + "x" * 12000, project="big")
        page = self.store.retrieve(project="big", limit=50)
        entries = list(page["entries"])
        self.assertLess(len(entries), 8)
        while page["next_cursor"]:
            page = self.store.retrieve(
                project="big", limit=50, cursor=page["next_cursor"]
            )
            entries += page["entries"]
        self.assertEqual(len(entries), 8)
        self.assertEqual(len({entry["id"] for entry in entries}), 8)

    def test_update_delete_stable_id_stale_revision_and_history(self):
        saved = self.store.save("Original", source="chat:first")
        updated = self.store.change(
            saved["entry"]["id"],
            saved["revision"],
            memory="Changed",
            source="chat:second",
        )
        entry = self.store.retrieve()["entries"][0]
        self.assertEqual(entry["id"], saved["entry"]["id"])
        self.assertEqual(entry["text"], "Changed")
        self.assertEqual(entry["source"], "chat:second")
        with self.assertRaisesRegex(ValueError, "revision changed"):
            self.store.change(entry["id"], saved["revision"], delete=True)
        self.store.change(entry["id"], updated["revision"], delete=True)
        self.assertEqual(self.store.retrieve(include_history=True)["entries"], [])
        self.assertNotIn(
            "Changed", (self.home / ".config/fernando/steering/memory.md").read_text()
        )
        self.assertTrue(list((self.state / "history").glob("*/*.md")))

    def test_supersession_and_context_only_active_records(self):
        first = self.store.save("Old policy")
        second = self.store.save("New policy")
        self.store.change(
            second["entry"]["id"], second["revision"], supersedes=first["entry"]["id"]
        )
        self.assertEqual(self.store.retrieve()["total"], 1)
        self.assertEqual(self.store.retrieve(include_history=True)["total"], 2)
        content = (self.home / ".config/fernando/steering/memory.md").read_text()
        rendered = context_text(content)
        self.assertIn("New policy", rendered)
        self.assertNotIn("Old policy", rendered)
        self.assertNotIn("Metadata:", rendered)
        self.assertEqual(context_text("ordinary steering"), "ordinary steering")

    def test_failed_atomic_replace_retains_original(self):
        saved = self.store.save("Original")
        path = Path(saved["path"])
        original = path.read_bytes()
        import src.services.memory as module

        replace = module.os.replace

        def fail_target(source, destination, **kwargs):
            if destination == "memory.md":
                raise OSError("simulated failure")
            return replace(source, destination, **kwargs)

        with (
            patch.object(module.os, "replace", side_effect=fail_target),
            self.assertRaises(OSError),
        ):
            self.store.save("Next")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.glob(".memory-*.tmp")), [])

    def test_supersession_rejects_cycles(self):
        first = self.store.save("First")
        second = self.store.save("Second")
        linked = self.store.change(
            second["entry"]["id"], second["revision"], supersedes=first["entry"]["id"]
        )
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.store.change(
                first["entry"]["id"],
                linked["revision"],
                supersedes=second["entry"]["id"],
            )

    def test_global_new_parent_and_permissions(self):
        saved = self.store.save("Global")
        self.assertEqual(Path(saved["path"]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
