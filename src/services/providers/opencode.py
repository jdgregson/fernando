import copy
import json
import logging
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from urllib.parse import quote

import psutil
import requests
from src.services import custom_inference as inference

from src.services.providers.base import (
    Capabilities,
    Launch,
    Provider,
    configured_environment,
)


OPENCODE_TOOLS = {
    "question": "Question",
    "shell": "Shell",
    "skill": "Skill",
    "subagent": "Subagent",
    "webfetch": "Web fetch",
    "websearch": "Web search",
}


def native_tool_denials(enabled):
    return [
        {"action": name, "resource": "*", "effect": "deny"}
        for name in OPENCODE_TOOLS
        if name not in enabled
    ]


class OpenCodeProvider(Provider):
    id = "opencode"
    name = "OpenCode"
    model_setting = "opencode_model"
    enabled_setting = "providers_opencode"
    default_model = "amazon-bedrock/us.anthropic.claude-opus-4-6-v1"
    initialize_timeout = 30
    icon_path = "M4 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z M5 6l3 2-3 2 M9 10h3"
    capabilities = Capabilities(fork=True, fork_at_turn=True, cost=True, quota=True)
    context_paths = ("XDG_CONFIG_HOME", "OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR")
    context_flags = (
        "OPENCODE_DISABLE_PROJECT_CONFIG",
        "OPENCODE_DISABLE_CLAUDE_CODE_PROMPT",
    )

    @property
    def executable(self):
        from agent_backends import executable

        return executable(self.id)

    def launch(self, session, context_env, context_args):
        env = configured_environment()
        env.update(context_env)
        from src.services.provider_profiles import (
            compaction_buffer,
            current_account,
            environment,
            selected_model,
        )

        account = current_account(session.profile_id, self.id, session.model)
        session.profile_id = account["id"]
        session.model = selected_model(account["id"], session.model)
        env.pop("OPENCODE_AUTH_CONTENT", None)
        env.update(environment(session.profile_id))
        config = {"enabled_providers": [account["provider"]]}
        if "compact_at" in account:
            config["compaction"] = {
                "buffer": compaction_buffer(
                    account, session.model, account["compact_at"]
                )
            }
        if account["provider"] == inference.ID:
            config["provider"] = {
                inference.ID: inference.provider(account, session.model)
            }
        if session.model:
            config["model"] = session.model
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        env["OPENCODE_LOG_LEVEL"] = "ERROR"
        return Launch([self.executable, "acp"], env)

    def prepare_context(self, context, directory, instructions, snapshot):
        config = context.opencode_base()
        denials = native_tool_denials(snapshot.get("native_tools", []))
        config.pop("permission", None)
        config["permissions"] = [
            {"action": "*", "resource": "*", "effect": "allow"},
            *config.get("permissions", []),
            *denials,
        ]
        for section in ("agent", "agents"):
            for agent in config.get(section, {}).values():
                agent.pop("permission", None)
                agent["permissions"] = [*agent.get("permissions", []), *denials]
        config["mcp"] = copy.deepcopy(snapshot["servers"])
        for server in config["mcp"].values():
            server["codemode"] = False
        config["instructions"] = [str(instructions)]
        config["$schema"] = "https://opencode.ai/config.json"
        path = directory / "config/opencode/opencode.json"
        context._write(path, config)
        return {
            "XDG_CONFIG_HOME": str(directory / "config"),
            "OPENCODE_CONFIG": str(path),
            "OPENCODE_CONFIG_DIR": str(path.parent),
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "OPENCODE_DISABLE_CLAUDE_CODE_PROMPT": "1",
        }, []

    def global_mcp(self, context):
        path = context.HOME / ".config/opencode/opencode.jsonc"
        return path, context.read_jsonc(path), "mcp"

    def import_servers(self, context):
        return {
            name: (definition, definition.get("enabled", True))
            for name, definition in context.opencode_base().get("mcp", {}).items()
        }

    def decode_server(self, definition):
        value = copy.deepcopy(definition)
        command = value.get("command")
        if "command" in value and (
            not isinstance(command, list)
            or not command
            or any(not isinstance(arg, str) or not arg for arg in command)
        ):
            raise ValueError("OpenCode MCP command must be a nonempty string array")
        if "type" in value and value["type"] not in ("local", "remote"):
            raise ValueError("OpenCode MCP type must be local or remote")
        value.pop("enabled", None)
        if "environment" in value:
            value["env"] = value.pop("environment")
        return value

    def encode_server(self, definition):
        value = copy.deepcopy(definition)
        value.setdefault("type", "remote" if value.get("url") else "local")
        command = value.get("command")
        if not value.get("url") and (
            not isinstance(command, list)
            or not command
            or any(not isinstance(arg, str) or not arg for arg in command)
        ):
            raise ValueError("OpenCode MCP command must be a nonempty string array")
        if "env" in value:
            value["environment"] = value.pop("env")
        value["enabled"] = True
        return value

    def list_models(self):
        result = subprocess.run(
            [self.executable, "models"],
            capture_output=True,
            text=True,
            timeout=30,
            env=configured_environment(),
            check=True,
        )
        return {
            "models": [
                line.strip() for line in result.stdout.splitlines() if line.strip()
            ]
        }

    def matches_native_id(self, native_id):
        return native_id.startswith("ses_")

    @contextmanager
    def _server_get(self, process, path, *, stream=False, **params):
        if process is None or process.poll() is not None:
            raise RuntimeError("OpenCode session is not loaded")
        parent = psutil.Process(process.pid)
        servers = [
            child
            for child in parent.children()
            if child.exe() == parent.exe() and "serve" in child.cmdline()
        ]
        if len(servers) != 1:
            raise RuntimeError("Expected one private OpenCode server")
        server = servers[0]
        listeners = [
            c.laddr.port
            for c in server.net_connections(kind="tcp")
            if c.status == psutil.CONN_LISTEN and c.laddr.ip == "127.0.0.1"
        ]
        if len(listeners) != 1:
            raise RuntimeError("Expected one OpenCode loopback HTTP listener")
        with requests.Session() as client:
            client.trust_env = False
            with client.get(
                f"http://127.0.0.1:{listeners[0]}/api/{path}",
                auth=("opencode", server.environ()["OPENCODE_PASSWORD"]),
                params=params,
                timeout=(5, 60),
                allow_redirects=False,
                stream=stream,
            ) as response:
                if not 200 <= response.status_code < 300:
                    raise RuntimeError(
                        f"OpenCode HTTP request failed ({response.status_code})"
                    )
                yield response

    def mcp_status(self, session):
        with self._server_get(
            session.proc, "mcp", directory=os.path.expanduser("~/fernando")
        ) as response:
            return {item["name"]: item["status"] for item in response.json()["data"]}

    def _watch_usage(self, session, process, sid):
        with self._server_get(
            process, "event", stream=True, types="session.step.ended"
        ) as response:
            for line in response.iter_lines():
                if session.proc is not process:
                    return
                if not line.startswith(b"data:"):
                    continue
                event = json.loads(line[5:])
                if event["type"] != "session.step.ended":
                    continue
                step = event["data"]
                if step["sessionID"] != sid or step["finish"] != "tool-calls":
                    continue
                tokens = step["tokens"]
                used = (
                    tokens["input"]
                    + tokens["output"]
                    + tokens["reasoning"]
                    + tokens["cache"]["read"]
                    + tokens["cache"]["write"]
                )
                with session._lock:
                    if session.proc is not process or session.acp_session_id != sid:
                        return
                    if used <= 0 or not session._is_prompting:
                        continue
                    update = {"sessionUpdate": "usage_update", "used": used}
                    session.publish_update(
                        {
                            "method": "session/update",
                            "params": {"sessionId": sid, "update": update},
                        }
                    )

    def _stream_usage(self, session, process, sid):
        while session.proc is process and process.poll() is None:
            try:
                self._watch_usage(session, process, sid)
            except (
                requests.RequestException,
                psutil.Error,
                RuntimeError,
                ValueError,
            ) as error:
                if session.proc is process and process.poll() is None:
                    logging.getLogger(__name__).warning(
                        "[%s] OpenCode usage stream interrupted: %s", session.id, error
                    )
            if session.proc is process and process.poll() is None:
                time.sleep(1)

    def check_mcp_startup(self, session):
        with session.mcp_startup.lock:
            generation = session.mcp_startup.generation
            configured = tuple(session.mcp_startup.servers)
        if session.proc is not None:
            threading.Thread(
                target=self._stream_usage,
                args=(session, session.proc, session.acp_session_id),
                daemon=True,
            ).start()
        try:
            deadline = time.monotonic() + 20
            statuses = self.mcp_status(session)
            while any(
                name not in statuses or statuses[name]["status"] == "pending"
                for name in configured
            ):
                if (
                    time.monotonic() >= deadline
                    or generation != session.mcp_startup.generation
                ):
                    break
                time.sleep(0.25)
                statuses = self.mcp_status(session)
        except (
            requests.RequestException,
            RuntimeError,
            ValueError,
            psutil.Error,
            KeyError,
        ) as error:
            session.mcp_startup.unconfirmed(
                generation, f"Unable to verify MCP startup: {error}"
            )
        else:
            session.mcp_startup.opencode(generation, statuses)

    def messages(self, session):
        from src.services.provider_profiles import server

        service = server(session.profile_id)
        path = (
            "/api/session/"
            + quote(session.acp_session_id, safe="")
            + "/message?limit=200&"
        )
        query = "order=asc"
        messages = []
        while True:
            page = service.request("GET", path + query)
            messages.extend(page["data"])
            cursor = page["cursor"].get("next")
            if not cursor:
                return messages
            query = "cursor=" + quote(cursor, safe="")

    def fork_session(self, session, history=None, boundary=None, turn_index=None):
        from src.services.provider_profiles import server

        path = "/api/session/" + quote(session.acp_session_id, safe="")
        body = {}
        if boundary is not None:
            users = [m for m in self.messages(session) if m["type"] == "user"]
            prompts = [
                e
                for e in history[: boundary + 1]
                if e.get("type") in ("user_prompt", "continuation", "agent_message")
            ]
            if not prompts or len(users) < len(prompts):
                raise ValueError(
                    "Selected turn has not reached OpenCode yet; retry once it has been accepted"
                )
            for event, message in zip(prompts, users):
                text = event["text"]
                if event["type"] == "agent_message":
                    text = f"[AGENT MESSAGE from {event['from']}] {text}"
                if text != message["text"]:
                    raise ValueError(
                        "Fernando and OpenCode prompt histories do not match; refusing an ambiguous fork"
                    )
            body["before"] = users[len(prompts) - 1]["id"]
        service = server(session.profile_id)
        fork_id = service.request("POST", path + "/fork", body)["data"]["id"]
        branch = quote(fork_id, safe="")
        service.request(
            "DELETE", f"/api/session/{branch}/inbox/msg_fork_notice_{branch}"
        )
        return fork_id
