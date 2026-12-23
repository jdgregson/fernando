import json
import os
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parent
OPENCODE_VERSION = "2.6.7"
PROVIDERS = {
    "kiro": {
        "command": "kiro-cli",
        "setting": "providers_kiro",
        "paths": (".local/bin/kiro-cli",),
    },
    "opencode": {
        "command": "opencode",
        "setting": "providers_opencode",
        "paths": (".opencode/bin/opencode",),
    },
    "claude-code": {
        "command": "claude-agent-acp",
        "setting": "providers_claude_code",
        "paths": (".local/share/fernando/claude-code/current/claude-agent-acp",),
    },
    "bedrock": {"setting": "providers_bedrock", "builtin": True},
}


def read_settings(root=ROOT):
    path = root / "data/settings.json"
    return json.loads(path.read_text()) if path.exists() else {}


def executable(backend, settings=None, home=None):
    settings = read_settings() if settings is None else settings
    home = Path.home() if home is None else home
    definition = PROVIDERS[backend]
    if definition.get("builtin"):
        return str(ROOT / "venv/bin/python")
    configured = (
        settings.get("provider_installations", {}).get(backend, {}).get("executable")
    )
    if configured:
        return str(Path(configured).expanduser())
    found = shutil.which(definition["command"])
    candidates = ([Path(found)] if found else []) + [
        home / path for path in definition["paths"]
    ]
    return next(
        (
            str(path.absolute())
            for path in candidates
            if path.is_file() and os.access(path, os.X_OK)
        ),
        None,
    )


def claude_executable(settings=None, home=None):
    settings = read_settings() if settings is None else settings
    home = Path.home() if home is None else home
    configured = (
        settings.get("provider_installations", {})
        .get("claude-code", {})
        .get("cli_executable")
    )
    if configured:
        return str(Path(configured).expanduser())
    adapter = executable("claude-code", settings, home)
    if adapter:
        for adjacent in (
            Path(adapter).parent / "claude",
            Path(adapter).resolve().parent / "claude",
        ):
            if adjacent.is_file() and os.access(adjacent, os.X_OK):
                return str(adjacent)
    found = shutil.which("claude")
    return found or next(
        (
            str(path)
            for path in (home / ".local/bin/claude",)
            if path.is_file() and os.access(path, os.X_OK)
        ),
        None,
    )


def installed(backend, settings=None, home=None):
    if PROVIDERS[backend].get("builtin"):
        return True
    paths = [executable(backend, settings, home)]
    if backend == "claude-code":
        paths.append(claude_executable(settings, home))
    return all(
        path and Path(path).is_file() and os.access(path, os.X_OK) for path in paths
    )


def enabled(backend, settings=None):
    settings = read_settings() if settings is None else settings
    return (
        settings.get(PROVIDERS[backend]["setting"], installed(backend, settings))
        is True
    )


def managed(backend, settings=None):
    if PROVIDERS[backend].get("builtin"):
        return False
    settings = read_settings() if settings is None else settings
    if not enabled(backend, settings):
        return False
    record = settings.get("provider_installations", {}).get(backend)
    if record is not None:
        return record.get("managed") is True
    return executable(backend, settings) == str(
        Path.home() / PROVIDERS[backend]["paths"][0]
    )


def default_backend(settings=None):
    settings = read_settings() if settings is None else settings
    selected = settings.get("default_backend")
    if selected is not None:
        if selected not in PROVIDERS or not enabled(selected, settings):
            raise ValueError(
                "Select an enabled default provider in Settings > Providers"
            )
        return selected
    available = [
        backend
        for backend in PROVIDERS
        if enabled(backend, settings) and installed(backend, settings)
    ]
    if not available:
        raise ValueError(
            "No agent provider is available. Run scripts/configure-providers.py"
        )
    return available[0]
