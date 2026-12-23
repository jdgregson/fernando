import asyncio
import json
import os
from pathlib import Path
import struct
from socketserver import StreamRequestHandler, UnixStreamServer
import subprocess
import tempfile
import threading
import unittest
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch
from zlib import crc32

from botocore.exceptions import ProfileNotFound
from src.services import bedrock_accounts as aws, provider_profiles as profiles
from src.services.bedrock_cache import cache_fields, with_checkpoints
from src.services.chat_cache import request_metrics
from src.services.context_templates import bridge_servers
from src.services.providers import get_provider


def event(name, data):
    headers = b""
    for key, value in (
        (b":message-type", b"event"),
        (b":event-type", name.encode()),
        (b":content-type", b"application/json"),
    ):
        headers += bytes([len(key)]) + key + struct.pack(">BH", 7, len(value)) + value
    payload = json.dumps(data).encode()
    prelude = struct.pack(">II", 16 + len(headers) + len(payload), len(headers))
    body = prelude + struct.pack(">I", crc32(prelude)) + headers + payload
    return body + struct.pack(">I", crc32(body))


class BedrockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        config = self.root / "config"
        config.write_text(
            "[profile work]\nregion=us-west-2\n[profile empty]\nregion=us-east-1\n"
        )
        credentials = self.root / "credentials"
        credentials.write_text(
            "[work]\naws_access_key_id=fixture\naws_secret_access_key=secret\naws_session_token=temporary\n"
        )
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=temp.name,
                AWS_CONFIG_FILE=str(config),
                AWS_SHARED_CREDENTIALS_FILE=str(credentials),
                AWS_ACCESS_KEY_ID="ambient",
                AWS_SECRET_ACCESS_KEY="ambient",
            )
        )
        self.enterContext(patch.object(profiles, "ROOT", self.root / "profiles"))
        self.enterContext(
            patch(
                "src.services.settings.get_all",
                return_value={"default_backend": "bedrock"},
            )
        )

    def test_invalid_call_cannot_poison_following_turn(self):
        from src.services import bedrock_agent as br

        params = {"model": "minimax.minimax-m2", "cacheFields": []}
        specs = [{"toolSpec": {"name": "call_tool"}}]
        tools = AsyncMock()
        agent = br.Agent(params, tools, specs, "instructions")
        prompt = {"sessionId": agent.sid, "prompt": [{"text": "hello"}]}
        valid = {"name": "call_tool", "toolUseId": "valid:1", "input": {}}
        invalid = {"name": "system.run_command", "toolUseId": "bad", "input": {}}
        with patch.object(br, "client"), patch.object(br, "completion") as complete:
            complete.side_effect = [
                ([{"toolUse": valid}, {"toolUse": invalid}], "tool_use"),
                ([{"text": "ok"}], "end_turn"),
                ([{"text": "ok"}], "end_turn"),
            ]
            with self.assertRaises(br.InvalidToolCall):
                asyncio.run(agent.prompt(prompt))
            tools.call_tool.assert_not_awaited()
            self.assertEqual(agent.path.read_bytes(), b"")
            self.assertEqual(agent.messages, [])
            self.assertEqual(asyncio.run(agent.prompt(prompt)), "end_turn")
            restored = br.Agent(
                {**params, "sessionId": agent.sid}, tools, specs, "instructions"
            )
            self.assertEqual(asyncio.run(restored.prompt(prompt)), "end_turn")
            self.assertNotIn("system.run_command", agent.path.read_text())

    def test_profile_only(self):
        with self.assertRaises(ProfileNotFound):
            aws.settings({"aws_profile": "missing", "region": "us-west-2"})
        with self.assertRaises(ValueError):
            aws.settings({"aws_profile": "work", "aws_secret_access_key": "reject"})
        self.assertIsNone(
            aws.session(aws.settings({"aws_profile": "empty"})).get_credentials()
        )
        self.assertIsNone(profiles.get())
        account = profiles.create(
            "Work",
            "bedrock",
            "bedrock",
            setup={"aws_profile": "work", "model_ids": ["us.example"]},
        )
        self.assertEqual(aws.session(account).region_name, "us-west-2")
        profiles.set_default_model(account["id"], "us.example")
        profiles.set_default(account["id"])
        self.assertEqual(profiles.launch_selection()["model"], "us.example")
        profiles.update_bedrock(
            account["id"], {"aws_profile": "work", "region": "eu-west-1"}
        )
        self.assertEqual(aws.session(profiles.get()).region_name, "eu-west-1")
        self.assertNotIn("secret", (profiles.ROOT / "profiles.json").read_text())

    def test_discovery(self):
        with patch.object(aws, "client") as client:
            api = client.return_value.__enter__.return_value
            api.list_foundation_models.return_value = {
                "modelSummaries": [
                    {
                        "modelId": "one",
                        "modelName": "One",
                        "inputModalities": ["TEXT"],
                        "responseStreamingSupported": True,
                    }
                ]
            }
            api.list_inference_profiles.side_effect = [
                {"inferenceProfileSummaries": [], "nextToken": "next"},
                {
                    "inferenceProfileSummaries": [
                        {
                            "inferenceProfileId": "us.one",
                            "inferenceProfileName": "US One",
                            "status": "ACTIVE",
                        }
                    ]
                },
            ]
            self.assertEqual(
                [m["id"] for m in aws.models({"model_ids": []})["models"]],
                ["one", "us.one"],
            )
            api.list_inference_profiles.assert_called_with(nextToken="next")

    def test_cache_choices_and_checkpoint_placement(self):
        claude = "global.anthropic.claude-opus-4-6-v1"
        nova = "us.amazon.nova-lite-v1:0"
        ergo = "amazon.ergo-1.0"
        other = "minimax.minimax-m2.5"
        models = aws.models({"model_ids": [other, claude, nova, ergo]})["models"]
        self.assertEqual([item["id"] for item in models], [claude, nova, ergo, other])
        self.assertEqual(
            [item["explicit_caching"] for item in models], [True, True, True, False]
        )
        self.assertFalse(cache_fields("anthropic.claude-opus-4-6-v1-unknown"))
        self.assertFalse(cache_fields("openai.gpt-6-astra"))
        self.assertEqual(
            cache_fields(
                "arn:aws:bedrock:us-west-2:123456789012:inference-profile/" + claude
            ),
            cache_fields(claude),
        )
        request = {
            "system": [{"text": "system"}],
            "toolConfig": {"tools": [{"toolSpec": {}}]},
            "messages": [
                {"role": role, "content": [{"text": "x"}]}
                for role in ["user", "assistant", "user", "assistant", "user"]
            ],
        }
        self.assertIs(with_checkpoints(request, cache_fields(other)), request)
        for model, tools, messages in [
            (claude, True, True),
            (nova, False, True),
            (ergo, True, False),
        ]:
            result = with_checkpoints(request, cache_fields(model))
            self.assertEqual(result["system"][-1], {"cachePoint": {"type": "default"}})
            self.assertEqual("cachePoint" in result["toolConfig"]["tools"][-1], tools)
            self.assertEqual(
                [
                    i
                    for i, m in enumerate(result["messages"])
                    if "cachePoint" in m["content"][-1]
                ],
                [2, 4] if messages else [],
            )
        self.assertNotIn("cachePoint", json.dumps(request))

    def test_discovered_application_profile(self):
        account = {"model_ids": []}
        profile = {
            "inferenceProfileId": "abcdefghijkl",
            "inferenceProfileName": "Work",
            "status": "ACTIVE",
            "models": [
                {
                    "modelArn": "arn:aws:bedrock:us-west-2::foundation-model/anthropic.claude-opus-4-8"
                }
            ],
        }
        with patch.object(aws, "client") as client:
            api = client.return_value.__enter__.return_value
            api.list_foundation_models.return_value = {"modelSummaries": []}
            api.list_inference_profiles.return_value = {
                "inferenceProfileSummaries": [profile]
            }
            self.assertTrue(aws.models(account)["models"][0]["explicit_caching"])
            self.assertEqual(
                aws.session_fields(account, "abcdefghijkl"),
                cache_fields("anthropic.claude-opus-4-8"),
            )

    def test_stream_and_reload(self):
        requests = []
        operations = []

        class Tools(StreamRequestHandler):
            def handle(self):
                operations.append(json.loads(self.rfile.readline()))
                self.wfile.write(b'{"result":{"status":"fixture"}}\n')

        socket = str(self.root / "tools.sock")
        tools = self.enterContext(UnixStreamServer(socket, Tools))
        threading.Thread(target=tools.serve_forever, daemon=True).start()
        self.addCleanup(tools.shutdown)

        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(
                    (
                        self.headers,
                        json.loads(
                            self.rfile.read(int(self.headers["Content-Length"]))
                        ),
                    )
                )
                body = (
                    event("messageStart", {"role": "assistant"})
                    + event(
                        "contentBlockDelta",
                        {"contentBlockIndex": 0, "delta": {"text": "hello"}},
                    )
                    + event("contentBlockStop", {"contentBlockIndex": 0})
                    + event("messageStop", {"stopReason": "end_turn"})
                )
                if len(requests) == 1:
                    body = (
                        event("messageStart", {"role": "assistant"})
                        + event(
                            "contentBlockStart",
                            {
                                "contentBlockIndex": 0,
                                "start": {
                                    "toolUse": {
                                        "name": "service_status",
                                        "toolUseId": "example",
                                    }
                                },
                            },
                        )
                        + event(
                            "contentBlockDelta",
                            {
                                "contentBlockIndex": 0,
                                "delta": {"toolUse": {"input": "{}"}},
                            },
                        )
                        + event("contentBlockStop", {"contentBlockIndex": 0})
                        + event("messageStop", {"stopReason": "tool_use"})
                    )
                body += event(
                    "metadata",
                    {
                        "usage": {
                            "inputTokens": 40,
                            "cacheReadInputTokens": 8000,
                            "cacheWriteInputTokens": 200,
                            "outputTokens": 5,
                            "totalTokens": 8245,
                        },
                        "metrics": {"latencyMs": 10},
                    },
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.amazon.eventstream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Endpoint))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        env = dict(
            os.environ,
            AWS_ENDPOINT_URL_BEDROCK_RUNTIME=f"http://127.0.0.1:{server.server_port}",
            NO_PROXY="127.0.0.1",
            AWS_BEARER_TOKEN_BEDROCK="unrelated",
        )
        provider = get_provider("bedrock")
        steering = self.root / "steering.md"
        steering.write_text("fixture instructions")
        launch = provider.launch(None, {}, [str(steering)])
        model = "us.anthropic.claude-opus-4-6-v1"
        account = profiles.create(
            "Work",
            "bedrock",
            "bedrock",
            setup={"aws_profile": "work", "model_ids": [model]},
        )
        servers = bridge_servers("bedrock")
        servers["fernando-tools"]["env"] = {"FERNANDO_TOOLS_SOCKET": socket}
        params = provider.session_parameters(
            SimpleNamespace(
                profile_id=account["id"],
                model=model,
                context_snapshot={"servers": servers},
            )
        )
        usage_events = [{"type": "user_prompt", "ts": 1}]
        for method in ("session/new", "session/load"):
            with subprocess.Popen(
                launch.command,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            ) as proc:

                def rpc(method, params):
                    proc.stdin.write(
                        json.dumps({"id": 1, "method": method, "params": params}) + "\n"
                    )
                    proc.stdin.flush()
                    return json.loads(proc.stdout.readline())

                rpc("initialize", {})
                setup = rpc(method, params)
                params["sessionId"] = setup["result"]["sessionId"]
                chunk = rpc(
                    "session/prompt",
                    {
                        "sessionId": params["sessionId"],
                        "prompt": [{"type": "text", "text": "hi"}],
                    },
                )
                if method == "session/new":
                    usage_events.append(chunk)
                    chunk = json.loads(proc.stdout.readline())
                    self.assertEqual(
                        chunk["params"]["update"]["sessionUpdate"], "tool_call"
                    )
                    result = json.loads(proc.stdout.readline())["params"]["update"]
                    self.assertEqual(result["status"], "completed")
                    chunk = json.loads(proc.stdout.readline())
                self.assertEqual(
                    chunk.get("params", {})
                    .get("update", {})
                    .get("content", {})
                    .get("text"),
                    "hello",
                    chunk,
                )
                usage_events.append(json.loads(proc.stdout.readline()))
                self.assertEqual(
                    json.loads(proc.stdout.readline())["result"]["stopReason"],
                    "end_turn",
                )
                proc.stdin.close()
                self.assertEqual(proc.wait(timeout=15), 0)
        headers, body = requests[-1]
        self.assertIn("Credential=fixture/", headers["Authorization"])
        self.assertEqual(headers["X-Amz-Security-Token"], "temporary")
        self.assertEqual(operations, [{"operation": "service_status", "arguments": {}}])
        self.assertEqual(len(body["messages"]), 5)
        self.assertIn(
            "fixture",
            body["messages"][2]["content"][0]["toolResult"]["content"][0]["text"],
        )
        for i, usage in enumerate(usage_events[1:], 2):
            usage.update(event_id=str(i), ts=i, backend="bedrock")
            self.assertEqual(usage["params"]["update"]["used"], 8245)
        totals = request_metrics(usage_events)
        self.assertEqual(totals["totalCached"], 24000)
        self.assertEqual(totals["totalFresh"], 720)
        self.assertEqual(totals["turns"]["1000"]["actual"], 8000)
        self.assertEqual(
            body["system"],
            [{"text": "fixture instructions"}, {"cachePoint": {"type": "default"}}],
        )
        for i, (_, request) in enumerate(requests):
            self.assertEqual(
                json.dumps(request).count('"cachePoint"'), 3 if i == 0 else 4
            )
            self.assertIn("cachePoint", request["messages"][-1]["content"][-1])
            self.assertIn("cachePoint", request["toolConfig"]["tools"][-1])
        self.assertNotIn(
            "cachePoint",
            (
                self.root
                / ".local/share/fernando/bedrock"
                / (params["sessionId"] + ".jsonl")
            ).read_text(),
        )
        self.assertIn(
            "call_tool",
            [
                t["toolSpec"]["name"]
                for t in body["toolConfig"]["tools"]
                if "toolSpec" in t
            ],
        )
