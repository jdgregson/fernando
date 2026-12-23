import copy
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import sys

from src.services.providers import get_provider, provider_ids, providers
from steering_storage import (
    migrate_steering,
    migrate_document_paths,
    steering_directory,
)

from src.services.mcp_client import BUNDLED_SERVERS, module_command

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / "data" / "context_templates.json"
RUNTIME = ROOT / "data" / "agent_context"
HOME = Path.home()
_lock = threading.RLock()
_lock_state = threading.local()


@contextmanager
def _config_lock():
    with _lock:
        if getattr(_lock_state, "held", False):
            yield
            return
        STORE.parent.mkdir(parents=True, exist_ok=True)
        with STORE.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _lock_state.held = True
            try:
                yield
            finally:
                _lock_state.held = False


def read_jsonc(path):
    path = Path(path)
    if not path.exists():
        return {}
    text = path.read_text()
    token = r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/'
    text = re.sub(token, lambda m: m[0] if m[0].startswith('"') else " ", text)
    text = re.sub(r'("(?:\\.|[^"\\])*")|,\s*(?=[}\]])', lambda m: m[1] or "", text)
    return json.loads(text)


def _write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.chmod(0o600)
    tmp.replace(path)


def _merge(left, right):
    for key, value in right.items():
        if isinstance(value, dict) and isinstance(left.get(key), dict):
            _merge(left[key], value)
        else:
            left[key] = copy.deepcopy(value)
    return left


def opencode_base():
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
    if config_home.is_relative_to(RUNTIME):
        config_home = HOME / ".config"
    config_dir = config_home / "opencode"
    result = {}
    for directory in (config_dir, ROOT, ROOT / ".opencode"):
        for name in ("config.json", "opencode.json", "opencode.jsonc"):
            config = read_jsonc(directory / name)
            if "plugin" in config:
                config["plugin"] = [
                    str((directory / p).resolve())
                    if isinstance(p, str) and p.startswith(".")
                    else p
                    for p in config["plugin"]
                ]
            _merge(result, config)
    return result


def _initial():
    servers = {
        name: {
            "description": info["description"],
            "kiro": {"command": info["command"], "args": info["args"]},
            "global": info["default_enabled"],
        }
        for name, info in BUNDLED_SERVERS.items()
    }
    imported_servers = set()
    for provider in providers():
        for name, (definition, enabled) in provider.import_servers(
            sys.modules[__name__]
        ).items():
            imported_servers.add(name)
            item = servers.setdefault(name, {"description": name})
            item[provider.id] = definition
            item["global_enabled"] = enabled
    for item in servers.values():
        item["global"] = item.pop("global_enabled", item.get("global", False))
    if "microsoft" not in imported_servers and imported_servers.intersection(
        {"microsoft-mail", "microsoft-extras"}
    ):
        servers.pop("microsoft", None)
    documents = {}
    personal = steering_directory(HOME)
    for directory in (personal, ROOT / "steering"):
        for path in sorted(directory.glob("**/*.md")):
            if not path.is_file():
                continue
            key = hashlib.sha256(str(path).encode()).hexdigest()[:12]
            documents[key] = {
                "name": path.stem,
                "path": str(path),
                "global": path == personal / "FERNANDO.md",
            }
    return {"revision": 0, "documents": documents, "servers": servers, "templates": {}}


def get_config():
    with _config_lock():
        migrate_steering(HOME)
        if not STORE.exists():
            _write(STORE, _initial())
        config = read_jsonc(STORE)
        migrated = migrate_document_paths(config, HOME, ROOT)
        migrated = migrate_microsoft_profiles(config) or migrated
        migrated = migrate_server_commands(config) or migrated
        for template in config["templates"].values():
            if "servers" in template:
                del template["servers"]
                migrated = True
        if migrated:
            config["revision"] += 1
            _write(STORE, config)
            _push_to_harnesses(config)
        return config


def migrate_server_commands(config):
    changed = False
    for name, item in config["servers"].items():
        builtin = BUNDLED_SERVERS.get(name)
        if not builtin or builtin["args"][:2] != ["-I", "-m"]:
            continue
        module = builtin["args"][2].split(".")[-1]
        script = str(ROOT / "mcp_servers" / f"{module}.py")
        for provider in providers():
            definition = item.get(provider.id)
            if not definition:
                continue
            command = definition.get("command")
            argv = (
                command
                if isinstance(command, list)
                else [command, *definition.get("args", [])]
            )
            if argv[:2] not in (["python3", script], [builtin["command"], script]):
                continue
            updated = [builtin["command"], *builtin["args"], *argv[2:]]
            if isinstance(command, list):
                definition["command"] = updated
            else:
                definition["command"], definition["args"] = updated[0], updated[1:]
            changed = True
    return changed


