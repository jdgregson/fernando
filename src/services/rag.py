import json
import logging
import os
import re
import threading
from pathlib import Path
from src.services.rag_chunking import chunk_text as _chunk_text

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
CHROMA_DIR = os.path.join(DATA_DIR, "chroma_db")
HISTORY_DIR = os.path.join(DATA_DIR, "chat_history")
COLLECTION_NAME = "chat_history"
NEW_COLLECTION_NAME = "chat_history_sentences_v2"
ACTIVE_COLLECTION_FILE = os.path.join(DATA_DIR, "rag_collection.json")
_index_lock = threading.RLock()
_migration_thread = None


def _get_collection(name=None):
    import chromadb

    if name is None:
        try:
            with open(ACTIVE_COLLECTION_FILE) as stream:
                name = json.load(stream)["collection"]
        except FileNotFoundError:
            name = COLLECTION_NAME
    client = chromadb.PersistentClient(path=CHROMA_DIR)
    return client.get_or_create_collection(name)


def indexed_session_names():
    from chromadb.errors import ChromaError

    try:
        collection = _get_collection()
        rows = collection.get(include=["metadatas"])["metadatas"]
    except (ChromaError, OSError, RuntimeError, ValueError, KeyError) as error:
        logger.warning("Cannot read session names from index: %s", type(error).__name__)
        return {}
    names = {}
    for row in rows or ():
        if not isinstance(row, dict) or not row.get("session_id"):
            continue
        if row.get("session_name"):
            names.setdefault(row["session_id"], row["session_name"])
    return names


def _extract_turns(history):
    turns = []
    turn_idx = 0
    i = 0
    while i < len(history):
        entry = history[i]
        if not isinstance(entry, dict):
            i += 1
            continue
        entry_type = entry.get("type", "")
        if entry_type in ("user_prompt", "continuation"):
            user_text = entry.get("text", "")
            assistant_parts = []
            i += 1
            while i < len(history):
                e = history[i]
                if not isinstance(e, dict):
                    i += 1
                    continue
                if e.get("type") in ("user_prompt", "continuation"):
                    break
                if e.get("method") == "session/update":
                    update = e.get("params", {}).get("update") or {}
                    if update.get("sessionUpdate") == "agent_message_chunk":
                        content = update.get("content", {})
                        if content.get("type") == "text":
                            assistant_parts.append(content.get("text", ""))
                if "result" in e and e.get("result", {}).get("stopReason"):
                    i += 1
                    break
                i += 1
            assistant_text = "".join(assistant_parts).strip()
            if user_text or assistant_text:
                turns.append((turn_idx, user_text, assistant_text))
            turn_idx += 1
        else:
            i += 1
    return turns


def index_session(session_id, session_name, history, collection_name=None):
    from src.services.chat_history import path_for

    with _index_lock:
        if not path_for(session_id).exists():
            return
        _index_session(session_id, session_name, history, collection_name)


def _index_session(session_id, session_name, history, collection_name=None):
    from src.services.chat_history import inherited_count

    inherited = inherited_count(session_id)
    offset = sum(
        e.get("type") in ("user_prompt", "continuation") for e in history[:inherited]
    )
    turns = _extract_turns(history[inherited:])
    collection = (
        _get_collection(collection_name) if collection_name else _get_collection()
    )
    existing = collection.get(
        where={"session_id": session_id}, include=["documents", "metadatas"]
    )
    previous = dict(
        zip(existing["ids"], zip(existing["documents"], existing["metadatas"]))
    )
    ids = []
    documents = []
    metadatas = []
    desired = set()
    for turn_idx, user_text, assistant_text in turns:
        turn_idx += offset
        for role, text in [("user", user_text), ("assistant", assistant_text)]:
            for chunk_idx, chunk in enumerate(_chunk_text(text)):
                chunk_id = f"{session_id}_{turn_idx}_{role}_{chunk_idx}"
                desired.add(chunk_id)
                metadata = {
                    "session_id": session_id,
                    "session_name": session_name,
                    "turn_index": turn_idx,
                    "role": role,
                }
                if previous.get(chunk_id) == (chunk, metadata):
                    continue
                ids.append(chunk_id)
                documents.append(chunk)
                metadatas.append(metadata)
    for start in range(0, len(ids), 128):
        collection.upsert(
            ids=ids[start : start + 128],
            documents=documents[start : start + 128],
            metadatas=metadatas[start : start + 128],
        )
    stale = list(set(previous) - desired)
    for start in range(0, len(stale), 128):
        collection.delete(ids=stale[start : start + 128])
    logger.info(f"Indexed {len(ids)} chunks for session {session_id}")


def delete_session(session_id):
    with _index_lock:
        _delete_session(session_id)


def _delete_session(session_id):
    collection = _get_collection()
    results = collection.get(where={"session_id": session_id})
    if results["ids"]:
        collection.delete(ids=results["ids"])
        logger.info(f"Deleted {len(results['ids'])} chunks for session {session_id}")


def exact_search_phrase(query):
    match = re.fullmatch(r'"([^"]+)"|“([^”]+)”', query.strip())
    return (match.group(1) or match.group(2)) if match else None


