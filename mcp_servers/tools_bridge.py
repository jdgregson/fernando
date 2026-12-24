from mcp_servers import _mcp_common

import asyncio
import json
import os
from pathlib import Path
import re

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool


SOCKET = Path(
    os.environ.get(
        "FERNANDO_TOOLS_SOCKET",
        str(Path(_mcp_common.PROJECT_ROOT) / "data" / "tools.sock"),
    )
)
LIMIT = 64 * 1024 * 1024
app = Server("fernando-tools")
TOOLS = [
    Tool(
        name="search_tools",
        description="Search connected tools by capability or enumerate an exact server. Returns names, descriptions, total and next_cursor; follow next_cursor until null for the complete inventory. Availability is live; use service_status for unavailable backends.",
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "server": {"type": "string"},
                "cursor": {"type": "integer", "minimum": 0, "default": 0},
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 20,
                },
            },
            "additionalProperties": False,
        },
    ),
    Tool(
        name="describe_tools",
        description="Read full instructions and input schemas for selected tool names before calling them.",
        inputSchema={
            "type": "object",
            "properties": {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 10,
                }
            },
            "required": ["names"],
            "additionalProperties": False,
        },
    ),
    Tool(
        name="call_tool",
        description="Execute a discovered tool with arguments matching its schema. Caller identity is supplied by Fernando, never arguments.",
        inputSchema={
            "type": "object",
            "properties": {"name": {"type": "string"}, "arguments": {"type": "object"}},
            "required": ["name", "arguments"],
            "additionalProperties": False,
        },
    ),
    Tool(
        name="service_status",
        description="Read shared tool service and backend status.",
        inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
]


async def request_service(name, arguments):
    reader, writer = await asyncio.open_unix_connection(str(SOCKET), limit=LIMIT)
    try:
        writer.write(
            json.dumps({"operation": name, "arguments": arguments}).encode() + b"\n"
        )
        await writer.drain()
        raw = await reader.readline()
        if not raw.endswith(b"\n") or len(raw) > LIMIT:
            raise ValueError("Invalid tools-service response")
        response = json.loads(raw)
        if "error" in response:
            raise ValueError(response["error"])
        return response["result"]
    finally:
        writer.close()
        await writer.wait_closed()


@app.list_tools()
async def list_tools():
    return TOOLS


JSON_TOKENS = re.compile(r'"(?:[^"\\]++|\\.)*+"|[ \t\r\n]++')


def _compact_token(match):
    token = match[0]
    if token[0] != '"':
        return ""
    if "\\u" not in token:
        return token
    value = json.loads(token)
    if re.search(r"[\ud800-\udfff]", value):
        return token
    return json.dumps(value, ensure_ascii=False)


def _invalid_constant(token):
    raise json.JSONDecodeError("Invalid JSON constant", token, 0)


def _compact_text(text):
    if not text.strip(" \t\r\n").startswith(("{", "[")):
        return text
    try:
        json.loads(
            text, parse_int=str, parse_float=str, parse_constant=_invalid_constant
        )
    except (json.JSONDecodeError, RecursionError):
        return text
    return JSON_TOKENS.sub(_compact_token, text)


@app.call_tool()
async def call_tool(name, arguments):
    result = await request_service(name, arguments)
    if name == "call_tool":
        response = CallToolResult.model_validate(result)
        for part in response.content:
            if isinstance(part, TextContent):
                part.text = _compact_text(part.text)
        return response
    return [
        TextContent(
            type="text",
            text=json.dumps(result, ensure_ascii=False, separators=(",", ":")),
        )
    ]


async def main():
    async with stdio_server() as (reader, writer):
        await app.run(reader, writer, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
