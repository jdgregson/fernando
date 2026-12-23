import asyncio
from contextlib import closing
import json
from pathlib import Path
import re
import secrets
import sys

from botocore.exceptions import ClientError
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from src.services.bedrock_accounts import client
from src.services.bedrock_cache import with_checkpoints
from src.services.providers.bedrock import history_path
from src.services.turn_edits import encode, replace_file


class InvalidToolCall(ValueError):
    pass


def send(**message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def message(role, content):
    return {"role": role, "content": content}


def tool_spec(tool):
    return {
        "toolSpec": {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": {"json": tool.inputSchema},
        }
    }


async def completion(runtime, request, update):
    response = await asyncio.to_thread(runtime.converse_stream, **request)
    content = []
    block = {}
    reason = None
    with closing(response["stream"]) as stream:
        events = iter(stream)
        while event := await asyncio.to_thread(next, events, None):
            if "contentBlockStart" in event:
                start = event["contentBlockStart"]["start"]
                block = {"toolUse": {**start["toolUse"], "input": ""}}
            elif "contentBlockDelta" in event:
                delta = event["contentBlockDelta"]["delta"]
                if "text" in delta:
                    block["text"] = block.get("text", "") + delta["text"]
                    update(
                        "agent_message_chunk",
                        content={"type": "text", "text": delta["text"]},
                    )
                elif "toolUse" in delta:
                    block["toolUse"]["input"] += delta["toolUse"]["input"]
                elif "reasoningContent" in delta:
                    reasoning = block.setdefault("reasoningContent", {}).setdefault(
                        "reasoningText", {}
                    )
                    for key, value in delta["reasoningContent"].items():
                        if key not in ("text", "signature"):
                            raise ValueError("Unsupported Bedrock reasoning format")
                        reasoning[key] = reasoning.get(key, "") + value
                else:
                    raise ValueError("Unsupported Bedrock content block")
            elif "contentBlockStop" in event:
                if "toolUse" in block:
                    tool = block["toolUse"]
                    tool["input"] = json.loads(tool["input"])
                if block:
                    content.append(block)
                block = {}
            elif "messageStop" in event:
                reason = event["messageStop"]["stopReason"]
            elif "metadata" in event:
                usage = event["metadata"]["usage"]
                read = usage.get("cacheReadInputTokens", 0)
                written = usage.get("cacheWriteInputTokens", 0)
                update(
                    "usage_update",
                    used=usage["inputTokens"] + read + written + usage["outputTokens"],
                    usage={
                        "inputTokens": usage["inputTokens"],
                        "outputTokens": usage["outputTokens"],
                        "cacheReadInputTokens": read,
                        "cacheCreationInputTokens": written,
                    },
                )
    if (
        reason not in ("end_turn", "stop_sequence", "max_tokens", "tool_use")
        or not content
    ):
        raise RuntimeError("Bedrock stopped: " + str(reason))
    return content, reason


class Agent:
    def __init__(self, params, tools, specs, steering):
        self.sid = params.get("sessionId") or "br_" + secrets.token_hex(16)
        self.path = history_path(self.sid)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if "sessionId" not in params:
            self.path.touch(mode=0o600, exist_ok=False)
        self.messages = [
            json.loads(line) for line in self.path.read_text().splitlines()
        ]
        self.tools = tools
        self.tool_names = {spec["toolSpec"]["name"] for spec in specs}
        self.account = params
        self.request = {
            "modelId": params["model"],
            "system": [{"text": steering}],
            "toolConfig": {"tools": specs},
        }

    def update(self, event_type, **fields):
        send(
            method="session/update",
            params={
                "sessionId": self.sid,
                "update": {"sessionUpdate": event_type, **fields},
            },
        )

    async def invoke(self, tool):
        name, args, uid = tool["name"], tool["input"], tool["toolUseId"]
        self.update(
            "tool_call",
            toolCallId=uid,
            title=args.get("name", name) if name == "call_tool" else name,
            kind="other",
            status="in_progress",
            rawInput=args,
        )
        result = await self.tools.call_tool(name, args)
        text = (
            "\n".join(
                part.text if part.type == "text" else part.model_dump_json()
                for part in result.content
            )
            or "(empty)"
        )
        self.update(
            "tool_call_update",
            toolCallId=uid,
            status="failed" if result.isError else "completed",
            rawOutput=text,
            content=[{"type": "content", "content": {"type": "text", "text": text}}],
        )
        return {
            "toolResult": {
                "toolUseId": uid,
                "content": [
                    {"text": f"Tool error: {text}" if result.isError else text}
                ],
            }
        }

    async def prompt(self, params):
        if params["sessionId"] != self.sid:
            raise ValueError("Bedrock session mismatch")
        text = "\n\n".join(part["text"] for part in params["prompt"])
        messages = self.messages.copy()
        if messages and messages[-1]["role"] == "user":
            messages.append(
                message(
                    "assistant",
                    [
                        {
                            "text": "The previous turn was interrupted after tool execution."
                        }
                    ],
                )
            )
        messages.append(message("user", [{"text": text}]))
        with await asyncio.to_thread(
            client, self.account, "bedrock-runtime"
        ) as runtime:
            while True:
                content, reason = await completion(
                    runtime,
                    with_checkpoints(
                        {**self.request, "messages": messages},
                        self.account["cacheFields"],
                    ),
                    self.update,
                )
                messages.append(message("assistant", content))
                calls = [part["toolUse"] for part in content if "toolUse" in part]
                if reason == "tool_use":
                    if not calls:
                        raise ValueError("Missing Bedrock tool call")
                    ids = set()
                    for tool in calls:
                        uid = tool["toolUseId"]
                        if (
                            tool["name"] not in self.tool_names
                            or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,64}", uid)
                            or uid in ids
                            or not isinstance(tool["input"], dict)
                        ):
                            raise InvalidToolCall(
                                "Model returned an invalid or undeclared tool call. No tools in this batch ran."
                            )
                        ids.add(uid)
                    results = [await self.invoke(tool) for tool in calls]
                    messages.append(message("user", results))
                elif calls:
                    raise ValueError("Incomplete Bedrock tool call")
                replace_file(self.path, encode(messages))
                self.messages = messages.copy()
                if reason != "tool_use":
                    return "max_tokens" if reason == "max_tokens" else "end_turn"


