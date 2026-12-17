import json
from pathlib import Path

import psutil
import requests


def main():
    root = Path(__file__).resolve().parents[1]
    headers = {"X-API-Key": Path("/tmp/fernando-api-key").read_text().strip()}
    base = "http://127.0.0.1:5000"
    with requests.Session() as client:
        client.trust_env = False
        response = client.get(
            base + "/api/provider-profiles", headers=headers, timeout=30
        )
        assert response.status_code == 200, response.status_code
        profiles = response.json()
        assert any(p["id"] == "existing" for p in profiles["profiles"])
        assert all("chats" not in p for p in profiles["profiles"])
        response = client.get(
            base + "/api/provider-profiles/existing/catalog",
            headers=headers,
            timeout=90,
        )
        assert response.status_code == 200, response.status_code
        catalog = response.json()
        assert any(p["id"] == "openai" and p["connected"] for p in catalog["providers"])
        for method, path in [
            ("GET", ""),
            ("POST", ""),
            ("GET", "/existing/catalog"),
            ("POST", "/existing/authenticate"),
        ]:
            response = client.request(
                method, base + "/api/provider-profiles" + path, timeout=10
            )
            assert response.status_code == 401, (method, path, response.status_code)
        response = client.get(base + "/", headers=headers, timeout=30)
        assert response.status_code == 200
        assert 'id="authenticatedProfiles"' in response.text
        assert "/static/js/provider-profiles.js" in response.text
        assert "/static/css/modal.css" in response.text
        assert "/static/css/provider-profiles.css" not in response.text
        assert "/static/js/openai-usage.js" in response.text
        response = client.get(
            base + "/api/openai_quota?profile_id=existing", headers=headers, timeout=30
        )
        quota_status = response.status_code
        quota_windows = len(response.json().get("windows", []))
    sessions = json.loads((root / "data/chat_sessions.json").read_text())
    pids = json.loads((root / "data/acp_pid_map.json").read_text())
    registry = json.loads(
        (
            Path.home() / ".local/share/fernando/provider-profiles/profiles.json"
        ).read_text()
    )
    existing = next(p for p in registry["profiles"] if p["id"] == "existing")
    checked = 0
    for pid, sid in pids.items():
        session = sessions.get(sid, {})
        if session.get("backend") != "opencode":
            continue
        assert session["current_account"] == "existing"
        assert "profile_id" not in session
        environment = psutil.Process(int(pid)).environ()
        assert environment["XDG_DATA_HOME"] == existing["data_home"]
        assert environment["OPENCODE_DB"] == registry["database"]
        checked += 1
    assert checked > 0
    result = {
        "profile_api": "ok",
        "catalog_providers": len(catalog["providers"]),
        "profile_ownership_counts_removed": True,
        "existing_ui_components_reused": True,
        "unauthorized_requests_rejected": True,
        "profile_controls_rendered": True,
        "restored_processes_verified": checked,
        "quota_http_status": quota_status,
        "quota_windows": quota_windows,
    }
    (root / "data/provider-profile-deployment-result-bd6157ee.json").write_text(
        json.dumps(result, indent=2)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
