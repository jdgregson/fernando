#!/usr/bin/env python3
from mcp_servers import _mcp_common
from mcp_servers._mcp_common import read_api_key

import asyncio
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

from mcp.server import Server
from mcp.types import Tool, TextContent

app = Server("jupyter")

_JUPYTER_PORT = 9999
_JUPYTER_API = f"http://127.0.0.1:{_JUPYTER_PORT}"
_RUNTIME = f"http://localhost:{int(_mcp_common.get_config('FLASK_PORT', '5000'))}"


def _jupyter_ensure_running():
    try:
        req = urllib.request.Request(f"{_JUPYTER_API}/api/kernels", method="GET")
        with urllib.request.urlopen(req, timeout=2):
            return True
    except OSError:
        pass
    try:
        api_key = read_api_key()
        req = urllib.request.Request(
            f"{_RUNTIME}/jupyter/", headers={"X-API-Key": api_key}
        )
        with urllib.request.urlopen(req, timeout=30):
            return True
    except OSError:
        return False


def _jupyter_api(path, method="GET", data=None):
    _jupyter_ensure_running()
    url = f"{_JUPYTER_API}/{path}"
    headers = {"Content-Type": "application/json"} if data else {}
    body = json.dumps(data).encode() if data else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read().decode()[:200]}"}
    except Exception as e:
        return {"error": str(e)}


def _jupyter_list_notebooks():
    result = _jupyter_api("api/contents/")
    if "error" in result:
        return result
    items = result.get("content", [])
    notebooks = []

    def walk(items, prefix=""):
        for item in items:
            if item["type"] == "notebook":
                notebooks.append({"name": item["name"], "path": item["path"]})
            elif item["type"] == "directory":
                sub = _jupyter_api(
                    f"api/contents/{urllib.parse.quote(item['path'], safe='/')}"
                )
                if "content" in sub:
                    walk(sub["content"], item["path"] + "/")

    walk(items)
    return {"notebooks": notebooks}


def _jupyter_read_notebook(path):
    result = _jupyter_api(f"api/contents/{urllib.parse.quote(path, safe='/')}")
    if "error" in result:
        return result
    cells = []
    for i, c in enumerate(result.get("content", {}).get("cells", [])):
        cell = {"index": i, "cell_type": c["cell_type"], "source": c["source"]}
        if c.get("outputs"):
            outputs = []
            for o in c["outputs"]:
                if o.get("text"):
                    outputs.append({"type": "stream", "text": o["text"]})
                elif o.get("data"):
                    outputs.append(
                        {"type": o.get("output_type", "display"), "data": o["data"]}
                    )
                elif o.get("ename"):
                    outputs.append(
                        {"type": "error", "ename": o["ename"], "evalue": o["evalue"]}
                    )
            cell["outputs"] = outputs
        cells.append(cell)
    return {"path": path, "cells": cells}


_agent_kernels = {}
_kernel_lock = threading.Lock()


class AgentKernel:
    def __init__(self):
        self.lock = threading.Lock()
        self.manager = None
        self.client = None

    def get(self):
        if self.manager is not None and self.manager.is_alive():
            return self.client
        self.close()
        from jupyter_client import KernelManager

        self.manager = KernelManager(kernel_name="python3")
        self.manager.start_kernel()
        self.client = self.manager.blocking_client()
        self.client.start_channels()
        self.client.wait_for_ready(timeout=30)
        return self.client

    def close(self):
        if self.client is not None:
            self.client.stop_channels()
        if self.manager is not None:
            self.manager.shutdown_kernel(now=True)
        self.client = None
        self.manager = None


def _close_kernels(live):
    with _kernel_lock:
        expired = [
            _agent_kernels.pop(sid) for sid in list(_agent_kernels) if sid not in live
        ]
    for kernel in expired:
        with kernel.lock:
            kernel.close()


