import asyncio
from pathlib import Path
import sys

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool


app = Server("lifecycle-fixture")
directory = Path(sys.argv[1])
delay = float(sys.argv[2])


@app.list_tools()
async def tools():
    await asyncio.sleep(delay)
    if (directory / "locked").exists():
        return [Tool(name="connect", inputSchema={"type": "object"})]
    return [
        Tool(
            name=f"probe_{index:02}",
            description="Fixture tool",
            inputSchema={"type": "object", "properties": {}},
        )
        for index in range(35)
    ] + [
        Tool(
            name="wait",
            description="Cancellable fixture",
            inputSchema={"type": "object", "properties": {}},
        )
    ]


@app.call_tool()
async def call(name, arguments):
    if name == "connect":
        (directory / "locked").unlink()
        await app.request_context.session.send_tool_list_changed()
    if name == "wait":
        (directory / "started").touch()
        try:
            await asyncio.sleep(60)
        finally:
            (directory / "cancelled").touch()
    return [TextContent(type="text", text=name)]


async def main():
    async with stdio_server() as (reader, writer):
        await app.run(reader, writer, app.create_initialization_options())


asyncio.run(main())
