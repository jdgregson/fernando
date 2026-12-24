import atexit
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from contextlib import closing
import subprocess
import threading
import time
from urllib.parse import parse_qs, quote, urlsplit

import psutil
import requests
from src.services import custom_inference as inference

from src.services.providers.base import configured_environment


ROOT = Path.home() / ".local/share/fernando/provider-profiles"
_lock = threading.RLock()
_servers = {}
PURPOSES = ("chat", "project", "subagent", "job", "background")


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + "." + secrets.token_hex(8))
    with open(
        temporary, "x", opener=lambda name, flags: os.open(name, flags, 0o600)
    ) as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def registry():
    with _lock:
        path = ROOT / "profiles.json"
        if not path.exists():
            env = configured_environment()
            data = Path(env.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
            value = {
                "default": "existing",
                "database": env.get("OPENCODE_DB", str(data / "opencode/opencode.db")),
                "profiles": [
                    {
                        "id": "existing",
                        "name": "Existing OpenCode",
                        "data_home": str(data),
                    }
                ],
            }
            _write(path, value)
        value = json.loads(path.read_text())
        if value.get("version", 1) < 2:
            accounts = []
            for profile in value["profiles"]:
                auth_path = Path(profile["data_home"]) / "opencode/auth.json"
                auth = json.loads(auth_path.read_text()) if auth_path.exists() else {}
                providers = list(auth) or ["openai"]
                if "openai" in providers:
                    providers.remove("openai")
                    providers.insert(0, "openai")
                for index, provider in enumerate(providers):
                    accounts.append(
                        {
                            **profile,
                            "id": profile["id"] if index == 0 else secrets.token_hex(8),
                            "backend": "opencode",
                            "provider": provider,
                            "legacy_profile": profile["id"],
                        }
                    )
            env = configured_environment()
            for backend, location in [
                ("kiro", env.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))),
                (
                    "claude-code",
                    env.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude")),
                ),
            ]:
                accounts.append(
                    {
                        "id": "existing-" + backend,
                        "name": "Existing "
                        + ("Kiro" if backend == "kiro" else "Claude Code"),
                        "backend": backend,
                        "provider": backend,
                        "data_home": location,
                    }
                )
            value.update(
                version=2,
                profiles=accounts,
                defaults={
                    "opencode": value["default"],
                    "kiro": "existing-kiro",
                    "claude-code": "existing-claude-code",
                },
            )
            _write(path, value)
        if value["version"] < 3:
            from src.services.settings import get_all
            from src.services.providers import get_provider
            from agent_backends import default_backend

            settings = get_all()
            backend = default_backend(settings)
            chosen = value["defaults"].get(backend)
            value["launch_defaults"] = {purpose: chosen for purpose in PURPOSES}
            value["launch_defaults"]["background"] = None
            value["migration_accounts"] = value.pop("defaults")
            value["migration_models"] = {
                name: settings.get(get_provider(name).model_setting)
                or get_provider(name).default_model
                for name in value["migration_accounts"]
            }
            value.pop("default", None)
            for profile in value["profiles"]:
                provider = get_provider(profile["backend"])
                model = settings.get(provider.model_setting) or provider.default_model
                profile["default_model"] = (
                    model
                    if profile["backend"] != "opencode"
                    or model.startswith(profile["provider"] + "/")
                    else None
                )
            value["version"] = 3
            _write(path, value)
        if "project" not in value["launch_defaults"]:
            value["launch_defaults"]["project"] = value["launch_defaults"]["chat"]
            _write(path, value)
        value["launch_defaults"].setdefault("background", None)
        return value


def get(profile_id=None, backend=None, purpose="chat"):
    value = registry()
    if purpose not in PURPOSES:
        raise ValueError("Unknown account default purpose")
    profile_id = value["launch_defaults"][purpose] if profile_id is None else profile_id
    return next((p for p in value["profiles"] if p["id"] == profile_id), None)


