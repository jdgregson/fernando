import sqlite3
from contextlib import closing
from pathlib import Path


DATABASE = Path.home() / ".local/share/fernando/quota-history.sqlite3"


def _connect():
    DATABASE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    DATABASE.touch(mode=0o600, exist_ok=True)
    return sqlite3.connect(DATABASE)


def record_turn(profile_id, chat_id, session_id, started_at):
    with closing(_connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS turn_history (
            id INTEGER PRIMARY KEY, profile_id TEXT NOT NULL,
            chat_id TEXT NOT NULL, session_id TEXT NOT NULL, started_at REAL NOT NULL
        )""")
        db.execute(
            "CREATE INDEX IF NOT EXISTS turn_session ON turn_history(session_id, started_at)"
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS turn_profile ON turn_history(profile_id, started_at)"
        )
        db.execute(
            "INSERT INTO turn_history(profile_id, chat_id, session_id, started_at) VALUES (?, ?, ?, ?)",
            (profile_id, chat_id, session_id, started_at),
        )


def initialize(db):
    db.execute("BEGIN IMMEDIATE")
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS quota_history (
            profile_id TEXT NOT NULL, fetched_at REAL NOT NULL,
            window_index INTEGER NOT NULL, email TEXT, plan_type TEXT,
            label TEXT NOT NULL, used_percent REAL NOT NULL, reset_at INTEGER,
            last_confirmed_at REAL, previous_confirmed_at REAL,
            PRIMARY KEY (profile_id, fetched_at, window_index)
        ) WITHOUT ROWID""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(quota_history)")}
        if "last_confirmed_at" not in columns:
            db.execute("ALTER TABLE quota_history ADD COLUMN last_confirmed_at REAL")
            db.execute(
                "ALTER TABLE quota_history ADD COLUMN previous_confirmed_at REAL"
            )
        db.execute(
            "CREATE INDEX IF NOT EXISTS quota_series ON quota_history(profile_id, label, fetched_at)"
        )


def record(profile_id, result):
    ts = result["fetched_at"]
    with closing(_connect()) as db, db:
        initialize(db)
        db.execute("BEGIN IMMEDIATE")
        for index, window in enumerate(result["windows"]):
            label = window["label"]
            used = window["used_percent"]
            prior = db.execute(
                """SELECT fetched_at, window_index, used_percent, last_confirmed_at
                FROM quota_history WHERE profile_id=? AND label=?
                ORDER BY fetched_at DESC LIMIT 1""",
                (profile_id, label),
            ).fetchone()
            if prior:
                first, idx, value, confirmed = prior
                if ts <= (confirmed if confirmed is not None else first):
                    continue
                if used == value:
                    db.execute(
                        """UPDATE quota_history SET last_confirmed_at=?
                        WHERE profile_id=? AND fetched_at=? AND window_index=?""",
                        (ts, profile_id, first, idx),
                    )
                    continue
            db.execute(
                """INSERT INTO quota_history
                (profile_id,fetched_at,window_index,email,plan_type,label,used_percent,
                 reset_at,last_confirmed_at,previous_confirmed_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    profile_id,
                    ts,
                    index,
                    result["email"],
                    result["plan_type"],
                    label,
                    used,
                    window["reset_at"],
                    ts,
                    prior[3] if prior else None,
                ),
            )
