from mcp_servers import _mcp_common

import asyncio
import json
import os
from pathlib import Path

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


@app.call_tool()
async def call_tool(name, arguments):
    result = await request_service(name, arguments)
    if name == "call_tool":
        return CallToolResult.model_validate(result)
    return [TextContent(type="text", text=json.dumps(result))]


async def main():
    async with stdio_server() as (reader, writer):
        await app.run(reader, writer, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