def require(profile_id, backend=None):
    profile = get(profile_id)
    if profile is None:
        raise ValueError("Unknown saved account")
    if backend is not None and profile["backend"] != backend:
        raise ValueError("Select an account for this chat runtime")
    return profile


def create(name, backend="opencode", provider_id="openai", *, setup=None):
    from src.services.providers import get_provider

    get_provider(backend)
    if not isinstance(provider_id, str) or not re.fullmatch(
        r"[a-zA-Z0-9._-]+", provider_id
    ):
        raise ValueError("Select a supported provider")
    if backend != "opencode" and provider_id != backend:
        raise ValueError("Account provider must match its runtime")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
        raise ValueError("Account name must contain 1 to 80 characters")
    custom = inference.settings(setup or {}) if provider_id == inference.ID else None
    if backend == "bedrock":
        from src.services import bedrock_accounts

        aws = bedrock_accounts.settings(setup or {})
    with _lock:
        value = registry()
        profile_id = secrets.token_hex(8)
        data = ROOT / profile_id / "data"
        data.mkdir(parents=True, mode=0o700)
        if backend == "opencode":
            (data / "opencode").mkdir(mode=0o700)
        if backend == "claude-code":
            env = configured_environment()
            projects = (
                Path(env.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude")))
                / "projects"
            )
            projects.mkdir(parents=True, exist_ok=True)
            (data / "projects").symlink_to(projects, target_is_directory=True)
        profile = {
            "id": profile_id,
            "name": name.strip(),
            "data_home": str(data),
            "backend": backend,
            "provider": provider_id,
            "default_model": None,
        }
        if custom:
            _write(inference.path(profile), custom)
        if backend == "bedrock":
            profile.update(aws)
        value["profiles"].append(profile)
        _write(ROOT / "profiles.json", value)
        return profile


def set_native_tool(profile_id, name, enabled):
    from src.services.providers.opencode import OPENCODE_TOOLS

    if (
        not isinstance(name, str)
        or name not in OPENCODE_TOOLS
        or type(enabled) is not bool
    ):
        raise ValueError("Invalid OpenCode tool setting")
    with _lock:
        require(profile_id, "opencode")
        value = registry()
        profile = next(p for p in value["profiles"] if p["id"] == profile_id)
        tools = set(profile.get("native_tools", []))
        if (name in tools) == enabled:
            return
        if enabled:
            tools.add(name)
        else:
            tools.remove(name)
        profile["native_tools"] = sorted(tools)
        _write(ROOT / "profiles.json", value)
    reload_agents(profile_id)


def reload_agents(profile_id):
    from src.services.acp import acp_manager

    acp_manager.reload_provider(profile_id)


def update_bedrock(profile_id, data):
    from src.services import bedrock_accounts

    aws = bedrock_accounts.settings(data)
    with _lock:
        require(profile_id, "bedrock")
        value = registry()
        profile = next(p for p in value["profiles"] if p["id"] == profile_id)
        if all(profile.get(key) == value for key, value in aws.items()):
            return
        profile.update(aws)
        profile["default_model"] = None
        _write(ROOT / "profiles.json", value)
    reload_agents(profile_id)


def update_inference(profile_id, data):
    profile = require(profile_id)
    if profile["provider"] != inference.ID:
        raise ValueError("Select a custom inference account")
    previous = inference.load(profile)
    updated = inference.settings(data, previous)
    with _lock:
        require(profile_id)
        if previous != inference.load(profile):
            raise ValueError("Account changed. Reopen settings.")
        if previous == updated:
            return
        _write(inference.path(profile), updated)
    reload_agents(profile_id)


def current_account(profile_id=None, backend="opencode", model=None):
    if profile_id is None:
        profile_id = registry()["migration_accounts"][backend]
    profile = get(profile_id, backend)
    if profile is not None and profile["backend"] != backend:
        raise ValueError("The saved account belongs to a different runtime")
    if profile and profile.get("legacy_profile") and model and backend == "opencode":
        provider = model.split("/")[0]
        matches = [
            p
            for p in registry()["profiles"]
            if p.get("legacy_profile") == profile["legacy_profile"]
            and p["provider"] == provider
        ]
        if matches:
            return matches[0]
    if profile is None:
        raise ValueError("The saved account is unavailable; select another account")
    return profile


def stored_account(record):
    if not isinstance(record, dict):
        return None
    if "current_account" in record:
        return record["current_account"]
    previous = record.get("profile_id")
    return previous if previous != "existing" else None


def set_default(profile_id, purpose="chat"):
    if purpose not in PURPOSES:
        raise ValueError("Unknown account default purpose")
    with _lock:
        if purpose == "background" and profile_id == "off":
            profile_id = None
        elif purpose == "background":
            if not require(profile_id)["default_model"]:
                raise ValueError("Set a default model for background work first")
        else:
            require(profile_id)
        value = registry()
        value["launch_defaults"][purpose] = profile_id
        _write(ROOT / "profiles.json", value)


def delete(profile_id):
    with _lock:
        account = require(profile_id)
        value = registry()
        value["profiles"] = [
            profile for profile in value["profiles"] if profile["id"] != profile_id
        ]
        for purpose, selected in value["launch_defaults"].items():
            if selected == profile_id:
                value["launch_defaults"][purpose] = None
        _write(ROOT / "profiles.json", value)
        if account["provider"] == inference.ID:
            inference.path(account).unlink()


def set_default_model(profile_id, model):
    if (
        not isinstance(model, str)
        or not model
        or model not in {item["id"] for item in models(profile_id)["models"]}
    ):
        raise ValueError("Select an available model for this account")
    with _lock:
        value = registry()
        profile = next(item for item in value["profiles"] if item["id"] == profile_id)
        profile["default_model"] = model
        _write(ROOT / "profiles.json", value)


def compaction_buffer(account, model, tokens):
    if account["provider"] == inference.ID:
        window = inference.load(account)["context"]
    else:
        current = server(account["id"])
        wait_for_catalog(current, "plugin")
        available = current.request("GET", "/api/model")["data"]
        limits = next(
            (m["limit"] for m in available if f"{m['providerID']}/{m['id']}" == model),
            {},
        )
        sizes = [limits[k] for k in ("input", "context") if limits.get(k)]
        if not sizes:
            raise ValueError(f"OpenCode reported no input or context limit for {model}")
        window = min(sizes)
    if tokens >= window:
        raise ValueError(f"Compact at must be below {window:,} tokens for {model}")
    return window - tokens


def set_compaction(profile_id, tokens):
    if tokens is not None:
        if type(tokens) is not int or tokens < 1:
            raise ValueError("Enter a positive whole number of tokens")
        account = require(profile_id, "opencode")
        if account["default_model"]:
            compaction_buffer(account, account["default_model"], tokens)
    with _lock:
        require(profile_id, "opencode")
        value = registry()
        profile = next(p for p in value["profiles"] if p["id"] == profile_id)
        if profile.get("compact_at") == tokens:
            return
        if tokens is None:
            profile.pop("compact_at", None)
        else:
            profile["compact_at"] = tokens
        _write(ROOT / "profiles.json", value)
    reload_agents(profile_id)


def launch_selection(profile_id=None, model=None, backend=None, purpose="chat"):
    profile = get(profile_id, purpose=purpose)
    if profile is None:
        raise ValueError("Select an available account")
    if backend is not None and backend != profile["backend"]:
        raise ValueError("Select an account for the requested runtime")
    chosen = model or profile["default_model"]
    if not chosen:
        raise ValueError(
            "Set a default model for this account or select a model for this launch"
        )
    if profile["backend"] == "opencode" and not chosen.startswith(
        profile["provider"] + "/"
    ):
        raise ValueError("Select a model for the chosen account")
    return {"profile_id": profile["id"], "backend": profile["backend"], "model": chosen}


def migrate_selection(value):
    if value.get("profile_id"):
        return value
    saved = registry()
    backend = value["backend"]
    profile_id = saved["migration_accounts"][backend]
    model = value.get("model") or saved["migration_models"][backend]
    profile = current_account(profile_id, backend, model)
    return {**value, "profile_id": profile["id"], "model": model}


def environment(profile_id):
    profile = require(profile_id)
    if profile["backend"] == "bedrock":
        return {}
    if profile["backend"] == "claude-code":
        return {"CLAUDE_CONFIG_DIR": profile["data_home"]}
    if profile["backend"] == "kiro":
        return {"XDG_DATA_HOME": profile["data_home"]}
    return opencode_environment(ROOT / "opencode-v2", profile["id"])


def opencode_environment(root, account):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", account):
        raise ValueError("Invalid OpenCode account ID")
    directory = root / account
    return {
        "XDG_DATA_HOME": str(directory / "data"),
        "OPENCODE_DB": str(directory / "opencode.db"),
    }


def credentials(profile_id):
    integration = require(profile_id)["provider"]
    return {
        integration: item["value"]
        for item in server(profile_id).request("GET", "/api/credential")["data"]
        if item["active"] and item["integrationID"] == integration
    }


def cli_environment(profile_id):
    env = configured_environment()
    for key in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN_FILE_DESCRIPTOR",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_FOUNDRY",
        "ANTHROPIC_BASE_URL",
    ):
        env.pop(key, None)
    env.update(environment(profile_id))
    return env


