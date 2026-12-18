import json
import time
from threading import Event
from unittest.mock import Mock

import pytest

from src.services import microsoft_auth as auth

IDS = {
    "tenant_id": "11111111-1111-1111-1111-111111111111",
    "client_id": "22222222-2222-2222-2222-222222222222",
}


@pytest.fixture
def device(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(auth, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(auth, "TOKEN_FILE", tmp_path / "tokens.json")
    app = Mock()
    app.initiate_device_flow.return_value = {
        "device_code": "private",
        "user_code": "VISIBLE",
        "expires_at": time.time() + 600,
    }

    def public(config, cache):
        cache.deserialize(json.dumps({"RefreshToken": {"key": {"secret": "private"}}}))
        return app

    monkeypatch.setattr(auth, "_public", public)
    yield app
    auth.connector_action("disconnect", {})


def test_named_encrypted_connector(device):
    from src.services import microsoft365

    data = dict(IDS, connector="personal", password="test passphrase")
    assert auth.connector_action("create", dict(data, confirmation="mismatch"))["error"]
    data["confirmation"] = data["password"]
    auth.connector_action("create", data)
    device.acquire_token_by_device_flow.return_value = {
        "access_token": "private",
        "id_token_claims": {"tid": IDS["tenant_id"]},
    }
    auth.connector_action("start", data)
    item = auth.instance("personal")
    item.pending[1].result(3)
    assert auth.connector_action("status", data)["connected"]
    assert "private" not in item.path.read_text() and not auth.load_tokens()
    assert auth.connector_action("set_default", data)["rows"][0]["is_default"]
    assert not auth.connector_action("clear_default", data)["rows"][0]["is_default"]
    assert auth.connector_action("set_default", data)["rows"][0]["is_default"]
    auth.connector_action("lock", data)
    assert "locked" in microsoft365.execute("microsoft_status", {})["error"]
    assert auth.connector_action("set_default", data)["error"]
    assert (
        "locked"
        in microsoft365.execute("microsoft_status", {"connector": "personal"})["error"]
    )
    assert auth.connector_action("unlock", dict(data, password="wrong"))["error"]
    assert auth.connector_action("unlock", data)["connected"]
    item.deadline = 0
    item.expired()
    assert item.key is None and item.locked
    auth.connector_action("disconnect", data)


def test_default_routes_tools_and_automation(device, monkeypatch):
    from src.services import microsoft365, automation

    data = dict(connector="work", encrypted=False)
    auth.connector_action("create", data)
    assert auth.connector_action("set_default", data)["error"]
    item = auth.instance("work")
    item.save({"tokens": {"cache": "fixture"}, "config": IDS})
    assert auth.connector_action("set_default", data)["rows"][0]["is_default"]
    monkeypatch.setattr(microsoft365, "_execute", lambda *_: auth._current.get())
    assert microsoft365.execute("microsoft_status", {}) is item
    assert microsoft365.execute("microsoft_status", {"connector": "default"}) is item
    seen = []
    monkeypatch.setattr(
        microsoft365, "unread_messages", lambda: seen.append(auth._current.get()) or []
    )
    automation.EmailPoller()._poll_once()
    assert seen == [item] and auth._current.get() is None
    auth.connector_action("disconnect", data)
    assert microsoft365.execute("microsoft_status", {})["error"]


def test_device_cache_and_disconnect(device):
    device.acquire_token_by_device_flow.return_value = {
        "access_token": "private",
        "scope": "Mail.ReadWrite",
        "id_token_claims": {
            "tid": IDS["tenant_id"],
            "preferred_username": "test@example.org",
        },
    }
    start = auth.connector_action("start", IDS)
    assert start["code"] == "VISIBLE" and "private" not in json.dumps(start)
    auth._pending[1].result(3)
    state = auth.connector_action("status", {})
    assert state["connected"] and state["account"] == "test@example.org"
    assert state["scopes"] == ["Mail.ReadWrite"] and "private" not in json.dumps(state)
    assert auth.TOKEN_FILE.stat().st_mode & 0o777 == 0o600
    device.get_accounts.return_value = [{"username": "test@example.org"}]
    device.acquire_token_silent.return_value = {"access_token": "renewed"}
    assert auth.get_access_token() == ("renewed", None)
    auth.connector_action("disconnect", {})
    assert not auth.TOKEN_FILE.exists() and not auth.CONFIG_FILE.exists()


def test_cancel_blocks_late_result(device):
    release = Event()

    def complete(flow):
        release.wait(3)
        return {"access_token": "late", "id_token_claims": {"tid": IDS["tenant_id"]}}

    device.acquire_token_by_device_flow.side_effect = complete
    auth.connector_action("start", IDS)
    future = auth._pending[1]
    auth.connector_action("cancel", {})
    release.set()
    future.result(4)
    assert not auth.TOKEN_FILE.exists()


def test_invalid_tenant_never_starts_flow(device):
    assert auth.connector_action("start", dict(IDS, tenant_id="common"))["error"]
    device.initiate_device_flow.assert_not_called()


def test_browser_public_pkce_and_refresh(device):
    auth._write(auth.TOKEN_FILE, {"refresh_token": "existing"})
    device.initiate_auth_code_flow.return_value = {
        "state": "expected",
        "auth_uri": "url",
        "code_verifier": "secret",
    }
    data = dict(
        IDS,
        redirect_uri="https://host/static/microsoft-callback.html",
    )
    start = auth.connector_action("browser", data)
    assert auth.load_tokens() == {"refresh_token": "existing"}
    assert (
        device.initiate_auth_code_flow.call_args.kwargs["redirect_uri"]
        == data["redirect_uri"]
    )
    assert start["url"] == "url" and "secret" not in json.dumps(start)
    assert auth.connector_action("complete", {"state": "wrong", "code": "bad"})["error"]
    device.acquire_token_by_auth_code_flow.assert_not_called()
    device.acquire_token_by_auth_code_flow.return_value = {
        "access_token": "token",
        "id_token_claims": {"tid": IDS["tenant_id"], "preferred_username": "user"},
    }
    response = {"state": "expected", "code": "ok"}
    connected = auth.connector_action("complete", response)
    assert connected["account"] == "user" and connected["method"] == "browser"
    assert auth.load_tokens()["public"] == {**IDS, "method": "browser"}
    assert auth.connector_action("complete", response)["error"]
    device.get_accounts.return_value = [{"username": "user"}]
    device.acquire_token_silent.return_value = {"access_token": "new"}
    assert auth.get_access_token() == ("new", None)
