import os
import re
from pathlib import Path

from src.services.providers.base import Launch, Provider


def history_path(native_id):
    if not re.fullmatch(r"br_[0-9a-f]{32}", native_id):
        raise ValueError("Invalid Bedrock session ID")
    return Path.home() / ".local/share/fernando/bedrock" / (native_id + ".jsonl")


class BedrockProvider(Provider):
    id = "bedrock"
    name = "AWS · Amazon Bedrock"
    enabled_setting = "providers_bedrock"
    model_setting = "bedrock_model"
    default_model = None
    initialize_timeout = 45
    icon_path = "M2 12h11a2.5 2.5 0 0 0 0-5 5 5 0 0 0-10-1 3 3 0 0 0-1 6Z"

    @property
    def executable(self):
        from agent_backends import executable

        return executable(self.id)

    def launch(self, session, context_env, context_args):
        return Launch(
            [self.executable, "-I", "-m", "src.services.bedrock_agent", *context_args],
            os.environ.copy(),
        )

    def prepare_context(self, context, directory, instructions, snapshot):
        return {}, [str(instructions)]

    def session_parameters(self, session, native_id=None):
        from src.services.bedrock_accounts import session_fields
        from src.services.provider_profiles import require

        account = require(session.profile_id, self.id)
        return {
            **super().session_parameters(session, native_id),
            "model": session.model,
            "cacheFields": session_fields(account, session.model),
            "aws_profile": account["aws_profile"],
            "region": account["region"],
            "mcpServers": [
                {"name": name, **config}
                for name, config in session.context_snapshot["servers"].items()
            ],
        }

    def account_models(self, profile_id):
        from src.services import bedrock_accounts, provider_profiles

        return bedrock_accounts.models(provider_profiles.require(profile_id, self.id))

    def list_models(self):
        from src.services.provider_profiles import get

        account = get()
        if not account or account["backend"] != self.id:
            return {"models": []}
        return self.account_models(account["id"])

    def normalize_models(self, result):
        return result

    def global_mcp(self, context):
        return None

    def import_servers(self, context):
        return {}

    def decode_server(self, definition):
        command = definition.get("command")
        if command is not None and (
            not isinstance(command, list)
            or not command
            or not all(isinstance(arg, str) for arg in command)
        ):
            raise ValueError("Bedrock MCP commands require a string array")
        return dict(definition)

    def encode_server(self, definition):
        return self.decode_server(definition)

    def check_mcp_startup(self, session):
        startup = session.mcp_startup
        startup.update(startup.generation, "fernando-tools", "connected")

    def matches_native_id(self, native_id):
        return bool(re.fullmatch(r"br_[0-9a-f]{32}", native_id or ""))

    def can_resume(self, native_id):
        return self.matches_native_id(native_id) and history_path(native_id).is_file()