def account_status(profile):
    from src.services.providers import get_provider

    backend = profile["backend"]
    if backend == "bedrock":
        return {
            "connected": True,
            "type": "AWS profile",
            **{key: profile[key] for key in ("aws_profile", "region", "model_ids")},
        }
    if profile["provider"] == inference.ID:
        config = inference.load(profile)
        return {
            "connected": True,
            "type": "Custom headers" if config["headers"] else "None",
            "header_names": list(config["headers"]),
            "url": config["url"],
            "context": config["context"],
        }
    if backend == "opencode":
        from agent_backends import installed, enabled

        if not installed(backend) or not enabled(backend):
            return {"connected": False}
        auth = credentials(profile["id"]).get(profile["provider"], {})
        return {
            "connected": bool(auth),
            "type": auth.get("type"),
            "account_id": auth.get("metadata", {}).get("accountID"),
        }
    provider = get_provider(backend)
    if not provider.executable or (
        backend == "claude-code" and not provider.cli_executable
    ):
        return {"connected": False}
    command = (
        [provider.executable, "whoami"]
        if backend == "kiro"
        else [provider.cli_executable, "auth", "status", "--json"]
    )
    result = subprocess.run(
        command,
        env=cli_environment(profile["id"]),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError("Could not read account authentication status")
    if backend == "kiro":
        return {
            "connected": result.returncode == 0,
            "account_id": result.stdout.strip() if result.returncode == 0 else None,
        }
    status = json.loads(result.stdout)
    return {
        "connected": status["loggedIn"],
        "account_id": status.get("email"),
        "type": status.get("authMethod"),
    }


def public_profiles():
    from src.services.providers.opencode import OPENCODE_TOOLS

    value = registry()
    profiles = []
    for profile in value["profiles"]:
        status = account_status(profile)
        if profile["backend"] == "opencode":
            status = {
                **status,
                "native_tools": [
                    {
                        "name": name,
                        "label": label,
                        "enabled": name in profile.get("native_tools", []),
                    }
                    for name, label in OPENCODE_TOOLS.items()
                ],
            }
        profiles.append(
            {
                key: profile[key]
                for key in ("id", "name", "backend", "provider", "default_model")
            }
            | ({"compact_at": profile["compact_at"]} if "compact_at" in profile else {})
            | status
        )
    return {"defaults": value["launch_defaults"], "accounts": profiles}


class ProfileServer:
    def __init__(self, profile_id, *, migration_env=None):
        from src.services.providers import get_provider

        provider = get_provider("opencode")
        provider.validate_start()
        self.profile_id = profile_id
        self.password = secrets.token_urlsafe(32)
        self.flow = None
        self.lock = threading.RLock()
        env = configured_environment()
        for key in (
            *provider.context_paths,
            *provider.context_flags,
            "OPENCODE_AUTH_CONTENT",
        ):
            env.pop(key, None)
        env.update(environment(profile_id) if migration_env is None else migration_env)
        self.database = Path(env["OPENCODE_DB"])
        env["OPENCODE_PASSWORD"] = self.password
        env["OPENCODE_DISABLE_PROJECT_CONFIG"] = "1"
        env["XDG_CONFIG_HOME"] = str(Path(env["OPENCODE_DB"]).parent / "service-config")
        from src.services.context_templates import opencode_base

        config = (
            opencode_base()
            if migration_env is None
            else {"enabled_providers": [], "permission": "deny"}
        )
        config["mcp"] = {}
        config["instructions"] = []
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        self.proc = subprocess.Popen(
            [
                provider.executable,
                "serve",
                "--stdio",
                "--hostname",
                "127.0.0.1",
                "--port",
                "0",
            ],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        ready = threading.Event()
        self.url = None

        def read_output():
            with self.proc.stdout as stream:
                for line in stream:
                    if not ready.is_set():
                        url = json.loads(line)["url"]
                        if re.fullmatch(r"http://127\.0\.0\.1:\d+", url):
                            self.url = url
                        ready.set()
            ready.set()

        threading.Thread(target=read_output, daemon=True).start()
        if not ready.wait(30) or self.url is None or self.proc.poll() is not None:
            self.close()
            raise RuntimeError("OpenCode profile service failed to start")

    def request(self, method, path, body=None, timeout=60):
        if self.proc.poll() is not None:
            raise RuntimeError("OpenCode profile service stopped; reload profiles")
        with requests.Session() as client:
            client.trust_env = False
            response = client.request(
                method,
                self.url + path,
                auth=("opencode", self.password),
                json=body,
                timeout=(5, timeout),
                allow_redirects=False,
            )
        if not 200 <= response.status_code < 300:
            raise RuntimeError(
                f"OpenCode profile request failed (HTTP {response.status_code})"
            )
        return response.json() if response.content else None

    def session_tree(self, sid):
        with closing(
            sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True)
        ) as db:
            return dict(
                db.execute(
                    """
                WITH RECURSIVE tree(id, parent_id, depth) AS (
                    SELECT id, parent_id, 0 FROM session_v2 WHERE id=?
                    UNION ALL
                    SELECT s.id, s.parent_id, t.depth+1 FROM session_v2 s JOIN tree t ON s.parent_id=t.id
                ) SELECT id, parent_id FROM tree ORDER BY depth,id
            """,
                    (sid,),
                )
            )

    def close(self):
        self.proc.stdin.close()
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)


