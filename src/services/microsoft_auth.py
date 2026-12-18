import fcntl
import json
import os
import tempfile
import re
import threading
import time
import secrets
from contextvars import ContextVar, copy_context
from src.services.connector_vault import Vault, valid_connector_name
from concurrent.futures import ThreadPoolExecutor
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
    if _current.get():
        return _current.get().read().get("config", {})
    return json.loads(CONFIG_FILE.read_text()) if CONFIG_FILE.exists() else {}


def load_tokens():
    if _current.get():
        return _current.get().read().get("tokens", {})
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


GRAPH_SCOPES = ["https://graph.microsoft.com/.default"]
GUID = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", re.I)
_lock = threading.RLock()
_current = ContextVar("ms_connector", default=None)
_instances = {}
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ms365")
_pending = None
_browser = None


class Instance(Vault):
    pending = browser = None

    def __init__(self, path):
        super().__init__(path, _write, self.expired)
        self.notebooks = {}, {}

    def expired(self):
        with _lock:
            if self.locked:
                self.lock()

    def lock(self):
        super().lock()
        if self.pending:
            self.pending[0]["expires_at"] = 0
        self.pending = self.browser = None
        self.notebooks = {}, {}


def instance(name):
    if not valid_connector_name(name):
        raise ValueError("Invalid connector ID")
    path = CONFIG_DIR / f"instance-{name}.json"
    if path not in _instances:
        _instances[path] = Instance(path)
    return _instances[path]


@contextmanager
def selected(item):
    token = _current.set(item)
    try:
        yield
    finally:
        _current.reset(token)


def default_id():
    path = CONFIG_DIR / "default.json"
    return json.loads(path.read_text()) if path.exists() else "default"


def inventory():
    rows = []
    if (
        TOKEN_FILE.exists()
        or CONFIG_FILE.exists()
        or (CONFIG_DIR / "enrollment.json").exists()
        or _pending
    ):
        tokens = load_tokens()
        rows.append(
            dict(
                id="default",
                account=tokens.get("account") or "Default",
                locked=False,
                connected=bool(tokens),
            )
        )
    for path in sorted(CONFIG_DIR.glob("instance-*.json")):
        name = path.stem[9:]
        item = instance(name)
        locked = item.locked
        tokens = {} if locked else item.read().get("tokens", {})
        rows.append(
            dict(
                id=name,
                locked=locked,
                encrypted=bool(item.salt),
                seconds=max(0, int(item.deadline - time.monotonic())),
                account=tokens.get("account"),
                connected=bool(tokens),
            )
        )
    chosen = default_id()
    for row in rows:
        row["is_default"] = row["id"] == chosen
    return rows


def _confidential(config, cache):
    return msal.ConfidentialClientApplication(
        config["client_id"],
        authority=f"https://login.microsoftonline.com/{config['tenant_id']}",
        client_credential={k: config[k] for k in ("private_key", "thumbprint")},
        token_cache=cache,
        timeout=15,
    )


def _browser_action(action, data, config):
    global _browser
    if action == "browser":
        redirect = data.get("redirect_uri", "")
        if not re.fullmatch(
            r"https://[a-zA-Z0-9.-]+(:[0-9]+)?/static/microsoft-callback\.html",
            redirect,
        ):
            return {"error": "Open Fernando over HTTPS for browser sign-in."}
        cache = msal.SerializableTokenCache()
        app = _public(config, cache)
        flow = app.initiate_auth_code_flow(
            GRAPH_SCOPES,
            redirect_uri=redirect,
            response_mode="fragment",
            state=secrets.token_urlsafe(32),
            prompt="select_account",
        )
        _browser = (flow, app, cache, config, time.monotonic() + 600)
        return {"url": flow["auth_uri"], "state": flow["state"]}
    if (
        not _browser
        or time.monotonic() > _browser[4]
        or data.get("state") != _browser[0]["state"]
    ):
        return {"error": "Sign-in expired or mismatched. Start again."}
    flow, app, cache, setup, _ = _browser
    _browser = None
    if not data.get("code"):
        return {"error": "Microsoft sign-in was cancelled or denied."}
    result = app.acquire_token_by_auth_code_flow(
        flow, {"state": data["state"], "code": data["code"]}
    )
    error = _save_result({**setup, "method": "browser"}, cache, result, "public")
    if error:
        return {
            "error": f"{error} Check the redirect URI under Mobile and desktop applications in Entra."
        }
    return {}


