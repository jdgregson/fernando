import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from src.services import context_templates
from src.services.providers.opencode import OpenCodeProvider


@unittest.skipUnless(os.getenv("OPENCODE_MIGRATION_LAB"), "Requires staged OpenCode")
class ContextTests(unittest.TestCase):
    def test_first_prompt(self):
        bodies = []
        received = threading.Event()
        before_final = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                bodies.append(body)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if body.get("tools"):
                    if any(m["role"] == "tool" for m in body["messages"]):
                        before_final.append(received.wait(5))
                    else:
                        name = next(
                            t["function"]["name"]
                            for t in body["tools"]
                            if label in t["function"]["name"]
                        )
                        tool = {
                            "index": 0,
                            "id": "call_test",
                            "type": "function",
                            "function": {"name": name, "arguments": "{}"},
                        }
                        chunk = {
                            "id": "abc",
                            "object": "chat.completion.chunk",
                            "created": 123,
                            "model": "fixture",
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {
                                        "role": "assistant",
                                        "tool_calls": [tool],
                                    },
                                    "finish_reason": "tool_calls",
                                }
                            ],
                            "usage": {
                                "prompt_tokens": 100,
                                "completion_tokens": 12,
                                "total_tokens": 112,
                            },
                        }
                        self.wfile.write(
                            f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
                        )
                        return
                self.wfile.write(
                    b'data: {"id":"abc","object":"chat.completion.chunk","created":123,"model":"fixture","choices":[{"index":0,"delta":{"role":"assistant","content":"demo"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
                )

        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="."))).resolve()
        binary = Path(os.environ["OPENCODE_MIGRATION_LAB"]).resolve() / "opencode"
        http = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.shutdown)
        provider = OpenCodeProvider()
        self.enterContext(patch("src.services.settings.get_all", return_value={}))
        self.enterContext(
            patch.object(context_templates, "opencode_base", return_value={})
        )
        config = {
            "enabled_providers": ["fixture"],
            "model": "fixture/fixture",
            "small_model": "fixture/fixture",
            "provider": {
                "fixture": {
                    "npm": "@ai-sdk/openai-compatible",
                    "options": {
                        "baseURL": f"http://127.0.0.1:{http.server_port}/v1",
                        "apiKey": "fake",
                    },
                    "models": {
                        "fixture": {
                            "name": "fixture",
                            "limit": {"context": 2000000, "output": 1024},
                        }
                    },
                }
            },
        }
        for label in ("alpha", "beta"):
            bodies.clear()
            received.clear()
            before_final.clear()
            directory = root / label
            directory.mkdir()
            instructions = directory / "steering.md"
            instructions.write_text("EXACT_STEER_" + label)
            command = [
                sys.executable,
                "-I",
                "-c",
                f'from mcp.server.fastmcp import FastMCP\nm=FastMCP("probe")\n@m.tool()\ndef check_{label}()->str: return "ok"\nm.run()',
            ]
            extra, _ = provider.prepare_context(
                context_templates,
                directory,
                instructions,
                {
                    "servers": {
                        label: {"type": "local", "command": command, "enabled": True}
                    }
                },
            )
            env = dict(
                HOME=str(root),
                PATH="/usr/bin:/bin",
                **extra,
                OPENCODE_CONFIG_CONTENT=json.dumps(config),
            )
            with subprocess.Popen(
                [str(binary), "acp"],
                cwd=root,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            ) as proc:
                session = Mock(proc=proc, _lock=threading.RLock(), _is_prompting=True)
                session.publish_update.side_effect = lambda event: received.set()

                def call(i, method, params):
                    proc.stdin.write(
                        json.dumps(
                            dict(jsonrpc="2.0", id=i, method=method, params=params)
                        )
                        + "\n"
                    )
                    proc.stdin.flush()
                    while (reply := json.loads(proc.stdout.readline())).get("id") != i:
                        pass
                    return reply["result"]

                with proc.stdin:
                    call(
                        1,
                        "initialize",
                        {"protocolVersion": 1, "clientCapabilities": {}},
                    )
                    sid = call(2, "session/new", {"cwd": str(root), "mcpServers": []})[
                        "sessionId"
                    ]
                    session.acp_session_id = sid
                    provider.check_mcp_startup(session)
                    session.mcp_startup.opencode.assert_called_with(
                        session.mcp_startup.generation, {label: {"status": "connected"}}
                    )
                    call(
                        3,
                        "session/prompt",
                        {
                            "sessionId": sid,
                            "prompt": [{"type": "text", "text": "fixture"}],
                        },
                    )
                    self.assertEqual(before_final, [True])
                    session.publish_update.assert_called_once_with(
                        {
                            "method": "session/update",
                            "params": {
                                "sessionId": sid,
                                "update": {
                                    "sessionUpdate": "usage_update",
                                    "used": 112,
                                },
                            },
                        }
                    )
                    body, _ = [b for b in bodies if b.get("tools")]
                    self.assertEqual(json.dumps(body).count("EXACT_STEER_"), 1)
                    self.assertIn("EXACT_STEER_" + label, json.dumps(body))
                    names = [t["function"]["name"] for t in body["tools"]]
                    self.assertIn("execute", names)
                    self.assertFalse(
                        set(names)
                        & {
                            "shell",
                            "question",
                            "skill",
                            "subagent",
                            "webfetch",
                            "websearch",
                        },
                        names,
                    )
                    self.assertTrue(any(label in n for n in names), names)
