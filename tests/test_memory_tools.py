import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp_servers"))
import chat_mcp
import memory_tools
from src.services.memory import MemoryStore


class MemoryToolTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name).resolve()
        repository = home / "fernando"
        repository.mkdir()
        self.store = MemoryStore(home, home / "state", repository)
        factory = patch.object(memory_tools, "MemoryStore", return_value=self.store)
        factory.start()
        self.addCleanup(factory.stop)
        session = patch.object(chat_mcp, "find_my_session_id", return_value="0ae235bf")
        session.start()
        self.addCleanup(session.stop)

    def call(self, name, **args):
        return json.loads(asyncio.run(chat_mcp.call_tool(name, args))[0].text)

    def test_advertised_tools_and_actual_dispatch(self):
        tools = asyncio.run(chat_mcp.list_tools())
        self.assertTrue(memory_tools.NAMES.issubset({tool.name for tool in tools}))
        for tool in memory_tools.TOOLS:
            self.assertFalse(tool.inputSchema["additionalProperties"])
        saved = self.call(
            "save_memory", memory="Exact\nmultiline memory", project="Example"
        )
        self.assertEqual(saved["entry"]["source"], "chat:0ae235bf")
        projects = self.call("list_memory_projects")
        self.assertIn("Example", {item["name"] for item in projects["projects"]})
        self.call(
            "register_memory_project",
            project="Example",
            path=str(Path(saved["path"]).parent),
            aliases=["Alias"],
        )
        read = self.call("read_memory", project="alias", memory_id=saved["entry"]["id"])
        self.assertEqual(read["entries"][0]["text"], "Exact\nmultiline memory")
        update = self.call(
            "update_memory",
            project="Example",
            memory_id=saved["entry"]["id"],
            expected_revision=saved["revision"],
            memory="Updated",
            status="historical",
        )
        self.assertEqual(self.call("read_memory", project="Example")["total"], 0)
        search = self.call("search_memory", query="UPDATED")
        self.assertEqual(search["total"], 1)
        self.assertEqual(search["entries"][0]["status"], "historical")
        self.call(
            "delete_memory",
            project="Example",
            memory_id=saved["entry"]["id"],
            expected_revision=update["revision"],
        )
        self.assertEqual(self.call("search_memory", query="Updated")["total"], 0)

    def test_empty_project_and_query_fail_without_global_write(self):
        with self.assertRaises(ValueError):
            self.call("save_memory", memory="should fail", project="")
        with self.assertRaises(ValueError):
            self.call("search_memory", query="")
        self.assertEqual(self.call("read_memory")["total"], 0)
