import atexit
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import threading
import time

from src.services import provider_profiles as accounts
from src.services.providers import get_provider


_logins = {}
_lock = threading.RLock()
_ansi = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


class Login:
    def __init__(self, account, command):
        self.account = account
        self.lock = threading.RLock()
        self.flow = {
            "id": secrets.token_hex(16),
            "status": "pending",
            "method": "code" if account["backend"] == "claude-code" else "auto",
            "url": "",
            "instructions": (
                "Open the authorization page, then paste the authorization code here if one is shown."
                if account["backend"] == "claude-code"
                else "Open the authorization page to sign in."
            ),
        }
        env = accounts.cli_environment(account["id"])
        launcher = Path(__file__).resolve().parents[2] / "scripts/account-browser"
        directory = accounts.ROOT / account["id"]
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.url_path = directory / ("authorization-" + self.flow["id"])
        env.update(
            BROWSER=str(launcher / "xdg-open"),
            PATH=str(launcher) + os.pathsep + env.get("PATH", os.defpath),
            FERNANDO_AUTH_URL_FILE=str(self.url_path),
            NO_COLOR="1",
        )
        self.proc = subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.timer = threading.Timer(600, self.expire)
        self.timer.daemon = True
        self.timer.start()
        threading.Thread(target=self.read, daemon=True).start()
        threading.Thread(target=self.read_url, daemon=True).start()

    def read_url(self):
        while self.proc.poll() is None:
            with self.lock:
                if self.url_path.exists():
                    url = self.url_path.read_text().strip()
                    if url:
                        self.flow["url"] = url
                        return
            time.sleep(0.1)

    def read(self):
        text = ""
        with self.proc.stdout:
            while chunk := os.read(self.proc.stdout.fileno(), 4096):
                text = (text + chunk.decode("utf-8", errors="replace"))[-16000:]
                clean = _ansi.sub("", text).replace("\r", "")
                with self.lock:
                    code = re.search(r"\b[A-Z0-9]{4}-[A-Z0-9]{4}\b", clean)
                    if code and self.account["backend"] == "kiro":
                        self.flow["instructions"] = (
                            "Open the authorization page and enter code "
                            + code[0]
                            + "."
                        )
                    urls = re.findall(r"https://[^\s\x1b<>]+", clean)
                    links = [
                        url
                        for url in urls
                        if any(
                            part in url
                            for part in (
                                "oauth",
                                "authorize",
                                "device",
                                "signin",
                                "activate",
                            )
                        )
                    ]
                    if links:
                        self.flow["url"] = links[-1]
        result = self.proc.wait()
        self.timer.cancel()
        with self.lock:
            if self.flow["status"] == "pending":
                if result == 0 and accounts.account_status(self.account)["connected"]:
                    self.flow["status"] = "complete"
                    accounts.reload_agents(self.account["id"])
                else:
                    self.flow.update(
                        status="failed",
                        error="Sign-in did not complete. Start sign-in again.",
                    )
        self.proc.stdin.close()
        with self.lock:
            self.url_path.unlink(missing_ok=True)

    def close(self):
        self.timer.cancel()
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)
                self.proc.wait(timeout=5)
        with self.lock:
            self.url_path.unlink(missing_ok=True)

    def expire(self):
        with self.lock:
            if self.flow["status"] == "pending":
                self.flow.update(
                    status="failed", error="Sign-in expired. Start sign-in again."
                )
        self.close()


def start(account, method, inputs):
    methods = accounts.catalog(account["id"])["providers"][0]["methods"]
    if type(method) is not int or not 0 <= method < len(methods):
        raise ValueError("Select a supported sign-in method")
    if not isinstance(inputs, dict) or any(
        not isinstance(v, str) for v in inputs.values()
    ):
        raise ValueError("Authentication inputs must be strings")
    selected = methods[method]
    provider = get_provider(account["backend"])
    if account["backend"] == "kiro":
        command = [provider.executable, "login"]
        if "social" in selected:
            command.extend(["--social", selected["social"]])
        else:
            command.extend(["--use-device-flow", "--license", selected["license"]])
        if selected.get("license") == "pro":
            if not inputs.get("identity_provider", "").startswith(
                "https://"
            ) or not inputs.get("region"):
                raise ValueError(
                    "Identity Center requires an HTTPS start URL and region"
                )
            command.extend(
                [
                    "--identity-provider",
                    inputs["identity_provider"],
                    "--region",
                    inputs["region"],
                ]
            )
    else:
        command = [
            provider.cli_executable,
            "auth",
            "login",
            "--console" if selected.get("console") else "--claudeai",
        ]
    with _lock:
        previous = _logins.get(account["id"])
        if previous and previous.flow["status"] == "pending":
            raise ValueError("Sign-in is already in progress for this account")
        login = Login(account, command)
        _logins[account["id"]] = login
    deadline = time.monotonic() + 2
    while (
        time.monotonic() < deadline
        and not login.flow["url"]
        and login.flow["status"] == "pending"
    ):
        time.sleep(0.05)
    return status(account["id"], login.flow["id"])


def matching(account_id, flow_id):
    login = _logins.get(account_id)
    if not login or login.flow["id"] != flow_id:
        raise ValueError("Sign-in expired; start again")
    return login


def status(account_id, flow_id):
    login = matching(account_id, flow_id)
    with login.lock:
        return dict(login.flow)


def submit(account_id, flow_id, code):
    login = matching(account_id, flow_id)
    with login.lock:
        if login.flow["status"] != "pending" or login.flow["method"] != "code":
            raise ValueError("No pending authorization-code login")
        if (
            not isinstance(code, str)
            or not code.strip()
            or "\n" in code
            or "\r" in code
        ):
            raise ValueError("Enter the authorization code")
        login.proc.stdin.write((code.strip() + "\n").encode())
        login.proc.stdin.flush()


def cancel(account_id, flow_id):
    login = matching(account_id, flow_id)
    with login.lock:
        if login.flow["status"] != "pending":
            return
        login.flow["status"] = "cancelled"
    login.close()


def close_all():
    for login in list(_logins.values()):
        login.close()


atexit.register(close_all)
