from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo
from difflib import SequenceMatcher
import json
import logging
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import threading

from src.services import chat_history
from src.services.rag import exact_search_phrase, search as rag_search


logger = logging.getLogger(__name__)
WORKERS = min(4, max(1, (os.cpu_count() or 2) - 1))
_slots = threading.BoundedSemaphore(WORKERS)
_semantic_slot = threading.Semaphore(1)
_lock = threading.Lock()
_searches = {}
_versions = {}
WORKER = Path(__file__).with_name("history_search_worker.py")


def parse_time_filters(query, timezone="America/Los_Angeles"):
    tokens = re.findall(r'"[^"]*"|“[^”]*”|\S+', query)
    bounds = {}
    text = []
    for token in tokens:
        name, separator, value = token.partition(":")
        if name not in ("before", "after") or not separator:
            text.append(token)
            continue
        if name in bounds:
            raise ValueError("Use only one " + name + ": filter")
        if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})?)?",
            value,
        ):
            raise ValueError(
                "Use "
                + name
                + ":YYYY-MM-DD or "
                + name
                + ":YYYY-MM-DDTHH:MM[:SS][Z|±HH:MM]"
            )
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.tzinfo is None:
            zone = ZoneInfo(timezone)
            instant = instant.replace(tzinfo=zone)
            if datetime.fromtimestamp(instant.timestamp(), zone).replace(
                tzinfo=None
            ) != instant.replace(tzinfo=None):
                raise ValueError(
                    "That local time does not exist; use an explicit UTC offset"
                )
            if instant.utcoffset() != instant.replace(fold=1).utcoffset():
                raise ValueError(
                    "That local time is ambiguous; use an explicit UTC offset"
                )
        bounds[name] = instant.timestamp()
    if "before" in bounds and "after" in bounds and bounds["after"] >= bounds["before"]:
        raise ValueError("after: must be earlier than before:")
    return " ".join(text), bounds


def parse_query(query):
    tokens = re.findall(r'"[^"]*"|“[^”]*”|\S+', query)
    groups = [token[6:] for token in tokens if token.startswith("group:")]
    if len(groups) > 1 or (
        groups and not re.fullmatch(r"[a-f0-9]{8}|__ungrouped__", groups[0])
    ):
        raise ValueError("Use one group:<id> filter")
    excluded = [
        kind for kind in ("text", "tools", "agent", "user") if "-" + kind in tokens
    ]
    return (
        " ".join(
            token
            for token in tokens
            if not token.startswith("group:")
            and token not in ("-text", "-tools", "-agent", "-user")
        ).strip(),
        groups[0] if groups else None,
        excluded,
    )


def scoped_sessions(sessions, memberships, group_id):
    if group_id is None:
        return sessions
    return [
        session
        for session in sessions
        if (memberships.get("chat:" + session["id"]) or "__ungrouped__") == group_id
    ]


def cancel(client, request_id=None):
    with _lock:
        if request_id is not None:
            version = (request_id, 0)
            if version <= _versions.get(client, (-1, -1)):
                return
            _versions[client] = version
        else:
            _versions.pop(client, None)
        state = _searches.pop(client, None)
        if state:
            state.set()


def start(
    client,
    query,
    sessions,
    send,
    preferred=None,
    request_id=0,
    excluded=(),
    all_matches=False,
    bounds=None,
):
    with _lock:
        version = (request_id, 1)
        if version <= _versions.get(client, (-1, -1)):
            return None
        _versions[client] = version
        previous = _searches.get(client)
        if previous:
            previous.set()
        cancelled = threading.Event()
        _searches[client] = cancelled
    thread = threading.Thread(
        target=_run,
        args=(
            client,
            cancelled,
            query,
            sessions,
            send,
            preferred,
            excluded,
            all_matches,
            bounds,
        ),
        daemon=True,
    )
    thread.start()
    return thread


