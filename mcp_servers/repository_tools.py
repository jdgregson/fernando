import subprocess
import time

from mcp.types import Tool
from mcp_servers._mcp_common import find_my_session_id, read_api_key
from src.services import repositories


TOOLS = [
    Tool(
        name="list_access",
        description="List providers and repositories with lock status and IDs for request_unlock. Unlocked sshKey entries include SSH_AUTH_SOCK and ssh_config. Use ssh -F <ssh_config> <account> through run_command, or scp -F / rsync -e with the same config. Lock and expiry stop signing, not established connections. Includes repository public keys and pending repository requests. No secrets.",
        inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    Tool(
        name="repositories_create",
        description="Register a GitHub SSH repository and request key setup in Settings > Repositories. Waits up to five minutes for the owner to enter a passphrase in the UI, then returns the public deploy key or pending status. Use list_access to inspect later completion.",
        inputSchema={
            "type": "object",
            "properties": {"remote": {"type": "string"}, "name": {"type": "string"}},
            "required": ["remote"],
            "additionalProperties": False,
        },
    ),
    Tool(
        name="request_unlock",
        description="Ask the owner via Fernando UI to unlock a provider or SSH repository from list_access. Waits up to five minutes. Already unlocked targets return immediately. Shared across chats. Providers unlock for one hour. Never ask for a passphrase in chat.",
        inputSchema={
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["microsoft365", "apiKey", "sshKey", "repository"],
                },
                "id": {"type": "string", "minLength": 1},
                "duration_seconds": {
                    "description": "Repository only. Omit for providers.",
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 86400,
                },
                "reason": {"type": "string", "minLength": 1, "maxLength": 1000},
            },
            "required": ["kind", "id", "reason"],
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


def provider_request(data):
    import requests
    from src.services.service_boundary import runtime_url

    with requests.Session() as client:
        client.trust_env = False
        response = client.post(
            runtime_url() + "/api/runtime/provider-access",
            json=data,
            headers={"X-API-Key": read_api_key()},
            timeout=10,
            allow_redirects=False,
        )
        response.raise_for_status()
        return response.json()


def request_provider(arguments):
    if "duration_seconds" in arguments:
        raise ValueError("Provider unlocks last one hour. Omit duration_seconds.")
    target = dict(kind=arguments["kind"], target_id=arguments["id"])
    result = provider_request(
        dict(target, chat_id=find_my_session_id() or "", reason=arguments["reason"])
    )
    deadline = time.monotonic() + 300
    while result["status"] == "pending" and time.monotonic() < deadline:
        time.sleep(1)
        result = provider_request(dict(target, request_id=result["request_id"]))
    return result


def call(name, arguments):
    if name == "list_access":
        state = repositories.call("list")
        for repo in state["repositories"]:
            repo.update(kind="repository", locked=not repo["unlocked"])
        return {**state, **provider_request({})}
    if name == "repositories_access":
        return repositories.git_access(arguments["repository_id"])
    action = {
        "repositories_create": "create",
        "request_unlock": "request_unlock",
    }[name]
    if action == "request_unlock":
        if arguments["kind"] != "repository":
            return request_provider(arguments)
        arguments = dict(
            repository_id=arguments["id"],
            reason=arguments["reason"],
            duration_seconds=arguments.get("duration_seconds", 3600),
        )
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
