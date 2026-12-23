#!/usr/bin/env python3

from mcp_servers import _mcp_common

import asyncio
import json
import os
import subprocess
import base64
import struct
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from mcp.server import Server
from mcp.types import Tool, TextContent, ImageContent
from mcp_servers.browser_cdp import browser
from mcp_servers.desktop_process import run_desktop, run_process
from src.services.desktop_update import require_ready


CDP_PORT = 9222
CHROME = "/usr/bin/google-chrome"
CHROME_NAMES = {
    "chrome",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "x-www-browser",
    "gnome-www-browser",
    CHROME,
    "/usr/bin/google-chrome-stable",
    "/opt/google/chrome/google-chrome",
    "/opt/google/chrome/chrome",
}


async def launch_application(*argv):
    script = """
import subprocess, sys, tempfile, time
with tempfile.TemporaryFile() as errors:
    process = subprocess.Popen(sys.argv[1:], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors)
    deadline = time.monotonic() + 1
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    if process.returncode is None:
        print(f"Process {process.pid} running after 1s; window not verified.")
    elif process.returncode == 0:
        print("Launcher exited 0; window not verified.")
    else:
        errors.seek(0)
        sys.exit(f"Launcher exited {process.returncode}: {errors.read(4096).decode(errors='replace')}")
"""
    return await exec_in_kasm(
        ["/usr/bin/python3", "-c", script, *argv], env={"DISPLAY": ":1"}
    )


