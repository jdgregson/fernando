import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import pexpect
import psutil


class RepositoryError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def directory():
    return Path(
        os.environ.get("FERNANDO_REPOSITORIES_DIR", "~/.ssh/fernando-repositories")
    ).expanduser()


def clone_directory():
    return Path(__file__).resolve().parents[2] / "data" / "repositories"


def remote_name(value):
    match = re.fullmatch(
        r"(?:git@github\.com:|ssh://git@github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?",
        value,
    )
    if not match or any(part in {".", ".."} for part in match[1].split("/")):
        raise RepositoryError(
            "Use a GitHub SSH URL: git@github.com:owner/repository.git"
        )
    return match[1]


def ssh_command(repository_id):
    home = directory() / repository_id
    return shlex.join(
        [
            "ssh",
            "-F",
            "/dev/null",
            "-o",
            "BatchMode=yes",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "IdentityAgent=" + str(home / "agent.sock"),
            "-i",
            str(home / "id_ed25519.pub"),
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ControlMaster=no",
            "-o",
            "ControlPath=none",
            "-o",
            "ForwardAgent=no",
            "-o",
            "ConnectTimeout=10",
        ]
    )


def agent_environment(repository_id):
    return {
        **os.environ,
        "LC_ALL": "C",
        "SSH_ASKPASS_REQUIRE": "never",
        "SSH_AUTH_SOCK": str(directory() / repository_id / "agent.sock"),
    }


def agent_keys(repository_id):
    result = subprocess.run(
        ["ssh-add", "-L"],
        env=agent_environment(repository_id),
        capture_output=True,
        text=True,
        timeout=5,
    )
    if result.returncode not in {0, 1, 2}:
        raise RepositoryError("Unable to inspect SSH agent", 502)
    return result


def user_service_environment():
    runtime = "/run/user/" + str(os.getuid())
    return {
        **os.environ,
        "XDG_RUNTIME_DIR": runtime,
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + runtime + "/bus",
    }