def _public(config, cache):
    return msal.PublicClientApplication(
        config["client_id"],
        authority=f"https://login.microsoftonline.com/{config['tenant_id']}",
        token_cache=cache,
        timeout=15,
    )


def _finish(config, app, cache, flow):
    result = app.acquire_token_by_device_flow(flow)
    with _lock:
        item = _current.get()
        pending = item.pending if item else _pending
        if not pending or pending[0] is not flow or (item and item.locked):
            return "Cancelled"
        return _save_result(config, cache, result, "public")


def _save_result(config, cache, result, method):
    if "access_token" not in result:
        return result.get("error", "Sign-in failed")
    claims = result.get("id_token_claims", {})
    if claims.get("tid", "").lower() != config["tenant_id"] or not cache.find(
        msal.TokenCache.CredentialType.REFRESH_TOKEN
    ):
        return "Microsoft did not confirm this tenant and offline access."
    with auth_lock():
        tokens = {
            method: config,
            "cache": cache.serialize(),
            "account": claims.get("preferred_username") or claims.get("name"),
            "scopes": result.get("scope", "").split(),
        }
        if item := _current.get():
            item.save(
                dict(
                    tokens=tokens,
                    config={k: config[k] for k in ("tenant_id", "client_id")},
                )
            )
            return
        _write(TOKEN_FILE, tokens)
        _write(CONFIG_FILE, {k: config[k] for k in ("tenant_id", "client_id")})
        (CONFIG_DIR / "enrollment.json").unlink(missing_ok=True)


def connector_action(action, data):
    with _lock:
        name = data.get("connector", "default")
        if action == "list":
            return {"rows": inventory()}
        if action in ("set_default", "clear_default"):
            row = next((r for r in inventory() if r["id"] == name), None)
            if not row or row["locked"] or not row["connected"]:
                return {"error": "Connect and unlock this Microsoft account first."}
            if action == "clear_default" and not row["is_default"]:
                return {"error": "Default changed. Reopen the connector."}
            _write(
                CONFIG_DIR / "default.json", name if action == "set_default" else None
            )
            return {"rows": inventory()}
        if (
            action == "disconnect"
            and name == default_id()
            and (CONFIG_DIR / "default.json").exists()
        ):
            _write(CONFIG_DIR / "default.json", None)
        if name == "default":
            if action == "create" and (
                data.get("encrypted", True)
                or any(row["id"] == "default" for row in inventory())
            ):
                return {
                    "error": "Default is reserved for the persistent automation account."
                }
            result = _action(action, data)
        else:
            item = instance(name)
            password = data.get("password", "")
            if action == "create":
                if item.path.exists():
                    return {"error": "Connector ID already exists."}
                if data.get("encrypted", True):
                    if len(password) < 12:
                        return {"error": "Use at least 12 characters."}
                    if password != data.get("confirmation"):
                        return {"error": "Passphrases do not match."}
                    item.unlock(password, create=True)
                CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
                item.save({})
            elif not item.path.exists():
                return {"error": "Unknown connector."}
            if action == "disconnect":
                item.lock()
                item.path.unlink()
                del _instances[item.path]
                return {"rows": inventory()}
            if action == "lock":
                item.lock()
                return {"rows": inventory()}
            if action == "unlock" and item.salt and not item.unlock(password):
                return {"error": "Invalid passphrase."}
            if item.locked:
                return {"error": "Connector locked.", "rows": inventory()}
            with selected(item):
                result = _instance_action(item, action, data)
        result["rows"] = inventory()
        return result


def _instance_action(item, action, data):
    global _pending, _browser
    previous = _pending, _browser
    _pending, _browser = item.pending, item.browser
    try:
        return _action(action, data)
    finally:
        item.pending, item.browser = _pending, _browser
        _pending, _browser = previous