async def cdp_send(ws_url, method, params=None):
    msg_json = json.dumps({"id": 1, "method": method, "params": params or {}})
    script = """
import websocket, json, sys
msg = sys.stdin.read()
ws = websocket.create_connection(sys.argv[1], timeout=10, suppress_origin=True)
ws.send(msg)
while True:
    resp = json.loads(ws.recv())
    if resp.get("id") == 1:
        print(json.dumps(resp))
        break
ws.close()
"""
    result = await run_desktop(
        ["python3", "-c", script, ws_url],
        input=msg_json,
        timeout=15,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    response = json.loads(result.stdout)
    if "error" in response:
        raise RuntimeError(f"{method}: {response['error']['message']}")
    return response


async def chrome_json(path, *, method="GET", allow_offline=False):
    result = await run_desktop(
        [
            "curl",
            "-fsS",
            "--max-time",
            "4",
            "-X",
            method,
            f"http://localhost:{CDP_PORT}/json{path}",
        ],
        timeout=5,
    )
    if result.returncode == 7 and allow_offline:
        return None
    if result.returncode:
        raise RuntimeError(
            f"Chrome CDP unavailable: {result.stderr.strip()} "
            "Use desktop.browser_open(url) to open a page in Kasm."
        )
    return json.loads(result.stdout)


async def get_chrome_tabs():
    return await chrome_json("")


async def open_chrome(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Expected an absolute HTTP or HTTPS URL")
    if await chrome_json("/version", allow_offline=True) is None:
        launch = await launch_application(CHROME)
        deadline = asyncio.get_running_loop().time() + 15
        while await chrome_json("/version", allow_offline=True) is None:
            if asyncio.get_running_loop().time() >= deadline:
                raise RuntimeError(
                    f"Chrome CDP unavailable on port {CDP_PORT}. {launch}"
                )
            await asyncio.sleep(0.15)
    page = await chrome_json("/new?about:blank", method="PUT")
    ws = page["webSocketDebuggerUrl"]
    navigation = await cdp_send(ws, "Page.navigate", {"url": url})
    result = navigation["result"]
    if result.get("errorText") or result.get("isDownload"):
        raise RuntimeError(f"Chrome navigation failed: {result}")
    deadline = asyncio.get_running_loop().time() + 20
    while True:
        response = await cdp_send(
            ws,
            "Runtime.evaluate",
            {
                "expression": "({url: location.href, title: document.title, state: document.readyState})",
                "returnByValue": True,
            },
        )
        document = response["result"]["result"]["value"]
        if document["url"] != "about:blank" and document["state"] != "loading":
            pages = [t for t in await get_chrome_tabs() if t["type"] == "page"]
            for index, tab in enumerate(pages):
                if tab["id"] == page["id"]:
                    return {"target_id": tab["id"], "tab_index": index, **document}
            raise RuntimeError("Chrome tab closed during navigation")
        if asyncio.get_running_loop().time() >= deadline:
            raise RuntimeError(f"Chrome document not ready: {document}")
        await asyncio.sleep(0.2)


app = Server("kasm-desktop")

IMAGE_DELIVERY = os.environ.get("FERNANDO_DESKTOP_IMAGE_DELIVERY", "inline")
if IMAGE_DELIVERY not in {"inline", "native-read"}:
    raise ValueError("Invalid FERNANDO_DESKTOP_IMAGE_DELIVERY")


def image_content(path):
    if IMAGE_DELIVERY == "native-read":
        return TextContent(
            type="text",
            text=f"Screenshot saved to: {path}\nYou have NOT viewed this image yet. Read this file now using your native image-reading tool (fs_read with mode Image and image_paths containing this path) before describing the screen or choosing your next action. This also displays the image to the user.",
        )
    return ImageContent(
        type="image",
        mimeType="image/png",
        data=base64.b64encode(path.read_bytes()).decode("ascii"),
    )


OBSERVED_ACTIONS = {
    "type_text",
    "press_key",
    "click_mouse",
    "open_application",
    "scroll",
    "move_mouse",
    "drag_mouse",
    "double_click",
    "right_click",
    "focus_window",
    "set_screen_size",
}

RECORDING_ACTION_SCHEMA = {
    "type": "array",
    "maxItems": 200,
    "description": "Ordered actions. Keys/buttons remain held across waits and moves; all held inputs are released on completion or cancellation. Use separate key_down actions for chords. Move duration interpolates at up to 60Hz; relative moves support pointer-locked games.",
    "items": {
        "type": "object",
        "required": ["kind"],
        "properties": {
            "kind": {
                "type": "string",
                "enum": [
                    "wait",
                    "key_down",
                    "key_up",
                    "button_down",
                    "button_up",
                    "move",
                ],
            },
            "key": {
                "type": "string",
                "description": "Single X keysym, e.g. w, space, Shift_L",
            },
            "button": {"type": "integer", "minimum": 1, "maximum": 9},
            "x": {"type": "number", "minimum": -32767, "maximum": 32767},
            "y": {"type": "number", "minimum": -32767, "maximum": 32767},
            "relative": {"type": "boolean", "default": False},
            "duration": {
                "type": "number",
                "minimum": 0,
                "maximum": 60,
                "description": "Seconds for wait or interpolated move. Total sequence at most 60 seconds.",
            },
        },
    },
}


async def recording_operation(operation, **arguments):
    script = Path(__file__).with_name("desktop_recording.py").read_text()
    process = await asyncio.create_subprocess_exec(
        "docker",
        "exec",
        "-i",
        "--user",
        "1000:1000",
        "-e",
        "DISPLAY=:1",
        "fernando-desktop",
        "timeout",
        "--signal=TERM",
        "--kill-after=5",
        "80",
        "/usr/bin/python3",
        "-u",
        "-c",
        script,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        process.stdin.write(
            (json.dumps({"operation": operation, **arguments}) + "\n").encode()
        )
        await process.stdin.drain()
        output, errors, code = await asyncio.wait_for(
            asyncio.gather(
                process.stdout.read(), process.stderr.read(), process.wait()
            ),
            timeout=90,
        )
        if code:
            raise RuntimeError(f"Desktop recording operation failed: {errors.decode()}")
        return json.loads(output)
    finally:
        process.stdin.close()
        if process.returncode is None:
            try:
                await asyncio.wait_for(process.wait(), timeout=10)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()


async def recording_frames(recording_id, timestamps):
    result = await recording_operation(
        "frames", recording_id=recording_id, timestamps=timestamps
    )
    directory = Path(__file__).resolve().parent.parent / "data" / "desktop"
    manifest = {
        "recording_id": recording_id,
        "path": str(directory / f"gameplay_{recording_id}.mp4"),
        "duration": result["duration"],
        "delivery": IMAGE_DELIVERY,
        "frames": [
            {
                "path": str(directory / frame["file"]),
                "seconds": frame["requested_seconds"],
            }
            for frame in result["frames"]
        ],
    }
    content = [
        TextContent(type="text", text="FERNANDO_RECORDING: " + json.dumps(manifest))
    ]
    for frame in result["frames"]:
        path = (
            Path(__file__).resolve().parent.parent / "data" / "desktop" / frame["file"]
        )
        content.append(
            TextContent(
                type="text",
                text=f"Frame requested at {frame['requested_seconds']:.3f}s; saved to {path}",
            )
        )
        content.append(image_content(path))
    return content


async def desktop_observation(*args):
    script = Path(__file__).with_name("desktop_observe.py").read_text()
    result = await run_desktop(
        ["/usr/bin/python3", "-", *args],
        env={"DISPLAY": ":1"},
        input=script,
        timeout=20,
    )
    if result.returncode:
        raise RuntimeError(f"Desktop observation failed: {result.stderr}")
    return json.loads(result.stdout)


async def screenshot_content():
    filename = f"screenshot_{uuid.uuid4().hex[:12]}.png"
    metadata = await desktop_observation("screenshot", f"/home/kasm-user/{filename}")
    path = Path(__file__).resolve().parent.parent / "data" / "desktop" / filename
    image = path.read_bytes()
    width, height = struct.unpack(">II", image[16:24])
    metadata.update(
        {
            "path": str(path),
            "width": width,
            "height": height,
            "coordinate_system": "Desktop pixels, origin at top left; pointer coordinates are the cursor hotspot.",
        }
    )
    return [
        TextContent(type="text", text=json.dumps(metadata, indent=2)),
        image_content(path),
    ]


async def exec_in_kasm(cmd, env=None, shell=False, stdin_data=None):
    result = await run_desktop(
        ["bash", "-c", cmd] if shell else cmd,
        env=env,
        input=stdin_data,
        timeout=120 if shell else 30,
    )
    if result.returncode:
        raise RuntimeError(
            f"Desktop command exited {result.returncode}:\n{result.stdout}{result.stderr}"
        )
    return result.stdout + result.stderr


@app.list_tools()
async def list_tools() -> list[Tool]:
    tools = [
        Tool(
            name="browser_capture",
            description="Browser-wide CDP capture, including current/future pages, out-of-process frames and workers; persists for this server's lifetime. Start BEFORE actions: no past requests. Limits: 4000 events/16 MiB, bodies 32 MiB/target and 8 MiB/resource. Status returns stable target IDs/attachment failures; stop clears events. Traffic may contain credentials: retrieve only task-relevant data.",
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["start", "status", "stop"]},
                },
                "required": ["action"],
            },
        ),
        Tool(
            name="browser_network",
            description="List captured requests: IDs, URLs, methods, status/errors/completion, targets. Filter URL substring/method/status/target/cursor; paginate while has_more. Requires browser_capture start. Headers/cookies/timing/redirects/WebSocket frames: browser_request or browser_events.",
            inputSchema={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "method": {"type": "string"},
                    "status": {"type": "integer"},
                    "target_id": {"type": "string"},
                    "after": {"type": "integer", "minimum": 0, "default": 0},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 500,
                        "default": 100,
                    },
                },
            },
        ),
        Tool(
            name="browser_request",
            description="Captured request details: headers, initiator, timing, redirects, extra-info cookies, raw events. Body parts use character pagination/base64 flag; expired/unavailable bodies are errors, not empty. Reassemble base64 chunks BEFORE decoding. CDP may omit uploaded files.",
            inputSchema={
                "type": "object",
                "properties": {
                    "request_id": {"type": "string"},
                    "part": {
                        "type": "string",
                        "enum": ["details", "request_body", "response_body"],
                        "default": "details",
                    },
                    "offset": {"type": "integer", "minimum": 0, "default": 0},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 100000,
                        "default": 16000,
                    },
                },
                "required": ["request_id"],
            },
        ),
        Tool(
            name="browser_cdp",
            description="Run any CDP command on the persistent connection. target_id selects a target; omit for browser session. Enable domains for browser_events. Commands can modify browser state, execute code or send requests: stay within the user's task. Requires browser_capture start.",
            inputSchema={
                "type": "object",
                "properties": {
                    "method": {"type": "string"},
                    "params": {"type": "object"},
                    "target_id": {"type": "string"},
                    "timeout": {
                        "type": "number",
                        "minimum": 0.1,
                        "maximum": 60,
                        "default": 15,
                    },
                },
                "required": ["method"],
            },
        ),
        Tool(
            name="browser_events",
            description="Read timestamped raw CDP events and dropped-event counts; paginate by cursor, filter method prefix/target. Enable non-Network domains with browser_cdp first.",
            inputSchema={
                "type": "object",
                "properties": {
                    "after": {"type": "integer", "minimum": 0, "default": 0},
                    "method": {"type": "string", "default": ""},
                    "target_id": {"type": "string"},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 500,
                        "default": 100,
                    },
                },
            },
        ),
        Tool(
            name="browser_wait",
            description="Bounded wait for ONE condition: truthy JS in target_id OR completed/failed request matching URL substring and optional status/target. Requires started capture. Set after to the pre-action cursor to exclude old matches. Returns network failures; timeout raises an error.",
            inputSchema={
                "type": "object",
                "properties": {
                    "target_id": {"type": "string"},
                    "expression": {"type": "string"},
                    "url": {"type": "string"},
                    "status": {"type": "integer"},
                    "after": {"type": "integer", "minimum": 0, "default": 0},
                    "timeout": {
                        "type": "number",
                        "minimum": 0.1,
                        "maximum": 60,
                        "default": 15,
                    },
                },
            },
        ),
        Tool(
            name="browser_replay",
            description="Replay a captured request, repeating side effects: task authorization required. xhr: native replay, no edits. fetch: editable URL/method/headers/body, original frame/current cookies, CORS enforced, stops at redirects. URL MUST keep original origin to protect credentials. Browser headers regenerate; fetch is not byte-identical. Binary/multipart requires replacement body. Inspect new traffic after after_cursor.",
            inputSchema={
                "type": "object",
                "properties": {
                    "request_id": {"type": "string"},
                    "mode": {
                        "type": "string",
                        "enum": ["fetch", "xhr"],
                        "default": "fetch",
                    },
                    "url": {"type": "string"},
                    "method": {"type": "string"},
                    "headers": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                    },
                    "body": {"type": "string"},
                    "timeout": {
                        "type": "number",
                        "minimum": 0.1,
                        "maximum": 60,
                        "default": 15,
                    },
                },
                "required": ["request_id"],
            },
        ),
        Tool(
            name="type_text",
            description="Type text on the Kasm desktop",
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to type"}
                },
                "required": ["text"],
            },
        ),
        Tool(
            name="press_key",
            description="Press a keyboard key or key combination (e.g., 'Return', 'ctrl+c', 'alt+Tab')",
            inputSchema={
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "description": "Key or key combination to press",
                    }
                },
                "required": ["key"],
            },
        ),
        Tool(
            name="click_mouse",
            description="Click mouse at coordinates or click a button",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "X coordinate (optional)"},
                    "y": {"type": "integer", "description": "Y coordinate (optional)"},
                    "button": {
                        "type": "integer",
                        "description": "Mouse button (1=left, 2=middle, 3=right)",
                        "default": 1,
                    },
                },
            },
        ),
        Tool(
            name="open_application",
            description="Launch a Kasm desktop application by executable name and report the process result. To open a URL use desktop.browser_open(url).",
            inputSchema={
                "type": "object",
                "properties": {
                    "app": {
                        "type": "string",
                        "minLength": 1,
                        "description": "Executable name only, e.g. google-chrome. No arguments.",
                    }
                },
                "required": ["app"],
            },
        ),
        Tool(
            name="desktop_shell",
            description="Run a shell command in the Kasm desktop container with a 120-second deadline. Cancellation terminates its process group. Launch persistent applications using open_application or explicitly detach them with setsid and redirect all three standard streams.",
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute",
                    }
                },
                "required": ["command"],
            },
        ),
        Tool(
            name="screenshot",
            description="See a screenshot of the Kasm desktop including the cursor, with dimensions, pointer coordinates, active window and accessible focused controls. Returns the actual image, also displayed in chat, plus its saved path.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="scroll",
            description="Scroll the mouse wheel up or down at specified coordinates. You must specify where to scroll.",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {
                        "type": "integer",
                        "description": "X coordinate to scroll at",
                    },
                    "y": {
                        "type": "integer",
                        "description": "Y coordinate to scroll at",
                    },
                    "direction": {
                        "type": "string",
                        "description": "Direction to scroll: 'up' or 'down'",
                        "enum": ["up", "down"],
                    },
                    "amount": {
                        "type": "integer",
                        "description": "Number of scroll clicks (default: 3)",
                        "default": 3,
                    },
                },
                "required": ["x", "y", "direction"],
            },
        ),
        Tool(
            name="move_mouse",
            description="Move mouse cursor to coordinates without clicking",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "X coordinate"},
                    "y": {"type": "integer", "description": "Y coordinate"},
                },
                "required": ["x", "y"],
            },
        ),
        Tool(
            name="drag_mouse",
            description="Click and drag from one point to another",
            inputSchema={
                "type": "object",
                "properties": {
                    "x1": {"type": "integer", "description": "Starting X coordinate"},
                    "y1": {"type": "integer", "description": "Starting Y coordinate"},
                    "x2": {"type": "integer", "description": "Ending X coordinate"},
                    "y2": {"type": "integer", "description": "Ending Y coordinate"},
                    "button": {
                        "type": "integer",
                        "description": "Mouse button (1=left, 2=middle, 3=right)",
                        "default": 1,
                    },
                    "delay": {
                        "type": "number",
                        "description": "Delay in seconds after mousedown and before mouseup (default: 0.1)",
                        "default": 0.1,
                    },
                },
                "required": ["x1", "y1", "x2", "y2"],
            },
        ),
        Tool(
            name="get_mouse_position",
            description="Get current mouse cursor position",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="double_click",
            description="Double-click at coordinates or current position",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "X coordinate (optional)"},
                    "y": {"type": "integer", "description": "Y coordinate (optional)"},
                },
            },
        ),
        Tool(
            name="right_click",
            description="Right-click at coordinates or current position",
            inputSchema={
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "description": "X coordinate (optional)"},
                    "y": {"type": "integer", "description": "Y coordinate (optional)"},
                },
            },
        ),
        Tool(
            name="get_window_info",
            description="List open windows with their IDs, names, and positions",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="focus_window",
            description="Bring a window to front by name or ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "window": {"type": "string", "description": "Window name or ID"}
                },
                "required": ["window"],
            },
        ),
        Tool(
            name="get_screen_size",
            description="Get desktop screen resolution",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="set_screen_size",
            description="Set desktop screen resolution",
            inputSchema={
                "type": "object",
                "properties": {
                    "width": {
                        "type": "integer",
                        "description": "Screen width in pixels",
                    },
                    "height": {
                        "type": "integer",
                        "description": "Screen height in pixels",
                    },
                },
                "required": ["width", "height"],
            },
        ),
        Tool(
            name="get_clipboard",
            description="Get text content from clipboard",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="set_clipboard",
            description="Set text content to clipboard",
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Text to copy to clipboard",
                    }
                },
                "required": ["text"],
            },
        ),
        Tool(
            name="desktop_exec",
            description="Execute a bash command in the Kasm desktop container with a 120-second deadline. Cancellation terminates its process group. Launch persistent applications using open_application or explicitly detach them with setsid and redirect all three standard streams.",
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Bash command to execute",
                    }
                },
                "required": ["command"],
            },
        ),
        Tool(
            name="browser_open",
            description="Open a URL in a new Kasm desktop Chrome tab, starting Chrome with CDP if needed. Returns verified target_id, tab_index, URL, title, and document state. No capture required.",
            inputSchema={
                "type": "object",
                "properties": {"url": {"type": "string", "minLength": 1}},
                "required": ["url"],
            },
        ),
        Tool(
            name="browser_tabs",
            description="List open Chrome browser tabs (title, URL, tab ID)",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="browser_get_dom",
            description="Read Chrome tab outerHTML or text. Open a URL first with desktop.browser_open. No capture required.",
            inputSchema={
                "type": "object",
                "properties": {
                    "tab_index": {
                        "type": "integer",
                        "description": "Tab index from browser_tabs (default: 0, the first tab)",
                        "default": 0,
                    },
                    "selector": {
                        "type": "string",
                        "description": "CSS selector to extract (default: 'body'). Use 'document' for full page HTML.",
                        "default": "body",
                    },
                    "text_only": {
                        "type": "boolean",
                        "description": "Return innerText instead of HTML (default: true)",
                        "default": True,
                    },
                },
            },
        ),
        Tool(
            name="browser_exec_js",
            description="Evaluate JavaScript in a Chrome tab via CDP; returns its result. Supports DOM inspection/manipulation and interaction.",
            inputSchema={
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "JavaScript expression to evaluate (e.g., \"document.querySelector('.panel').style.display='none'\")",
                    },
                    "tab_index": {
                        "type": "integer",
                        "description": "Tab index from browser_tabs (default: 0)",
                        "default": 0,
                    },
                },
                "required": ["expression"],
            },
        ),
        Tool(
            name="browser_console",
            description="Chrome console logs/errors/warnings via CDP; enables Runtime, collects buffered exceptions and installs a persistent collector.",
            inputSchema={
                "type": "object",
                "properties": {
                    "tab_index": {
                        "type": "integer",
                        "description": "Tab index from browser_tabs (default: 0)",
                        "default": 0,
                    },
                },
            },
        ),
        Tool(
            name="desktop_copy_file",
            description="Copy host/Kasm file by source path and direction; returns automatically chosen destination.",
            inputSchema={
                "type": "object",
                "properties": {
                    "src": {
                        "type": "string",
                        "description": "Source file path (host path for to_desktop, container path for from_desktop)",
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["to_desktop", "from_desktop"],
                        "description": "to_desktop: host→container, from_desktop: container→host",
                    },
                },
                "required": ["src", "direction"],
            },
        ),
    ]
    for tool in tools:
        if tool.name in OBSERVED_ACTIONS:
            tool.inputSchema["properties"]["observe"] = {
                "type": "boolean",
                "default": False,
                "description": "Return chat-visible post-action screenshot with pointer/focus. Observed state does not prove the intended effect.",
            }
    tools.append(
        Tool(
            name="accessibility",
            description="Bounded native AT-SPI snapshot: supported control names/roles/states, screen bounds, focus, truncation and accessibility errors.",
            inputSchema={
                "type": "object",
                "properties": {
                    "max_nodes": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 1000,
                        "default": 300,
                    },
                    "max_depth": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 30,
                        "default": 12,
                    },
                },
            },
        )
    )
    tools.extend(
        [
            Tool(
                name="input_sequence",
                description="Bounded timed keyboard/mouse actions: simultaneous holds and smooth absolute/relative movement. Releases inputs on completion/cancel. Optional screenshot visible to agent/user. Posted input does not prove the intended effect.",
                inputSchema={
                    "type": "object",
                    "required": ["actions"],
                    "properties": {
                        "actions": RECORDING_ACTION_SCHEMA,
                        "observe": {"type": "boolean", "default": True},
                    },
                },
            ),
            Tool(
                name="record_desktop",
                description="Record 1-60s desktop/cursor video without audio, optionally with timed input. Returns MP4 path, recording ID, input timing and four timestamped frames. Chat shows video/Model frames; agent inspects frames, not video directly. Recording can affect performance.",
                inputSchema={
                    "type": "object",
                    "required": ["duration"],
                    "properties": {
                        "duration": {"type": "number", "minimum": 1, "maximum": 60},
                        "fps": {
                            "type": "integer",
                            "minimum": 5,
                            "maximum": 60,
                            "default": 30,
                        },
                        "actions": RECORDING_ACTION_SCHEMA,
                    },
                },
            ),
            Tool(
                name="recording_frames",
                description="Inspect 1-12 recording frames in the chat's video/Model frames view; longest edge <=1280px. Timestamps MUST precede duration; closely space them to inspect motion.",
                inputSchema={
                    "type": "object",
                    "required": ["recording_id", "timestamps"],
                    "properties": {
                        "recording_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
                        "timestamps": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 12,
                            "items": {"type": "number", "minimum": 0, "maximum": 60},
                        },
                    },
                },
            ),
        ]
    )
    if IMAGE_DELIVERY == "native-read":
        for tool in tools:
            if tool.name in OBSERVED_ACTIONS | {
                "screenshot",
                "input_sequence",
                "record_desktop",
                "recording_frames",
            }:
                tool.description += " Screenshots are paths, not visual input: MUST fs_read mode Image each before interpreting/acting; reading displays it to the user."
                if "observe" in tool.inputSchema.get("properties", {}):
                    tool.inputSchema["properties"]["observe"]["description"] = (
                        "Capture a post-action screenshot and return its path. Read it using fs_read mode Image to see it and display it to the user."
                    )
    return tools