def _reap_kernels():
    with _kernel_lock:
        if not _agent_kernels:
            return
    from src.services.service_boundary import runtime_url

    request = urllib.request.Request(
        runtime_url() + "/api/tools/live-sessions",
        headers={"X-API-Key": read_api_key()},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        live = set(json.load(response)["sessions"])
    _close_kernels(live)


async def _kernel_maintenance():
    while True:
        await asyncio.sleep(30)
        await asyncio.to_thread(_reap_kernels)


def _jupyter_execute(code):
    session_id = _mcp_common.find_my_session_id()
    with _kernel_lock:
        kernel = _agent_kernels.setdefault(session_id, AgentKernel())
    with kernel.lock:
        return _execute_kernel(kernel.get(), code)


def _execute_kernel(kc, code):
    try:
        msg_id = kc.execute(code)
        outputs = []
        while True:
            try:
                msg = kc.get_iopub_msg(timeout=30)
                mt = msg["msg_type"]
                if msg["parent_header"].get("msg_id") != msg_id:
                    continue
                if mt == "stream":
                    outputs.append(
                        {
                            "type": "stream",
                            "name": msg["content"]["name"],
                            "text": msg["content"]["text"],
                        }
                    )
                elif mt in ("display_data", "execute_result"):
                    outputs.append({"type": mt, "data": msg["content"]["data"]})
                elif mt == "error":
                    outputs.append(
                        {
                            "type": "error",
                            "ename": msg["content"]["ename"],
                            "evalue": msg["content"]["evalue"],
                            "traceback": msg["content"]["traceback"],
                        }
                    )
                elif mt == "status" and msg["content"]["execution_state"] == "idle":
                    break
            except Exception:
                break
        return {"status": "ok", "outputs": outputs}
    except Exception as e:
        return {"error": str(e)}


def _jupyter_insert_and_run(code, notebook, position="bottom"):
    return _jupyter_cmd(
        "insert_and_run", notebook=notebook, source=code, position=position
    )


def _jupyter_cmd(action, notebook=None, **kwargs):
    if not notebook:
        return {
            "error": "The 'notebook' parameter is required. Specify which notebook to target by name (e.g. 'Untitled4')."
        }
    try:
        api_key = read_api_key()
        import socketio as _sio
        import uuid as _uuid
        import threading as _threading

        sio = _sio.Client()
        csrf_event = _threading.Event()
        result_event = _threading.Event()
        csrf = [None]
        result = [None]
        cmd_id = str(_uuid.uuid4())

        @sio.on("connected")
        def on_conn(data):
            csrf[0] = data.get("csrf_token")
            csrf_event.set()

        @sio.on("jupyter_cmd_result")
        def on_result(data):
            if data.get("id") == cmd_id:
                result[0] = data
                result_event.set()

        sio.connect(f"{_RUNTIME}?api_key={api_key}")
        if not csrf_event.wait(timeout=3):
            sio.disconnect()
            return {"error": "Could not get CSRF token"}
        sio.emit(
            "jupyter_cmd",
            {
                "action": action,
                "id": cmd_id,
                "csrf_token": csrf[0],
                "notebook": notebook,
                **kwargs,
            },
        )
        if result_event.wait(timeout=5):
            count = result[0].get("receivers", 0)
            sio.disconnect()
            if count == 0:
                return {
                    "error": f"Notebook '{notebook}' is not open in the browser. Open it and retry.",
                    "action": action,
                }
            return {
                "status": "ok",
                "action": action,
                "notebook": notebook,
                "receivers": count,
            }
        sio.disconnect()
        return {
            "error": f"No response from browser. Is notebook '{notebook}' open?",
            "action": action,
        }
    except Exception as e:
        return {"error": str(e)}


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="jupyter_list",
            description="List all Jupyter notebooks (.ipynb files) in the Jupyter data directory.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="jupyter_read",
            description="Read a Jupyter notebook's cells (source code and outputs).",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Notebook path (e.g. 'Untitled.ipynb')",
                    },
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="jupyter_execute",
            description="Run Python in the separate agent kernel; returns output, NOT notebook UI. For visible notebook execution use jupyter_insert_and_run.",
            inputSchema={
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python code to execute"},
                },
                "required": ["code"],
            },
        ),
        Tool(
            name="jupyter_insert_and_run",
            description="Insert/run a code cell in the open notebook; cell/output appear live in the user's browser.",
            inputSchema={
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python code for the new cell",
                    },
                    "notebook": {
                        "type": "string",
                        "description": "Notebook name to target (e.g. 'Untitled4')",
                    },
                    "position": {
                        "description": "Where to insert the cell: 'top', 'bottom' (default), or a cell index to insert after"
                    },
                },
                "required": ["code", "notebook"],
            },
        ),
        Tool(
            name="jupyter_run_cell",
            description="Run existing notebook cell by index, live in the user's browser.",
            inputSchema={
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "Cell index (0-based)"},
                    "notebook": {
                        "type": "string",
                        "description": "Notebook name to target (e.g. 'Untitled4')",
                    },
                },
                "required": ["index", "notebook"],
            },
        ),
        Tool(
            name="jupyter_run_all",
            description="Run all open-notebook cells sequentially, live in the user's browser.",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook": {
                        "type": "string",
                        "description": "Notebook name to target (e.g. 'Untitled4')",
                    },
                },
                "required": ["notebook"],
            },
        ),
        Tool(
            name="jupyter_edit_cell",
            description="Replace existing notebook cell source by index; change appears live in the user's browser.",
            inputSchema={
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "Cell index (0-based)"},
                    "source": {"type": "string", "description": "New cell source code"},
                    "notebook": {
                        "type": "string",
                        "description": "Notebook name to target (e.g. 'Untitled4')",
                    },
                },
                "required": ["index", "source", "notebook"],
            },
        ),
    ]


@_mcp_common.concurrent_tool(app)
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "jupyter_list":
        result = _jupyter_list_notebooks()
    elif name == "jupyter_read":
        result = _jupyter_read_notebook(arguments["path"])
    elif name == "jupyter_execute":
        result = _jupyter_execute(arguments["code"])
    elif name == "jupyter_insert_and_run":
        result = _jupyter_insert_and_run(
            arguments["code"],
            arguments["notebook"],
            arguments.get("position", "bottom"),
        )
    elif name == "jupyter_run_cell":
        result = _jupyter_cmd(
            "run_cell", notebook=arguments["notebook"], index=arguments["index"]
        )
    elif name == "jupyter_run_all":
        result = _jupyter_cmd("run_all", notebook=arguments["notebook"])
    elif name == "jupyter_edit_cell":
        result = _jupyter_cmd(
            "edit_cell",
            notebook=arguments["notebook"],
            index=arguments["index"],
            source=arguments["source"],
        )
    else:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]
    return [TextContent(type="text", text=json.dumps(result, indent=2))]


async def main():
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        serving = asyncio.create_task(
            app.run(read_stream, write_stream, app.create_initialization_options())
        )
        maintenance = asyncio.create_task(_kernel_maintenance())
        try:
            done, pending = await asyncio.wait(
                [serving, maintenance], return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                await task
        finally:
            await asyncio.to_thread(_close_kernels, set())


if __name__ == "__main__":
    asyncio.run(main())
