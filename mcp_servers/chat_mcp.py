#!/usr/bin/env python3
"""Fernando MCP server: chat/session utilities.

Tools: schedule_resume, cancel_resume, set_chat_name, save_memory, attach_file, live_canvas,
       search_conversations, get_conversation
"""
import _mcp_common  # noqa: F401  (activates venv + sys.path)
from _mcp_common import PROJECT_ROOT, read_api_key, find_my_session_id, concurrent_tool
from job_tools import TOOLS as JOB_TOOLS, call as call_job_tool
from memory_tools import TOOLS as MEMORY_TOOLS, NAMES as MEMORY_NAMES, call as call_memory_tool

import asyncio
import json
import os
import urllib.request
from chat_identity import rename_chat

from src.services import rag
from mcp.server import Server
from mcp.types import Tool, TextContent

app = Server("chat")


def _set_chat_name(name):
    return rename_chat(find_my_session_id(require_acp=True), name)


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name='schedule_resume',
            description='Resume this chat after a delay; survives sleep/restarts and waits while busy. End your turn after confirmation; only then promise follow-up. One pending timer per chat: cancel before replacing.',
            inputSchema={
                'type': 'object',
                'properties': {
                    'delay_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 31536000},
                    'reason': {'type': 'string', 'minLength': 1, 'maxLength': 1000, 'description': 'Short user-visible purpose'},
                    'continuation': {'type': 'string', 'minLength': 1, 'maxLength': 16000, 'description': 'Instructions to yourself when this conversation resumes'},
                },
                'required': ['delay_seconds', 'reason', 'continuation'],
            },
        ),
        Tool(
            name='cancel_resume',
            description='Cancel a pending scheduled resume belonging to this chat.',
            inputSchema={'type': 'object', 'properties': {'schedule_id': {'type': 'string'}}, 'required': ['schedule_id']},
        ),
        Tool(
            name="set_chat_name",
            description="Rename this sidebar chat from the user's task. Use lowercase hyphen-separated words, e.g. debug-lambda-function.",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "The new display name for this chat session"},
                },
                "required": ["name"],
            },
        ),
        *MEMORY_TOOLS,
        Tool(
            name="attach_file",
            description="Attach a downloadable file to this chat; cached copy survives original deletion. Allowed: ~/Documents, ~/Downloads, ~/Desktop, ~/uploads, /tmp and Fernando data directories.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to the file to attach"},
                    "name": {"type": "string", "description": "Display name for the file (optional, defaults to filename)"},
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="search_conversations",
            description="Semantic search of past chats; returns snippets and session IDs. Read full context with get_conversation.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "limit": {"type": "integer", "description": "Max results (default 5)"},
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="get_conversation",
            description="Read a chat's user/assistant turns by session ID, including full context after search_conversations.",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "The session ID to retrieve"},
                    "offset": {"type": "integer", "description": "Starting turn index (0-based, default 0)"},
                    "limit": {"type": "integer", "description": "Max number of turns to return (default: all)"},
                },
                "required": ["session_id"],
            },
        ),
        Tool(
            name="live_canvas",
            description="Render interactive HTML/CSS/JS inline in a sandboxed chat iframe; suitable for diagrams, visualizations and formatted code.",
            inputSchema={
                "type": "object",
                "properties": {
                    "html": {"type": "string", "description": "Complete HTML document to render (include <!DOCTYPE html>, <style>, <script> as needed)"},
                },
                "required": ["html"],
            },
        ),
    ] + JOB_TOOLS


@concurrent_tool(app)
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name.startswith('job_'):
        result = call_job_tool(name, arguments)
    elif name in {'schedule_resume', 'cancel_resume'}:
        session_id = find_my_session_id(require_acp=True)
        if not session_id:
            raise ValueError('Cannot identify the current chat')
        from src.services.service_boundary import runtime_url
        payload = {**arguments, 'session_id': session_id, 'action': 'schedule' if name == 'schedule_resume' else 'cancel'}
        req = urllib.request.Request(
            runtime_url() + '/api/acp/chat_resume', data=json.dumps(payload).encode(),
            headers={'Content-Type': 'application/json', 'X-API-Key': read_api_key()},
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            result = json.load(response)
    elif name == "set_chat_name":
        result = _set_chat_name(arguments["name"])
    elif name in MEMORY_NAMES:
        result = call_memory_tool(name, arguments, find_my_session_id())
    elif name == "attach_file":
        import hashlib, shutil
        file_path = os.path.realpath(arguments["path"])
        display_name = arguments.get("name") or os.path.basename(file_path)
        home = os.path.realpath(os.path.expanduser("~"))
        allowed = [os.path.join(home, d) for d in ("Documents", "Downloads", "Desktop", "uploads", "fernando/data/desktop", "fernando/data/image_cache", "fernando/data/file_cache")]
        allowed.append("/tmp")
        if not any(file_path.startswith(d + "/") or file_path == d for d in allowed):
            result = {"error": f"Path not allowed: {file_path}"}
        elif not os.path.isfile(file_path):
            result = {"error": f"File not found: {file_path}"}
        else:
            session_id = find_my_session_id() or "unknown"
            cache_dir = os.path.join(PROJECT_ROOT, "data", "file_cache", session_id)
            os.makedirs(cache_dir, exist_ok=True)
            ext = os.path.splitext(file_path)[1]
            file_hash = hashlib.sha256(file_path.encode()).hexdigest()[:16]
            cached_name = file_hash + ext
            cached_path = os.path.join(cache_dir, cached_name)
            shutil.copy2(file_path, cached_path)
            # Return path relative to home for the /api/files/ route
            rel_path = os.path.relpath(cached_path, home)
            result = {"status": "attached", "name": display_name, "path": cached_path, "url_path": rel_path}
    elif name == "search_conversations":
        result = rag.search(arguments["query"], limit=arguments.get("limit", 5))
    elif name == "get_conversation":
        conv = rag.get_conversation(arguments["session_id"], offset=arguments.get("offset", 0), limit=arguments.get("limit"))
        result = conv if conv is not None else {"error": "Session history not found"}
    elif name == "live_canvas":
        html = arguments["html"]
        return [TextContent(type="text", text=f"IMPORTANT: To render this canvas, you MUST include the following code block verbatim in your response message (not in a tool call). Copy it exactly:\n\n```html-canvas\n{html}\n```")]
    else:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]
    return [TextContent(type="text", text=json.dumps(result, indent=2))]


async def main():
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