def _action(action, data):
    global _pending, _browser
    with _lock:
        error = None
        if _pending and _pending[1].done():
            _, future = _pending
            _pending = None
            error = (
                "Microsoft connection failed. Check your tenant and network."
                if future.exception()
                else future.result()
            )
        if action in ("cancel", "disconnect") and _pending:
            _pending[0]["expires_at"] = 0
            _pending = None
        if action in ("disconnect", "cancel", "browser", "start"):
            _browser = None
        if action == "disconnect":
            with auth_lock():
                (CONFIG_DIR / "enrollment.json").unlink(missing_ok=True)
                TOKEN_FILE.unlink(missing_ok=True)
                CONFIG_FILE.unlink(missing_ok=True)
        extra = {}
        if action in ("start", "browser", "complete") and not _pending:
            config = {
                k: str(data.get(k, "")).strip().lower()
                for k in ("tenant_id", "client_id")
            }
            if action != "complete" and not all(
                GUID.fullmatch(x) for x in config.values()
            ):
                return {"error": "Enter a valid Tenant ID and Client ID."}
            if action != "start":
                extra = _browser_action(action, data, config)
        if action == "start" and not _pending:
            cache = msal.SerializableTokenCache()
            app = _public(config, cache)
            flow = app.initiate_device_flow(scopes=GRAPH_SCOPES)
            if "user_code" not in flow:
                return {"error": flow.get("error", "Device sign-in is unavailable.")}
            _pending = (
                flow,
                _worker.submit(copy_context().run, _finish, config, app, cache, flow),
            )
        with auth_lock():
            tokens = load_tokens()
            config = tokens.get("browser") or tokens.get("public") or load_config()
        state = {k: config.get(k, "") for k in ("tenant_id", "client_id")}
        state.update(
            connected=bool(tokens.get("cache") or tokens.get("refresh_token")),
            account=tokens.get("account"),
            scopes=tokens.get("scopes", []),
            legacy=bool(config.get("client_secret")),
            error=error,
        )
        if _pending:
            state.update(
                code=_pending[0]["user_code"],
                remaining=max(0, int(_pending[0]["expires_at"] - time.time())),
            )
        state["method"] = (
            "browser"
            if "browser" in tokens or config.get("method") == "browser"
            else "device"
        )
        state.update(extra)
        return state


def get_msal_app():
    config = load_config()
    if not config.get("client_id") or not config.get("tenant_id"):
        return (
            None,
            "Not configured. Open Settings > Connectors > Microsoft 365.",
        )
    return msal.ConfidentialClientApplication(
        config["client_id"],
        authority=f"https://login.microsoftonline.com/{config['tenant_id']}",
        client_credential=config.get("client_secret"),
    ), None


def get_access_token():
    if item := _current.get():
        with _lock:
            if (
                item.locked
                or not item.path.exists()
                or _instances.get(item.path) is not item
            ):
                return None, "Connector locked or removed."
            return _token()
    return _token()


def _token():
    with auth_lock():
        tokens = load_tokens()
        if "public" in tokens or "browser" in tokens:
            cache = msal.SerializableTokenCache()
            cache.deserialize(tokens["cache"])
            app = (
                _confidential(tokens["browser"], cache)
                if "browser" in tokens
                else _public(tokens["public"], cache)
            )
            accounts = app.get_accounts()
            result = (
                app.acquire_token_silent(GRAPH_SCOPES, account=accounts[0])
                if len(accounts) == 1
                else None
            )
            if cache.has_state_changed:
                tokens["cache"] = cache.serialize()
                if result and result.get("scope"):
                    tokens["scopes"] = result["scope"].split()
                if item := _current.get():
                    if item.locked:
                        return None, "Connector locked."
                    item.save({**item.read(), "tokens": tokens})
                else:
                    _write(TOKEN_FILE, tokens)
            if not result or "access_token" not in result:
                return None, "Sign in again in Settings > Connectors > Microsoft 365."
            if _current.get() and _current.get().locked:
                return None, "Connector locked."
            return result["access_token"], None
        app, error = get_msal_app()
        if error:
            return None, error
        if not tokens.get("refresh_token"):
            return (
                None,
                "Not authenticated. Open Settings > Connectors > Microsoft 365.",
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