def server(profile_id):
    require(profile_id)
    with _lock:
        current = _servers.get(profile_id)
        if current is None or current.proc.poll() is not None:
            current = ProfileServer(profile_id)
            _servers[profile_id] = current
        return current


def copy_opencode_session(source, target, sid, *, existing=False):
    if not re.fullmatch(r"ses_[a-zA-Z0-9_-]+", sid):
        raise ValueError("Invalid OpenCode session ID")
    path = "/api/experimental/session/" + sid + "/export"
    original = source.request("GET", path)["data"]
    if not existing:
        created = target.request("POST", "/api/experimental/session/import", original)[
            "data"
        ]
        if created["id"] != sid:
            raise RuntimeError("OpenCode changed the native session ID")
    if target.request("GET", path)["data"]["messages"] != original["messages"]:
        raise RuntimeError(
            "OpenCode failed to preserve session history during account transfer"
        )


def copy_session_tree(source, target, sid):
    tree = source.session_tree(sid)
    if not tree:
        raise ValueError("Missing source session")
    existing = target.session_tree(sid)
    if not existing.items() <= tree.items():
        raise ValueError("Conflicting native sessions on destination account")
    parent = tree[sid]
    ancestors = []
    while parent and not target.session_tree(parent):
        ancestors.append(parent)
        parent = source.session_tree(parent)[parent]
    for ancestor in reversed(ancestors):
        copy_opencode_session(source, target, ancestor)
    for native_id in tree:
        copy_opencode_session(source, target, native_id, existing=native_id in existing)
    if target.session_tree(sid) != tree:
        raise RuntimeError("Incomplete OpenCode subagent transfer")
    return tree