def search(query, limit=5, session_ids=None, distinct_sessions=False, roles=None):
    if session_ids is not None and not session_ids:
        return []
    if roles is not None and not roles:
        return []
    collection = _get_collection()
    if collection.count() == 0:
        return []
    limit = max(1, min(int(limit), 100))
    scope = (
        {"where": {"session_id": {"$in": list(session_ids)}}}
        if session_ids is not None
        else {}
    )
    if roles is not None:
        role_filter = {"role": {"$in": list(roles)}}
        scope = {
            "where": {"$and": [scope["where"], role_filter]} if scope else role_filter
        }
    phrase = exact_search_phrase(query)
    if phrase is not None:
        hits = []
        seen = set()
        offset = 0
        while True:
            page = collection.get(
                limit=256, offset=offset, include=["documents", "metadatas"], **scope
            )
            for document, meta in zip(page["documents"], page["metadatas"]):
                key = (
                    meta["session_id"]
                    if distinct_sessions
                    else (meta["session_id"], meta["turn_index"])
                )
                if key in seen or phrase not in document:
                    continue
                seen.add(key)
                start = max(0, document.index(phrase) - 120)
                hits.append(
                    {
                        "session_id": meta["session_id"],
                        "session_name": meta.get("session_name", ""),
                        "turn_index": meta.get("turn_index", 0),
                        "snippet": document[start : start + 500],
                        "score": 0,
                    }
                )
                if len(hits) >= limit:
                    return hits
            if len(page["ids"]) < 256:
                return hits
            offset += 256
    results = collection.query(
        query_texts=[query], n_results=min(limit * 5, collection.count()), **scope
    )
    hits = []
    seen = set()
    for i, doc_id in enumerate(results["ids"][0]):
        meta = results["metadatas"][0][i]
        key = (
            meta["session_id"]
            if distinct_sessions
            else (meta["session_id"], meta["turn_index"])
        )
        if key in seen:
            continue
        seen.add(key)
        hits.append(
            {
                "session_id": meta["session_id"],
                "session_name": meta.get("session_name", ""),
                "turn_index": meta.get("turn_index", 0),
                "role": meta.get("role"),
                "snippet": results["documents"][0][i][:500],
                "score": results["distances"][0][i]
                if results.get("distances")
                else None,
            }
        )
        if len(hits) >= limit:
            break
    return hits


def get_conversation(session_id, offset=0, limit=None):
    from src.services.acp import load_history_file

    history = load_history_file(session_id)
    if not history:
        return None
    turns = _extract_turns(history)
    end = offset + limit if limit else None
    sliced = turns[offset:end]
    return [{"turn_index": t[0], "user": t[1], "assistant": t[2]} for t in sliced]


def _needs_migration():
    if os.path.exists(ACTIVE_COLLECTION_FILE):
        return False
    import chromadb

    try:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        old_collection = client.get_collection(COLLECTION_NAME)
        return old_collection.count() > 0
    except chromadb.errors.NotFoundError:
        return False
    except (chromadb.errors.ChromaError, OSError, RuntimeError, ValueError) as error:
        logger.warning("Cannot check index migration status: %s", type(error).__name__)
        return False


def _run_migration():
    from src.services import chat_history

    logger.info("Starting RAG index migration to sentence-based chunking...")

    activation_path = Path(ACTIVE_COLLECTION_FILE)
    temp_path = activation_path.with_suffix(".tmp")
    temp_path.write_text(json.dumps({"collection": NEW_COLLECTION_NAME}) + "\n")
    os.replace(temp_path, activation_path)
    logger.info(f"Activated new collection: {NEW_COLLECTION_NAME}")

    import chromadb

    client = chromadb.PersistentClient(path=CHROMA_DIR)
    try:
        old_collection = client.get_collection(COLLECTION_NAME)
        old_meta = old_collection.get(include=["metadatas"])
        names = {
            m["session_id"]: m.get("session_name", "") for m in old_meta["metadatas"]
        }
    except (
        chromadb.errors.ChromaError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        logger.warning("Cannot read legacy index metadata: %s", type(error).__name__)
        names = {}

    sessions_path = Path(DATA_DIR) / "chat_sessions.json"
    if sessions_path.exists():
        try:
            names.update(
                {
                    sid: data.get("name", sid)
                    for sid, data in json.loads(sessions_path.read_text()).items()
                }
            )
        except (OSError, ValueError, AttributeError) as error:
            logger.warning(
                "Cannot read session names for migration: %s", type(error).__name__
            )

    paths = sorted(chat_history.HISTORY_DIR.glob("*.jsonl"))
    total = len(paths)
    failures = 0
    for i, path in enumerate(paths, 1):
        try:
            history = chat_history.load(path.stem)
            index_session(
                path.stem, names.get(path.stem, path.stem), history, NEW_COLLECTION_NAME
            )
        except (chromadb.errors.ChromaError, OSError, RuntimeError, ValueError) as e:
            failures += 1
            logger.warning(
                "Failed to migrate session %s: %s", path.stem, type(e).__name__
            )
        if i % 50 == 0 or i == total:
            logger.info(
                "Migration progress: %d/%d processed, %d failed", i, total, failures
            )

    logger.info("RAG migration finished: %d processed, %d failed", total, failures)


def maybe_start_migration():
    global _migration_thread

    if _migration_thread is not None and _migration_thread.is_alive():
        return

    if not _needs_migration():
        return

    logger.info("Detected old RAG index format, scheduling migration...")
    _migration_thread = threading.Thread(
        target=_run_migration, daemon=True, name="rag-migration"
    )
    _migration_thread.start()
