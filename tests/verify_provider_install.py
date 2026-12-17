import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.services.providers.base import Launch
from src.services.providers.probe import probe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("backend", choices=("opencode", "claude-code"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    home = args.directory.absolute()
    if home.exists():
        raise ValueError("Use a new verification directory")
    checkout = home / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    for relative in (
        "agent_backends.py",
        "scripts/configure-providers.py",
        "scripts/update-backends.sh",
        "scripts/update-claude-code.py",
    ):
        shutil.copy2(ROOT / relative, checkout / relative)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("OPENCODE_", "CLAUDE_", "KIRO_", "XDG_"))
    }
    env.update(HOME=str(home), PATH="/usr/bin:/bin", PYTHONPATH=str(checkout))
    result = subprocess.run(
        [
            sys.executable,
            str(checkout / "scripts/configure-providers.py"),
            "--providers",
            args.backend,
        ],
        env=env,
        cwd=checkout,
        text=True,
        capture_output=True,
        timeout=300,
    )
    (home / "install.log").write_text(result.stdout + result.stderr)
    result.check_returncode()
    settings = json.loads((checkout / "data/settings.json").read_text())
    assert settings["default_backend"] == args.backend
    assert settings["providers_kiro"] is False
    assert not (home / ".kiro").exists()
    assert not (home / ".local/bin/kiro-cli").exists()
    binary = settings["provider_installations"][args.backend]["executable"]
    command = [binary]
    if args.backend == "opencode":
        command += ["acp", "--hostname", "127.0.0.1", "--port", "0", "--mdns=false"]
    else:
        env["CLAUDE_AGENT_ACP_PROTOCOL"] = "v1"
    os.chdir(checkout)
    response = probe(
        Launch(command, env),
        "initialize",
        {"protocolVersion": 1, "clientCapabilities": {}},
        timeout=60,
    )
    report = {
        "backend": args.backend,
        "executable": binary,
        "kiro_installed": False,
        "initialize": response,
    }
    (home / "result.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