def migrate_microsoft_profiles(config):
    servers = config["servers"]
    legacy = [
        name for name in ("microsoft-mail", "microsoft-extras") if name in servers
    ]
    if not legacy:
        return False
    merged = copy.deepcopy(servers.get("microsoft", {}))
    for name in legacy:
        item = servers[name]
        profile = name.split("-")[1]
        for provider in providers():
            if provider.id not in item:
                continue
            definition = provider.decode_server(item[provider.id])
            command = definition.get("command", [])
            if command[-2:] != ["--profile", profile] or not any(
                Path(part).name == "microsoft_mcp.py" for part in command
            ):
                raise ValueError(
                    "Microsoft profile migration requires the bundled local server"
                )
            definition["command"] = command[:-2]
            if (
                provider.id in merged
                and provider.decode_server(merged[provider.id]) != definition
            ):
                raise ValueError(f"Conflicting Microsoft commands for {provider.id}")
            merged[provider.id] = provider.encode_server(definition)
        merged["global"] = merged.get("global", False) or item.get("global", False)
    merged["description"] = BUNDLED_SERVERS["microsoft"]["description"]
    for name in legacy:
        del servers[name]
    servers["microsoft"] = merged
    return True


def _ids(value, available, label):
    if not isinstance(value, list) or any(
        not isinstance(v, str) or v not in available for v in value
    ):
        raise ValueError(f"Invalid {label} selection")
    return list(dict.fromkeys(value))


def save_config(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a context configuration object")
    data = copy.deepcopy(data)
    for field in ("documents", "servers", "templates"):
        if not isinstance(data.get(field), dict):
            raise ValueError(f"{field} must be an object")
        for key, item in data[field].items():
            if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", key) or not isinstance(
                item, dict
            ):
                raise ValueError(f"Invalid {field} entry")
    for item in data["documents"].values():
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            raise ValueError("Steering files need a name")
        if not isinstance(item.get("path"), str) or not item["path"].strip():
            raise ValueError("Steering files need a path")
        if type(item.get("global", False)) is not bool:
            raise ValueError("Global selection must be a boolean")
    for name, item in data["servers"].items():
        if type(item.get("global", False)) is not bool:
            raise ValueError("Global selection must be a boolean")
        for backend in provider_ids():
            config = item.get(backend)
            if config is not None and not isinstance(config, dict):
                raise ValueError(f"Invalid {backend} configuration for {name}")
        if not any(item.get(backend) for backend in provider_ids()):
            raise ValueError(f"Missing server configuration: {name}")
        for backend in provider_ids():
            server_config(item, backend)
    for item in data["templates"].values():
        if not isinstance(item.get("name"), str) or not item["name"].strip():
            raise ValueError("Templates need a name")
        if not isinstance(item.get("initial_prompt", ""), str):
            raise ValueError("Template initial prompt must be text")
        item.pop("servers", None)
    with _config_lock():
        current = get_config()
        if data.get("revision") != current["revision"]:
            raise ValueError(
                "Context settings changed elsewhere. Reload and try again."
            )
        govee = data["servers"].get("govee")
        old = current["servers"].get("govee", {})
        if (
            govee
            and govee != old
            and (govee.get("global") or govee != dict(old, **{"global": False}))
        ):
            from src.services.api_keys import exists

            if not exists(govee.get("api_key_connector")):
                raise ValueError("Select an API key connector for Govee.")
        previous = current["documents"]
        for key, item in data["documents"].items():
            if item["path"] == previous.get(key, {}).get("path"):
                continue
            path = ROOT / Path(item["path"]).expanduser()
            if not path.is_file():
                raise ValueError(f"Steering file does not exist: {path}")
            item["path"] = str(path.resolve())
        removed = previous.keys() - data["documents"].keys()
        available = previous.keys() | data["documents"].keys()
        for template in data["templates"].values():
            selected = _ids(template.get("documents", []), available, "steering")
            template["documents"] = [key for key in selected if key not in removed]
        data["revision"] = current["revision"] + 1
        _write(STORE, data)
        _push_to_harnesses(data)
    return data


