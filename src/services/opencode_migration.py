import json
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path

from src.services import provider_profiles as profiles


def assignments(records):
    owners = {}
    for record in records:
        if not isinstance(record, dict) or record.get("backend") != "opencode":
            continue
        sid = record.get("acp_id")
        if not sid:
            continue
        owner = profiles.current_account(
            profiles.stored_account(record), "opencode", record.get("model")
        )["id"]
        if owners.setdefault(sid, owner) != owner:
            raise ValueError("Conflicting saved accounts for OpenCode session " + sid)
    return owners


def migrate_source(database, env):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(env["OPENCODE_DB"])) as snapshot:
            source.backup(snapshot)
            expected = {row[0] for row in snapshot.execute("SELECT id FROM session")}
    return expected


def wait_for_history(source, expected, database):
    deadline = time.monotonic() + 1800
    while True:
        status = source.request("GET", "/api/experimental/migration/v1")["status"]
        if status == "completed":
            break
        if status == "failed" or time.monotonic() >= deadline:
            raise RuntimeError("OpenCode migration incomplete: " + status)
        time.sleep(1)
    with closing(sqlite3.connect(Path(database).as_uri() + "?mode=ro", uri=True)) as db:
        parents = dict(db.execute("SELECT id,parent_id FROM session_v2"))
    if expected - parents.keys():
        raise RuntimeError("OpenCode skipped native session IDs")
    return parents


def import_order(sessions, parents):
    ordered = {}
    for sid in sorted(sessions):
        chain = []
        while sid and sid not in ordered:
            if sid in chain or sid not in parents:
                raise ValueError("Invalid native session ancestry")
            chain.append(sid)
            sid = parents[sid]
        ordered.update(dict.fromkeys(reversed(chain)))
    return list(ordered)


def provision(source, root, account, sessions):
    env = profiles.opencode_environment(root, account["id"])
    auth = Path(account["data_home"]) / "opencode/auth.json"
    integration = account["provider"]
    saved = json.loads(auth.read_text()) if auth.exists() else {}
    imported = Path(env["XDG_DATA_HOME"]) / "opencode/auth.json"
    if integration in saved:
        profiles._write(imported, {integration: saved[integration]})
    with closing(profiles.ProfileServer(account["id"], migration_env=env)) as target:
        active = {
            c["integrationID"]
            for c in target.request("GET", "/api/credential")["data"]
            if c["active"]
        }
        if active != {integration}.intersection(saved):
            raise RuntimeError(
                "OpenCode credential migration mismatch for " + account["id"]
            )
        for sid in sessions:
            profiles.copy_opencode_session(source, target, sid)
    imported.unlink(missing_ok=True)


def prepare(records):
    destination = profiles.ROOT / "opencode-v2"
    if destination.exists():
        raise FileExistsError(destination)
    registry = profiles.registry()
    owners = assignments(records)
    accounts = [p for p in registry["profiles"] if p["backend"] == "opencode"]
    with tempfile.TemporaryDirectory(dir=profiles.ROOT) as work:
        staging = Path(work) / "accounts"
        staging.mkdir(mode=0o700)
        env = profiles.opencode_environment(Path(work), "source")
        Path(env["XDG_DATA_HOME"]).mkdir(parents=True, mode=0o700)
        database = Path(registry["database"])
        expected = migrate_source(database, env) if database.exists() else set()
        if owners.keys() - expected:
            raise RuntimeError("Missing native histories for saved OpenCode chats")
        with closing(profiles.ProfileServer("source", migration_env=env)) as source:
            parents = (
                wait_for_history(source, expected, env["OPENCODE_DB"])
                if expected
                else {}
            )
            for sid in import_order(parents, parents):
                if sid not in owners and parents[sid] in owners:
                    owners[sid] = owners[parents[sid]]
            for account in accounts:
                sessions = {
                    sid for sid, owner in owners.items() if owner == account["id"]
                }
                provision(source, staging, account, import_order(sessions, parents))
        staging.rename(destination)
    return len(owners)


def initialize_runtime():
    from agent_backends import OPENCODE_VERSION, enabled, executable
    from src.services.acp import SESSIONS_FILE, ARCHIVED_FILE

    if not enabled("opencode"):
        return
    version = subprocess.check_output(
        [executable("opencode"), "--version"], text=True, timeout=15
    ).strip()
    if version != f"opencode v{OPENCODE_VERSION}":
        raise RuntimeError(f"Expected OpenCode {OPENCODE_VERSION}, found {version}")
    if (profiles.ROOT / "opencode-v2").is_dir():
        return
    records = []
    for path in (Path(SESSIONS_FILE), Path(ARCHIVED_FILE)):
        if path.exists():
            records.extend(json.loads(path.read_text()).values())
    prepare(records)
