import hashlib
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from src.services import account_login, provider_profiles as accounts


def main():
    source = accounts.registry()
    protected = [
        Path(p["data_home"])
        / ("opencode/auth.json" if p["backend"] == "opencode" else ".credentials.json")
        for p in source["profiles"]
        if p["backend"] in ("opencode", "claude-code")
    ]
    before = {
        path: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in protected
        if path.exists()
    }
    results = {}
    with tempfile.TemporaryDirectory(
        prefix="fernando-account-verification-"
    ) as directory:
        with (
            patch.object(accounts, "ROOT", Path(directory)),
            patch.object(accounts, "_servers", {}),
        ):
            for backend in ("kiro", "claude-code", "opencode"):
                provider = "openai" if backend == "opencode" else backend
                account = accounts.create("Verification", backend, provider)
                assert not accounts.account_status(account)["connected"], backend
                catalog = accounts.catalog(account["id"])["providers"]
                assert len(catalog) == 1 and catalog[0]["id"] == provider
                methods = catalog[0]["methods"]
                method = next(
                    (
                        i
                        for i, m in enumerate(methods)
                        if "headless" in m["label"].lower()
                    ),
                    0,
                )
                flow = accounts.authenticate(account["id"], provider, method, {})
                deadline = time.monotonic() + 25
                while (
                    not flow.get("url")
                    and flow["status"] == "pending"
                    and time.monotonic() < deadline
                ):
                    time.sleep(0.2)
                    flow = accounts.flow_status(account["id"], flow["id"])
                assert flow.get("url", "").startswith("https://"), (
                    backend,
                    flow["status"],
                    flow.get("instructions", ""),
                )
                assert flow["status"] == "pending", (backend, flow["status"])
                accounts.cancel(account["id"], flow["id"])
                assert (
                    accounts.flow_status(account["id"], flow["id"])["status"]
                    == "cancelled"
                )
                assert not accounts.account_status(account)["connected"]
                results[backend] = {
                    "isolated_credentials": True,
                    "oauth_started": True,
                    "oauth_cancelled": True,
                }
                if backend == "kiro":
                    for index, method in enumerate(methods):
                        if "social" not in method:
                            continue
                        flow = accounts.authenticate(account["id"], provider, index, {})
                        deadline = time.monotonic() + 25
                        while (
                            not flow.get("url")
                            and flow["status"] == "pending"
                            and time.monotonic() < deadline
                        ):
                            time.sleep(0.2)
                            flow = accounts.flow_status(account["id"], flow["id"])
                        assert flow.get("url", "").startswith("https://"), (
                            method["label"],
                            flow["status"],
                            flow.get("instructions", ""),
                        )
                        query = parse_qs(urlsplit(flow["url"]).query)
                        redirect = urlsplit(query["redirect_uri"][0])
                        assert (
                            redirect.scheme == "http"
                            and redirect.hostname in ("localhost", "127.0.0.1")
                            and redirect.port
                        )
                        assert query["state"]
                        accounts.cancel(account["id"], flow["id"])
                        results[backend][method["social"]] = (
                            "oauth_started_and_cancelled"
                        )
            accounts.close_servers()
            account_login.close_all()
    assert all(
        hashlib.sha256(path.read_bytes()).hexdigest() == digest
        for path, digest in before.items()
    )
    results["original_credentials_unchanged"] = True
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
