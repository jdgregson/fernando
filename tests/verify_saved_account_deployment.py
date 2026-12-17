import json
from pathlib import Path
import sys

import psutil
import requests


def main():
    root = Path(__file__).resolve().parents[1]
    baseline_path = root / "data/saved-accounts-before-5e7de102.json"
    if sys.argv[1:] == ["--before"]:
        sessions = json.loads((root / "data/chat_sessions.json").read_text())
        baseline = {
            sid: {
                key: record.get(key)
                for key in ("backend", "acp_id", "model", "current_account")
            }
            for sid, record in sessions.items()
        }
        baseline_path.write_text(json.dumps(baseline, indent=2))
        print("Recorded native conversation identities for", len(baseline), "chats")
        return
    headers = {"X-API-Key": Path("/tmp/fernando-api-key").read_text().strip()}
    with requests.Session() as client:
        client.trust_env = False
        base = "http://127.0.0.1:5000"
        response = client.get(
            base + "/api/provider-profiles", headers=headers, timeout=60
        )
        response.raise_for_status()
        data = response.json()
        accounts = {account["id"]: account for account in data["accounts"]}
        assert {account["backend"] for account in accounts.values()} == {
            "kiro",
            "opencode",
            "claude-code",
        }
        assert all("connections" not in account for account in accounts.values())
        for backend, account_id in data["defaults"].items():
            assert accounts[account_id]["backend"] == backend
        response = client.get(
            base + "/api/provider-profiles/providers", headers=headers, timeout=90
        )
        response.raise_for_status()
        choices = response.json()["providers"]
        assert {choice["backend"] for choice in choices} == {
            "kiro",
            "opencode",
            "claude-code",
        }
        for method, path in [
            ("GET", ""),
            ("POST", ""),
            ("GET", "/providers"),
            ("POST", "/existing/authenticate"),
            ("GET", "/existing-kiro/models"),
            ("GET", "/existing-claude-code/catalog"),
            ("POST", "/chat/5e7de102"),
        ]:
            response = client.request(
                method, base + "/api/provider-profiles" + path, timeout=10
            )
            assert response.status_code == 401, (method, path, response.status_code)
        response = client.get(base + "/", headers=headers, timeout=30)
        response.raise_for_status()
        assert "<h3>Accounts</h3>" not in response.text
        assert "Add account</button>" in response.text
        assert "Authenticated OpenCode profiles" not in response.text
        for filename in [
            "src/static/js/provider-profiles.js",
            "src/static/js/chat.js",
            "src/static/js/openai-usage.js",
        ]:
            response = client.get(
                base + "/" + filename.removeprefix("src/"), headers=headers, timeout=15
            )
            response.raise_for_status()
            assert response.content == (root / filename).read_bytes(), filename
        for account in accounts.values():
            if account["connected"]:
                response = client.get(
                    base + "/api/provider-profiles/" + account["id"] + "/models",
                    headers=headers,
                    timeout=90,
                )
                response.raise_for_status()
                assert response.json()["models"], account["backend"]
    sessions = json.loads((root / "data/chat_sessions.json").read_text())
    baseline = json.loads(baseline_path.read_text())
    for sid, record in baseline.items():
        if sid in sessions:
            assert sessions[sid]["acp_id"] == record["acp_id"], sid
            assert sessions[sid].get("backend") == record["backend"], sid
            if record["current_account"]:
                assert (
                    sessions[sid]["current_account"] == record["current_account"]
                ), sid
    pids = json.loads((root / "data/acp_pid_map.json").read_text())
    registry = json.loads(
        (
            Path.home() / ".local/share/fernando/provider-profiles/profiles.json"
        ).read_text()
    )
    private = {account["id"]: account for account in registry["profiles"]}
    restored = {}
    for pid, sid in pids.items():
        session = sessions.get(sid, {})
        backend = session.get("backend", "kiro")
        account = private[session["current_account"]]
        assert account["backend"] == backend
        env = psutil.Process(int(pid)).environ()
        key = "CLAUDE_CONFIG_DIR" if backend == "claude-code" else "XDG_DATA_HOME"
        assert env[key] == account["data_home"], (sid, backend)
        if backend == "opencode":
            assert json.loads(env["OPENCODE_CONFIG_CONTENT"])["enabled_providers"] == [
                account["provider"]
            ]
            assert env["OPENCODE_DB"] == registry["database"]
        restored[backend] = restored.get(backend, 0) + 1
    assert restored
    print(
        json.dumps(
            {
                "account_api": "ok",
                "account_rows": len(accounts),
                "login_choices": len(choices),
                "native_conversations_preserved": True,
                "unauthenticated_requests_rejected": True,
                "current_assets_served": True,
                "restored_account_environments": restored,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
