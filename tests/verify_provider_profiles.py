import json
from pathlib import Path
import tempfile

from src.services import provider_profiles as profiles


def main():
    original_root = profiles.ROOT
    original = profiles.require("existing")
    auth = Path(original["data_home"]) / "opencode/auth.json"
    before = auth.read_bytes()
    with tempfile.TemporaryDirectory(
        prefix="fernando-profile-verification-"
    ) as directory:
        profiles.ROOT = Path(directory) / "profiles"
        profiles.registry()
        second = profiles.create("Verification profile")
        primary = profiles.server("existing")
        secondary = profiles.server(second["id"])
        catalog = profiles.catalog("existing")
        assert any(p["id"] == "openai" and p["connected"] for p in catalog["providers"])
        methods = next(
            p
            for p in profiles.catalog(second["id"])["providers"]
            if p["id"] == "openai"
        )["methods"]
        api_method = next(
            index for index, method in enumerate(methods) if method["type"] == "api"
        )
        result = profiles.authenticate(
            second["id"], "openai", api_method, {}, "verification-only-not-a-real-key"
        )
        assert result["status"] == "complete"
        assert (
            profiles.credentials(second["id"])["openai"]["key"]
            == "verification-only-not-a-real-key"
        )
        assert auth.read_bytes() == before
        assert "verification-only-not-a-real-key" not in json.dumps(
            profiles.public_profiles()
        )
        session = primary.request(
            "POST", "/session", {"title": "Fernando profile storage verification"}
        )
        recovered = secondary.request("GET", "/session/" + session["id"])
        assert recovered["id"] == session["id"]
        primary.request("DELETE", "/session/" + session["id"])
        device_method = next(
            index
            for index, method in enumerate(methods)
            if "headless" in method["label"].lower()
        )
        flow = profiles.authenticate(second["id"], "openai", device_method, {})
        assert flow["status"] == "pending" and flow["method"] == "auto"
        assert flow["url"].startswith("https://auth.openai.com/")
        profiles.cancel(second["id"], flow["id"])
        assert profiles.flow_status(second["id"], flow["id"])["status"] == "cancelled"
        assert auth.read_bytes() == before
        profiles.close_servers()
        profiles._servers.clear()
    profiles.ROOT = original_root
    print(
        json.dumps(
            {
                "existing_credentials_unchanged": True,
                "new_credentials_separate": True,
                "native_history_shared": True,
                "credential_values_redacted": True,
                "device_authorization_started_and_cancelled": True,
                "providers_discovered": len(catalog["providers"]),
            }
        )
    )


if __name__ == "__main__":
    main()