def start_agent(repository_id):
    socket_path = directory() / repository_id / "agent.sock"
    socket_path.unlink(missing_ok=True)
    if sys.platform != "linux":
        agent = subprocess.run(
            ["ssh-agent", "-a", str(socket_path), "-s"],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        return int(re.search(r"SSH_AGENT_PID=(\d+);", agent.stdout)[1])
    environment = user_service_environment()
    unit = "fernando-repository-" + repository_id + ".service"
    executable = shutil.which("ssh-agent")
    if not executable:
        raise RepositoryError("OpenSSH is required: ssh-agent")
    launched = subprocess.run(
        [
            "systemd-run",
            "--user",
            "--quiet",
            "--collect",
            "--unit=" + unit,
            "--property=Type=exec",
            "--property=StandardOutput=null",
            executable,
            "-D",
            "-a",
            str(socket_path),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if launched.returncode:
        raise RepositoryError(
            "Cannot start repository SSH agent: " + launched.stderr.strip(), 503
        )
    deadline = time.monotonic() + 5
    while agent_keys(repository_id).returncode == 2:
        if time.monotonic() >= deadline:
            subprocess.run(
                ["systemctl", "--user", "stop", unit],
                env=environment,
                check=True,
                timeout=10,
            )
            raise RepositoryError("SSH agent did not become ready", 503)
        time.sleep(0.02)
    result = subprocess.run(
        ["systemctl", "--user", "show", unit, "--property=MainPID", "--value"],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    return int(result.stdout.strip())


def interact(command, arguments, prompts, passphrase, env):
    executable = shutil.which(command)
    if not executable:
        raise RepositoryError("OpenSSH is required: " + command)
    with pexpect.spawn(
        executable, arguments, env=env, encoding="utf-8", timeout=20, echo=False
    ) as child:
        for prompt in prompts:
            if child.expect([prompt, pexpect.EOF]) == 1:
                break
            child.sendline(passphrase)
        result = (
            child.expect([pexpect.EOF, r"Bad passphrase, try again"])
            if child.isalive()
            else 0
        )
        if result == 1:
            raise RepositoryError("Incorrect key passphrase")
        child.close()
        if child.exitstatus != 0:
            raise RepositoryError(command + " failed", 502)


class Store:
    def __init__(self, database):
        self.db = database
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS repositories (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, remote TEXT NOT NULL UNIQUE,
                public_key TEXT, fingerprint TEXT, encrypted INTEGER,
                requested_by TEXT NOT NULL, created REAL NOT NULL,
                expires_at REAL, agent_pid INTEGER
            );
            CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, repository_id TEXT NOT NULL, chat_id TEXT NOT NULL,
                duration INTEGER NOT NULL, reason TEXT NOT NULL, created REAL NOT NULL,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY, at REAL NOT NULL, action TEXT NOT NULL,
                repository_id TEXT, chat_id TEXT, detail TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clones (
                id TEXT PRIMARY KEY, repository_id TEXT NOT NULL, destination TEXT NOT NULL,
                status TEXT NOT NULL, error TEXT, created REAL NOT NULL, finished REAL,
                owner_pid INTEGER NOT NULL, owner_started REAL NOT NULL
            );
        """)

    def audit(self, action, repository=None, chat="", detail=""):
        self.db.execute(
            "INSERT INTO audit(at,action,repository_id,chat_id,detail) VALUES(?,?,?,?,?)",
            (time.time(), action, repository, chat, detail),
        )

    def repository(self, repository_id):
        row = self.db.execute(
            "SELECT * FROM repositories WHERE id=?", (repository_id,)
        ).fetchone()
        if row is None:
            raise RepositoryError("Repository not found", 404)
        return dict(row)

    def public(self, row):
        result = dict(row)
        result.pop("requested_by", None)
        result.pop("agent_pid", None)
        result["unlocked"] = False
        if result["expires_at"] and result["expires_at"] > time.time():
            keys = agent_keys(result["id"])
            identity = result["public_key"].split()[:2]
            result["unlocked"] = keys.returncode == 0 and any(
                line.split()[:2] == identity for line in keys.stdout.splitlines()
            )
        if not result["unlocked"]:
            result["expires_at"] = None
        result["deploy_keys_url"] = (
            "https://github.com/" + remote_name(result["remote"]) + "/settings/keys"
        )
        return result

    def dispatch(self, action, data):
        chat = data.get("chat_id", "")
        if not isinstance(chat, str) or len(chat) > 128:
            raise RepositoryError("Invalid chat ID")
        if action == "list":
            self.refresh_clones()
            return {
                "repositories": [
                    self.public(row)
                    for row in self.db.execute(
                        "SELECT * FROM repositories ORDER BY created"
                    )
                ],
                "requests": [
                    dict(row)
                    for row in self.db.execute(
                        "SELECT * FROM requests WHERE status='pending' ORDER BY created"
                    )
                ],
                "clone_root": str(clone_directory()),
                "clones": [
                    dict(row)
                    for row in self.db.execute(
                        "SELECT id,repository_id,destination,status,error,created,finished FROM clones c WHERE id=(SELECT id FROM clones latest WHERE latest.repository_id=c.repository_id ORDER BY created DESC LIMIT 1)"
                    )
                ],
            }
        if action == "identify":
            return next(
                (
                    row["id"]
                    for row in self.db.execute("SELECT id FROM repositories")
                    if ssh_command(row["id"]) == data["ssh_command"]
                ),
                None,
            )
        if action == "create":
            remote = "git@github.com:" + remote_name(data["remote"]) + ".git"
            name = data.get("name") or remote_name(remote)
            if not isinstance(name, str) or not 1 <= len(name) <= 120:
                raise RepositoryError("Repository name must be 1 to 120 characters")
            if self.db.execute(
                "SELECT 1 FROM repositories WHERE remote=? COLLATE NOCASE", (remote,)
            ).fetchone():
                raise RepositoryError("Repository is already registered")
            repository_id = uuid.uuid4().hex
            self.db.execute(
                "INSERT INTO repositories VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    repository_id,
                    name,
                    remote,
                    None,
                    None,
                    None,
                    chat,
                    time.time(),
                    None,
                    None,
                ),
            )
            self.audit("repository_requested", repository_id, chat)
            return self.public(self.repository(repository_id))
        if action == "dismiss":
            self.db.execute(
                "UPDATE requests SET status='dismissed' WHERE id=?",
                (data["request_id"],),
            )
            self.audit("request_dismissed", detail=data["request_id"])
            return {"ok": True}
        repository = self.repository(data["repository_id"])
        repository_id = repository["id"]
        if action == "update":
            return self._update(repository, data)
        if action == "delete":
            return self._delete(repository)
        if action == "prepare_clone":
            return self._prepare_clone(repository, data)
        if action == "finish_clone":
            return self._finish_clone(repository_id, data)
        if action == "request_unlock":
            return self._request_unlock(repository_id, data, chat)
        if action == "generate":
            return self._generate_key(repository, data)
        if action == "unlock":
            return self._unlock(repository, data, chat)
        if action == "lock":
            self._clear_keys(repository_id)
            self.audit("locked", repository_id)
            return self.public(self.repository(repository_id))
        if action == "access":
            result = self.public(repository)
            if not result["unlocked"]:
                raise RepositoryError(
                    "Repository is locked. Use repositories_request_unlock.", 403
                )
            return result
        raise RepositoryError("Unknown repository action")

    def _require_idle_clone(self, repository_id, message):
        self.refresh_clones()
        if self.db.execute(
            "SELECT 1 FROM clones WHERE repository_id=? AND status='running'",
            (repository_id,),
        ).fetchone():
            raise RepositoryError(message, 409)

    def _clear_keys(self, repository_id):
        if agent_keys(repository_id).returncode != 2:
            subprocess.run(
                ["ssh-add", "-D"],
                env=agent_environment(repository_id),
                capture_output=True,
                check=True,
                timeout=5,
            )
        self.db.execute(
            "UPDATE repositories SET expires_at=NULL WHERE id=?", (repository_id,)
        )

    def _update(self, repository, data):
        repository_id = repository["id"]
        name = data.get("name", repository["name"])
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
            raise RepositoryError("Repository name must be 1 to 120 characters")
        remote = (
            "git@github.com:"
            + remote_name(data.get("remote", repository["remote"]))
            + ".git"
        )
        if self.db.execute(
            "SELECT 1 FROM repositories WHERE remote=? COLLATE NOCASE AND id<>?",
            (remote, repository_id),
        ).fetchone():
            raise RepositoryError("Repository is already registered")
        if remote != repository["remote"]:
            self._require_idle_clone(
                repository_id, "Wait for cloning to finish before changing the remote"
            )
            self._clear_keys(repository_id)
            self.db.execute(
                "UPDATE requests SET status='dismissed' WHERE repository_id=? AND status='pending'",
                (repository_id,),
            )
        self.db.execute(
            "UPDATE repositories SET name=?,remote=? WHERE id=?",
            (name.strip(), remote, repository_id),
        )
        self.audit(
            "repository_updated",
            repository_id,
            detail=json.dumps({"name": name.strip(), "remote": remote}),
        )
        return self.public(self.repository(repository_id))

    def _delete(self, repository):
        repository_id = repository["id"]
        home = directory() / repository_id
        self._require_idle_clone(
            repository_id, "Wait for cloning to finish before deleting this repository"
        )
        self._clear_keys(repository_id)
        if repository["agent_pid"]:
            try:
                process = psutil.Process(repository["agent_pid"])
                arguments = process.cmdline()
                if (
                    process.uids().real == os.getuid()
                    and process.name() == "ssh-agent"
                    and any(
                        flag == "-a" and value == str(home / "agent.sock")
                        for flag, value in zip(arguments, arguments[1:])
                    )
                ):
                    process.terminate()
                    process.wait(timeout=5)
            except psutil.NoSuchProcess:
                pass
        if home.exists():
            shutil.rmtree(home)
        self.db.execute("DELETE FROM requests WHERE repository_id=?", (repository_id,))
        self.db.execute("DELETE FROM clones WHERE repository_id=?", (repository_id,))
        self.db.execute("DELETE FROM repositories WHERE id=?", (repository_id,))
        self.audit("repository_deleted", repository_id, detail=repository["remote"])
        return {"deleted": True, "checkout_preserved": True}

    def _prepare_clone(self, repository, data):
        repository_id = repository["id"]
        if not self.public(repository)["unlocked"]:
            raise RepositoryError("Unlock this repository before cloning it", 403)
        folder = data.get("folder", "")
        if (
            not isinstance(folder, str)
            or not folder
            or folder in {".", ".."}
            or "/" in folder
            or "\\" in folder
            or len(folder.encode()) > 200
            or any(ord(char) < 32 for char in folder)
        ):
            raise RepositoryError("Enter a folder name, not a path")
        self._require_idle_clone(
            repository_id, "This repository is already being cloned"
        )
        root = clone_directory()
        root.mkdir(mode=0o755, parents=True, exist_ok=True)
        destination = root / folder
        try:
            destination.mkdir(mode=0o755)
        except FileExistsError:
            raise RepositoryError(
                "A file or folder already exists at " + str(destination), 409
            )
        job_id = uuid.uuid4().hex
        self.db.execute(
            "INSERT INTO clones VALUES(?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                repository_id,
                str(destination),
                "running",
                None,
                time.time(),
                None,
                os.getpid(),
                psutil.Process().create_time(),
            ),
        )
        self.audit("clone_started", repository_id, detail=str(destination))
        return {
            "id": job_id,
            "repository_id": repository_id,
            "destination": str(destination),
            "status": "running",
            "remote": repository["remote"],
        }

    def _finish_clone(self, repository_id, data):
        self.db.execute(
            "UPDATE clones SET status=?,error=?,finished=? WHERE id=? AND repository_id=? AND status='running'",
            (data["status"], data.get("error"), time.time(), data["id"], repository_id),
        )
        self.audit("clone_" + data["status"], repository_id, detail=data["id"])
        return {"ok": True}

    def _request_unlock(self, repository_id, data, chat):
        duration = self.duration(data)
        reason = data.get("reason", "")
        if not isinstance(reason, str) or len(reason) > 1000:
            raise RepositoryError("Reason must be at most 1000 characters")
        request_id = uuid.uuid4().hex
        self.db.execute(
            "INSERT INTO requests VALUES(?,?,?,?,?,?,?)",
            (request_id, repository_id, chat, duration, reason, time.time(), "pending"),
        )
        self.audit("unlock_requested", repository_id, chat, str(duration))
        return {
            "request_id": request_id,
            "status": "pending",
            "repository_id": repository_id,
        }

    def _generate_key(self, repository, data):
        repository_id = repository["id"]
        home = directory() / repository_id
        if repository["public_key"] or home.exists():
            raise RepositoryError("This repository already has key files")
        password = self.password(data)
        with tempfile.TemporaryDirectory(
            prefix=".keygen-", dir=directory()
        ) as temporary:
            key = Path(temporary) / "id_ed25519"
            interact(
                "ssh-keygen",
                [
                    "-q",
                    "-t",
                    "ed25519",
                    "-f",
                    str(key),
                    "-C",
                    "fernando-" + repository_id,
                ],
                [r"Enter passphrase .*: ", r"Enter same passphrase again: "],
                password,
                {**os.environ, "LC_ALL": "C", "SSH_ASKPASS_REQUIRE": "never"},
            )
            public_key = key.with_suffix(".pub").read_text().strip()
            fingerprint = subprocess.run(
                ["ssh-keygen", "-lf", str(key.with_suffix(".pub"))],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            ).stdout.split()[1]
            os.rename(temporary, home)
        self.db.execute(
            "UPDATE repositories SET public_key=?,fingerprint=?,encrypted=? WHERE id=?",
            (public_key, fingerprint, bool(password), repository_id),
        )
        self.audit("key_generated", repository_id, repository["requested_by"])
        return self.public(self.repository(repository_id))

    def _unlock(self, repository, data, chat):
        repository_id = repository["id"]
        home = directory() / repository_id
        if not repository["public_key"]:
            raise RepositoryError("Create the repository key first")
        duration = self.duration(data)
        password = self.password(data, allow_empty=True)
        if data.get("request_id"):
            pending = self.db.execute(
                "SELECT * FROM requests WHERE id=? AND repository_id=? AND status='pending'",
                (data["request_id"], repository_id),
            ).fetchone()
            if pending is None:
                raise RepositoryError("Unlock request is no longer pending")
            chat = pending["chat_id"]
        if agent_keys(repository_id).returncode == 2:
            pid = start_agent(repository_id)
            self.db.execute(
                "UPDATE repositories SET agent_pid=? WHERE id=?", (pid, repository_id)
            )
        interact(
            "ssh-add",
            ["-t", str(duration), str(home / "id_ed25519")],
            [r"Enter passphrase for .*: "],
            password,
            agent_environment(repository_id),
        )
        self.db.execute(
            "UPDATE repositories SET expires_at=? WHERE id=?",
            (time.time() + duration, repository_id),
        )
        self.db.execute(
            "UPDATE requests SET status='approved' WHERE repository_id=? AND status='pending'",
            (repository_id,),
        )
        self.audit(
            "unlocked", repository_id, chat, json.dumps({"duration_seconds": duration})
        )
        return self.public(self.repository(repository_id))

    def duration(self, data):
        duration = data.get("duration_seconds", 3600)
        if type(duration) is not int or not 1 <= duration <= 86400:
            raise RepositoryError("Duration must be 1 to 86400 seconds")
        return duration

    def refresh_clones(self):
        for job in self.db.execute(
            "SELECT id,owner_pid,owner_started FROM clones WHERE status='running'"
        ).fetchall():
            try:
                alive = (
                    psutil.Process(job["owner_pid"]).create_time()
                    == job["owner_started"]
                )
            except psutil.NoSuchProcess:
                alive = False
            if not alive:
                self.db.execute(
                    "UPDATE clones SET status='interrupted',error=?,finished=? WHERE id=?",
                    (
                        "The application stopped during cloning. Files were retained for inspection.",
                        time.time(),
                        job["id"],
                    ),
                )

    def password(self, data, allow_empty=False):
        password = data.get("passphrase", "")
        if (
            not isinstance(password, str)
            or len(password.encode()) > 1024
            or any(ord(char) < 32 or ord(char) == 127 for char in password)
        ):
            raise RepositoryError(
                "Passphrases must be at most 1024 bytes and contain no control characters"
            )
        if not password and not (allow_empty or data.get("no_passphrase") is True):
            raise RepositoryError(
                "Enter a passphrase or explicitly choose No passphrase"
            )
        return password


def call(action, data=None):
    root = directory()
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.mkdir(mode=0o700, exist_ok=True)
    root.chmod(0o700)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        database = sqlite3.connect(root / "metadata.sqlite3")
        (root / "metadata.sqlite3").chmod(0o600)
        try:
            with database:
                return Store(database).dispatch(action, data or {})
        finally:
            database.close()


def git_access(repository_id):
    access = call("access", {"repository_id": repository_id})
    command = ssh_command(repository_id)
    return {
        "remote": access["remote"],
        "expires_at": access["expires_at"],
        "git_ssh_command": command,
        "configure_command": shlex.join(
            ["git", "config", "--local", "core.sshCommand", command]
        ),
        "clone_command": shlex.join(
            ["git", "clone", "--config", "core.sshCommand=" + command, access["remote"]]
        ),
    }


def clone_repository(data):
    job = call("prepare_clone", data)
    thread = threading.Thread(
        target=run_clone, args=(job,), name="repository-clone-" + job["id"], daemon=True
    )
    thread.start()
    return job


def run_clone(job):
    log = directory() / job["repository_id"] / ("clone-" + job["id"] + ".log")
    command = [
        "git",
        "clone",
        "--config",
        "core.sshCommand=" + ssh_command(job["repository_id"]),
        job["remote"],
        job["destination"],
    ]
    status = "failed"
    error = None
    try:
        with log.open("xb") as output:
            log.chmod(0o600)
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            )
            try:
                code = process.wait(timeout=600)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=10)
                code = -1
                error = "Cloning exceeded ten minutes and was stopped."
        if code == 0:
            status = "completed"
        elif error is None:
            with log.open("rb") as output:
                output.seek(max(0, log.stat().st_size - 4096))
                error = output.read().decode("utf-8", errors="replace").strip()
    except OSError as failure:
        error = str(failure)
    call("finish_clone", {**job, "status": status, "error": error})
