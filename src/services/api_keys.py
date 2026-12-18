import json
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path

import requests

from src.services.connector_vault import Vault, valid_connector_name

DIRECTORY = Path(__file__).resolve().parents[2] / "data" / "api_keys"
_lock = threading.RLock()
_vaults = {}


def _write(path, value):
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        pending = Path(directory) / "key.json"
        with os.fdopen(
            os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
        ) as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)


def exists(name):
    return valid_connector_name(name) and (DIRECTORY / f"{name}.json").is_file()


def _vault(name):
    path = DIRECTORY / f"{name}.json"
    if path not in _vaults:

        def expire():
            with _lock:
                if vault.locked:
                    vault.lock()

        vault = Vault(path, _write, expire)
        _vaults[path] = vault
    return _vaults[path]


def inventory():
    with _lock:
        rows = []
        for path in sorted(DIRECTORY.glob("*.json")):
            vault = _vault(path.stem)
            name = json.loads(path.read_text()).get("name", path.stem)
            rows.append(
                dict(
                    kind="apiKey",
                    id=path.stem,
                    name=name,
                    locked=vault.locked,
                    encrypted=bool(vault.salt),
                    seconds=max(0, int(vault.deadline - time.monotonic())),
                )
            )
        return rows


def action(data):
    op = data.get("action")
    if op == "list":
        return {"rows": inventory()}
    name = data.get("connector")
    if not valid_connector_name(name):
        return {"error": "Invalid API key connector ID."}
    password = data.get("password", "")
    with _lock:
        if op in ("create", "edit"):
            editing = op == "edit"
            title = data.get("name") if editing else name
            if not valid_connector_name(title):
                return {"error": "Invalid connector name."}
            if any(
                row["name"] == title and not (editing and row["id"] == name)
                for row in inventory()
            ):
                return {"error": "API key connector already exists."}
            key = data.get("key", "").strip()
            if (key or not editing) and not re.fullmatch(r"[!-~]{1,8192}", key):
                return {
                    "error": "Enter an API key without whitespace or control characters."
                }
            if editing:
                if not exists(name) or _vault(name).locked:
                    return {"error": "Unlock the connector before editing."}
                vault = _vault(name)
                vault.save({"key": key or vault.read()["key"]}, name=title)
                return {"rows": inventory()}
            encrypted = data.get("encrypted") is not False
            if encrypted and (
                len(password) < 12 or password != data.get("confirmation")
            ):
                return {"error": "Use matching passphrases of at least 12 characters."}
            DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
            vault = _vault(secrets.token_hex(16) if exists(name) else name)
            if encrypted:
                vault.unlock(password, create=True)
            vault.save({"key": key}, name=title)
        elif not exists(name):
            return {"error": "Unknown API key connector."}
        elif op == "disconnect":
            vault = _vault(name)
            vault.lock()
            vault.path.unlink()
            del _vaults[vault.path]
        elif op == "lock":
            _vault(name).lock()
        elif op == "unlock" and _vault(name).locked:
            if not _vault(name).unlock(password):
                return {"error": "Invalid passphrase."}
        else:
            return {"error": "Invalid API key action."}
        return {"rows": inventory()}


V1 = "https://developer-api.govee.com/v1/devices"
V2 = "https://openapi.api.govee.com/router/api/v1/device"
GOVEE = {
    "devices": ("GET", V1),
    "state": ("GET", V1 + "/state"),
    "control": ("PUT", V1 + "/control"),
    "sensor": ("POST", V2 + "/state"),
    "capability": ("POST", V2 + "/control"),
    "scenes": ("POST", V2 + "/scenes"),
}


def govee_request(data):
    from src.services.context_templates import get_config

    server = get_config()["servers"].get("govee", {})
    name = server.get("api_key_connector")
    with _lock:
        if not server.get("global") or not exists(name) or _vault(name).locked:
            if data is None:
                return {"available": False}
            return {"error": "Govee connector unavailable."}, 403
        if data is None:
            return {"available": True}
        if data.get("operation") not in GOVEE or not isinstance(
            data.get("payload"), dict
        ):
            return {"error": "Invalid Govee operation."}, 400
        key = _vault(name).read()["key"]
    method, url = GOVEE[data["operation"]]
    with requests.Session() as client:
        client.trust_env = False
        response = client.request(
            method,
            url,
            headers={"Govee-API-Key": key},
            **{"params" if method == "GET" else "json": data["payload"]},
            timeout=30,
            allow_redirects=False,
        )
    if not 200 <= response.status_code < 300 or key in response.text:
        return {"error": "Govee request failed."}, 502
    return response.json()
