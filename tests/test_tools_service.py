import asyncio
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from flask import Flask
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import (
    ClientNotification,
    CancelledNotification,
    CancelledNotificationParams,
)
import psutil
from werkzeug.serving import make_server

from src.routes import web
from src.services import acp


ROOT = Path(__file__).resolve().parents[1]


class ToolsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_backend_preserves_socket_caller_identity(self):
        sessions = {}
        names = {}
        manager = SimpleNamespace(
            sessions=sessions,
            get_session=sessions.get,
            rename_session=lambda sid, name: names.update({sid: name}),
        )
        app = Flask(__name__)
        app.register_blueprint(web.bp)
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(web, "acp_manager", manager),
            patch.object(acp, "acp_manager", manager),
        ):
            server = make_server("127.0.0.1", 0, app, threaded=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            env = {
                **os.environ,
                "FERNANDO_TOOLS_SOCKET": str(Path(directory) / "tools.sock"),
                "FLASK_PORT": str(server.server_port),
            }
            from src.services.mcp_client import module_command

            definitions = {
                name: {"command": module_command(name + "_mcp")}
                for name in ("chat", "system", "jupyter")
            }
            config_file = Path(directory) / "backends.json"
            config_file.write_text(json.dumps(definitions))
            code = "import asyncio, json, pathlib, sys; from mcp_servers.tools_service import main; asyncio.run(main(lambda: json.loads(pathlib.Path(sys.argv[1]).read_text())))"
            service = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    code,
                    str(config_file),
                ],
                env=env,
            )
            try:
                for _ in range(200):
                    if (
                        Path(env["FERNANDO_TOOLS_SOCKET"]).exists()
                        and Path(env["FERNANDO_TOOLS_SOCKET"]).stat().st_mode & 0o777
                        == 0o600
                    ):
                        break
                    self.assertIsNone(service.poll())
                    await asyncio.sleep(0.05)
                self.assertTrue(Path(env["FERNANDO_TOOLS_SOCKET"]).exists())
                self.assertEqual(
                    Path(env["FERNANDO_TOOLS_SOCKET"]).stat().st_mode & 0o777, 0o600
                )
                async with AsyncExitStack() as stack:
                    clients = []
                    for sid in ("alice", "bob"):
                        pid_file = Path(directory) / sid
                        code = "import os, pathlib, sys; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); os.execv(sys.argv[2], sys.argv[2:])"
                        parameters = StdioServerParameters(
                            command=sys.executable,
                            args=[
                                "-c",
                                code,
                                str(pid_file),
                                *module_command("tools_bridge"),
                            ],
                            env=env,
                        )
                        reader, writer = await stack.enter_async_context(
                            stdio_client(parameters)
                        )
                        client = await stack.enter_async_context(
                            ClientSession(reader, writer)
                        )
                        await client.initialize()
                        pid = int(pid_file.read_text())
                        events = []
                        sessions[sid] = SimpleNamespace(
                            id=sid,
                            proc=SimpleNamespace(pid=pid, poll=lambda: None),
                            history=events,
                            publish_update=events.append,
                        )
                        clients.append(client)
                    inventories = await asyncio.gather(
                        *(client.list_tools() for client in clients)
                    )
                    self.assertTrue(
                        all(len(result.tools) == 4 for result in inventories)
                    )
                    statuses = await asyncio.gather(
                        *(client.call_tool("service_status", {}) for client in clients)
                    )
                    self.assertEqual(
                        {
                            json.loads(result.content[0].text)["pid"]
                            for result in statuses
                        },
                        {service.pid},
                    )
                    for _ in range(200):
                        status = await clients[0].call_tool("service_status", {})
                        if all(
                            backend["status"] == "connected"
                            for backend in json.loads(status.content[0].text)[
                                "backends"
                            ].values()
                        ):
                            break
                        await asyncio.sleep(0.05)
                    search = await clients[0].call_tool(
                        "search_tools", {"query": "rename"}
                    )
                    self.assertFalse(search.isError)
                    self.assertTrue(
                        search.content[0].text.startswith('{"tools":[{"name":')
                    )
                    self.assertEqual(
                        json.loads(search.content[0].text)["tools"][0]["name"],
                        "chat.set_chat_name",
                    )
                    described = await clients[0].call_tool(
                        "describe_tools", {"names": ["chat.set_chat_name"]}
                    )
                    self.assertIn(
                        "inputSchema", json.loads(described.content[0].text)[0]
                    )
                    results = await asyncio.gather(
                        *(
                            client.call_tool(
                                "call_tool",
                                {
                                    "name": "chat.set_chat_name",
                                    "arguments": {"name": sid + "-renamed"},
                                },
                            )
                            for sid, client in zip(("alice", "bob"), clients)
                        )
                    )
                    self.assertTrue(
                        all(not result.isError for result in results), results
                    )
                    self.assertEqual(
                        names, {"alice": "alice-renamed", "bob": "bob-renamed"}
                    )
                    self.assertEqual(
                        [
                            json.loads(result.content[0].text)["session_id"]
                            for result in results
                        ],
                        ["alice", "bob"],
                    )
                    kernel = await clients[0].call_tool(
                        "call_tool",
                        {
                            "name": "jupyter.jupyter_execute",
                            "arguments": {
                                "code": 'private_value = "alice"; print(private_value)'
                            },
                        },
                    )
                    self.assertIn("alice", kernel.content[0].text)
                    other_kernel = await clients[1].call_tool(
                        "call_tool",
                        {
                            "name": "jupyter.jupyter_execute",
                            "arguments": {
                                "code": 'print("private_value" in globals())'
                            },
                        },
                    )
                    self.assertIn("False", other_kernel.content[0].text)
                    original_kernel = await clients[0].call_tool(
                        "call_tool",
                        {
                            "name": "jupyter.jupyter_execute",
                            "arguments": {"code": "print(private_value)"},
                        },
                    )
                    self.assertIn("alice", original_kernel.content[0].text)
                    pipeline = asyncio.create_task(
                        clients[0].call_tool(
                            "call_tool",
                            {
                                "name": "system.run_steps",
                                "arguments": {
                                    "steps": [
                                        {
                                            "label": "Wait",
                                            "command": "printf retained; sleep 2",
                                            "output_on_error": True,
                                            "timeout": 5,
                                        },
                                        {
                                            "label": "Print",
                                            "command": "printf finished",
                                            "timeout": 5,
                                        },
                                    ]
                                },
                            },
                        )
                    )
                    for _ in range(200):
                        if any(
                            event["data"]["running_index"] == 0
                            for event in sessions["alice"].history
                        ):
                            break
                        await asyncio.sleep(0.025)
                    self.assertTrue(sessions["alice"].history)
                    command = await clients[1].call_tool(
                        "call_tool",
                        {
                            "name": "system.run_command",
                            "arguments": {"command": "printf concurrent", "timeout": 5},
                        },
                    )
                    self.assertEqual(
                        json.loads(command.content[0].text),
                        {"exit_code": 0, "stdout": "concurrent"},
                    )
                    self.assertFalse(
                        pipeline.done(),
                        "A running pipeline must not block another chat command",
                    )
                    result = await pipeline
                    self.assertFalse(result.isError)
                    self.assertEqual(
                        json.loads(result.content[0].text),
                        {
                            "steps": [
                                {"exit_code": 0},
                                {"exit_code": 0, "stdout": "finished"},
                            ]
                        },
                    )
                    progress = sessions["alice"].history[-1]["data"]
                    self.assertEqual(progress["results"][0]["stdout"], "retained")
                    self.assertEqual(progress["results"][0]["label"], "Wait")
                    self.assertIn("duration", progress["results"][0])
                    self.assertTrue(
                        all(
                            event["data"]["session_id"] == "alice"
                            for event in sessions["alice"].history
                        )
                    )
                    self.assertEqual(sessions["bob"].history, [])
                    alice_command = asyncio.create_task(
                        clients[0].call_tool(
                            "call_tool",
                            {
                                "name": "system.run_command",
                                "arguments": {"command": "sleep 10", "timeout": 15},
                            },
                        )
                    )
                    bob_command = asyncio.create_task(
                        clients[1].call_tool(
                            "call_tool",
                            {
                                "name": "system.run_command",
                                "arguments": {
                                    "command": "sleep 1; printf survived",
                                    "timeout": 5,
                                },
                            },
                        )
                    )
                    for _ in range(200):
                        if list(Path("/tmp").glob("fernando-cmd-alice-*.pid")):
                            break
                        await asyncio.sleep(0.025)
                    with (
                        app.test_client() as client,
                        patch.object(web, "_check_api_key", return_value=True),
                    ):
                        cancelled = client.post(
                            "/api/cancel_commands", json={"session_id": "alice"}
                        )
                    self.assertEqual(cancelled.status_code, 200)
                    self.assertEqual(cancelled.get_json()["killed"], 1)
                    stopped, survived = await asyncio.gather(alice_command, bob_command)
                    self.assertNotEqual(
                        json.loads(stopped.content[0].text)["exit_code"], 0
                    )
                    self.assertEqual(
                        json.loads(survived.content[0].text)["stdout"], "survived"
                    )
                    request_id = clients[0]._request_id
                    protocol_cancel = asyncio.create_task(
                        clients[0].call_tool(
                            "call_tool",
                            {
                                "name": "system.run_steps",
                                "arguments": {
                                    "steps": [
                                        {
                                            "label": "Wait for cancellation",
                                            "command": "sleep 60",
                                            "timeout": 65,
                                        },
                                        {
                                            "label": "Must not run",
                                            "command": "touch "
                                            + str(Path(directory) / "unexpected"),
                                            "timeout": 5,
                                        },
                                    ]
                                },
                            },
                        )
                    )
                    async with asyncio.timeout(10):
                        while not any(
                            event["data"]["steps"][0] == "Wait for cancellation"
                            and event["data"]["running_index"] == 0
                            for event in sessions["alice"].history
                        ):
                            await asyncio.sleep(0.025)
                    await clients[0].send_notification(
                        ClientNotification(
                            CancelledNotification(
                                params=CancelledNotificationParams(requestId=request_id)
                            )
                        )
                    )
                    protocol_cancel.cancel()
                    await asyncio.gather(protocol_cancel, return_exceptions=True)
                    async with asyncio.timeout(10):
                        while not any(
                            event["data"]["steps"][0] == "Wait for cancellation"
                            and event["data"]["running_index"] == -2
                            for event in sessions["alice"].history
                        ):
                            await asyncio.sleep(0.025)
                    self.assertFalse((Path(directory) / "unexpected").exists())
                    definitions["thirdparty"] = {
                        "command": [
                            sys.executable,
                            str(ROOT / "tests/context_mcp_fixture.py"),
                            "external",
                        ]
                    }
                    config_file.with_suffix(".tmp").write_text(json.dumps(definitions))
                    config_file.with_suffix(".tmp").replace(config_file)
                    for _ in range(300):
                        status = json.loads(
                            (await clients[0].call_tool("service_status", {}))
                            .content[0]
                            .text
                        )
                        if (
                            status["backends"].get("thirdparty", {}).get("status")
                            == "connected"
                        ):
                            break
                        await asyncio.sleep(0.05)
                    external = await clients[0].call_tool(
                        "call_tool",
                        {"name": "thirdparty.external_probe", "arguments": {}},
                    )
                    self.assertFalse(external.isError)
                    self.assertEqual(external.content[0].text, "external")
                    self.assertEqual(status["pid"], service.pid)
                    del definitions["thirdparty"]
                    config_file.with_suffix(".tmp").write_text(json.dumps(definitions))
                    config_file.with_suffix(".tmp").replace(config_file)
                    for _ in range(100):
                        status = json.loads(
                            (await clients[0].call_tool("service_status", {}))
                            .content[0]
                            .text
                        )
                        if "thirdparty" not in status["backends"]:
                            break
                        await asyncio.sleep(0.05)
                    disabled = await clients[0].call_tool(
                        "call_tool",
                        {"name": "thirdparty.external_probe", "arguments": {}},
                    )
                    self.assertTrue(disabled.isError)
                    spoof = await clients[0].call_tool(
                        "call_tool",
                        {
                            "name": "chat.set_chat_name",
                            "arguments": {"name": "spoof"},
                            "session_id": "bob",
                        },
                    )
                    self.assertTrue(spoof.isError)
                    invalid = await clients[0].call_tool(
                        "call_tool",
                        {"name": "chat.set_chat_name", "arguments": {"name": 123}},
                    )
                    self.assertTrue(invalid.isError)
                    hidden = await clients[0].call_tool(
                        "call_tool", {"name": "chat.nonexistent_tool", "arguments": {}}
                    )
                    self.assertTrue(hidden.isError)
                    children = psutil.Process(service.pid).children(recursive=True)
                    backends = [
                        process
                        for process in children
                        if any(
                            value == "mcp_servers.chat_mcp"
                            for value in process.cmdline()
                        )
                    ]
                    self.assertEqual(len(backends), 1)
                    del sessions["alice"]
                    standalone = await clients[0].call_tool(
                        "call_tool",
                        {
                            "name": "system.run_command",
                            "arguments": {"command": "printf standalone", "timeout": 5},
                        },
                    )
                    self.assertEqual(
                        json.loads(standalone.content[0].text)["stdout"], "standalone"
                    )
                    denied = await clients[0].call_tool(
                        "call_tool",
                        {
                            "name": "chat.set_chat_name",
                            "arguments": {"name": "unassigned"},
                        },
                    )
                    self.assertTrue(denied.isError)
                    self.assertEqual(
                        names, {"alice": "alice-renamed", "bob": "bob-renamed"}
                    )
                parameters = StdioServerParameters(
                    command=sys.executable,
                    args=module_command("chat_mcp")[1:],
                    env=env,
                )
                async with stdio_client(parameters) as (reader, writer):
                    async with ClientSession(reader, writer) as client:
                        await client.initialize()
                        missing = await client.call_tool(
                            "set_chat_name", {"name": "missing-context"}
                        )
                        self.assertTrue(missing.isError)
                with app.test_client() as client:
                    self.assertEqual(
                        client.post(
                            "/api/tools/resolve-caller",
                            json={"pid": os.getpid(), "created": 0},
                        ).status_code,
                        401,
                    )
            finally:
                service.terminate()
                await asyncio.to_thread(service.wait, timeout=10)
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