def finish(request_id, task):
    if task.cancelled():
        send(id=request_id, result={"stopReason": "cancelled"})
    elif error := task.exception():
        if isinstance(error, InvalidToolCall):
            send(
                id=request_id,
                error={"code": -32000, "message": f"Amazon Bedrock: {error}"},
            )
            return
        code = (
            error.response["Error"]["Code"]
            if isinstance(error, ClientError)
            else type(error).__name__
        )
        send(
            id=request_id,
            error={
                "code": -32000,
                "message": f"Amazon Bedrock: {code}. Check the AWS profile, region, permissions, and model support for ConverseStream and tools.",
            },
        )
    else:
        send(id=request_id, result={"stopReason": task.result()})


async def main():
    reader = asyncio.StreamReader(limit=64 * 1024 * 1024)
    await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin
    )
    init = json.loads(await reader.readline())
    send(
        id=init["id"],
        result={"protocolVersion": 1, "agentCapabilities": {"loadSession": True}},
    )
    setup = json.loads(await reader.readline())
    params = setup["params"]
    (server,) = params["mcpServers"]
    command, *args = server["command"]
    bridge = StdioServerParameters(command=command, args=args, env=server.get("env"))
    async with stdio_client(bridge) as streams, ClientSession(*streams) as tools:
        await tools.initialize()
        specs = [tool_spec(tool) for tool in (await tools.list_tools()).tools]
        agent = Agent(params, tools, specs, Path(sys.argv[1]).read_text())
        send(id=setup["id"], result={"sessionId": agent.sid})
        active = None
        async for line in reader:
            msg = json.loads(line)
            if msg["method"] == "session/cancel":
                if active:
                    active.cancel()
            elif msg["method"] == "session/prompt":
                if active and not active.done():
                    raise RuntimeError("Concurrent Bedrock prompts")
                active = asyncio.create_task(agent.prompt(msg["params"]))
                active.add_done_callback(lambda task, rid=msg["id"]: finish(rid, task))
            else:
                send(
                    id=msg["id"],
                    error={"code": -32601, "message": "Unsupported ACP method"},
                )
        if active:
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
