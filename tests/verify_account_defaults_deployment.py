import json
from pathlib import Path
import sys

import requests


ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "data/account-defaults-before-73646361.json"


def main():
    sessions_path = ROOT / "data/chat_sessions.json"
    if sys.argv[1:] == ["--before"]:
        sessions = json.loads(sessions_path.read_text())
        BASELINE.write_text(
            json.dumps(
                {
                    sid: {
                        key: record.get(key)
                        for key in ("backend", "acp_id", "model", "current_account")
                    }
                    for sid, record in sessions.items()
                },
                indent=2,
            )
        )
        print(f"Recorded {len(sessions)} native chat identities")
        return
    headers = {"X-API-Key": Path("/tmp/fernando-api-key").read_text().strip()}
    base = "http://127.0.0.1:5000"
    with requests.Session() as client:
        client.trust_env = False
        response = client.get(
            base + "/api/provider-profiles", headers=headers, timeout=90
        )
        response.raise_for_status()
        data = response.json()
        assert set(data["defaults"]) == {"chat", "subagent", "job"}, data["defaults"]
        accounts = {account["id"]: account for account in data["accounts"]}
        for purpose, account_id in data["defaults"].items():
            assert account_id in accounts
            response = client.post(
                base + f"/api/provider-profiles/{account_id}/default",
                json={"purpose": purpose},
                headers=headers,
                timeout=30,
            )
            response.raise_for_status()
        checked_models = {}
        for account in accounts.values():
            if not account["connected"]:
                continue
            response = client.get(
                base + f"/api/provider-profiles/{account['id']}/models",
                headers=headers,
                timeout=120,
            )
            response.raise_for_status()
            choices = {model["id"] for model in response.json()["models"]}
            assert choices, account["name"]
            checked_models[account["name"]] = {
                "default": account["default_model"],
                "available": account["default_model"] in choices,
            }
        response = client.get(
            base + "/api/provider-profiles/providers", headers=headers, timeout=90
        )
        response.raise_for_status()
        assert response.json()["providers"]
        response = client.get(base + "/", headers=headers, timeout=30)
        response.raise_for_status()
        assert 'id="chatAccountLauncher"' in response.text
        assert 'id="accountLaunchDefaults"' in response.text
        assert 'id="defaultAgentProvider"' not in response.text
        assert "data-provider-model=" not in response.text
        response = client.get(base + "/jobs/new", headers=headers, timeout=90)
        response.raise_for_status()
        assert '"default_account": "' + data["defaults"]["job"] + '"' in response.text
        for filename in (
            "provider-profiles.js",
            "chat.js",
            "job-panel.js",
            "automation.js",
        ):
            response = client.get(base + "/static/js/" + filename, timeout=30)
            response.raise_for_status()
            assert (
                response.content == (ROOT / "src/static/js" / filename).read_bytes()
            ), filename
        for suffix in ("default", "default-model"):
            response = client.post(
                base + "/api/provider-profiles/existing/" + suffix, json={}, timeout=30
            )
            assert response.status_code == 401
        response = client.get(base + "/api/jobs", headers=headers, timeout=30)
        response.raise_for_status()
        jobs = response.json()["jobs"]
        for job in jobs:
            for role in ("worker", "reviewer"):
                account = accounts[job[role]["profile_id"]]
                assert account["backend"] == job[role]["backend"]
    baseline = json.loads(BASELINE.read_text())
    sessions = json.loads(sessions_path.read_text())
    preserved = 0
    for sid, old in baseline.items():
        if sid not in sessions:
            continue
        assert sessions[sid]["acp_id"] == old["acp_id"], sid
        assert sessions[sid]["backend"] == old["backend"], sid
        assert sessions[sid]["model"] == old["model"], sid
        if old["current_account"]:
            assert sessions[sid]["current_account"] == old["current_account"], sid
        preserved += 1
    print(
        json.dumps(
            {
                "defaults": data["defaults"],
                "models": checked_models,
                "jobs_checked": len(jobs),
                "native_chats_preserved": preserved,
                "assets": "current",
                "authentication": "enforced",
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
