import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import psutil
import jsonschema


ROOT = Path(__file__).resolve().parents[1]
from mcp_servers.tools_service import ToolsService
from src.services.mcp_client import module_command


class SharedToolsLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)
        self.service = ToolsService()
        self.addAsyncCleanup(self.close_backends)

    async def close_backends(self):
        await asyncio.gather(
            *(backend.close() for backend in self.service.backends.values())
        )

    def definition(self, delay=0):
        return {
            "command": [
                sys.executable,
                str(ROOT / "tests/shared_tools_fixture.py"),
                str(self.path),
                str(delay),
            ]
        }

    async def ready(self, name):
        backend = self.service.backends[name]
        await asyncio.wait_for(backend.ready.wait(), 15)
        self.assertEqual(backend.status, "connected", backend.error)
        return backend

    async def wait_for(self, predicate):
        async with asyncio.timeout(15):
            while not predicate():
                await asyncio.sleep(0.025)

    async def test_connect_replaces_catalog_on_same_session(self):
        (self.path / "locked").touch()
        await self.service.synchronize({"fixture": self.definition()})
        backend = await self.ready("fixture")
        session = backend.session
        self.assertEqual(set(self.service.catalog()), {"fixture.connect"})
        await asyncio.wait_for(session.call_tool("connect", {}), 15)
        await self.wait_for(lambda: "fixture.probe_34" in self.service.catalog())
        self.assertNotIn("fixture.connect", self.service.catalog())
        self.assertIs(backend.session, session)

    async def test_builtin_arguments_are_strict_but_cdp_params_are_open(self):
        await self.service.synchronize(
            {"desktop": {"command": module_command("desktop_mcp")}}
        )
        backend = await self.ready("desktop")
        self.assertIn("browser_open", backend.tools)
        jsonschema.validate(
            {"method": "Page.navigate", "params": {"url": "https://example.org"}},
            backend.tools["browser_cdp"].inputSchema,
        )
        with self.assertRaisesRegex(
            jsonschema.ValidationError, "arguments.*unexpected"
        ):
            await self.service.dispatch(
                {
                    "operation": "call_tool",
                    "arguments": {
                        "name": "desktop.open_application",
                        "arguments": {"app": "google-chrome", "arguments": ["ignored"]},
                    },
                },
                {},
            )

    async def test_backend_exit_invalidates_catalog_and_reconnects(self):
        definitions = {"fixture": self.definition()}
        await self.service.synchronize(definitions)
        backend = await self.ready("fixture")
        child = next(
            child
            for child in psutil.Process().children()
            if str(self.path) in child.cmdline()
        )
        child.terminate()
        await asyncio.wait_for(asyncio.shield(backend.task), 15)
        self.assertEqual(backend.status, "failed")
        self.assertEqual(self.service.catalog(), {})
        self.assertTrue(backend.error)
        await self.service.synchronize(definitions)
        self.assertIs(self.service.backends["fixture"], backend)
        backend.retry_at = 0
        await self.service.synchronize(definitions)
        replacement = await self.ready("fixture")
        self.assertIsNot(replacement, backend)
        self.assertEqual(len(self.service.catalog()), 36)

    async def test_discovery_paginates_exact_server_without_waiting_for_startup(self):
        await self.service.synchronize(
            {"fixture": self.definition(), "slow": self.definition(60)}
        )
        await self.ready("fixture")
        request = {
            "operation": "search_tools",
            "arguments": {"server": "fixture", "limit": 10},
        }
        names = []
        while True:
            result = await asyncio.wait_for(self.service.dispatch(request, {}), 0.5)
            names.extend(tool["name"] for tool in result["tools"])
            self.assertEqual(result["total"], 36)
            if result["next_cursor"] is None:
                break
            request["arguments"]["cursor"] = result["next_cursor"]
        self.assertEqual(len(set(names)), 36)
        self.assertTrue(all(name.startswith("fixture.") for name in names))
        result = await asyncio.wait_for(
            self.service.dispatch(
                {
                    "operation": "call_tool",
                    "arguments": {"name": "fixture.probe_00", "arguments": {}},
                },
                {},
            ),
            0.5,
        )
        self.assertEqual(result["content"][0]["text"], "probe_00")
        await asyncio.wait_for(
            self.service.synchronize({"fixture": self.definition()}), 5
        )
        self.assertNotIn("slow", self.service.backends)

    async def test_socket_disconnect_cancels_only_its_backend_request(self):
        await self.service.synchronize({"fixture": self.definition()})
        await self.ready("fixture")
        socket = str(self.path / "tools.sock")
        server = await asyncio.start_unix_server(self.service.handle, path=socket)
        async with server, self.caller():
            reader, writer = await asyncio.open_unix_connection(socket)
            writer.write(
                json.dumps(
                    {
                        "operation": "call_tool",
                        "arguments": {"name": "fixture.wait", "arguments": {}},
                    }
                ).encode()
                + b"\n"
            )
            await writer.drain()
            await self.wait_for(lambda: (self.path / "started").exists())
            other_reader, other_writer = await asyncio.open_unix_connection(socket)
            other_writer.write(
                json.dumps(
                    {
                        "operation": "call_tool",
                        "arguments": {"name": "fixture.probe_00", "arguments": {}},
                    }
                ).encode()
                + b"\n"
            )
            await other_writer.drain()
            writer.close()
            await writer.wait_closed()
            await self.wait_for(lambda: (self.path / "cancelled").exists())
            response = json.loads(await asyncio.wait_for(other_reader.readline(), 5))
            self.assertEqual(response["result"]["content"][0]["text"], "probe_00")
            other_writer.close()
            await other_writer.wait_closed()
            self.assertEqual(self.service.backends["fixture"].status, "connected")

    async def test_socket_disconnect_terminates_shell_process_group(self):
        await self.service.synchronize(
            {"system": {"command": module_command("system_mcp")}}
        )
        await self.ready("system")
        socket = str(self.path / "tools.sock")
        server = await asyncio.start_unix_server(self.service.handle, path=socket)
        async with server, self.caller():
            reader, writer = await asyncio.open_unix_connection(socket)
            writer.write(
                json.dumps(
                    {
                        "operation": "call_tool",
                        "arguments": {
                            "name": "system.run_command",
                            "arguments": {"command": "sleep 60", "timeout": 65},
                        },
                    }
                ).encode()
                + b"\n"
            )
            await writer.drain()
            await self.wait_for(
                lambda: list(Path("/tmp").glob("fernando-cmd-lifecycle-fixture-*.pid"))
            )
            pid_file = next(Path("/tmp").glob("fernando-cmd-lifecycle-fixture-*.pid"))
            process = psutil.Process(int(pid_file.read_text()))
            writer.close()
            await writer.wait_closed()
            await self.wait_for(lambda: not pid_file.exists())
            self.assertFalse(process.is_running())

    def caller(self):
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def context():
            with patch(
                "mcp_servers.tools_service.resolve_caller",
                return_value={"session_id": "lifecycle-fixture", "kind": "acp"},
            ):
                yield

        return context()
