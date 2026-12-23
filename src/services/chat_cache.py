import json
import sqlite3
from contextlib import closing
from pathlib import Path

from src.services.acp import SESSIONS_FILE
from src.services.provider_profiles import environment, stored_account
from src.services import chat_history


def forecast(history, model, now):
    for event in reversed(history):
        if event.get("method") != "session/update":
            continue
        context = chat_history.context_token_count(event["params"]["update"])
        if context is None or not event.get("ts"):
            continue
        age = max(0, now - event["ts"])
        rate = 0
        if event.get("model") == model:
            for minutes, reuse in [
                (5, 0.98),
                (10, 0.95),
                (20, 0.93),
                (30, 0.86),
                (60, 0.81),
                (90, 0.67),
                (120, 0.57),
                (240, 0.54),
                (480, 0.24),
                (1440, 0.11),
            ]:
                if age < minutes * 60:
                    rate = reuse
                    break
        return {
            "predicted": round(context * rate),
            "age": round(age),
            "context": context,
        }
    return {"predicted": 0, "context": 0}


def comparisons(db, acp_id, events):
    prompts = [
        e
        for e in events
        if e.get("type") in ("user_prompt", "continuation", "agent_message")
        and e.get("ts")
    ]
    turns = {}
    for event in prompts:
        if event["type"] == "user_prompt":
            turns[str(round(event["ts"] * 1000))] = dict(
                event.get("cache_forecast", {})
            )
    users = []
    for ts, role, completed, cached, fresh in db.execute(
        """
        SELECT time_created,type,data->>'$.time.completed',
               data->>'$.tokens.cache.read', (data->>'$.tokens.input') + (data->>'$.tokens.cache.write')
        FROM session_message WHERE session_id=? ORDER BY time_created,id""",
        (acp_id,),
    ):
        if role == "user":
            users.append([ts, None])
        elif role == "assistant" and users and users[-1][1] is None:
            users[-1][1] = (completed, cached, fresh)
    index = 0
    for ts, result in users:
        while index + 1 < len(prompts) and prompts[index + 1]["ts"] * 1000 < ts + 1:
            index += 1
        if index >= len(prompts):
            break
        event = prompts[index]
        if not -1 < ts - event["ts"] * 1000 < 10000:
            continue
        index += 1
        if event["type"] != "user_prompt" or not result:
            continue
        turn = turns[str(round(event["ts"] * 1000))]
        completed, cached, fresh = result
        if (
            completed
            and cached is not None
            and fresh is not None
            and cached + fresh > 0
        ):
            turn.update(actual=cached, fresh=fresh, completed=completed)
    return comparison_totals(turns)


def comparison_totals(turns):
    matched = [t for t in turns.values() if "predicted" in t and "actual" in t]
    return {
        "turns": turns,
        "matched": len(matched),
        "predicted": sum(t["predicted"] for t in matched),
        "actual": sum(t["actual"] for t in matched),
    }


def claude_forecast(history, model, now):
    for event in reversed(history):
        if event.get("type") != "claude_usage":
            continue
        age = max(0, now - event["ts"])
        reusable = event["cached"] + event["written"]
        return {
            "predicted": reusable if age < 300 and event["model"] == model else 0,
            "age": round(age),
        }
    return {"predicted": 0}


def request_metrics(events):
    turns = {}
    requests = {}
    pending = None
    for event in events:
        kind = event.get("type")
        if kind == "user_prompt":
            pending = dict(event.get("cache_forecast", {}))
            turns[str(round(event["ts"] * 1000))] = pending
        elif kind in ("continuation", "agent_message"):
            pending = None
        elif kind == "claude_usage" or event.get("method") == "session/update":
            if kind == "claude_usage":
                key = event["request"]
                cached, fresh, output = event["cached"], event["fresh"], event["output"]
            else:
                update = event["params"]["update"]
                if (
                    event.get("backend") != "bedrock"
                    or update.get("sessionUpdate") != "usage_update"
                ):
                    continue
                usage = update["usage"]
                key = event["event_id"]
                cached = usage["cacheReadInputTokens"]
                fresh = usage["inputTokens"] + usage["cacheCreationInputTokens"]
                output = usage["outputTokens"]
            if key not in requests and pending is not None:
                pending.update(
                    actual=cached,
                    fresh=fresh,
                    completed=round(event["ts"] * 1000),
                )
                pending = None
            requests[key] = (
                round(event["ts"] * 1000),
                cached,
                fresh,
                output,
            )
    return usage_totals(comparison_totals(turns), list(reversed(requests.values())))


def metrics(session_id):
    with open(SESSIONS_FILE) as sessions:
        chat = json.load(sessions).get(session_id)
    if chat and chat.get("backend") in ("claude-code", "bedrock"):
        return request_metrics(chat_history.load(session_id))
    if not chat or chat.get("backend") != "opencode" or not chat.get("acp_id"):
        return {}
    uri = Path(environment(stored_account(chat))["OPENCODE_DB"]).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        comparison = comparisons(db, chat["acp_id"], chat_history.load(session_id))
        rows = db.execute(
            """SELECT data->>'$.time.completed' AS completed,
                      data->>'$.tokens.cache.read' AS cached,
                      (data->>'$.tokens.input') + (data->>'$.tokens.cache.write') AS fresh,
                      (data->>'$.tokens.output') + (data->>'$.tokens.reasoning') AS generated
               FROM session_message WHERE session_id = ? AND type = 'assistant'
               AND completed IS NOT NULL AND cached + fresh + generated > 0
               ORDER BY completed DESC""",
            (chat["acp_id"],),
        ).fetchall()
    return usage_totals(comparison, rows)


def usage_totals(comparison, rows):
    if not rows:
        return comparison
    completed, cached, fresh, _ = rows[0]
    return {
        **comparison,
        "completed": completed,
        "cached": cached,
        "fresh": fresh,
        "totalCached": sum(row[1] for row in rows),
        "totalFresh": sum(row[2] for row in rows),
        "totalOutput": sum(row[3] for row in rows),
        "requests": len(rows),
    }