def wait_for_catalog(current, resource):
    deadline = time.monotonic() + 20
    while True:
        items = current.request("GET", f"/api/{resource}")["data"]
        if items:
            return items
        if time.monotonic() >= deadline:
            raise RuntimeError(f"OpenCode {resource} catalog did not load")
        time.sleep(0.25)


def integrations(current):
    wait_for_catalog(current, "plugin")
    return wait_for_catalog(current, "integration")


def supported_methods(integration):
    return [
        method
        for method in integration["methods"]
        if method["type"] in ("key", "oauth")
    ]


def login_methods(integration):
    methods = []
    for method in supported_methods(integration):
        prompts = [
            {"key": field["key"], "message": field["title"], "type": "text"}
            for field in method.get("form", [])
            if not field.get("hidden")
        ]
        methods.append(
            {
                "type": "api" if method["type"] == "key" else "oauth",
                "label": method.get("label", "API key"),
                "id": method.get("id"),
                "prompts": prompts,
            }
        )
    return methods


def catalog(profile_id):
    profile = require(profile_id)
    if profile["backend"] == "bedrock":
        return {
            "providers": [
                {
                    "id": "bedrock",
                    "name": "Amazon Bedrock",
                    "connected": True,
                    "models": [],
                    "methods": [],
                }
            ]
        }
    if profile["backend"] != "opencode":
        from src.services.providers import get_provider

        provider = get_provider(profile["backend"])
        return {
            "providers": [
                {
                    "id": profile["provider"],
                    "name": provider.name,
                    "connected": account_status(profile)["connected"],
                    "models": [],
                    "methods": (
                        [
                            {"type": "oauth", "label": "Builder ID", "license": "free"},
                            {
                                "type": "oauth",
                                "label": "IAM Identity Center",
                                "license": "pro",
                                "prompts": [
                                    {
                                        "key": "identity_provider",
                                        "message": "Start URL",
                                        "type": "text",
                                    },
                                    {
                                        "key": "region",
                                        "message": "Region",
                                        "type": "text",
                                    },
                                ],
                            },
                            {"type": "oauth", "label": "Google", "social": "google"},
                            {"type": "oauth", "label": "GitHub", "social": "github"},
                        ]
                        if profile["backend"] == "kiro"
                        else [
                            {"type": "oauth", "label": "Claude subscription"},
                            {
                                "type": "oauth",
                                "label": "Anthropic Console",
                                "console": True,
                            },
                        ]
                    ),
                }
            ]
        }
    current = server(profile_id)
    items = integrations(current)
    available = current.request("GET", "/api/model")["data"]
    return {
        "providers": [
            {
                "id": p["id"],
                "name": p["name"],
                "connected": bool(p["connections"]),
                "methods": login_methods(p),
                "models": [
                    {"id": p["id"] + "/" + model["id"], "name": model["name"]}
                    for model in available
                    if model["providerID"] == p["id"]
                ],
            }
            for p in items
            if p["id"] == profile["provider"]
        ]
    }


