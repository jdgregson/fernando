import subprocess
import time

from mcp.types import Tool
from _mcp_common import find_my_session_id
from src.services import repositories


TOOLS = [
    Tool(
        name="repositories_list",
        description="List registered repository public keys, pending setup/unlock requests, and shared expiring grants. Never returns private keys or passphrases.",
        inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    Tool(
        name="repositories_create",
        description="Register a GitHub SSH repository and request key setup in Settings > Repositories. Waits up to five minutes for the owner to enter a passphrase in the UI, then returns the public deploy key or pending status. Use repositories_list to inspect later completion.",
        inputSchema={
            "type": "object",
            "properties": {"remote": {"type": "string"}, "name": {"type": "string"}},
            "required": ["remote"],
            "additionalProperties": False,
        },
    ),
    Tool(
        name="repositories_request_unlock",
        description="Ask the owner to unlock a repository key through the UI and wait up to five minutes for approval. Returns active access immediately if already unlocked. Grants are shared across Fernando chats and expire automatically. This tool cannot grant access itself.",
        inputSchema={
            "type": "object",
            "properties": {
                "repository_id": {"type": "string"},
                "duration_seconds": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 86400,
                    "default": 3600,
                },
                "reason": {"type": "string"},
            },
            "required": ["repository_id", "reason"],
            "additionalProperties": False,
        },
    ),
    Tool(
        name="repositories_access",
        description="Get clone and local Git configuration commands for an unlocked repository. Configure core.sshCommand to select its ordinary OpenSSH agent and public identity. OpenSSH expires the loaded key. No private key is returned.",
        inputSchema={
            "type": "object",
            "properties": {"repository_id": {"type": "string"}},
            "required": ["repository_id"],
            "additionalProperties": False,
        },
    ),
]


def call(name, arguments):
    if name == "repositories_list":
        return repositories.call("list")
    if name == "repositories_access":
        return repositories.git_access(arguments["repository_id"])
    action = {
        "repositories_create": "create",
        "repositories_request_unlock": "request_unlock",
    }[name]
    if action == "request_unlock":
        state = repositories.call("list")
        existing = next(
            (
                item
                for item in state["repositories"]
                if item["id"] == arguments["repository_id"]
            ),
            None,
        )
        if existing and existing["unlocked"]:
            return {
                "status": "unlocked",
                "repository": existing,
                "access": repositories.git_access(existing["id"]),
            }
    data = dict(arguments)
    data["chat_id"] = find_my_session_id() or ""
    result = repositories.call(action, data)
    repository_id = result["id"] if action == "create" else result["repository_id"]
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        state = repositories.call("list")
        repository = next(
            (item for item in state["repositories"] if item["id"] == repository_id),
            None,
        )
        if repository is None:
            return {"status": "deleted", "repository_id": repository_id}
        if action == "create" and repository["public_key"]:
            return repository
        if action == "request_unlock":
            if repository["unlocked"]:
                return {
                    "status": "unlocked",
                    "repository": repository,
                    "access": repositories.git_access(repository_id),
                }
            if not any(
                item["id"] == result["request_id"] for item in state["requests"]
            ):
                return {"status": "not_granted", "repository_id": repository_id}
        time.sleep(0.5)
    return {
        **result,
        "status": "pending",
        "message": "The owner can complete this request in Settings > Repositories.",
    }


def checkout_repository(directory):
    result = subprocess.run(
        ["git", "config", "--local", "--get", "core.sshCommand"],
        cwd=directory,
        capture_output=True,
        text=True,
        timeout=5,
    )
    if result.returncode not in {0, 1, 128}:
        raise RuntimeError("Cannot inspect repository SSH configuration")
    if result.returncode:
        return None
    command = result.stdout.strip()
    if "IdentityAgent=" not in command:
        return None
    return repositories.call("identify", {"ssh_command": command})


def checkout_grant(directory):
    repository_id = checkout_repository(directory)
    if repository_id:
        repositories.call("access", {"repository_id": repository_id})
    return repository_id
