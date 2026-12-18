from unittest.mock import patch

from src.services import api_keys


def test_bound_key_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(api_keys, "DIRECTORY", tmp_path)
    server = {"global": True, "api_key_connector": "Living Room"}
    monkeypatch.setattr(
        "src.services.context_templates.get_config",
        lambda: {"servers": {"govee": server}},
    )
    secret = "test-govee-secret"
    password = "test passphrase"
    data = dict(action="create", connector="Living Room", key=secret, password=password)
    assert "error" in api_keys.action(dict(data, confirmation="wrong"))
    assert not list(tmp_path.iterdir())
    result = api_keys.action(dict(data, confirmation=password))
    path = tmp_path / "Living Room.json"
    assert path.stat().st_mode & 0o777 == 0o600
    for value in (password, secret):
        assert value not in str(result) + path.read_text()
    assert api_keys.govee_request(None)["available"]
    request = {"operation": "devices", "payload": {}}
    edit = dict(action="edit", connector="Living Room", name="Lights")
    rows = api_keys.action(edit)["rows"]
    assert rows[0]["name"] == "Lights" and rows[0]["id"] == "Living Room"
    assert api_keys._vault("Living Room").read()["key"] == secret
    secret = "replacement-key"
    result = api_keys.action(dict(edit, key=secret))
    assert secret not in str(result) + path.read_text()
    with patch("requests.Session.request") as send:
        api_keys.action(dict(action="lock", connector="Living Room"))
        assert "error" in api_keys.action(dict(edit, key="blocked"))
        assert not api_keys.govee_request(None)["available"]
        assert api_keys.govee_request(request)[1] == 403
        assert "error" in api_keys.action(
            dict(action="unlock", connector="Living Room", password="wrong")
        )
        api_keys.action(
            dict(action="unlock", connector="Living Room", password=password)
        )
        assert (
            api_keys.govee_request(dict(request, operation="https://example.org"))[1]
            == 400
        )
        send.assert_not_called()
        send.return_value.status_code = 200
        send.return_value.text = "{}"
        send.return_value.json.return_value = {}
        assert api_keys.govee_request(request) == {}
        send.assert_called_once_with(
            "GET",
            api_keys.V1,
            headers={"Govee-API-Key": secret},
            params={},
            timeout=30,
            allow_redirects=False,
        )
        api_keys.action(dict(action="disconnect", connector="Living Room"))
        assert not api_keys.govee_request(None)["available"]
        assert not path.exists()