def providers():
    from agent_backends import enabled, installed
    from src.services.providers import get_provider

    result = []
    from src.services.providers import provider_ids

    for backend in provider_ids():
        provider = get_provider(backend)
        if not enabled(backend) or not installed(backend):
            continue
        if backend == "opencode":
            account = next(
                profile
                for profile in registry()["profiles"]
                if profile["backend"] == backend
            )
            current = server(account["id"])
            available = integrations(current)
            result.append(
                {
                    "backend": backend,
                    "id": inference.ID,
                    "name": "OpenCode · " + inference.NAME,
                }
            )
            result.extend(
                {"backend": backend, "id": p["id"], "name": "OpenCode · " + p["name"]}
                for p in available
                if supported_methods(p) or p["connections"]
            )
        else:
            result.append({"backend": backend, "id": backend, "name": provider.name})
    return {"providers": result}


def selected_model(profile_id, model):
    account = require(profile_id)
    if account["provider"] == inference.ID:
        return model or account["default_model"]
    if account["backend"] != "opencode" or (
        model and model.startswith(account["provider"] + "/")
    ):
        return model
    default = account["default_model"]
    if not default:
        raise ValueError("Choose a model for the selected account")
    return default


def models(profile_id):
    profile = require(profile_id)
    if profile["provider"] == inference.ID:
        return {
            "models": [
                {"id": inference.ID + "/" + model, "name": model}
                for model in inference.discover(inference.load(profile))
            ]
        }
    if profile["backend"] != "opencode":
        from src.services.providers import get_provider

        provider = get_provider(profile["backend"])
        return provider.account_models(profile_id)
    return {
        "models": [
            {"id": m["id"], "name": p["name"] + " / " + m["name"]}
            for p in catalog(profile_id)["providers"]
            if p["connected"]
            for m in p["models"]
        ]
    }


