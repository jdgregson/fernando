import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from src.services.connector_vault import Vault, valid_connector_name, write_record

DIRECTORY = Path(__file__).resolve().parents[2] / "data" / "ssh_keys"
_lock = threading.RLock()
_agents = {}
LIFETIME = 3600


class Agent:
    def __init__(self, path, credentials, public):
        self.directory = tempfile.TemporaryDirectory(dir=DIRECTORY)
        home = Path(self.directory.name)
        sock = home / "agent.sock"
        config = home / "config"
        identity = home / "identity.pub"
        identity.write_text(public + "\n")
        options = [
            f'IdentityAgent "{sock}"',
            f'IdentityFile "{identity}"',
            "IdentitiesOnly yes",
            "BatchMode yes",
            "PreferredAuthentications publickey",
            "StrictHostKeyChecking yes",
        ]
        if credentials.get("skip_host_check") is True:
            options[-1:] = [
                "StrictHostKeyChecking no",
                "UserKnownHostsFile /dev/null",
                "GlobalKnownHostsFile /dev/null",
                "UpdateHostKeys no",
            ]
        config.write_text("\n".join(options) + "\n")
        self.access = dict(SSH_AUTH_SOCK=str(sock), ssh_config=str(config))
        self.deadline = time.monotonic() + LIFETIME
        self.process = subprocess.Popen(
            ["ssh-agent", "-D", "-a", str(sock)], stdout=subprocess.DEVNULL
        )
        self.timer = threading.Timer(LIFETIME, self.expire, args=(path,))
        self.timer.daemon = True
        try:
            until = time.monotonic() + 3
            while not sock.is_socket():
                if self.process.poll() is not None or time.monotonic() >= until:
                    raise RuntimeError("OpenSSH agent failed to start")
                time.sleep(0.01)
            subprocess.run(
                ["ssh-add", "-t", str(LIFETIME), "-"],
                input=credentials["key"].encode(),
                env=dict(
                    os.environ, SSH_AUTH_SOCK=str(sock), SSH_ASKPASS_REQUIRE="never"
                ),
                capture_output=True,
                check=True,
                timeout=5,
            )
            self.timer.start()
        finally:
            if not self.timer.is_alive():
                self.close()

    def expire(self, path):
        with _lock:
            if _agents.get(path) is self:
                _agents.pop(path).close()

    def close(self):
        self.timer.cancel()
        self.process.terminate()
        self.process.wait(timeout=5)
        self.directory.cleanup()


def _active(path):
    agent = _agents.get(path)
    if agent and (
        agent.process.poll() is not None or time.monotonic() >= agent.deadline
    ):
        agent.expire(path)
        return None
    return agent


def inventory():
    with _lock:
        rows = []
        for path in sorted(DIRECTORY.glob("*.json")):
            agent = _active(path)
            record = json.loads(path.read_text())
            rows.append(
                dict(
                    kind="sshKey",
                    id=path.stem,
                    name=record["name"],
                    account=record["account"],
                    public_key=record["public_key"],
                    encrypted=bool(record.get("salt")),
                    locked=not agent,
                    seconds=max(0, int(agent.deadline - time.monotonic()))
                    if agent
                    else 0,
                    openssh=agent.access if agent else {},
                )
            )
        return rows


def action(data):
    op = data.get("action")
    name = data.get("connector")
    password = data.get("password", "")
    if not valid_connector_name(name) or not isinstance(password, str):
        return {"error": "Invalid SSH connector."}
    with _lock:
        if op == "create":
            account = data.get("account", "")
            if not isinstance(account, str) or not re.fullmatch(
                r"[\w.][\w.-]{0,63}@[a-zA-Z0-9.-]{1,253}", account
            ):
                return {"error": "Enter user@host."}
            encrypted = data.get("encrypted") is not False
            if (
                encrypted != bool(password)
                or (encrypted and len(password) < 12)
                or password != data.get("confirmation", "")
            ):
                return {"error": "Use matching passphrases of at least 12 characters."}
            if any(row["name"] == name for row in inventory()):
                return {"error": "SSH connector already exists."}
            DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = DIRECTORY / f"{secrets.token_hex(16)}.json"
            key = Ed25519PrivateKey.generate()
            public = (
                key.public_key()
                .public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH)
                .decode()
            )
            vault = Vault(
                path,
                lambda p, r: write_record(
                    p, dict(r, account=account, public_key=public)
                ),
                lambda: None,
            )
            if password:
                vault.unlock(password, create=True)
            try:
                vault.save(
                    dict(
                        account=account,
                        skip_host_check=data.get("skip_host_check") is True,
                        key=key.private_bytes(
                            Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()
                        ).decode(),
                    ),
                    name=name,
                )
            finally:
                vault.lock()
        else:
            path = DIRECTORY / f"{name}.json"
            if not path.is_file():
                return {"error": "Unknown SSH connector."}
            if op in ("lock", "disconnect"):
                if agent := _agents.pop(path, None):
                    agent.close()
                if op == "disconnect":
                    path.unlink()
            elif op == "unlock" and not _active(path):
                vault = Vault(path, write_record, lambda: None)
                if vault.salt and not vault.unlock(password):
                    return {"error": "Invalid passphrase."}
                try:
                    credentials = vault.read()
                finally:
                    vault.lock()
                _agents[path] = Agent(
                    path, credentials, json.loads(path.read_text())["public_key"]
                )
            else:
                return {"error": "Invalid SSH connector action."}
        return {"rows": inventory()}
