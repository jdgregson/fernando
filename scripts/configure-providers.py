import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_backends import (
    PROVIDERS,
    claude_executable,
    executable,
    installed,
    read_settings,
)


def write_settings(settings):
    path = ROOT / "data/settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".providers.tmp")
    temporary.write_text(json.dumps(settings, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(path)


def validate_binary(path, backend):
    result = subprocess.run(
        [path, "--version"], capture_output=True, text=True, timeout=30, check=True
    )
    version = result.stdout.strip()
    if not version:
        raise ValueError(f"{backend} returned an empty version")
    if backend == "opencode" and not re.fullmatch(
        r"(?:opencode v)?1\.\d+\.\d+", version
    ):
        raise ValueError(
            "Fernando currently supports OpenCode 1.x; OpenCode 2.x migration is deferred"
        )
    print(f"{backend}: {path} ({version})", flush=True)


def configure(selected, default, detect=False):
    settings = read_settings(ROOT)
    records = settings.setdefault("provider_installations", {})
    if detect:
        selected = [
            backend
            for backend in PROVIDERS
            if executable(backend, settings)
            or (backend == "claude-code" and claude_executable(settings))
        ]
    if not selected or any(backend not in PROVIDERS for backend in selected):
        raise ValueError(
            "Select at least one supported provider: " + ", ".join(PROVIDERS)
        )
    if default is None:
        default = settings.get("default_backend")
        if default not in selected:
            default = selected[0]
    if default not in selected:
        raise ValueError("The default provider must be selected")
    for backend, definition in PROVIDERS.items():
        settings[definition["setting"]] = backend in selected
        if backend not in selected or definition.get("builtin"):
            continue
        path = executable(backend, settings)
        record = records.get(backend)
        if record is None:
            record = {
                "executable": path or str(Path.home() / definition["paths"][0]),
                "managed": path is None,
            }
            records[backend] = record
        if backend == "claude-code":
            cli = claude_executable(settings)
            if cli:
                record["cli_executable"] = cli
        if path and Path(path).is_file():
            validate_binary(path, backend)
    settings["default_backend"] = default
    write_settings(settings)
    missing = [backend for backend in selected if not installed(backend, settings)]
    if missing:
        for backend in missing:
            if not records[backend]["managed"]:
                raise ValueError(
                    f"{backend} has a missing externally managed executable"
                )
        subprocess.run(["bash", str(ROOT / "scripts/update-backends.sh")], check=True)
    for backend in selected:
        if PROVIDERS[backend].get("builtin"):
            continue
        if not installed(backend, settings):
            raise RuntimeError(f"{backend} installation is incomplete")
        validate_binary(executable(backend, settings), backend)
        if backend == "claude-code":
            cli = claude_executable(settings)
            output = subprocess.check_output(
                [cli, "--version"], text=True, timeout=30
            ).strip()
            match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+) \(Claude Code\)", output)
            if not match or tuple(map(int, match.groups())) < (2, 1, 328):
                raise ValueError(
                    "Claude Code 2.1.328 or newer is required by the ACP adapter"
                )
    print("Default provider: " + default, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--providers",
        help="Comma-separated provider IDs, or detect to use existing installations",
    )
    parser.add_argument("--default", choices=PROVIDERS)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    settings = read_settings(ROOT)
    detected = []
    for backend in PROVIDERS:
        path = executable(backend, settings)
        cli = claude_executable(settings) if backend == "claude-code" else None
        if path or cli:
            detected.append(backend)
        print(
            f'{backend}: {path or "not installed"}'
            + (f"; Claude CLI: {cli}" if cli else ""),
            flush=True,
        )
    if args.list:
        return
    selection = args.providers or os.environ.get("FERNANDO_PROVIDERS") or None
    if selection is None:
        if not sys.stdin.isatty():
            raise ValueError(
                "Set FERNANDO_PROVIDERS or pass --providers (kiro, opencode, claude-code, bedrock, or detect)"
            )
        selection = input("Providers to use (comma-separated IDs, or detect): ").strip()
    selected = (
        detected
        if selection == "detect"
        else [value.strip() for value in selection.split(",")]
    )
    default = args.default or os.environ.get("FERNANDO_DEFAULT_PROVIDER") or None
    if default is None and len(selected) > 1 and sys.stdin.isatty():
        default = input("Default provider (" + ", ".join(selected) + "): ").strip()
    configure(selected, default, detect=selection == "detect")


if __name__ == "__main__":
    main()