def authenticate(profile_id, provider_id, method, inputs, key=None):
    profile = require(profile_id)
    if profile["backend"] == "bedrock":
        raise ValueError("Configure the AWS profile on the Fernando host")
    if provider_id != profile["provider"]:
        raise ValueError("A saved login contains exactly one provider account")
    if profile["backend"] != "opencode":
        from src.services.account_login import start

        return start(profile, method, inputs)
    current = server(profile_id)
    with current.lock:
        if current.flow and current.flow["status"] == "pending":
            raise ValueError("Authentication is already in progress for this profile")
        provider = next(
            (p for p in catalog(profile_id)["providers"] if p["id"] == provider_id),
            None,
        )
        if (
            provider is None
            or type(method) is not int
            or not 0 <= method < len(provider["methods"])
        ):
            raise ValueError("Unknown provider or authentication method")
        if not isinstance(inputs, dict) or any(
            not isinstance(v, str) for v in inputs.values()
        ):
            raise ValueError("Authentication inputs must be strings")
        selected = provider["methods"][method]
        path = "/api/integration/" + quote(provider_id, safe="") + "/connect/"
        body = {"answer": inputs} if inputs else {}
        if selected["type"] == "api":
            if not isinstance(key, str) or not key.strip():
                raise ValueError("API key is required")
            current.request("POST", path + "key", body | {"key": key})
            reload_agents(profile_id)
            return {"status": "complete"}
        result = current.request(
            "POST", path + "oauth", body | {"methodID": selected["id"]}
        )["data"]
        flow = {
            "id": secrets.token_hex(16),
            "provider": provider_id,
            "attempt": path + "oauth/" + quote(result["attemptID"], safe=""),
            "status": "pending",
            "url": result["url"],
            "method": result["mode"],
            "instructions": result["instructions"],
        }
        current.flow = flow
        return {k: v for k, v in flow.items() if k != "attempt"}


def _complete(current, flow, code):
    try:
        current.request(
            "POST",
            flow["attempt"] + "/complete",
            {"code": code},
            timeout=600,
        )
    except (requests.RequestException, RuntimeError):
        if flow["status"] == "pending":
            flow.update(
                status="failed",
                error="Authentication failed or expired. Start sign-in again.",
            )


