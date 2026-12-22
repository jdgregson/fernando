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


def record(profile_id, result):
    with closing(_connect()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS quota_history (
            profile_id TEXT NOT NULL, fetched_at REAL NOT NULL,
            window_index INTEGER NOT NULL, email TEXT, plan_type TEXT,
            label TEXT NOT NULL, used_percent REAL NOT NULL, reset_at INTEGER,
            PRIMARY KEY (profile_id, fetched_at, window_index)
        ) WITHOUT ROWID""")
        db.executemany(
            "INSERT INTO quota_history VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    profile_id,
                    result["fetched_at"],
                    index,
                    result["email"],
                    result["plan_type"],
                    window["label"],
                    window["used_percent"],
                    window["reset_at"],
                )
                for index, window in enumerate(result["windows"])
            ],
        )
