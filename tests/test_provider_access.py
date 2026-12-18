from src.services import api_keys, microsoft_auth, provider_access as access


def test_owner_unlock_scoped_by_kind_and_id(tmp_path, monkeypatch):
    monkeypatch.setattr(access.ssh_keys, "DIRECTORY", tmp_path / "ssh")
    monkeypatch.setattr(api_keys, "DIRECTORY", tmp_path / "keys")
    monkeypatch.setattr(microsoft_auth, "CONFIG_DIR", tmp_path / "ms")
    monkeypatch.setattr(microsoft_auth, "TOKEN_FILE", tmp_path / "ms/tokens.json")
    monkeypatch.setattr(microsoft_auth, "CONFIG_FILE", tmp_path / "ms/config.json")
    monkeypatch.setattr(access, "_pending", {})
    password = "test-only-passphrase"
    fields = dict(
        connector="Shared", password=password, confirmation=password, encrypted=True
    )
    api_keys.action(dict(fields, action="create", key="test-only-secret"))
    microsoft_auth.connector_action("create", fields)
    api_keys.action(dict(action="lock", connector="Shared"))
    microsoft_auth.connector_action("lock", {"connector": "Shared"})
    rows = access.tool({})["providers"]
    assert len(rows) == 2 and all(p["locked"] for p in rows)
    for kind in ("apiKey", "microsoft365"):
        target = dict(
            kind=kind, target_id="Shared", chat_id="test", reason="test unlock"
        )
        request = access.tool(target)
        assert request["status"] == "pending"
        assert access.owner({"action": "list"})["requests"][0]["kind"] == kind
        approval = dict(request_id=request["request_id"], action="unlock")
        assert access.owner(dict(approval, password="wrong"))["error"]
        assert access.owner(dict(approval, password=password)) == {"unlocked": True}
        assert access.tool(dict(target, **request))["status"] == "unlocked"
        assert access.tool(target)["status"] == "unlocked"
        assert access.owner(dict(approval, password=password))["error"]
        assert "test-only" not in str(access.tool({}))
        api_keys.action(dict(action="lock", connector="Shared"))
        microsoft_auth.connector_action("lock", {"connector": "Shared"})
        denied = access.tool(target)
        access.owner(dict(denied, action="dismiss"))
        assert access.tool(dict(target, **denied))["status"] == "not_granted"