def complete(profile_id, flow_id, code):
    if require(profile_id)["backend"] != "opencode":
        from src.services.account_login import submit

        return submit(profile_id, flow_id, code)
    current = server(profile_id)
    with current.lock:
        flow = current.flow
        if (
            not flow
            or flow["id"] != flow_id
            or flow["status"] != "pending"
            or flow["method"] != "code"
        ):
            raise ValueError("No matching authorization-code login")
        if not isinstance(code, str) or not code.strip():
            raise ValueError("Authorization code is required")
        flow["method"] = "auto"
        threading.Thread(
            target=_complete, args=(current, flow, code), daemon=True
        ).start()


def flow_status(profile_id, flow_id):
    if require(profile_id)["backend"] != "opencode":
        from src.services.account_login import status

        return status(profile_id, flow_id)
    current = _servers.get(profile_id)
    flow = current.flow if current else None
    if not flow or flow["id"] != flow_id:
        raise ValueError("Authentication flow expired; start sign-in again")
    with current.lock:
        if flow["status"] == "pending":
            status = current.request("GET", flow["attempt"])["data"]["status"]
            if status == "complete":
                flow["status"] = "complete"
                reload_agents(profile_id)
            elif status != "pending":
                flow.update(
                    status="failed",
                    error="Authentication failed or expired. Start sign-in again.",
                )
        return {k: flow[k] for k in ("id", "status", "error") if k in flow}


def cancel(profile_id, flow_id):
    if require(profile_id)["backend"] != "opencode":
        from src.services.account_login import cancel as cancel_login

        return cancel_login(profile_id, flow_id)
    current = _servers.get(profile_id)
    if (
        current
        and current.flow
        and current.flow["id"] == flow_id
        and current.flow["status"] == "pending"
    ):
        with current.lock:
            current.request("DELETE", current.flow["attempt"])
            current.flow["status"] = "cancelled"


def relay_callback(profile_id, flow_id, callback_url):
    if require(profile_id)["backend"] != "opencode":
        from src.services.account_login import matching

        current = matching(profile_id, flow_id)
    else:
        current = server(profile_id)
    flow = current.flow
    if not flow or flow["id"] != flow_id or flow["status"] != "pending":
        raise ValueError("No matching browser login")
    authorize = parse_qs(urlsplit(flow["url"]).query)
    redirects = authorize.get("redirect_uri", [])
    if len(redirects) != 1 or not isinstance(callback_url, str):
        raise ValueError("This login does not support callback relay")
    expected = urlsplit(redirects[0])
    actual = urlsplit(callback_url)
    if (
        expected.scheme != "http"
        or expected.hostname not in ("localhost", "127.0.0.1")
        or expected.port is None
        or actual.scheme != expected.scheme
        or actual.netloc != expected.netloc
        or actual.path != expected.path
        or actual.fragment
        or actual.username
        or actual.password
    ):
        raise ValueError("Callback must match the login redirect URL")
    states = authorize.get("state")
    if not states or parse_qs(actual.query).get("state") != states:
        raise ValueError("Callback state does not match this login")
    ports = {
        c.laddr.port
        for c in psutil.Process(current.proc.pid).net_connections(kind="tcp")
        if c.status == psutil.CONN_LISTEN
    }
    if expected.port not in ports:
        raise ValueError("The profile process does not own this callback listener")
    with requests.Session() as client:
        client.trust_env = False
        response = client.get(
            f"http://127.0.0.1:{expected.port}{expected.path}",
            params=parse_qs(actual.query),
            timeout=15,
            allow_redirects=False,
        )
    if response.status_code != 200:
        raise RuntimeError("OAuth callback was rejected")


def close_servers():
    for current in list(_servers.values()):
        current.close()


atexit.register(close_servers)