@_mcp_common.concurrent_tool(app)
async def call_tool(name: str, arguments: dict) -> list[TextContent | ImageContent]:
    require_ready()
    result = await dispatch_tool(name, arguments)
    if name in OBSERVED_ACTIONS and arguments.get("observe", False):
        result.extend(await screenshot_content())
    return result


async def _click(name, arguments):
    x, y = arguments.get("x"), arguments.get("y")
    argv = ["xdotool"]
    if x is not None and y is not None:
        argv.extend(["mousemove", str(x), str(y)])
    if name == "double_click":
        argv.extend(["click", "--repeat", "2", "1"])
        message = f"Double-clicked at ({x}, {y})"
    elif name == "right_click":
        argv.extend(["click", "3"])
        message = f"Right-clicked at ({x}, {y})"
    else:
        button = str(arguments.get("button", 1))
        argv.extend(["click", button])
        message = f"Clicked at ({x}, {y}) button {button}"
    result = await exec_in_kasm(argv, env={"DISPLAY": ":1"})
    return [TextContent(type="text", text=f"{message}\n{result}")]


async def dispatch_tool(name: str, arguments: dict) -> list[TextContent | ImageContent]:
    _e = {"DISPLAY": ":1"}

    if name == "input_sequence":
        result = await recording_operation("sequence", actions=arguments["actions"])
        content = [TextContent(type="text", text=json.dumps(result, indent=2))]
        if arguments.get("observe", True):
            content.extend(await screenshot_content())
        return content

    elif name == "record_desktop":
        recording_id = uuid.uuid4().hex
        result = await recording_operation(
            "record", recording_id=recording_id, **arguments
        )
        path = (
            Path(__file__).resolve().parent.parent
            / "data"
            / "desktop"
            / f"gameplay_{recording_id}.mp4"
        )
        result["path"] = str(path)
        content = [TextContent(type="text", text=json.dumps(result, indent=2))]
        last_frame = max(0, result["duration"] - 1 / result["fps"])
        content.extend(
            await recording_frames(
                recording_id,
                [
                    min(last_frame, result["duration"] * portion)
                    for portion in (0, 0.3, 0.6, 0.9)
                ],
            )
        )
        return content

    elif name == "recording_frames":
        return await recording_frames(
            arguments["recording_id"], arguments["timestamps"]
        )

    elif name == "browser_capture":
        action = arguments["action"]
        if action == "start":
            result = await browser.start()
        elif action == "stop":
            result = await browser.stop()
        else:
            result = browser.status()
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "browser_network":
        return [
            TextContent(
                type="text",
                text=json.dumps(browser.list_requests(**arguments), indent=2),
            )
        ]

    elif name == "browser_request":
        part = arguments.get("part", "details")
        if part == "details":
            result = browser.request(arguments["request_id"])
        else:
            result = await browser.body(
                arguments["request_id"],
                "response" if part == "response_body" else "request",
                arguments.get("offset", 0),
                arguments.get("limit", 16000),
            )
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "browser_cdp":
        target = arguments.get("target_id")
        result = await browser.command(
            arguments["method"],
            arguments.get("params"),
            browser.session(target) if target else None,
            arguments.get("timeout", 15),
        )
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "browser_events":
        return [
            TextContent(
                type="text", text=json.dumps(browser.get_events(**arguments), indent=2)
            )
        ]

    elif name == "browser_wait":
        result = await browser.wait(**arguments)
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "browser_replay":
        result = await browser.replay(**arguments)
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "type_text":
        result = await exec_in_kasm(
            ["xdotool", "type", "--", arguments["text"]], env=_e
        )
        return [TextContent(type="text", text=f"Typed: {arguments['text']}\n{result}")]

    elif name == "press_key":
        result = await exec_in_kasm(["xdotool", "key", "--", arguments["key"]], env=_e)
        return [TextContent(type="text", text=f"Pressed: {arguments['key']}\n{result}")]

    elif name in ("click_mouse", "double_click", "right_click"):
        return await _click(name, arguments)

    elif name == "browser_open":
        return [
            TextContent(
                type="text", text=json.dumps(await open_chrome(arguments["url"]))
            )
        ]

    elif name == "open_application":
        app_name = arguments["app"]
        if app_name in CHROME_NAMES:
            app_name = CHROME
        result = await launch_application(app_name)
        return [TextContent(type="text", text=f"{app_name}: {result}")]

    elif name == "desktop_shell":
        cmd = arguments["command"]
        result = await exec_in_kasm(f"DISPLAY=:1 {cmd}", shell=True)
        return [TextContent(type="text", text=f"Command output:\n{result}")]

    elif name == "screenshot":
        return await screenshot_content()

    elif name == "accessibility":
        result = await desktop_observation(
            "accessibility",
            str(arguments.get("max_nodes", 300)),
            str(arguments.get("max_depth", 12)),
        )
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    elif name == "scroll":
        x, y = str(arguments["x"]), str(arguments["y"])
        amount = str(arguments.get("amount", 3))
        button = "4" if arguments["direction"] == "up" else "5"
        result = await exec_in_kasm(
            ["xdotool", "mousemove", x, y, "click", "--repeat", amount, button], env=_e
        )
        return [
            TextContent(
                type="text",
                text=f"Scrolled {arguments['direction']} {amount} times at ({x}, {y})\n{result}",
            )
        ]

    elif name == "move_mouse":
        result = await exec_in_kasm(
            ["xdotool", "mousemove", str(arguments["x"]), str(arguments["y"])], env=_e
        )
        return [
            TextContent(
                type="text",
                text=f"Moved mouse to ({arguments['x']}, {arguments['y']})\n{result}",
            )
        ]

    elif name == "drag_mouse":
        x1, y1 = str(arguments["x1"]), str(arguments["y1"])
        x2, y2 = str(arguments["x2"]), str(arguments["y2"])
        button = str(arguments.get("button", 1))
        delay = str(arguments.get("delay", 0.1))
        result = await exec_in_kasm(
            [
                "xdotool",
                "mousemove",
                x1,
                y1,
                "mousedown",
                button,
                "sleep",
                delay,
                "mousemove",
                x2,
                y2,
                "sleep",
                delay,
                "mouseup",
                button,
            ],
            env=_e,
        )
        return [
            TextContent(
                type="text", text=f"Dragged from ({x1}, {y1}) to ({x2}, {y2})\n{result}"
            )
        ]

    elif name == "get_mouse_position":
        result = await exec_in_kasm(["xdotool", "getmouselocation", "--shell"], env=_e)
        return [TextContent(type="text", text=f"Mouse position:\n{result}")]

    elif name == "get_window_info":
        result = await exec_in_kasm(["wmctrl", "-lG"], env=_e)
        return [TextContent(type="text", text=f"Open windows:\n{result}")]

    elif name == "focus_window":
        window = arguments["window"]
        flag = "-ia" if window.startswith("0x") else "-a"
        result = await exec_in_kasm(["wmctrl", flag, window], env=_e)
        return [TextContent(type="text", text=f"Focused window: {window}\n{result}")]

    elif name == "get_screen_size":
        result = await exec_in_kasm("DISPLAY=:1 xdpyinfo | grep dimensions", shell=True)
        return [TextContent(type="text", text=f"Screen size:\n{result}")]

    elif name == "set_screen_size":
        w, h = str(arguments["width"]), str(arguments["height"])
        result = await exec_in_kasm(
            ["xrandr", "--output", "VNC-0", "--fb", f"{w}x{h}"], env=_e
        )
        return [TextContent(type="text", text=f"Set screen size to {w}x{h}\n{result}")]

    elif name == "get_clipboard":
        result = await exec_in_kasm(["xclip", "-selection", "clipboard", "-o"], env=_e)
        return [TextContent(type="text", text=f"Clipboard content:\n{result}")]

    elif name == "set_clipboard":
        result = await exec_in_kasm(
            [
                "python3",
                "-c",
                "import subprocess,sys; subprocess.run(['xclip', '-selection', 'clipboard'], stdin=sys.stdin, start_new_session=True, check=True)",
            ],
            env=_e,
            stdin_data=arguments["text"],
        )
        return [
            TextContent(
                type="text", text=f"Set clipboard to: {arguments['text']}\n{result}"
            )
        ]

    elif name == "desktop_exec":
        result = await exec_in_kasm(arguments["command"], shell=True)
        return [TextContent(type="text", text=f"Command output:\n{result}")]

    elif name == "browser_tabs":
        try:
            tabs = await get_chrome_tabs()
            pages = [t for t in tabs if t.get("type") == "page"]
            if not pages:
                return [
                    TextContent(
                        type="text",
                        text="Chrome CDP is reachable, but no page tabs are open. Use desktop.browser_open(url).",
                    )
                ]
            lines = [
                f"[{i}] {t['title']} ({t['id']})\n    {t['url']}"
                for i, t in enumerate(pages)
            ]
            return [TextContent(type="text", text="\n".join(lines))]
        except Exception as e:
            return [TextContent(type="text", text=f"Error listing tabs: {e}")]

    elif name == "browser_get_dom":
        try:
            tabs = await get_chrome_tabs()
            pages = [t for t in tabs if t.get("type") == "page"]
            idx = arguments.get("tab_index", 0)
            if not pages or idx >= len(pages):
                return [
                    TextContent(
                        type="text",
                        text="Tab not found. Use browser_tabs to list available tabs.",
                    )
                ]
            ws_url = pages[idx]["webSocketDebuggerUrl"]
            selector = arguments.get("selector", "body")
            text_only = arguments.get("text_only", True)
            prop = "innerText" if text_only else "outerHTML"
            if selector == "document":
                js = "document.documentElement.outerHTML"
            else:
                sel_escaped = json.dumps(selector)
                js = f"document.querySelector({sel_escaped})?.{prop} ?? 'Element not found: ' + {sel_escaped}"
            resp = await cdp_send(
                ws_url, "Runtime.evaluate", {"expression": js, "returnByValue": True}
            )
            result = resp.get("result", {}).get("result", {})
            if result.get("type") == "string":
                return [TextContent(type="text", text=result["value"])]
            return [
                TextContent(
                    type="text", text=f"Unexpected result: {json.dumps(result)}"
                )
            ]
        except Exception as e:
            return [TextContent(type="text", text=f"Error getting DOM: {e}")]

    elif name == "browser_exec_js":
        try:
            tabs = await get_chrome_tabs()
            pages = [t for t in tabs if t.get("type") == "page"]
            idx = arguments.get("tab_index", 0)
            if not pages or idx >= len(pages):
                return [
                    TextContent(
                        type="text",
                        text="Tab not found. Use browser_tabs to list available tabs.",
                    )
                ]
            ws_url = pages[idx]["webSocketDebuggerUrl"]
            resp = await cdp_send(
                ws_url,
                "Runtime.evaluate",
                {
                    "expression": arguments["expression"],
                    "returnByValue": True,
                    "awaitPromise": True,
                },
            )
            r = resp.get("result", {})
            if "exceptionDetails" in r:
                exc = r["exceptionDetails"]
                msg = exc.get("exception", {}).get(
                    "description", exc.get("text", str(exc))
                )
                return [TextContent(type="text", text=f"JS Error: {msg}")]
            val = r.get("result", {})
            if val.get("type") == "undefined":
                return [TextContent(type="text", text="undefined")]
            return [
                TextContent(
                    type="text",
                    text=json.dumps(val.get("value", val), indent=2, default=str),
                )
            ]
        except Exception as e:
            return [TextContent(type="text", text=f"Error executing JS: {e}")]

    elif name == "browser_console":
        try:
            tabs = await get_chrome_tabs()
            pages = [t for t in tabs if t.get("type") == "page"]
            idx = arguments.get("tab_index", 0)
            if not pages or idx >= len(pages):
                return [TextContent(type="text", text="Tab not found.")]
            ws_url = pages[idx]["webSocketDebuggerUrl"]
            script = """
import websocket, json, sys, time
ws = websocket.create_connection(sys.argv[1], timeout=10, suppress_origin=True)
msg_id = 1

def send(method, params=None):
    global msg_id
    ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
    msg_id += 1

send("Runtime.enable")
send("Log.enable")

entries = []
deadline = time.time() + 1.5
while time.time() < deadline:
    ws.settimeout(0.5)
    try:
        raw = ws.recv()
        msg = json.loads(raw)
        if msg.get("method") == "Runtime.consoleAPICalled":
            p = msg["params"]
            level = p.get("type", "log")
            args = " ".join(a.get("description", a.get("value", str(a))) for a in p.get("args", []))
            entries.append(f"[{level}] {args}")
        elif msg.get("method") == "Runtime.exceptionThrown":
            exc = msg["params"].get("exceptionDetails", {})
            text = exc.get("exception", {}).get("description", exc.get("text", "unknown"))
            entries.append(f"[exception] {text}")
        elif msg.get("method") == "Log.entryAdded":
            e = msg["params"].get("entry", {})
            entries.append(f"[{e.get('level','log')}] {e.get('text','')}")
    except websocket.WebSocketTimeoutException:
        break
    except Exception:
        break

ws.close()
print(json.dumps(entries))
"""
            result = await run_desktop(
                ["python3", "-c", script, ws_url],
                timeout=15,
            )
            if result.returncode != 0:
                return [TextContent(type="text", text=f"Error: {result.stderr}")]
            entries = json.loads(result.stdout)
            if entries:
                return [TextContent(type="text", text="\n".join(entries))]
            return [TextContent(type="text", text="(no console output)")]
        except Exception as e:
            return [TextContent(type="text", text=f"Error: {e}")]

    elif name == "desktop_copy_file":
        src = arguments["src"]
        direction = arguments["direction"]
        filename = os.path.basename(src)
        try:
            if direction == "to_desktop":
                dst = f"/home/kasm-user/{filename}"
                await run_process(
                    ["docker", "cp", src, f"fernando-desktop:{dst}"],
                    check=True,
                    timeout=120,
                )
                return [TextContent(type="text", text=f"Copied to container: {dst}")]
            else:
                dst = f"/tmp/{filename}"
                await run_process(
                    ["docker", "cp", f"fernando-desktop:{src}", dst],
                    check=True,
                    timeout=120,
                )
                return [TextContent(type="text", text=f"Copied to host: {dst}")]
        except subprocess.CalledProcessError as e:
            return [TextContent(type="text", text=f"Copy failed: {e.stderr}")]

    return [TextContent(type="text", text=f"Unknown tool: {name}")]


async def main():
    from mcp.server.stdio import stdio_server

    try:
        async with stdio_server() as (read_stream, write_stream):
            await app.run(
                read_stream, write_stream, app.create_initialization_options()
            )
    finally:
        await browser.stop()


if __name__ == "__main__":
    asyncio.run(main())