def _run(
    client,
    cancelled,
    query,
    sessions,
    send,
    preferred,
    excluded,
    all_matches,
    bounds=None,
):
    send_lock = threading.Lock()
    seen = {}
    completed = 0
    total = len(sessions)
    semantic_done = threading.Event()
    phrase = exact_search_phrase(query)
    terms = (
        [phrase]
        if phrase is not None
        else list(dict.fromkeys(query.casefold().split()))
    )
    roles = [
        role
        for actor, role in (("agent", "assistant"), ("user", "user"))
        if actor not in excluded
    ]
    search_text = "text" not in excluded and bool(roles)
    search_tools = "tools" not in excluded and "agent" not in excluded

    def notify(payload):
        with send_lock:
            if not cancelled.is_set():
                send(payload)

    def match(session, result):
        with send_lock:
            rank = {"Title": 1, "Related content": 2}.get(result["match"], 3)
            if not cancelled.is_set() and (
                all_matches or rank > seen.get(session["id"], 0)
            ):
                seen[session["id"]] = rank
                send({"sessions": [{**session, **result}]})

    def semantic():
        acquired = False
        try:
            while not cancelled.is_set():
                acquired = _semantic_slot.acquire(timeout=0.1)
                if acquired:
                    break
            if not acquired or cancelled.is_set():
                return
            by_id = {s["id"]: s for s in sessions}
            for hit in rag_search(
                query,
                limit=100 if all_matches else 20,
                session_ids=list(by_id),
                distinct_sessions=not all_matches,
                roles=roles,
            ):
                if hit["session_id"] in by_id:
                    match(
                        by_id[hit["session_id"]],
                        {
                            "snippet": hit["snippet"],
                            "match": "Related content",
                            "turn_index": hit["turn_index"],
                            "role": hit["role"],
                        },
                    )
        except Exception:
            logger.exception("Semantic conversation search failed")
            notify({"warning": "Semantic search failed; history scan continues"})
        finally:
            if acquired:
                _semantic_slot.release()
            semantic_done.set()

    processes = []
    buffers = {}
    selector = selectors.DefaultSelector()

    def close_workers():
        while processes:
            process = processes.pop()
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdin.close()
            process.stdout.close()
            _slots.release()

    try:
        notify({"state": "searching", "completed": 0, "total": total})
        pending = deque()
        for session in sorted(sessions, key=lambda s: s["id"] != preferred):
            words = re.findall(r"\w+", session["name"].casefold())
            title_match = not query or (
                phrase is not None and phrase in session["name"]
            )
            if phrase is None and terms:
                title_match = all(
                    any(
                        term in word
                        or (
                            len(term) >= 4
                            and SequenceMatcher(None, term, word).ratio() >= 0.78
                        )
                        for word in words
                    )
                    for term in terms
                )
            if title_match and not bounds and not excluded:
                match(session, {"snippet": "", "match": "Title"})
            if (query or bounds) and (search_text or search_tools):
                pending.append(session)
            else:
                completed += 1
        if phrase is None and query and sessions and search_text and not bounds:
            threading.Thread(target=semantic, daemon=True).start()
        else:
            semantic_done.set()

        def dispatch(process, session):
            process.stdin.write(
                (
                    json.dumps(
                        {
                            "root": str(chat_history.HISTORY_DIR),
                            "id": session["id"],
                            "terms": terms,
                            "excluded": excluded,
                            "all_matches": all_matches,
                            "bounds": bounds,
                            "exact": phrase is not None,
                        }
                    )
                    + "\n"
                ).encode()
            )
            process.stdin.flush()
            selector.register(process.stdout, selectors.EVENT_READ, (process, session))

        while pending and not cancelled.is_set() and len(processes) < WORKERS:
            acquired = _slots.acquire(timeout=0.1 if not processes else 0)
            if not acquired:
                if processes:
                    break
                continue
            try:
                process = subprocess.Popen(
                    [sys.executable, "-u", str(WORKER)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    bufsize=0,
                )
            except OSError:
                _slots.release()
                raise
            processes.append(process)
            buffers[process] = b""
            dispatch(process, pending.popleft())
        while selector.get_map() and not cancelled.is_set():
            for key, _ in selector.select(timeout=0.1):
                process, session = key.data
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError(
                        "History search worker exited before completing its scan"
                    )
                buffers[process] += chunk
                while b"\n" in buffers[process]:
                    line, buffers[process] = buffers[process].split(b"\n", 1)
                    reply = json.loads(line)
                    if "match" in reply:
                        match(session, reply["match"])
                        continue
                    if "progress" in reply:
                        notify(
                            {
                                "state": "searching",
                                "completed": completed,
                                "total": total,
                                "events": reply["progress"],
                            }
                        )
                        continue
                    if reply["result"]:
                        match(session, reply["result"])
                    completed += 1
                    notify(
                        {"state": "searching", "completed": completed, "total": total}
                    )
                    selector.unregister(process.stdout)
                    if pending:
                        dispatch(process, pending.popleft())
        close_workers()
        while not cancelled.is_set() and not semantic_done.wait(0.1):
            if completed == total:
                notify({"state": "semantic", "completed": completed, "total": total})
        if not cancelled.is_set():
            notify({"state": "complete", "completed": completed, "total": total})
    except Exception:
        logger.exception("Conversation history search failed")
        notify(
            {
                "state": "error",
                "error": "History search failed; see server logs",
                "completed": completed,
                "total": total,
            }
        )
        cancelled.set()
    finally:
        selector.close()
        close_workers()
        with _lock:
            if _searches.get(client) is cancelled:
                del _searches[client]
