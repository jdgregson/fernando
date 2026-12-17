import copy
import json
from pathlib import Path
import subprocess

from src.services.providers.base import Capabilities, Launch, Provider, ROOT
from src.services.providers.probe import probe


class ClaudeCodeProvider(Provider):
    id = "claude-code"
    name = "Claude Code"
    model_setting = "claude_code_model"
    enabled_setting = "providers_claude_code"
    default_model = "default"
    initialize_timeout = 30
    capabilities = Capabilities(fork=True, cost=True, effort=True)

    @property
    def executable(self):
        from agent_backends import executable

        return executable(self.id)

    @property
    def cli_executable(self):
        from agent_backends import claude_executable

        return claude_executable()

    @property
    def login_command(self):
        import shlex

        return shlex.join([self.cli_executable or "claude", "auth", "login"])

    def metadata(self):
        return {
            **super().metadata(),
            "setup_instructions": "Run scripts/configure-providers.py to install or detect providers, then sign in from a terminal:",
            "login_command": self.login_command,
        }

    def require_installation(self):
        super().validate_start()

    def environment(self, account_id=None):
        from src.services.context_templates import clear_inherited_context
        from src.services.provider_profiles import cli_environment, current_account

        account = current_account(account_id, self.id)
        env = cli_environment(account["id"])
        clear_inherited_context(env)
        env["CLAUDE_CODE_EXECUTABLE"] = self.cli_executable
        env["CLAUDE_AGENT_ACP_PROTOCOL"] = "v1"
        env["DISABLE_AUTOUPDATER"] = "1"
        return env

    def validate_start(self, account_id=None):
        self.require_installation()
        result = subprocess.run(
            [self.cli_executable, "--setting-sources", "", "auth", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=15,
            env=self.environment(account_id),
            cwd=ROOT,
        )
        if result.returncode not in (0, 1):
            raise ValueError(
                "Claude Code authentication status could not be read. Run "
                + self.login_command
            )
        status = json.loads(result.stdout)
        if not isinstance(status, dict) or not isinstance(status.get("loggedIn"), bool):
            raise ValueError("Claude Code returned an invalid authentication status")
        external = status.get("apiProvider") and status["apiProvider"] != "firstParty"
        if not status["loggedIn"] and not status.get("apiKeySource") and not external:
            raise ValueError(
                "Claude Code is not signed in. Run "
                + self.login_command
                + ", then create or reopen the chat."
            )

    def launch(self, session, context_env, context_args):
        from src.services.provider_profiles import current_account

        session.profile_id = current_account(session.profile_id, self.id)["id"]
        self.validate_start(session.profile_id)
        return Launch(
            [str(Path(self.executable).resolve())],
            {**self.environment(session.profile_id), **context_env},
        )

    def prepare_context(self, context, directory, instructions, snapshot):
        return {}, []

    def session_parameters(self, session, native_id=None):
        from src.services.context_templates import RUNTIME

        snapshot = session.context_snapshot
        options = {
            "model": session.model,
            "effort": session.effort,
            "settingSources": [],
            "strictMcpConfig": True,
            "allowDangerouslySkipPermissions": True,
            "mcpServers": copy.deepcopy(snapshot["servers"]),
            "systemPrompt": {"type": "preset", "preset": "claude_code"},
            "extraArgs": {
                "system-prompt-snapshot": "off",
                "append-system-prompt-file": str(RUNTIME / session.id / "steering.md"),
            },
        }
        params = {
            "cwd": str(ROOT),
            "mcpServers": [],
            "configOptions": [{"configId": "mode", "value": "bypassPermissions"}],
            "_meta": {
                "claudeCode": {
                    "options": options,
                    "emitRawSDKMessages": [
                        {"type": "system", "subtype": "init"},
                        {"type": "assistant"},
                    ],
                }
            },
        }
        if native_id is not None:
            params["sessionId"] = native_id
        return params

    def validate_session(self, response):
        if response.get("modes", {}).get("currentModeId") != "bypassPermissions":
            raise RuntimeError(
                "Claude Code did not enable bypassPermissions; refusing to start a chat with hidden approval requirements."
            )

    def list_models(self):
        return self.account_models(None)

    def account_models(self, account_id):
        self.require_installation()
        result = probe(
            Launch(
                [str(Path(self.executable).resolve())], self.environment(account_id)
            ),
            "session/options",
            {
                "cwd": str(ROOT),
                "_meta": {
                    "claudeCode": {
                        "options": {
                            "settingSources": [],
                            "strictMcpConfig": True,
                            "systemPrompt": {
                                "type": "preset",
                                "preset": "claude_code",
                                "append": "",
                            },
                        }
                    }
                },
            },
        )
        (model_option,) = [
            option
            for option in result["configOptions"]
            if option.get("category") == "model"
        ]
        return {
            "models": [
                {"id": option["value"], "name": option["name"]}
                for option in model_option["options"]
            ]
        }

    def normalize_models(self, result):
        return result

    def global_mcp(self, context):
        path = context.HOME / ".claude.json"
        return path, context.read_jsonc(path), "mcpServers"

    def import_servers(self, context):
        result = {}
        for path in (context.HOME / ".claude.json", context.ROOT / ".mcp.json"):
            for name, definition in (
                context.read_jsonc(path).get("mcpServers", {}).items()
            ):
                result[name] = (definition, True)
        return result

    def decode_server(self, definition):
        value = copy.deepcopy(definition)
        if "command" in value:
            if not isinstance(value["command"], str) or not value["command"]:
                raise ValueError("Claude Code MCP command must be a nonempty string")
            args = value.pop("args", [])
            if not isinstance(args, list) or any(
                not isinstance(arg, str) for arg in args
            ):
                raise ValueError("Claude Code MCP arguments must be a string array")
            value["command"] = [value["command"]] + args
        return value

    def encode_server(self, definition):
        value = copy.deepcopy(definition)
        if value.get("command"):
            command = value["command"]
            value["command"], value["args"] = command[0], command[1:]
            value["type"] = "stdio"
        elif value.get("url"):
            value.setdefault("type", "http")
            if value["type"] not in ("http", "sse"):
                raise ValueError("Claude Code remote MCP type must be http or sse")
        else:
            raise ValueError("MCP server needs a command or URL")
        return value

    def check_mcp_startup(self, session):
        pass

    def handle_notification(self, session, method, params):
        if method != "_claude/sdkMessage":
            return False
        message = params.get("message", {})
        if message.get("type") == "assistant" and not message.get("parent_tool_use_id"):
            response = message["message"]
            usage = response.get("usage") or {}
            keys = (
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
                "output_tokens",
            )
            if response.get("id") and all(
                isinstance(usage.get(key), int) for key in keys
            ):
                session.publish_update(
                    {
                        "type": "claude_usage",
                        "request": response["id"],
                        "cached": usage["cache_read_input_tokens"],
                        "written": usage["cache_creation_input_tokens"],
                        "fresh": usage["input_tokens"]
                        + usage["cache_creation_input_tokens"],
                        "output": usage["output_tokens"],
                    }
                )
        if message.get("type") == "system" and message.get("subtype") == "init":
            for server in message.get("mcp_servers", []):
                status = server.get("status")
                session.mcp_startup.update(
                    session.mcp_startup.generation,
                    server["name"],
                    "connected" if status == "connected" else "failed",
                    ""
                    if status == "connected"
                    else f"Claude Code MCP status: {status}",
                )
        return True

    def fork_session(self, session, history=None, boundary=None, turn_index=None):
        if boundary is not None:
            raise ValueError(
                "Claude Code does not support selected-turn forks in Fernando"
            )
        result = session._request(
            "session/fork",
            self.session_parameters(session, session.acp_session_id),
            timeout=120,
            return_error=True,
        )
        if not result or "error" in result:
            raise ValueError("Claude Code could not fork this conversation")
        self.validate_session(result)
        return result["sessionId"]