def _push_to_harnesses(data):
    from agent_backends import enabled, installed

    for provider in providers():
        if not enabled(provider.id) or not installed(provider.id):
            continue
        target = provider.global_mcp(sys.modules[__name__])
        if target is None:
            continue
        path, config, key = target
        config[key] = bridge_servers(provider.id)
        _write(path, config)


def sync_harness_settings():
    with _config_lock():
        _push_to_harnesses(get_config())


def bridge_servers(backend):
    definition = {"command": module_command("tools_bridge")}
    return {"fernando-tools": get_provider(backend).encode_server(definition)}


def server_config(item, backend):
    provider = get_provider(backend)
    definitions = {}
    for source in providers():
        definition = item.get(source.id)
        if definition is None:
            continue
        if not isinstance(definition, dict):
            raise ValueError(f"{source.id} server configuration must be an object")
        if "url" in definition and (
            not isinstance(definition["url"], str)
            or not definition["url"].startswith(("http://", "https://"))
        ):
            raise ValueError("Remote MCP servers need an HTTP(S) URL")
        for key in ("env", "environment", "headers"):
            if key in definition and (
                not isinstance(definition[key], dict)
                or any(not isinstance(v, str) for v in definition[key].values())
            ):
                raise ValueError(f"MCP {key} must contain string values")
        decoded = source.decode_server(definition)
        if decoded.get("command") or decoded.get("url"):
            definitions[source.id] = decoded
    if backend in definitions:
        return provider.encode_server(definitions[backend])
    if not definitions:
        raise ValueError("MCP server needs a command or URL")
    source = next(iter(definitions.values()))
    keys = ("url", "headers", "oauth") if source.get("url") else ("command", "env")
    shared = {key: copy.deepcopy(source[key]) for key in keys if key in source}
    if not source.get("url"):
        shared.setdefault("env", {})
    return provider.encode_server(shared)


def registered_server_names():
    return sorted(name for name in get_config()["servers"] if name != "fernando-tools")


def resolve(group_id, backend):
    from src.services import groups

    get_provider(backend)
    config = get_config()
    group = next((g for g in groups.list_groups() if g["id"] == group_id), None)
    if group_id and group is None:
        raise ValueError("Group does not exist")
    template_ids = (group or {}).get("template_ids", [])
    docs = [key for key, item in config["documents"].items() if item.get("global")]
    templates = []
    initial_prompts = []
    for key in template_ids:
        template = config["templates"].get(key)
        if template:
            templates.append({"id": key, "name": template["name"]})
            docs.extend(template["documents"])
            prompt = template.get("initial_prompt", "")
            if prompt.strip():
                initial_prompts.append(prompt)
    documents = []
    paths = set()
    for key in dict.fromkeys(docs):
        item = config["documents"][key]
        path = Path(item["path"]).expanduser().resolve()
        if path in paths:
            continue
        paths.add(path)
        from src.services.memory import context_text

        content = context_text(path.read_text())
        documents.append(
            {
                "id": key,
                "name": item["name"],
                "path": str(path),
                "content": content,
                "sha256": hashlib.sha256(content.encode()).hexdigest(),
            }
        )
    return {
        "revision": config["revision"],
        "group_id": group_id,
        "templates": templates,
        "initial_prompt": "\n\n".join(initial_prompts),
        "documents": documents,
        "servers": bridge_servers(backend),
        "mcp_server_names": sorted(
            name for name in config["servers"] if name != "fernando-tools"
        ),
    }


def clear_inherited_context(env):
    for provider in providers():
        provider.clear_inherited_context(env, RUNTIME)


def prepare(session_id, snapshot, backend):
    directory = RUNTIME / session_id
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    instructions = directory / "steering.md"
    instructions.write_text(
        "# MCP servers\nmcp_servers: "
        + ", ".join(snapshot["mcp_server_names"])
        + "\n\n"
        + "\n\n".join(
            f"# {d['name']}\nSource: {d['path']}\n\n{d['content']}"
            for d in snapshot["documents"]
        )
    )
    instructions.chmod(0o600)
    return get_provider(backend).prepare_context(
        sys.modules[__name__], directory, instructions, snapshot
    )


def summary(snapshot):
    if snapshot is None:
        return {"managed": False}
    return {
        "managed": True,
        "revision": snapshot["revision"],
        "group_id": snapshot["group_id"],
        "templates": snapshot["templates"],
        "servers": list(snapshot["servers"]),
        "documents": [
            {k: d[k] for k in ("id", "name", "path", "sha256")}
            for d in snapshot["documents"]
        ],
    }
