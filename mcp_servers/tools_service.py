from mcp_servers import _mcp_common

import asyncio
from contextlib import AsyncExitStack
import fcntl
import hmac
import json
import logging
import os
import signal
import time
import urllib.request

import jsonschema
import psutil
import requests
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import (
    ClientNotification,
    CancelledNotification,
    CancelledNotificationParams,
    ServerNotification,
    ToolListChangedNotification,
)

from src.services.context_templates import get_config, server_config
from src.services.mcp_client import BUNDLED_SERVERS
from src.services.providers import get_provider
from src.services.service_boundary import runtime_url
from src.services.unix_peer import peer_credentials
from mcp_servers.tools_bridge import LIMIT, SOCKET, TOOLS


logger = logging.getLogger("fernando.tools")


def resolve_caller(pid, created):
    request = urllib.request.Request(
        runtime_url() + "/api/tools/resolve-caller",
        data=json.dumps({"pid": pid, "created": created}).encode(),
        headers={
            "Content-Type": "application/json",
            "X-API-Key": _mcp_common.read_api_key(),
        },
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def connector_available(service):
    with requests.Session() as client:
        client.trust_env = False
        try:
            response = client.get(
                runtime_url() + "/api/runtime/" + service,
                headers={"X-API-Key": _mcp_common.read_api_key()},
                timeout=1,
                allow_redirects=False,
            )
            response.raise_for_status()
            return (
                response.status_code == 200 and response.json().get("available") is True
            )
        except requests.RequestException as error:
            logger.warning("%s availability check failed: %s", service, error)
            return False


def configured_backends():
    config = get_config()
    backends = {
        name: get_provider("kiro").decode_server(server_config(item, "kiro"))
        for name, item in config["servers"].items()
        if item.get("global")
        and name != "fernando-tools"
        and (name != "microsoft" or connector_available("microsoft365"))
        and (
            name != "govee"
            or (item.get("api_key_connector") and connector_available("govee"))
        )
    }
    if "govee" in backends:
        backends["govee"].setdefault("env", {})["FERNANDO_GOVEE_URL"] = (
            runtime_url() + "/api/runtime/govee"
        )
    return backends


class BackendSession(ClientSession):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.disconnected = asyncio.Event()

    async def _receive_loop(self):
        try:
            await super()._receive_loop()
        finally:
            self.disconnected.set()

    async def send_request(self, request, *args, **kwargs):
        request_id = self._request_id
        try:
            return await super().send_request(request, *args, **kwargs)
        except asyncio.CancelledError:
            if request.root.method == "tools/call" and not self.disconnected.is_set():
                await self.send_notification(
                    ClientNotification(
                        CancelledNotification(
                            params=CancelledNotificationParams(
                                requestId=request_id,
                                reason="Caller disconnected or cancelled",
                            )
                        )
                    )
                )
            raise


class Backend:
    def __init__(self, name, definition, failures=0):
        self.name = name
        self.definition = definition
        self.session = None
        self.tools = {}
        self.status = "starting"
        self.error = ""
        self.failures = failures
        self.retry_at = 0
        self.stop = asyncio.Event()
        self.ready = asyncio.Event()
        self.tools_changed = asyncio.Event()
        self.task = asyncio.create_task(self.run())

    async def handle_message(self, message):
        if isinstance(message, ServerNotification) and isinstance(
            message.root, ToolListChangedNotification
        ):
            self.tools_changed.set()

    async def refresh_tools(self):
        self.tools_changed.clear()
        tools = {}
        bundled = BUNDLED_SERVERS.get(self.name)
        strict = bundled and self.definition.get("command") == [
            bundled["command"],
            *bundled["args"],
        ]
        cursor = None
        while True:
            catalog = await self.session.list_tools(cursor=cursor)
            for tool in catalog.tools:
                if strict:
                    tool.inputSchema.setdefault("additionalProperties", False)
                tools[tool.name] = tool
            cursor = catalog.nextCursor
            if not cursor:
                self.tools = tools
                return

    async def watch_tools(self):
        while True:
            await self.tools_changed.wait()
            async with asyncio.timeout(60):
                await self.refresh_tools()

    async def run(self):
        try:
            async with AsyncExitStack() as stack:
                definition = self.definition
                if definition.get("url"):
                    if definition.get("oauth"):
                        raise ValueError(
                            "Configure explicit authenticated HTTP headers for shared remote servers"
                        )
                    reader, writer, _ = await stack.enter_async_context(
                        streamablehttp_client(
                            definition["url"],
                            headers=definition.get("headers", {}),
                            timeout=30,
                            sse_read_timeout=86400,
                        )
                    )
                else:
                    command = definition["command"]
                    parameters = StdioServerParameters(
                        command=command[0],
                        args=command[1:],
                        env={**os.environ, **definition.get("env", {})},
                    )
                    reader, writer = await stack.enter_async_context(
                        stdio_client(parameters)
                    )
                self.session = await stack.enter_async_context(
                    BackendSession(reader, writer, message_handler=self.handle_message)
                )
                async with asyncio.timeout(60):
                    await self.session.initialize()
                    await self.refresh_tools()
                self.status = "connected"
                self.ready.set()
                stopped = asyncio.create_task(self.stop.wait())
                disconnected = asyncio.create_task(self.session.disconnected.wait())
                watcher = asyncio.create_task(self.watch_tools())
                tasks = [stopped, disconnected, watcher]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    if watcher.done():
                        watcher.result()
                    if not self.stop.is_set():
                        raise ConnectionError("Backend transport closed")
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        except Exception as error:
            if not self.stop.is_set():
                self.status = "failed"
                self.error = str(error)
                self.failures += 1
                self.retry_at = time.monotonic() + min(60, 2 ** min(self.failures, 6))
                logger.exception("Backend %s failed", self.name)
        finally:
            self.session = None
            self.tools.clear()
            self.ready.set()

    async def close(self):
        self.status = "stopping"
        self.stop.set()
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


class ToolsService:
    def __init__(self):
        self.backends = {}
        self.schemas = {tool.name: tool.inputSchema for tool in TOOLS}

    async def synchronize(self, definitions):
        for name, backend in list(self.backends.items()):
            if definitions.get(name) != backend.definition:
                await backend.close()
                del self.backends[name]
        for name, definition in definitions.items():
            if name not in self.backends:
                self.backends[name] = Backend(name, definition)
            elif (
                self.backends[name].task.done()
                and self.backends[name].retry_at <= time.monotonic()
            ):
                self.backends[name] = Backend(
                    name, definition, self.backends[name].failures
                )

    def catalog(self):
        return {
            name + "." + tool.name: (backend, tool)
            for name, backend in self.backends.items()
            if backend.status == "connected" and backend.session
            for tool in backend.tools.values()
        }

    def status(self):
        return {
            "pid": os.getpid(),
            "backends": {
                name: {
                    "status": backend.status,
                    "error": backend.error,
                    "tool_count": len(backend.tools),
                    "retry_in_seconds": max(
                        0, round(backend.retry_at - time.monotonic())
                    )
                    if backend.status == "failed"
                    else None,
                }
                for name, backend in self.backends.items()
            },
            "tool_count": len(self.catalog()),
        }

    async def dispatch(self, request, caller):
        operation = request["operation"]
        arguments = request["arguments"]
        jsonschema.validate(arguments, self.schemas[operation])
        if operation == "service_status":
            return self.status()
        catalog = self.catalog()
        if operation == "search_tools":
            terms = arguments.get("query", "").lower().split()
            server = arguments.get("server")
            if server is not None and server not in self.backends:
                raise ValueError(f"Unknown or disabled backend: {server}")
            matches = [
                (
                    sum(
                        term in (name + " " + (tool.description or "")).lower()
                        for term in terms
                    ),
                    name,
                    tool,
                )
                for name, (backend, tool) in catalog.items()
                if server is None or backend.name == server
            ]
            matches.sort(key=lambda item: (-item[0], item[1]))
            matches = [
                {"name": name, "description": tool.description}
                for score, name, tool in matches
                if not terms or score > 0
            ]
            cursor = arguments.get("cursor", 0)
            end = cursor + arguments.get("limit", 20)
            return {
                "tools": matches[cursor:end],
                "total": len(matches),
                "next_cursor": end if end < len(matches) else None,
            }
        if operation == "describe_tools":
            return [
                {
                    **self.lookup(name)[1].model_dump(
                        mode="json", exclude_none=True, by_alias=True
                    ),
                    "name": name,
                }
                for name in arguments["names"]
            ]
        backend, tool = self.lookup(arguments["name"])
        jsonschema.validate(arguments["arguments"], tool.inputSchema)
        result = await backend.session.call_tool(
            tool.name, arguments["arguments"], meta={"fernando/caller": caller}
        )
        return result.model_dump(mode="json", exclude_none=True, by_alias=True)

    def lookup(self, name):
        catalog = self.catalog()
        if name not in catalog:
            raise ValueError(
                f"Tool unavailable: {name}. Use service_status for backend health."
            )
        return catalog[name]

    async def dispatch_connected(self, request, caller, reader):
        operation = asyncio.create_task(self.dispatch(request, caller))
        disconnected = asyncio.create_task(reader.read(1))
        try:
            done, _ = await asyncio.wait(
                [operation, disconnected], return_when=asyncio.FIRST_COMPLETED
            )
            if disconnected in done:
                operation.cancel()
                await asyncio.gather(operation, return_exceptions=True)
                raise ConnectionError("Caller disconnected")
            return await operation
        finally:
            operation.cancel()
            disconnected.cancel()
            await asyncio.gather(operation, disconnected, return_exceptions=True)

    async def handle(self, reader, writer):
        try:
            pid, uid, gid = peer_credentials(writer.get_extra_info("socket"))
            if uid != os.getuid():
                raise PermissionError("Wrong operating-system account")
            created = psutil.Process(pid).create_time()
            raw = await asyncio.wait_for(reader.readline(), timeout=10)
            if not raw.endswith(b"\n") or len(raw) > LIMIT:
                raise ValueError("Invalid request size")
            request = json.loads(raw)
            if not isinstance(request, dict):
                raise ValueError("Expected a request object")
            if "service_key" in request:
                service_key = _mcp_common.read_api_key()
                if not service_key or not hmac.compare_digest(
                    request["service_key"], service_key
                ):
                    raise PermissionError("Invalid service authentication")
                operation = request["operation"]
                if operation == "catalog":
                    result = [
                        {
                            **tool.model_dump(
                                mode="json", exclude_none=True, by_alias=True
                            ),
                            "server": backend.name,
                        }
                        for backend, tool in self.catalog().values()
                    ]
                elif operation == "service_status":
                    result = self.status()
                elif operation == "call_tool":
                    result = await self.dispatch_connected(
                        {"operation": operation, "arguments": request["arguments"]},
                        request.get("caller", {}),
                        reader,
                    )
                else:
                    raise ValueError("Unknown service operation")
            else:
                if set(request) != {"operation", "arguments"}:
                    raise ValueError("Expected operation and arguments only")
                caller = await asyncio.to_thread(resolve_caller, pid, created)
                result = await self.dispatch_connected(request, caller, reader)
            response = {"result": result}
        except Exception as error:
            logger.warning("Tool request failed: %s", type(error).__name__)
            response = {"error": str(error)}
        try:
            if not reader.at_eof():
                writer.write(json.dumps(response).encode() + b"\n")
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


async def main(config_provider=configured_backends):
    service = ToolsService()
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopped.set)
    with SOCKET.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        SOCKET.unlink(missing_ok=True)
        await service.synchronize(await asyncio.to_thread(config_provider))
        old_mask = os.umask(0o077)
        try:
            server = await asyncio.start_unix_server(
                service.handle, path=str(SOCKET), limit=LIMIT
            )
            SOCKET.chmod(0o600)
        finally:
            os.umask(old_mask)
        try:
            async with server:
                while not stopped.is_set():
                    await service.synchronize(await asyncio.to_thread(config_provider))
                    done, pending = await asyncio.wait(
                        [asyncio.create_task(stopped.wait())], timeout=2
                    )
                    for task in pending:
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await asyncio.gather(
                *(backend.close() for backend in service.backends.values())
            )
            SOCKET.unlink(missing_ok=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
