import json
import re
import sqlite3
import time
from bisect import bisect_right
from contextlib import ExitStack, closing
from pathlib import Path

from src.services import (
    acp,
    chat_cache,
    chat_history,
    groups,
    provider_profiles,
    quota_history,
)


DATABASE = quota_history.DATABASE.with_name("metrics.sqlite3")


def readonly(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def sessions():
    return acp._load_archived_map() | acp._load_sessions_map()


def tokens(cached, fresh, writes, output, reasoning):
    return {
        "requests": 1,
        "input": cached + fresh,
        "cached": cached,
        "fresh": fresh,
        "writes": writes,
        "output": output,
        "reasoning": reasoning,
        "total": cached + fresh + output + (reasoning or 0),
    }


def opencode_rows(db, session, events, *, fork_start=None):
    matched = chat_cache.comparisons(db, session, events)["turns"]
    forecasts = {
        turn["completed"]: turn["predicted"]
        for turn in matched.values()
        if "predicted" in turn and "actual" in turn
    }
    previous = None
    last_end = None
    pending = None
    for row in db.execute(
        """SELECT id, time_created, type, data->>'$.time.completed',
        data->>'$.time.firstToken', data->>'$.model.providerID', data->>'$.model.id',
        data->>'$.model.variant', data->>'$.native.serviceTier', data->>'$.native.responseId',
        data->>'$.tokens.cache.read', data->>'$.tokens.input', data->>'$.tokens.cache.write',
        data->>'$.tokens.output', data->>'$.tokens.reasoning', data->>'$.error.type',
        data->>'$.reason', data->>'$.status'
        FROM session_message WHERE session_id=? AND
        ((type='assistant' AND data->>'$.time.completed' IS NOT NULL)
        OR (type='compaction' AND data->>'$.status' IN ('completed','failed','cancelled')))
        ORDER BY time_created,id""",
        (session,),
    ):
        (
            message_id,
            start,
            kind,
            end,
            first,
            provider,
            model,
            variant,
            tier,
            response_id,
            cached,
            raw,
            writes,
            output,
            reasoning,
            error,
            reason,
            status,
        ) = row
        if fork_start is not None and start < fork_start:
            continue
        values = {"requests": 1}
        if None not in (cached, raw, writes, output):
            values = tokens(cached, raw + writes, writes, output, reasoning)
            values["requestContext"] = values["input"]
            if kind == "assistant" and end in forecasts:
                values.update(predicted=forecasts[end], observed=cached)
        else:
            values["missingUsage"] = 1
        if last_end is not None and start >= last_end:
            values["requestGap"] = start - last_end
        if first and first >= start:
            values["first"] = first - start
        if end is not None and end >= start:
            values["latency"] = end - start
        last_end = end
        if error == "aborted" or status == "cancelled":
            values["aborted"] = 1
        elif error or status == "failed":
            values["errors"] = 1
        values["_request"] = dict(
            id=message_id,
            session=session,
            response=response_id,
            provider=provider,
            kind=kind,
            completed=end,
            effort=variant,
            tier=tier,
            status=status,
            error=error,
            compaction=reason if kind == "compaction" else None,
        )
        name = f"{provider}/{model}" if provider and model else None
        if pending:
            if kind == "assistant" and "input" in values:
                pending[3]["afterCompaction"] = values["input"]
            yield pending
            pending = None
        if kind == "compaction":
            values["compactions"] = 1
            if reason in ("manual", "auto"):
                values[reason + "Compactions"] = 1
            for key in ("total", "cached", "fresh", "output", "reasoning"):
                if values.get(key) is not None:
                    values["compaction" + key.title()] = values[key]
            if previous is not None:
                values["beforeCompaction"] = previous
            if status == "completed":
                pending = (start, name, "", values)
                continue
        else:
            previous = values.get("input")
        yield start, name, "", values
    if pending:
        yield pending


def history_rows(events):
    messages = {}
    calls = {}
    requests = {}
    prompt = None
    turn_number = 0
    for event in events:
        ts = round(event["ts"] * 1000)
        model = event.get("model")
        update = (event.get("params") or {}).get("update") or {}
        kind = event.get("type") or update.get("sessionUpdate")
        if kind in ("user_prompt", "continuation", "agent_message"):
            prompt = ts
            turn_number += 1
            if kind == "user_prompt":
                text = event.get("text") or ""
                if event.get("error_retry"):
                    yield ts, model, "", {"retryPrompts": 1}
                    continue
                yield (
                    ts,
                    model,
                    "",
                    {
                        "sent": 1,
                        "sentChars": len(text),
                        "sentBytes": len(text.encode()),
                    },
                )
            else:
                yield ts, model, "", {"resumes": 1}
        elif kind == "agent_message_chunk":
            text = (update.get("content") or {}).get("text")
            if text:
                key = update.get("messageId") or (turn_number, len(calls))
                values = messages.setdefault(
                    key,
                    (ts, model, "", {"received": 1, "replyChars": 0, "replyBytes": 0}),
                )[3]
                values["replyChars"] += len(text)
                values["replyBytes"] += len(text.encode())
        elif kind in ("tool_call", "tool_call_update"):
            key = update.get("toolCallId")
            if not key:
                continue
            if kind == "tool_call" and key not in calls:
                name = update.get("name") or update.get("kind") or "Unknown"
                calls[key] = [ts, model, name, {"calls": 1}]
            if key not in calls:
                continue
            call = calls[key]
            payload = update.get("rawInput")
            if call[2].endswith("call_tool") and isinstance(payload, dict):
                name = payload.get("name")
                if isinstance(name, str) and re.fullmatch(r"[\w.-]{1,128}", name):
                    call[2] = name
            if update.get("status") in ("completed", "failed"):
                call[3]["toolTime"] = ts - call[0]
                call[3]["failures"] = int(update["status"] == "failed")
                if "content" in update:
                    call[3]["toolBytes"] = len(
                        json.dumps(update["content"], ensure_ascii=False).encode()
                    )
        elif kind == "prompt_cancelled":
            yield ts, model, "", {"cancelled": 1}
        elif kind == "claude_usage":
            requests[event["request"]] = (
                ts,
                model,
                "",
                tokens(
                    event["cached"],
                    event["fresh"],
                    event["written"],
                    event["output"],
                    None,
                ),
            )
        elif kind == "usage_update":
            context = chat_history.context_token_count(update)
            if context:
                values = {"context": context}
                if update.get("size"):
                    values["utilization"] = 100 * context / update["size"]
                yield ts, model, "", values
            if event.get("backend") == "bedrock" and update.get("usage"):
                usage = update["usage"]
                writes = usage["cacheCreationInputTokens"]
                requests[event["event_id"]] = (
                    ts,
                    model,
                    "",
                    tokens(
                        usage["cacheReadInputTokens"],
                        usage["inputTokens"] + writes,
                        writes,
                        usage["outputTokens"],
                        None,
                    ),
                )
        if (event.get("result") or {}).get("stopReason") and prompt is not None:
            yield ts, model, "", {"duration": ts - prompt}
            prompt = None
    if requests:
        turns = chat_cache.request_metrics(events)["turns"]
        models = {r[0]: r[1] for r in requests.values()}
        for turn in turns.values():
            if "actual" in turn and "predicted" in turn:
                yield (
                    turn["completed"],
                    models.get(turn["completed"]),
                    "",
                    {"observed": turn["actual"], "predicted": turn["predicted"]},
                )
    yield from requests.values()
    yield from calls.values()
    yield from messages.values()


def quota_rows(table, start=None, end=None):
    if not quota_history.DATABASE.exists():
        return []
    with readonly(quota_history.DATABASE) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone():
            return []
        if table == "turn_history":
            return db.execute(
                "SELECT chat_id, started_at, profile_id FROM turn_history ORDER BY started_at"
            ).fetchall()
        return db.execute(
            """SELECT profile_id, fetched_at, label, used_percent, reset_at
            FROM quota_history WHERE fetched_at>=:start AND fetched_at<:end
            UNION ALL
            SELECT profile_id, max(fetched_at), label, used_percent, reset_at
            FROM quota_history WHERE label='7d' AND fetched_at<:start
            GROUP BY profile_id ORDER BY fetched_at""",
            {"start": start / 1000, "end": end / 1000},
        ).fetchall()


def source_sessions(providers):
    stored = sessions()
    by_session = {
        info["acp_id"]: chat for chat, info in stored.items() if info.get("acp_id")
    }
    records = {}
    for account, provider in providers.items():
        for session, modified, fork_start in provider.execute(
            """SELECT s.id, max(m.time_updated), CASE WHEN s.fork_session_id IS NOT NULL THEN s.time_created END
            FROM session_v2 s JOIN session_message m ON m.session_id=s.id
            WHERE m.type IN ('assistant','compaction') GROUP BY s.id"""
        ):
            chat = by_session.get(session)
            if chat is None:
                yield (
                    "provider:" + session,
                    "",
                    {"acp_id": session},
                    account,
                    modified,
                    fork_start,
                )
            elif (
                chat not in records
                or provider_profiles.stored_account(stored[chat]) == account
            ):
                records[chat] = account, modified, fork_start
    for chat, info in stored.items():
        account, modified, fork_start = records.get(
            chat, (provider_profiles.stored_account(info), None, None)
        )
        yield chat, chat, info, account, modified, fork_start


def collect():
    DATABASE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not DATABASE.exists():
        DATABASE.touch(mode=0o600)
    turns = {}
    for chat, ts, account in quota_rows("turn_history"):
        turns.setdefault(chat, []).append((round(ts * 1000), account))
    with ExitStack() as stack:
        db = stack.enter_context(closing(sqlite3.connect(DATABASE)))
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS sources(chat TEXT PRIMARY KEY, stamp TEXT);
            CREATE TABLE IF NOT EXISTS samples(chat TEXT, ts INTEGER, account TEXT, model TEXT, tool TEXT, metrics TEXT);
            CREATE INDEX IF NOT EXISTS samples_ts ON samples(ts);
            CREATE INDEX IF NOT EXISTS samples_chat ON samples(chat);
            CREATE UNIQUE INDEX IF NOT EXISTS samples_message ON samples(json_extract(metrics,'$._request.id'))
                WHERE json_extract(metrics,'$._request.id') IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS samples_response ON samples(
                json_extract(metrics,'$._request.provider'),json_extract(metrics,'$._request.response'))
                WHERE json_extract(metrics,'$._request.response') IS NOT NULL;
            CREATE VIEW IF NOT EXISTS inference_requests AS
                SELECT chat,account,model,ts AS started_ms,metrics->>'$._request.completed' AS completed_ms,
                       metrics->>'$._request.id' AS message_id, metrics->>'$._request.session' AS session_id,
                       metrics->>'$._request.response' AS response_id, metrics->>'$._request.kind' AS kind,
                       metrics->>'$._request.effort' AS effort, metrics->>'$._request.tier' AS service_tier,
                       metrics->>'$._request.compaction' AS compaction, metrics->>'$._request.status' AS status,
                       metrics->>'$._request.error' AS error, json_remove(metrics,'$._request') AS usage
                FROM samples WHERE json_extract(metrics,'$._request.id') IS NOT NULL;
            CREATE TABLE IF NOT EXISTS refresh(id INTEGER PRIMARY KEY, ts INTEGER);
        """)
        sources = dict(db.execute("SELECT chat,stamp FROM sources"))
        providers = {}
        for account in provider_profiles.registry()["profiles"]:
            if account["backend"] != "opencode":
                continue
            path = Path(provider_profiles.environment(account["id"])["OPENCODE_DB"])
            if path.is_file():
                providers[account["id"]] = stack.enter_context(readonly(path))
        for source, chat, info, account, modified, fork_start in source_sessions(
            providers
        ):
            path = chat_history.path_for(chat) if chat else None
            session = info.get("acp_id")
            with chat_history.lock:
                local = path is not None and path.is_file()
                if not local and modified is None:
                    continue
                signature = [
                    path.stat().st_mtime_ns if local else None,
                    session,
                    account,
                    info.get("archived_at"),
                ]
                if modified is not None:
                    signature.append(modified)
                stamp = json.dumps(signature)
                if sources.get(source) == stamp:
                    continue
                data = path.read_bytes() if local else b""
            events = []
            for line in data.splitlines():
                if b'"ts"' in line:
                    event = json.loads(line)
                    if isinstance(event.get("ts"), (int, float)):
                        events.append(event)
            del data
            timeline = turns.get(chat, [])
            rows = list(history_rows(events))
            if modified is not None:
                rows.extend(
                    opencode_rows(
                        providers[account], session, events, fork_start=fork_start
                    )
                )
            for field, metric in (
                ("created_at", "created"),
                ("archived_at", "archived"),
            ):
                if info.get(field):
                    rows.append((round(info[field] * 1000), None, "", {metric: 1}))
            samples = []
            for ts, model, tool, values in rows:
                i = bisect_right(timeline, ts + 500, key=lambda item: item[0])
                owner = timeline[i - 1][1] if i else account
                samples.append(
                    (
                        chat,
                        ts,
                        owner,
                        model,
                        tool,
                        json.dumps(values, separators=(",", ":")),
                    )
                )
            with db:
                if local:
                    db.execute(
                        "DELETE FROM samples WHERE chat=? AND json_extract(metrics,'$._request.id') IS NULL",
                        (chat,),
                    )
                db.executemany(
                    """INSERT INTO samples VALUES (?,?,?,?,?,?)
                    ON CONFLICT(json_extract(metrics,'$._request.id'))
                    WHERE json_extract(metrics,'$._request.id') IS NOT NULL
                    DO UPDATE SET chat=excluded.chat,metrics=excluded.metrics,model=excluded.model,account=excluded.account
                    WHERE (excluded.chat!='' OR samples.chat='') AND
                    (samples.chat!=excluded.chat OR samples.metrics!=excluded.metrics OR samples.account IS NOT excluded.account)
                    ON CONFLICT DO NOTHING""",
                    samples,
                )
                db.execute(
                    "INSERT OR REPLACE INTO sources VALUES (?,?)", (source, stamp)
                )
        with db:
            db.execute(
                "INSERT OR REPLACE INTO refresh VALUES (1,?)",
                (round(time.time() * 1000),),
            )


def run():
    while True:
        collect()
        time.sleep(60)


def weekly_efficiency(readings, requests):
    fields = ("total", "fresh", "cached", "output", "reasoning")
    previous = {}
    anchors = {}
    positions = {}
    for account, seconds, label, used, reset in readings:
        if label != "7d":
            continue
        ts = round(seconds * 1000)
        prior = previous.get(account)
        previous[account] = used, reset
        if prior is None:
            continue
        last, boundary = prior
        if (
            used < last
            or (boundary and seconds >= boundary)
            or (boundary and reset and abs(reset - boundary) > 60)
        ):
            anchors.pop(account, None)
            continue
        if used == last:
            continue
        anchor = anchors.get(account)
        anchors[account] = ts
        samples = requests.get(account, [])
        i = positions.get(account, 0)
        j = bisect_right(samples, ts, lo=i, key=lambda row: row[0])
        positions[account] = j
        if anchor is None:
            continue
        matched = [v for t, v in samples[i:j] if t > anchor]
        if not matched or not all("total" in v for v in matched):
            continue
        values = {"weeklyPoints": used - last}
        for field in fields:
            if all(v.get(field) is not None for v in matched):
                values[field + "PerPoint"] = [
                    sum(v[field] for v in matched),
                    used - last,
                ]
        if values["totalPerPoint"][0] > 0:
            yield ts, account, values


def query(start, end):
    accounts = {p["id"]: p for p in provider_profiles.registry()["profiles"]}
    chats = {key: value.get("name") for key, value in sessions().items()}
    membership = groups.get_session_groups()
    names = {
        g["id"]: g["name"] for g in groups.list_groups() + groups.list_groups(True)
    }
    labels = {}
    rows = []
    requests = {}

    def add(ts, chat, account, model, tool, metrics):
        request = metrics.pop("_request", {})
        key = (chat, account, model, tool, request.get("effort"), request.get("tier"))
        rows.append([ts, labels.setdefault(key, len(labels)), metrics])

    updated = None
    if DATABASE.is_file():
        with readonly(DATABASE) as db:
            updated = db.execute("SELECT max(ts) FROM refresh").fetchone()[0]
            for chat, ts, account, model, tool, values in db.execute(
                "SELECT * FROM samples WHERE ts>=? AND ts<? ORDER BY ts", (start, end)
            ):
                sample = json.loads(values)
                add(ts, chat, account, model, tool, sample)
                if sample.get("requests"):
                    requests.setdefault(account, []).append((ts, sample))
    readings = quota_rows("quota_history", start, end)
    for account, seconds, label, used, _ in readings:
        ts = round(seconds * 1000)
        if start <= ts < end and label in ("5h", "7d", "Code Review"):
            key = {"5h": "five", "7d": "week", "Code Review": "review"}[label]
            add(ts, "", account, "", "", {key: used, key + "Left": 100 - used})
    for ts, account, values in weekly_efficiency(readings, requests):
        add(ts, "", account, "", "", values)
    dimensions = [
        dict(
            chat=chat,
            name=chats.get(chat),
            account=account,
            label=accounts.get(account, {}).get("name"),
            provider=accounts.get(account, {}).get("provider"),
            model=model,
            effort=effort,
            tier=tier,
            tool=tool,
            group=names.get(membership.get("chat:" + chat)),
        )
        for chat, account, model, tool, effort, tier in labels
    ]
    return {"dimensions": dimensions, "samples": rows, "updated": updated}
