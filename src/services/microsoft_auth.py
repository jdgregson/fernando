import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

import msal

from src.microsoft_scopes import SCOPES

CONFIG_DIR = Path(__file__).resolve().parents[2] / "data" / "microsoft"
CONFIG_FILE = CONFIG_DIR / "config.json"
TOKEN_FILE = CONFIG_DIR / "tokens.json"


@contextmanager
def auth_lock():
    CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(CONFIG_DIR / "auth.lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def load_config():
    return json.loads(CONFIG_FILE.read_text()) if CONFIG_FILE.exists() else {}


def load_tokens():
    return json.loads(TOKEN_FILE.read_text()) if TOKEN_FILE.exists() else {}


def _write(path, value):
    with tempfile.TemporaryDirectory(dir=CONFIG_DIR) as directory:
        pending = Path(directory) / "state.json"
        fd = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as output:
            json.dump(value, output, indent=2)
            output.flush()
            os.fsync(output.fileno())
        os.replace(pending, path)


def save_config(config):
    with auth_lock():
        _write(CONFIG_FILE, config)


def save_tokens(tokens):
    with auth_lock():
        _write(TOKEN_FILE, tokens)


def get_msal_app():
    config = load_config()
    if not config.get("client_id") or not config.get("tenant_id"):
        return (
            None,
            "Not configured. Load microsoft-extras and use microsoft_configure.",
        )
    return msal.ConfidentialClientApplication(
        config["client_id"],
        authority=f"https://login.microsoftonline.com/{config['tenant_id']}",
        client_credential=config.get("client_secret"),
    ), None


def get_access_token():
    with auth_lock():
        app, error = get_msal_app()
        if error:
            return None, error
        tokens = load_tokens()
        if not tokens.get("refresh_token"):
            return (
                None,
                "Not authenticated. Load microsoft-extras and use microsoft_login.",
            )
        result = app.acquire_token_by_refresh_token(
            tokens["refresh_token"], scopes=SCOPES
        )
        if "access_token" not in result:
            return (
                None,
                f"Token refresh failed: {result.get('error_description', result.get('error', 'unknown'))}",
            )
        tokens["access_token"] = result["access_token"]
        if "refresh_token" in result:
            tokens["refresh_token"] = result["refresh_token"]
        _write(TOKEN_FILE, tokens)
        return result["access_token"], None
