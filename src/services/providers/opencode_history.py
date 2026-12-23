import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path


def _validate_part(old, new):
    if old["type"] == "text" and isinstance(new.get("text"), str):
        if old | {"text": new["text"]} == new:
            return
    if old["type"] == "tool" and old["state"]["status"] == "completed":
        state = new["state"]
        if not isinstance(state["input"], dict) or not isinstance(
            state["content"], list
        ):
            raise ValueError("Invalid tool payload")
        for a, b in zip(old["state"]["content"], state["content"], strict=True):
            if a != b and (
                a["type"] != "text"
                or not isinstance(b.get("text"), str)
                or a | {"text": b["text"]} != b
            ):
                raise ValueError("Invalid tool output edit")
        allowed = old["state"] | {"input": state["input"], "content": state["content"]}
        if old | {"state": allowed} == new:
            return
    raise ValueError("Unsupported OpenCode part edit")


def _edit_message(db, sid, old, new, now):
    mid = old["id"]
    row = db.execute(
        "SELECT type,data,time_created FROM session_message WHERE session_id=? AND id=?",
        (sid, mid),
    ).fetchone()
    if not row or row[0] != old["type"]:
        raise ValueError("OpenCode message no longer matches")
    data = json.loads(row[1])
    if row[0] == "user":
        if (
            data["text"] != old["text"]
            or not isinstance(new["text"], str)
            or old | {"text": new["text"]} != new
        ):
            raise ValueError("Invalid or stale user edit")
        data["text"] = new["text"]
    elif row[0] == "assistant" and old | {"content": new["content"]} == new:
        stored = db.execute(
            "SELECT ordinal,data FROM session_part WHERE session_id=? AND message_id=? ORDER BY ordinal",
            (sid, mid),
        ).fetchall()
        inline = data.get("content")
        if inline and stored:
            raise ValueError("Ambiguous OpenCode message storage")
        if stored:
            inline = None
        data["content"] = []
        parts = (
            inline if inline is not None else [json.loads(value) for _, value in stored]
        )
        if parts != old["content"]:
            raise ValueError("Stale assistant edit")
        for index, (a, b) in enumerate(zip(parts, new["content"], strict=True)):
            if a != b:
                _validate_part(a, b)
            payload = json.dumps(b, allow_nan=False)
            if inline is not None:
                call_id = b["id"] if b["type"] == "tool" else None
                db.execute(
                    "INSERT INTO session_part(message_id,session_id,ordinal,type,call_id,time_created,time_updated,data) VALUES (?,?,?,?,?,?,?,?)",
                    (mid, sid, index, b["type"], call_id, row[2], now, payload),
                )
            elif a != b:
                db.execute(
                    "UPDATE session_part SET data=?,time_updated=? WHERE session_id=? AND message_id=? AND ordinal=?",
                    (payload, now, sid, mid, stored[index][0]),
                )
    else:
        raise ValueError("Unsupported OpenCode message edit")
    db.execute(
        "UPDATE session_message SET data=?,time_updated=? WHERE session_id=? AND id=?",
        (json.dumps(data), now, sid, mid),
    )


def patch_unloaded_history(database, sid, before, after):
    uri = Path(database).resolve(strict=True).as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        now = time.time_ns() // 1_000_000
        changed = 0
        for old, new in zip(before, after, strict=True):
            if old != new:
                _edit_message(db, sid, old, new, now)
                changed += 1
        if changed:
            db.execute("UPDATE session_v2 SET time_updated=? WHERE id=?", (now, sid))
        return changed
