import glob
import json
import logging
import os
import re
import select
import subprocess
import threading
import tempfile
import time
import uuid
import copy

from src.services import rag, chat_history
from src.services.mcp_startup import MCPStartup
from src.services.provider_errors import (
    is_cyber_policy_rejection,
    is_policy_rejection,
    is_quota_exhausted,
)
from src.services.providers import get_provider, legacy_provider

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
SESSIONS_FILE = os.path.join(DATA_DIR, "chat_sessions.json")
ARCHIVED_FILE = os.path.join(DATA_DIR, "chat_sessions_archived.json")
PID_MAP_FILE = os.path.join(DATA_DIR, "acp_pid_map.json")
LINEAGE_FILE = os.path.join(DATA_DIR, "session_lineage.json")
CHILD_MESSAGES_DIR = os.path.join(DATA_DIR, "child_messages")
HISTORY_DIR = os.path.join(DATA_DIR, "chat_history")


def load_history_file(session_id):
    return chat_history.load(session_id)


def _save_sessions_map(sessions_map):
    os.makedirs(DATA_DIR, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".chat_sessions-", suffix=".tmp", dir=os.path.dirname(SESSIONS_FILE)
    )
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(sessions_map, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, SESSIONS_FILE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _read_session_map(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        logger.error("Cannot load %s: %s", os.path.basename(path), type(error).__name__)
        return {}


def _load_sessions_map():
    return _read_session_map(SESSIONS_FILE)


_archived_lock = threading.RLock()
_archive_cache = None


def _archive_signature():
    if not os.path.exists(ARCHIVED_FILE):
        return None
    stat = os.stat(ARCHIVED_FILE)
    return ARCHIVED_FILE, stat.st_ino, stat.st_mtime_ns, stat.st_size


def _archive_records(records):
    return {
        sid: record.copy() if isinstance(record, dict) else record
        for sid, record in records.items()
    }


def _save_archived_map(archived_map):
    global _archive_cache
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = ARCHIVED_FILE + ".tmp"
    with open(tmp, "w") as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(archived_map, f, indent=2)
    os.replace(tmp, ARCHIVED_FILE)
    _archive_cache = _archive_signature(), _archive_records(archived_map)


def _load_archived_map():
    global _archive_cache
    with _archived_lock:
        signature = _archive_signature()
        if signature is None:
            return {}
        if _archive_cache is None or _archive_cache[0] != signature:
            _archive_cache = signature, _read_session_map(ARCHIVED_FILE)
        return _archive_records(_archive_cache[1])


_lineage_lock = threading.Lock()


def _load_lineage():
    try:
        with open(LINEAGE_FILE) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_lineage(lineage):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = LINEAGE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lineage, f, indent=2)
    os.replace(tmp, LINEAGE_FILE)


def set_parent(child_id, parent_id, *, kind=None, fork_turn=None):
    with _lineage_lock:
        lineage = _load_lineage()
        if child_id not in lineage:
            lineage[child_id] = {"parent": None, "children": []}
        lineage[child_id]["parent"] = parent_id
        if kind is not None:
            lineage[child_id]["kind"] = kind
            lineage[child_id]["fork_turn"] = fork_turn
        if parent_id:
            if parent_id not in lineage:
                lineage[parent_id] = {"parent": None, "children": []}
            if child_id not in lineage[parent_id]["children"]:
                lineage[parent_id]["children"].append(child_id)
        _save_lineage(lineage)


def get_parent(child_id):
    with _lineage_lock:
        lineage = _load_lineage()
        return lineage.get(child_id, {}).get("parent")


def _session_origin(session, relation):
    if relation.get("kind"):
        return relation["kind"], relation.get("fork_turn")
    suffix = re.search(r" \(fork(?:@(\d+))?\)$", session.display_name)
    ref = chat_history.reference(session.id)
    if suffix or ref:
        turn = int(suffix[1]) if suffix and suffix[1] else None
        if turn is None and ref:
            turn = sum(
                event.get("type") == "user_prompt"
                for event in session.history[: ref["event_count"]]
            )
        return "fork", turn
    return ("subagent", None) if relation.get("parent") else (None, None)


def get_children(parent_id):
    with _lineage_lock:
        lineage = _load_lineage()
        return lineage.get(parent_id, {}).get("children", [])


def is_child_of(child_id, parent_id):
    with _lineage_lock:
        lineage = _load_lineage()
        return lineage.get(child_id, {}).get("parent") == parent_id


def message_parents(session_id):
    from src.services.groups import project_parent

    return {get_parent(session_id), project_parent(session_id)} - {None}


def _get_message_queue_path(parent_id):
    return os.path.join(CHILD_MESSAGES_DIR, f"{parent_id}.json")


def queue_child_message(parent_id, child_id, message):
    os.makedirs(CHILD_MESSAGES_DIR, exist_ok=True)
    queue_path = _get_message_queue_path(parent_id)
    with _lineage_lock:
        try:
            with open(queue_path) as f:
                queue = json.load(f)
        except (OSError, json.JSONDecodeError):
            queue = []
        msg_id = uuid.uuid4().hex[:8]
        queue.append(
            {
                "id": msg_id,
                "from": child_id,
                "message": message,
                "ts": time.time(),
                "read": False,
            }
        )
        tmp = queue_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(queue, f, indent=2)
        os.replace(tmp, queue_path)
    return msg_id


def get_unread_child_messages(parent_id, mark_read=True):
    queue_path = _get_message_queue_path(parent_id)
    with _lineage_lock:
        try:
            with open(queue_path) as f:
                queue = json.load(f)
        except (OSError, json.JSONDecodeError):
            return []
        unread = [m for m in queue if not m.get("read")]
        if mark_read and unread:
            for m in queue:
                m["read"] = True
            tmp = queue_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(queue, f, indent=2)
            os.replace(tmp, queue_path)
        return unread


def count_unread_child_messages(parent_id):
    queue_path = _get_message_queue_path(parent_id)
    try:
        with open(queue_path) as f:
            queue = json.load(f)
        return sum(1 for m in queue if not m.get("read"))
    except (OSError, json.JSONDecodeError):
        return 0


def _save_pid_map(sessions):
    pid_map = {}
    for sid, session in sessions.items():
        if session.proc and session.proc.poll() is None:
            pid_map[str(session.proc.pid)] = sid
    temporary = PID_MAP_FILE + "." + uuid.uuid4().hex + ".tmp"
    with open(temporary, "w") as f:
        json.dump(pid_map, f)
    os.replace(temporary, PID_MAP_FILE)


CONTINUATION_FILE = os.path.join(DATA_DIR, "pending_continuation.json")
RESTART_SESSIONS_FILE = os.path.join(DATA_DIR, "restart_sessions.json")
_restart_sessions_lock = threading.Lock()


def _restart_sessions():
    if not os.path.exists(RESTART_SESSIONS_FILE):
        return []
    with open(RESTART_SESSIONS_FILE) as stream:
        return json.load(stream)


def _write_restart_sessions(session_ids):
    temporary = RESTART_SESSIONS_FILE + "." + uuid.uuid4().hex + ".tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(session_ids, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, RESTART_SESSIONS_FILE)


def _acknowledge_restart(session_id):
    with _restart_sessions_lock:
        pending = _restart_sessions()
        if session_id in pending:
            _write_restart_sessions([item for item in pending if item != session_id])


def _pop_continuation():
    try:
        with open(CONTINUATION_FILE) as f:
            data = json.load(f)
        os.remove(CONTINUATION_FILE)
        return data
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        logger.error("Cannot consume restart continuation: %s", type(error).__name__)
        return None


class ACPInitializationError(RuntimeError):
    pass


class ACPSession:
    def __init__(self, session_id, on_event=None, backend=None):
        from agent_backends import default_backend

        backend = default_backend() if backend is None else backend
        self.id = session_id
        self.on_event = on_event
        self.backend = get_provider(backend).id
        self.profile_id = None
        self.context_snapshot = None
        self._mcp_server_names = ()
        self._prompt_fields = {}
        self._context_used = 0
        self.pinned_messages = []
        self.proc = None
        self._on_process_change = None
        self.acp_session_id = None
        self.display_name = "Chat-" + session_id
        from src.services.settings import get as get_setting

        self.model = self.provider.configured_model()
        self.effort = get_setting("default_effort") or "max"
        self._reader_thread = None
        self._stderr_thread = None
        self._next_id = 0
        self._pending = {}
        from src.services.chat_updates import ChatStream

        self._stream = ChatStream.get(session_id)
        self._lock = self._stream.lock
        self._agent_message_queue = []
        self._turn_finishing = False
        self._alive = False
        self.history = []
        self.ready = False
        self._recording = True
        self._broadcasting = True
        self._last_activity = time.time()
        self.created_at = time.time()
        self.last_interaction = self.created_at
        self._on_interaction = None
        self._is_prompting = False
        self._has_unread = False
        self._flushed = 0
        self._retry_count = 0
        self._retry_pending = False
        self._reloading = False
        self._provider_reload = None
        self._exit_recovery_used = False
        self._recovering_exit = False
        self._start_on_open = False
        self.mcp_startup = MCPStartup(self.publish_update, lock=self._lock)

    def publish_update(self, event):
        with self._lock:
            event = dict(event)
            transient = event.get("type") in {
                "mcp_status",
                "session_loading",
                "history_edited",
                "session_ready",
                "session_working",
                "session_ended",
                "session_error",
                "session_slept",
                "session_restored",
                "session_deleted",
                "archived_preview",
                "message_pins",
                "session_status",
                "session_renamed",
                "mcp_selection",
                "profile_changed",
            }
            record = bool(event.get("type")) and not transient
            record = (
                record
                or event.get("method") == "session/update"
                or bool((event.get("result") or {}).get("stopReason"))
            )
            provider_event = not event.get("type")
            if record and (not provider_event or self._recording):
                update = (event.get("params") or {}).get("update") or {}
                context_tokens = chat_history.context_token_count(update)
                if context_tokens is not None:
                    if context_tokens <= self._context_used * 0.75:
                        self._prompt_fields = {}
                    self._context_used = context_tokens
                event.setdefault("ts", time.time())
                event.setdefault("event_id", uuid.uuid4().hex)
                event.setdefault("model", self.model)
                event["backend"] = self.backend
                index = len(self.history)
                self.history.append(event)
                self._save_history(
                    index_rag=bool((event.get("result") or {}).get("stopReason"))
                )
                event = {**event, "history_start": index, "history_end": index}
            if not provider_event or self._broadcasting:
                event = {**event, "sequence": self._stream.sequence}
                self._stream.sequence += 1
                if self.on_event:
                    self.on_event(self.id, event)
                if (
                    event.get("type")
                    in {"session_slept", "session_ready", "session_ended"}
                    and self._on_interaction
                ):
                    self._on_interaction()

    def subscribe(self, register, offset=0):
        from src.services.provider_profiles import current_account

        account = current_account(self.profile_id, self.backend, self.model)
        with self._lock:
            register()
            if self._reloading:
                state = {"type": "session_loading", "waking": True}
            elif self.is_loaded and (self._is_prompting or self._retry_pending):
                state = {"type": "session_working", "retrying": self._retry_pending}
            elif self.ready and self.is_loaded:
                state = {"type": "session_ready"}
            elif not self.is_loaded:
                state = {
                    "type": "session_slept"
                    if self.acp_session_id or self._start_on_open
                    else "session_ended"
                    if self.history
                    else "session_loading"
                }
            else:
                state = {"type": "session_loading"}
            return {
                "history": list(self.history[offset:]),
                "history_length": len(self.history),
                "sync_seq": self._stream.sequence,
                "model": self.model,
                "backend": self.backend,
                "profile_id": account["id"] if account else None,
                "profile_name": account["name"] if account else None,
                "provider": self.provider.metadata(),
                "mcp_status": self.mcp_startup.snapshot(),
                "state": state,
                "pins": list(self.pinned_messages),
            }

    @property
    def provider(self):
        return get_provider(self.backend)

    def _check_mcp_startup(self):
        self.provider.check_mcp_startup(self)

    def _spawn_and_init(self):
        from src.services import context_templates, groups

        if self.backend == "claude-code":
            self.provider.require_installation()
        else:
            self.provider.validate_start()
        group_id = groups.get_session_groups().get("chat:" + self.id)
        snapshot = context_templates.resolve(group_id, self.backend)
        if self.backend == "opencode":
            from src.services.provider_profiles import current_account

            account = current_account(self.profile_id, self.backend, self.model)
            self.profile_id = account["id"]
            snapshot["native_tools"] = account.get("native_tools", [])
        context_env, context_args = context_templates.prepare(
            self.id, snapshot, self.backend
        )
        self.context_snapshot = snapshot
        self._mcp_server_names = tuple(snapshot["mcp_server_names"])
        self._prompt_fields = {}
        self._context_used = 0
        generation = self.mcp_startup.begin(snapshot["servers"])
        timer = threading.Timer(
            120,
            self.mcp_startup.unconfirmed,
            args=(
                generation,
                "MCP startup has not been confirmed after 120 seconds. Its tools may be unavailable.",
            ),
        )
        timer.daemon = True
        timer.start()
        logger.info(
            f"[{self.id}] Resolved context for group={group_id}, servers={list(snapshot['servers'])}"
        )
        with self._lock:
            self._provider_reload = None
        launch = self.provider.launch(self, context_env, context_args)
        self.proc = subprocess.Popen(
            launch.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=os.path.expanduser("~/fernando"),
            env=launch.environment,
        )
        logger.info("[%s] %s pid=%s", self.id, self.provider.name, self.proc.pid)
        self._alive = True
        if self._on_process_change:
            self._on_process_change()
        self._last_activity = time.time()
        self._reader_thread = threading.Thread(
            target=self._read_loop, args=(self.proc,), daemon=True
        )
        self._reader_thread.start()
        self._stderr_thread = threading.Thread(
            target=self._stderr_loop, args=(self.proc,), daemon=True
        )
        self._stderr_thread.start()

        resp = self._request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "fernando-chat", "version": "1.0.0"},
            },
            timeout=self.provider.initialize_timeout,
        )
        if not resp:
            raise ACPInitializationError("ACP initialize failed")
        logger.info(f"[{self.id}] ACP initialized successfully")

    def start(self):
        self._spawn_and_init()
        resp = self._request(
            "session/new", self.provider.session_parameters(self), timeout=120
        )
        logger.info(
            f"[{self.id}] session/new response: sessionId={resp.get('sessionId') if resp else 'None'}"
        )
        if resp and "sessionId" in resp:
            self.provider.validate_session(resp)
            self.acp_session_id = resp["sessionId"]
            logger.info(f"[{self.id}] acp_session_id set to {self.acp_session_id}")
        else:
            raise RuntimeError("ACP session/new failed")
        self._check_mcp_startup()

    def load(self, acp_session_id):
        self.provider.prepare_resume(self, acp_session_id)
        self._load_history()
        self._patch_our_incomplete_mutate()
        self._recording = False
        self._broadcasting = False
        self._spawn_and_init()
        self.acp_session_id = acp_session_id

        load_params = self.provider.session_parameters(self, acp_session_id)
        logger.info(
            f"[{self.id}] Calling session/load for {acp_session_id} (backend={self.backend})"
        )
        resp = self._request("session/load", load_params, timeout=120)
        if not resp:
            raise RuntimeError(f"session/load failed for {acp_session_id}")
        self.provider.validate_session(resp)
        logger.info(f"[{self.id}] session/load succeeded")
        self._recording = True
        self._broadcasting = True

        self._check_mcp_startup()

    def send_prompt(
        self, text, *, initial_only=False, error_retry=False, queue_id=None
    ):
        with self._lock:
            if not self.acp_session_id or not self.ready or self._reloading:
                logger.warning(f"[{self.id}] send_prompt called but session not ready")
                return
            if error_retry:
                if not self._alive or self._is_prompting:
                    return
                for event in reversed(self.history):
                    if event.get("type") == "user_prompt":
                        if event.get("error_retry"):
                            return
                        break
            if initial_only and (
                self._is_prompting
                or any(
                    event.get("type") in ("user_prompt", "continuation")
                    for event in self.history
                )
            ):
                return
            was_prompting = self._is_prompting
            if not error_retry:
                self._exit_recovery_used = False
            self._is_prompting = True
        logger.info(
            f"[{self.id}] send_prompt: {len(text)} chars, alive={self._alive}, proc_poll={self.proc.poll() if self.proc else 'N/A'}, was_prompting={was_prompting}"
        )
        if self._retry_pending:
            self._retry_pending = False
            self._retry_count = 0
        if was_prompting:
            logger.info(f"[{self.id}] cancelling stuck prompt before sending new one")
            self.cancel()
            time.sleep(0.5)
        self._is_prompting = True
        self._has_unread = False
        self.publish_update({"type": "session_status", "status": self.get_status()})
        self._last_activity = time.time()
        evt = {"type": "user_prompt", "text": text, "ts": time.time()}
        if self.backend == "opencode" and (self.model or "").startswith("openai/"):
            from src.services.chat_cache import forecast

            evt["cache_forecast"] = forecast(self.history, self.model, evt["ts"])
        elif self.backend == "claude-code":
            from src.services.chat_cache import claude_forecast

            evt["cache_forecast"] = claude_forecast(self.history, self.model, evt["ts"])
        if queue_id:
            evt["queue_id"] = queue_id
        if error_retry:
            evt["error_retry"] = True
        self.publish_update(evt)
        self._send(
            {
                "jsonrpc": "2.0",
                "id": self._get_id(),
                "method": "session/prompt",
                "params": {
                    "sessionId": self.acp_session_id,
                    "prompt": [{"type": "text", "text": text}],
                },
            }
        )

    def send_continuation(self, text, *, schedule_id=None):
        if not self.acp_session_id:
            return False
        was_idle = not self._is_prompting
        logger.info(
            f"[{self.id}] send_continuation: {len(text)} chars, was_idle={was_idle}"
        )
        self._is_prompting = True
        self._has_unread = False
        self.publish_update({"type": "session_status", "status": self.get_status()})
        self._last_activity = time.time()
        prefixed = "[CONTINUATION] " + text
        evt = {"type": "continuation", "text": prefixed, "ts": time.time()}
        if schedule_id:
            evt["schedule_id"] = schedule_id
        self.publish_update(evt)
        self._send(
            {
                "jsonrpc": "2.0",
                "id": self._get_id(),
                "method": "session/prompt",
                "params": {
                    "sessionId": self.acp_session_id,
                    "prompt": [{"type": "text", "text": prefixed}],
                },
            },
            strict=bool(schedule_id),
        )
        if schedule_id:
            self.publish_update(
                {
                    "type": "resume_dispatched",
                    "schedule_id": schedule_id,
                    "ts": time.time(),
                }
            )
        return was_idle

    def queue_user_message(self, text):
        with self._lock:
            if (
                not self._is_prompting
                and not self._turn_finishing
                and not self._reloading
                and not self._provider_reload
                and not self._retry_pending
                and self.ready
                and self._alive
                and self.acp_session_id
                and not self._agent_message_queue
            ):
                context = acp_manager._initial_prompt_context(self.id, self)
                self.send_prompt(context + "\n" + text if context else text)
                return True
            for index, pending in enumerate(self._agent_message_queue):
                if pending["type"] == "user_message_queued":
                    evt = {**pending, "text": pending["text"] + "\n\n" + text}
                    self._agent_message_queue[index] = evt
                    self.publish_update(evt)
                    return self._drain_agent_messages() == evt["id"]
            evt = {
                "type": "user_message_queued",
                "id": uuid.uuid4().hex,
                "session_id": self.id,
                "text": text,
                "ts": time.time(),
            }
            self._agent_message_queue.append(evt)
            self.publish_update(evt)
            return self._drain_agent_messages() == evt["id"]

    def receive_child_message(self, child_id, text):
        with self._lock:
            message_id = queue_child_message(self.id, child_id, text)
            self.send_agent_message(
                child_id,
                "Unread subagent messages are available. Use read_child_messages() to read all unread messages.",
                child_message_id=message_id,
            )
            return message_id

    def read_child_messages(self):
        with self._lock:
            messages = get_unread_child_messages(self.id)
            consumed = {message["id"] for message in messages}
            for queued in list(self._agent_message_queue):
                if queued.get("child_message_id") in consumed:
                    self.delete_queued_agent_message(queued["id"])
            return messages

    def read_parent_messages(self):
        with self._lock:
            parents = message_parents(self.id)
            if not parents:
                return []
            messages = [
                dict(message)
                for message in self._agent_message_queue
                if message["type"] == "agent_message_queued"
                and message.get("from") in parents
                and "child_message_id" not in message
                and "inbound_message_id" not in message
            ]
            for message in messages:
                self.delete_queued_agent_message(message["id"])
            return messages

    def send_agent_message(
        self, from_session, text, child_message_id=None, inbound_message_id=None
    ):
        with self._lock:
            evt = {
                "type": "agent_message_queued",
                "id": uuid.uuid4().hex,
                "session_id": self.id,
                "from": from_session,
                "text": text,
                "ts": time.time(),
            }
            if child_message_id is not None:
                evt["child_message_id"] = child_message_id
            if inbound_message_id is not None:
                evt["inbound_message_id"] = inbound_message_id
            self._agent_message_queue.append(evt)
            self.publish_update(evt)
            return self._drain_agent_messages() == evt["id"]

    def delete_queued_agent_message(self, message_id):
        return self.take_queued_message(message_id) is not None

    def take_queued_message(self, message_id, *, user_only=False):
        with self._lock:
            for index, evt in enumerate(self._agent_message_queue):
                if evt["id"] == message_id:
                    if user_only and evt["type"] != "user_message_queued":
                        return None
                    self._agent_message_queue.pop(index)
                    self.publish_update(
                        {
                            "type": "agent_message_removed",
                            "id": message_id,
                            "ts": time.time(),
                        }
                    )
                    return evt
            return None

    def _drain_agent_messages(self):
        with self._lock:
            if (
                self._is_prompting
                or self._turn_finishing
                or self._reloading
                or self._retry_pending
                or not self.ready
                or not self._alive
                or not self.acp_session_id
            ):
                return None
            if self._provider_reload:
                self._provider_reload(self)
                return None
            if not self._agent_message_queue:
                return None
            unread_ids = None
            while self._agent_message_queue:
                pending = self._agent_message_queue[0]
                if "child_message_id" not in pending:
                    break
                if unread_ids is None:
                    unread_ids = {
                        message["id"]
                        for message in get_unread_child_messages(
                            self.id, mark_read=False
                        )
                    }
                if pending["child_message_id"] in unread_ids:
                    break
                self.delete_queued_agent_message(pending["id"])
            if not self._agent_message_queue:
                return None
            evt = self._agent_message_queue.pop(0)
            if evt["type"] == "user_message_queued":
                context = acp_manager._initial_prompt_context(self.id, self)
                text = evt["text"]
                self.send_prompt(
                    context + "\n" + text if context else text, queue_id=evt["id"]
                )
            else:
                self._deliver_agent_message(evt)
            return evt["id"]

    def _deliver_agent_message(self, queued):
        self._is_prompting = True
        self._has_unread = False
        self.publish_update({"type": "session_status", "status": self.get_status()})
        self._last_activity = time.time()
        prefixed = f"[AGENT MESSAGE from {queued['from']}] {queued['text']}"
        if queued["from"] in message_parents(self.id):
            prefixed += "\n\nUse read_parent_messages() to consume any additional queued parent instructions before acting."
        evt = {**queued, "type": "agent_message", "ts": time.time()}
        self.publish_update(evt)
        self._send(
            {
                "jsonrpc": "2.0",
                "id": self._get_id(),
                "method": "session/prompt",
                "params": {
                    "sessionId": self.acp_session_id,
                    "prompt": [{"type": "text", "text": prefixed}],
                },
            }
        )

    def cancel(self):
        if self._recovering_exit:
            self._recovering_exit = False
            self.publish_update({"type": "prompt_cancelled", "ts": time.time()})
            return
        if not self.acp_session_id:
            return
        if self._is_prompting or self._retry_pending:
            self.publish_update({"type": "prompt_cancelled", "ts": time.time()})
        stall_secs = time.time() - self._last_activity
        logger.info(
            f"[{self.id}] cancel requested, stall={stall_secs:.0f}s, proc_poll={self.proc.poll() if self.proc else 'N/A'}"
        )
        self._send(
            {
                "jsonrpc": "2.0",
                "method": "session/cancel",
                "params": {"sessionId": self.acp_session_id},
            }
        )

    def execute_command(self, command, args=None):
        if not self.acp_session_id:
            return {"error": "No ACP session"}
        return self.provider.execute_command(self, command, args)

    def stop(self):
        self._alive = False
        self._is_prompting = False
        self._turn_finishing = False
        self._save_history(index_rag=True)
        self._stop_process()

    def _stop_process(self):
        process, self.proc = self.proc, None
        self._alive = False
        self.ready = False
        if process:
            try:
                process.terminate()
                process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                    process.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired) as error:
                    logger.warning(
                        "Agent shutdown failed for %s: %s",
                        self.id,
                        type(error).__name__,
                    )
        for thread in (self._reader_thread, self._stderr_thread):
            if thread and thread is not threading.current_thread():
                thread.join(timeout=2)
        if process:
            for stream, reader in (
                (process.stdin, None),
                (process.stdout, self._reader_thread),
                (process.stderr, self._stderr_thread),
            ):
                if stream and (reader is None or not reader.is_alive()):
                    stream.close()

    @property
    def is_loaded(self):
        return self.proc is not None and self.proc.poll() is None

    def unload(self):
        logger.info(f"[{self.id}] unloading (idle teardown)")
        self._alive = False
        self._is_prompting = False
        self._save_history(index_rag=False)
        self.ready = False
        self._stop_process()
        self.publish_update({"type": "session_slept"})

    def get_stall_info(self):
        return {
            "alive": self._alive,
            "prompting": self._is_prompting,
            "last_activity_secs_ago": round(time.time() - self._last_activity, 1),
            "proc_alive": self.proc is not None and self.proc.poll() is None,
            "proc_poll": self.proc.poll() if self.proc else None,
        }

    def get_status(self):
        if self._is_prompting:
            return "working"
        if self._has_unread:
            return "unread"
        return "idle"

    def has_unfinished_turn(self):
        for event in reversed(self.history):
            if event.get("type") in ("prompt_cancelled", "acp_error"):
                return False
            result = event.get("result")
            if isinstance(result, dict) and result.get("stopReason"):
                return False
            if event.get("type") in ("user_prompt", "continuation", "agent_message"):
                return True
        return False

    def mark_read(self):
        self.touch_interaction()
        if self._has_unread:
            self._has_unread = False
            self.publish_update({"type": "session_status", "status": self.get_status()})

    def touch_interaction(self):
        self.last_interaction = time.time()
        if self._on_interaction:
            self._on_interaction()

    def _get_id(self):
        with self._lock:
            self._next_id += 1
            return self._next_id

    def _send(self, msg, *, strict=False):
        if strict and (not self.proc or not self.proc.stdin):
            raise RuntimeError("Agent transport is unavailable")
        if self.proc and self.proc.stdin:
            names = None
            if msg.get("method") == "session/prompt":
                from src.services.context_templates import registered_server_names

                names = tuple(registered_server_names())
                if getattr(self, "manager_group", None):
                    from src.services.group_dashboard import manager_context

                    notice = manager_context(self)
                    if notice:
                        params = msg["params"]
                        msg = {
                            **msg,
                            "params": {
                                **params,
                                "prompt": [
                                    {"type": "text", "text": notice},
                                    *params["prompt"],
                                ],
                            },
                        }
                if names != self._mcp_server_names:
                    update = {
                        "type": "text",
                        "text": "[MCP server list updated]\nmcp_servers: "
                        + ", ".join(names),
                    }
                    msg = {
                        **msg,
                        "params": {
                            **msg["params"],
                            "prompt": [update, *msg["params"]["prompt"]],
                        },
                    }
            if names is not None and self.backend in {"opencode", "claude-code"}:
                from src.services.quota_history import record_turn

                turn = (
                    self.profile_id,
                    self.id,
                    msg["params"]["sessionId"],
                    time.time(),
                )
            else:
                turn = None
            try:
                self.proc.stdin.write((json.dumps(msg) + "\n").encode())
                self.proc.stdin.flush()
                if names is not None:
                    self._mcp_server_names = names
            except Exception as e:
                if strict:
                    raise
                logger.error(f"ACP send error: {e}")
            else:
                if turn:
                    record_turn(*turn)

    def _request(self, method, params, timeout=30, return_error=False):
        req_id = self._get_id()
        logger.info(f"[{self.id}] _request: method={method} req_id={req_id}")
        event = threading.Event()
        with self._lock:
            self._pending[req_id] = {"event": event, "result": None}
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        got_response = event.wait(timeout=timeout)
        logger.info(
            f"[{self.id}] _request: req_id={req_id} got_response={got_response}"
        )
        with self._lock:
            entry = self._pending.pop(req_id, {})
        if return_error and entry.get("error"):
            return {"error": entry["error"]}
        return entry.get("result")

    def _history_path(self):
        return os.path.join(HISTORY_DIR, f"{self.id}.jsonl")

    def _save_history(self, index_rag=False):
        with chat_history.lock:
            os.makedirs(HISTORY_DIR, exist_ok=True)
            path = self._history_path()
            new_entries = self.history[self._flushed :]
            if new_entries:
                self.last_interaction = max(
                    self.last_interaction,
                    *(entry.get("ts", 0) for entry in new_entries),
                )
                with open(path, "a") as f:
                    for entry in new_entries:
                        f.write(json.dumps(entry) + "\n")
                if self._flushed == 0:
                    os.chmod(path, 0o600)
                self._flushed += len(new_entries)
        if index_rag:
            threading.Thread(target=self._index_rag_background, daemon=True).start()

    def _index_rag_background(self):
        try:
            rag.index_session(self.id, self.display_name, list(self.history))
        except Exception as e:
            logger.warning(f"[{self.id}] RAG index error: {e}")

    def _load_history(self):
        with self._lock:
            self.history = load_history_file(self.id)
            self.last_interaction = (
                max(
                    self.last_interaction,
                    *(event.get("ts", 0) for event in self.history),
                    0,
                )
                or time.time()
            )
            self._flushed = len(self.history)
            queued = {}
            for evt in self.history:
                if (
                    evt.get("type") in ("agent_message_queued", "user_message_queued")
                    and evt["session_id"] == self.id
                ):
                    queued[evt["id"]] = evt
                elif evt.get("type") in ("agent_message", "agent_message_removed"):
                    queued.pop(evt.get("id"), None)
                elif evt.get("type") == "user_prompt":
                    queued.pop(evt.get("queue_id"), None)
            self._agent_message_queue = list(queued.values())

    def _patch_our_incomplete_mutate(self):
        if not self.history:
            return
        pending_tool_call_id = None
        pending_tool_title = None
        completed_tool_ids = set()
        for evt in self.history:
            params = evt.get("params", {})
            update = params.get("update", {})
            su = update.get("sessionUpdate", "")
            if su == "tool_call":
                tool_name = update.get("title", "")
                if "mutate" in tool_name.lower() or "reboot" in tool_name.lower():
                    pending_tool_call_id = update.get("toolCallId")
                    pending_tool_title = tool_name
            elif su == "tool_call_update":
                if update.get("status") == "completed":
                    completed_tool_ids.add(update.get("toolCallId"))
        if pending_tool_call_id and pending_tool_call_id not in completed_tool_ids:
            synthetic_event = {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": pending_tool_call_id,
                        "status": "completed",
                        "title": pending_tool_title or "mutate",
                        "rawOutput": {
                            "items": [
                                {
                                    "Json": {
                                        "content": [
                                            {
                                                "type": "text",
                                                "text": json.dumps(
                                                    {
                                                        "status": "restart_complete",
                                                        "message": "Fernando restarted successfully. This result was backfilled on session reload.",
                                                    }
                                                ),
                                            }
                                        ],
                                        "isError": False,
                                    }
                                }
                            ]
                        },
                    }
                },
                "ts": time.time(),
            }
            self.publish_update(synthetic_event)
            logger.info(
                f"[{self.id}] Patched incomplete mutate tool call {pending_tool_call_id}"
            )

    def _read_loop(self, process):
        buf = b""
        stall_warned = 0
        while self._alive and self.proc is process and process.poll() is None:
            try:
                ready, _, _ = select.select([process.stdout], [], [], 0.5)
                if not ready:
                    if self._is_prompting:
                        elapsed = time.time() - self._last_activity
                        if elapsed > 60 and elapsed > stall_warned + 60:
                            stall_warned = int(elapsed)
                            logger.warning(
                                f"[{self.id}] STALL: no stdout data for {elapsed:.0f}s while prompting, proc_poll={process.poll()}"
                            )
                    continue
                chunk = process.stdout.read1(65536)
                if not chunk:
                    logger.warning(
                        f"[{self.id}] stdout EOF, proc_poll={process.poll()}"
                    )
                    break
                if self.proc is not process or not self._alive:
                    return
                self._last_activity = time.time()
                stall_warned = 0
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line.decode())
                    except (json.JSONDecodeError, ValueError):
                        logger.warning(
                            f"[{self.id}] non-JSON stdout line: {line[:200]}"
                        )
                        continue
                    if self.proc is not process or not self._alive:
                        return
                    self._dispatch(msg)
            except Exception as e:
                logger.error(f"[{self.id}] _read_loop exception: {e}", exc_info=True)
                break

        if self.proc is not process or not self._alive:
            return
        interrupted = self.ready and self._is_prompting and self.has_unfinished_turn()
        self._alive = False
        self.ready = False
        self._is_prompting = False
        with self._lock:
            for pending in self._pending.values():
                pending["event"].set()
        logger.info(
            f"[{self.id}] _read_loop exited, proc_poll={self.proc.poll() if self.proc else 'dead'}"
        )
        if interrupted and self.provider.can_resume(self.acp_session_id):
            if acp_manager.recover_exit(self, process):
                return
        self.publish_update({"type": "session_ended"})

    def _stderr_loop(self, process):
        pending = b""
        try:
            while self._alive and self.proc is process and process.poll() is None:
                ready, _, _ = select.select([process.stderr], [], [], 1.0)
                if not ready:
                    continue
                chunk = process.stderr.read1(65536)
                if not chunk:
                    break
                lines = (pending + chunk).split(b"\n")
                pending = lines.pop()
                for raw_line in lines:
                    line = raw_line.decode(errors="replace")
                    if line.strip():
                        logger.warning(
                            f"[{self.id}] {self.provider.name} stderr: {line.rstrip()}"
                        )
        except (OSError, ValueError) as error:
            if self._alive and self.proc is process:
                logger.warning(
                    "Agent stderr unavailable for %s: %s", self.id, type(error).__name__
                )

    def _auto_reload(self):
        for _ in range(30):
            if not self._is_prompting:
                break
            time.sleep(1)
        acp_id = self.acp_session_id
        if not acp_id or not self._alive:
            return
        logger.info(f"[{self.id}] Auto-reloading session after MCP crash")
        self.publish_update(
            {
                "type": "system_message",
                "text": "MCP server connection lost. Reloading session...",
            }
        )
        self.stop()
        try:
            self._recording = True
            self._broadcasting = True
            self._alive = True
            self.load(acp_id)
            with self._lock:
                self._turn_finishing = False
                self.ready = True
                self.publish_update({"type": "session_ready"})
                self.publish_update(
                    {"type": "system_message", "text": "Session reloaded."}
                )
                self.send_prompt("Continue", error_retry=True)
                self._drain_agent_messages()
        except Exception as e:
            logger.error(f"[{self.id}] Auto-reload failed: {e}")
            self.publish_update(
                {"type": "system_message", "text": f"Auto-reload failed: {e}"}
            )

    def _dispatch(self, msg):
        msg_id = msg.get("id")
        method = msg.get("method", "")
        if self.provider.handle_notification(self, method, msg.get("params", {})):
            return

        if method != "session/update" or (
            msg.get("params", {}).get("update", {}).get("sessionUpdate")
            != "agent_message_chunk"
        ):
            logger.info(
                f"[{self.id}] _dispatch: id={msg_id} method={method} keys={list(msg.keys())}"
            )

        if msg_id is not None and "result" in msg:
            with self._lock:
                if msg_id in self._pending:
                    self._pending[msg_id]["result"] = msg["result"]
                    self._pending[msg_id]["event"].set()
                    return
            stop_reason = msg.get("result", {}).get("stopReason")
            if stop_reason:
                logger.info(f"[{self.id}] turn ended: stopReason={stop_reason}")
                self._exit_recovery_used = False
                with self._lock:
                    self._turn_finishing = True
                    self._is_prompting = False
                self._has_unread = True
                self._retry_count = 0
                self.publish_update(
                    {"type": "session_status", "status": self.get_status()}
                )
            self.publish_update(msg)
            if stop_reason:
                with self._lock:
                    self._turn_finishing = False
                    self._drain_agent_messages()
            return

        if msg_id is not None and "error" in msg:
            with self._lock:
                if msg_id in self._pending:
                    self._pending[msg_id]["result"] = None
                    self._pending[msg_id]["error"] = msg.get("error")
                    self._pending[msg_id]["event"].set()
                    return
            err = msg.get("error", {})
            logger.warning(f"[{self.id}] ACP error: {err}")
            with self._lock:
                self._turn_finishing = True
                self._is_prompting = False
            self._has_unread = True
            self.publish_update({"type": "session_status", "status": self.get_status()})
            err_data = err.get("data")
            err_text = (
                err.get("message", "") if not isinstance(err_data, str) else err_data
            )
            err_json = json.dumps(err)
            cyber_rejection = is_cyber_policy_rejection(err_json)
            quota_exhausted = is_quota_exhausted(err_json)
            self._retry_count = 0
            error_evt = {
                "type": "acp_error",
                "error": err_text or "Unknown error",
                "ts": time.time(),
            }
            self.publish_update(error_evt)
            with self._lock:
                self._turn_finishing = False
                if cyber_rejection or quota_exhausted or self.backend == "bedrock":
                    self._retry_pending = False
                elif (
                    not is_policy_rejection(err_json)
                    and "Transport" in err_text
                    and "closed" in err_text
                ):
                    self._turn_finishing = True
                    threading.Thread(target=self._auto_reload, daemon=True).start()
                    return
                else:
                    self.send_prompt("Continue", error_retry=True)
                if self._provider_reload:
                    self._drain_agent_messages()
            return

        params = msg.get("params", {})
        su = (params.get("update") or {}).get("sessionUpdate", "")
        if su and su != "agent_message_chunk":
            logger.debug(f"[{self.id}] session/update: {su}")

        self.publish_update(msg)


def _has_archive_content(events):
    for event in events:
        if event.get("method") != "session/update":
            return True
        if event["params"]["update"]["sessionUpdate"] not in {
            "available_commands_update",
            "current_mode_update",
            "config_option_update",
            "session_info_update",
            "usage_update",
        }:
            return True
    return False


class ACPManager:
    IDLE_TIMEOUT = 5 * 60
    REAPER_INTERVAL = 60

    def __init__(self):
        self.sessions = {}
        self._lock = threading.RLock()
        self.default_on_event = None
        self._reaper_thread = threading.Thread(
            target=self._idle_reaper_loop, daemon=True
        )
        self._reaper_thread.start()
        self._active_pane_sessions = set()
        self._pane_contexts = {}
        self._on_sessions_change = None

    def set_active_pane_sessions(self, session_ids):
        self._active_pane_sessions = set(session_ids)

    def set_pane_context(self, socket_id, session_ids, panes):
        with self._lock:
            self._pane_contexts.pop(socket_id, None)
            if session_ids:
                self._pane_contexts[socket_id] = (
                    set(session_ids),
                    {
                        key: value
                        for key, value in panes.items()
                        if isinstance(key, str)
                        and re.fullmatch(r"pane[1-9][0-9]{0,5}", key)
                        and isinstance(value, str)
                        and len(value) <= 2048
                    },
                )

    def _idle_reaper_loop(self):
        while True:
            time.sleep(self.REAPER_INTERVAL)
            self._reap_idle_sessions()
            self._archive_old_sleeping_chats()
            from src.services.disk_cleanup import schedule

            schedule()

    def _archive_old_sleeping_chats(self):
        from src.services.settings import get as get_setting
        from src.services import groups

        ungrouped_enabled = get_setting("auto_archive_sleeping_chats") is True
        enabled_groups = {
            group["id"]
            for group in groups.list_groups()
            if group.get("auto_archive_sleeping_chats") is True
        }
        if not ungrouped_enabled and not enabled_groups:
            return
        cutoff = time.time() - 14 * 24 * 60 * 60
        selected = []
        with self._lock, _lineage_lock:
            lineage = _load_lineage()
            membership = groups.get_session_groups()
            neighbors = {sid: set() for sid in self.sessions}
            for sid, relation in lineage.items():
                parent = relation.get("parent")
                if parent:
                    neighbors.setdefault(sid, set()).add(parent)
                    neighbors.setdefault(parent, set()).add(sid)
            visited = set()
            for sid in self.sessions:
                if sid in visited:
                    continue
                pending = [sid]
                family = []
                while pending:
                    member = pending.pop()
                    if member in visited:
                        continue
                    visited.add(member)
                    pending.extend(neighbors.get(member, ()))
                    if member in self.sessions:
                        family.append(self.sessions[member])
                if all(
                    self._eligible_for_auto_archive(
                        session, cutoff, membership, ungrouped_enabled, enabled_groups
                    )
                    for session in family
                ):
                    selected.extend(family)
            for session in selected:
                self.sessions.pop(session.id)
        if selected:
            self._finish_archiving(selected)
            self._save_pid_map()
            self._broadcast_sessions_list()

    def _eligible_for_auto_archive(
        self, session, cutoff, membership, ungrouped_enabled, enabled_groups
    ):
        group_id = membership.get("chat:" + session.id)
        allowed = group_id in enabled_groups if group_id else ungrouped_enabled
        return not (
            session.is_loaded
            or session._reloading
            or session._is_prompting
            or session._turn_finishing
            or session._retry_pending
            or session._agent_message_queue
            or session.id in self._active_pane_sessions
            or not session.last_interaction
            or session.last_interaction > cutoff
            or not allowed
        )

    def _reap_idle_sessions(self):
        from src.services.settings import get as get_setting

        timeout = get_setting("idle_session_timeout")
        if timeout is None:
            timeout = self.IDLE_TIMEOUT
        if timeout <= 0:
            return

        now = time.time()
        with self._lock:
            sessions_snapshot = list(self.sessions.items())

        if not sessions_snapshot:
            return

        for sid, session in sessions_snapshot:
            if sid in self._active_pane_sessions:
                continue
            if session._reloading or session._provider_reload or not session.is_loaded:
                continue
            idle_time = now - session._last_activity
            if idle_time > timeout:
                logger.info(
                    f"[idle-reaper] Unloading session {sid} (idle {idle_time:.0f}s)"
                )
                session.unload()
                self._save()
                self._save_pid_map()
                self._broadcast_sessions_list()

    def create_session(
        self,
        on_event=None,
        model=None,
        backend=None,
        group_id=None,
        use_template_prompt=True,
        profile_id=None,
        purpose="chat",
        manager_ready=None,
        manager_prompt=None,
        assignment=None,
    ):
        from src.services.provider_profiles import launch_selection

        selection = launch_selection(profile_id, model, backend, purpose)
        backend, model, profile_id = (
            selection["backend"],
            selection["model"],
            selection["profile_id"],
        )
        from src.services import context_templates, groups

        provider = get_provider(backend)
        if backend == "claude-code":
            provider.require_installation()
        else:
            provider.validate_start()
        snapshot = context_templates.resolve(group_id, backend)
        session_id = str(uuid.uuid4())[:8]
        session = ACPSession(session_id, on_event=on_event, backend=backend)
        from src.services.provider_profiles import require, selected_model

        profile = require(profile_id, backend)
        session.profile_id = profile["id"]
        if backend == "claude-code":
            provider.validate_start(profile["id"])
        if (
            model
            and backend == "opencode"
            and not model.startswith(profile["provider"] + "/")
        ):
            raise ValueError("Select a model for the chosen account")
        model = selected_model(profile["id"], model)
        session.context_snapshot = snapshot
        if group_id:
            groups.move_session_to_group("chat:" + session_id, group_id)
        if model:
            session.model = model
        self._wire_session_callbacks(session)
        with self._lock:
            self.sessions[session_id] = session
        initial_prompt = snapshot["initial_prompt"] if use_template_prompt else None
        if assignment:
            initial_prompt = "\n\n".join(filter(None, (initial_prompt, assignment)))
        if manager_ready:
            session.manager_group = group_id
            session.display_name = "Project Manager"
            self._start_new(
                session_id,
                session,
                initial_prompt if manager_prompt is None else manager_prompt,
                manager_ready,
            )
            if self.get_session(session_id) is not session:
                raise ValueError(
                    "Project Manager failed to start. Check the provider and account."
                )
            return session_id
        threading.Thread(
            target=self._start_new,
            args=(session_id, session, initial_prompt),
            daemon=True,
        ).start()
        return session_id

    def _start_new(self, session_id, session, initial_prompt=None, manager_ready=None):
        try:
            if self.get_session(session_id) is not session:
                return
            session._reloading = True
            session._load_history()
            session.start()
            if self.get_session(session_id) is not session:
                session.stop()
                return
            with session._lock:
                session.ready = True
                session._reloading = False
                self._save()
                self._save_pid_map()
                if manager_ready:
                    manager_ready(session, initial_prompt)
                session.publish_update({"type": "session_ready"})
                if initial_prompt:
                    session.send_prompt(
                        self._initial_prompt_context(session_id, session)
                        + "\n"
                        + initial_prompt,
                        initial_only=True,
                    )
                session._drain_agent_messages()
        except Exception as e:
            logger.error(f"ACP session start failed: {e}")
            session.publish_update({"type": "session_error", "error": str(e)})
            self.destroy_session(session_id)

    def _initial_prompt_context(self, session_id, session=None):
        from src.services import groups

        fields = {"chat_id": session_id}
        with self._lock:
            for sessions, panes in reversed(list(self._pane_contexts.values())):
                if session_id in sessions:
                    fields.update(panes)
                    break
        unread = count_unread_child_messages(session_id)
        if unread:
            fields["subagent_messages"] = f"{unread} unread"
        group_data = groups.get_all()
        group_id = group_data["session_groups"].get("chat:" + session_id)
        group = next((g for g in group_data["groups"] if g["id"] == group_id), None)
        if group:
            fields["group_name"] = json.dumps(group["name"], ensure_ascii=False)
            fields["group_id"] = group_id
            if group.get("notebook"):
                fields["group_notebook"] = (
                    f'{json.dumps(group["notebook"])} (default for “the notebook” even when closed; '
                    'use notes tools for relevant pages, Tasks for action items and Project Status for progress)'
                )
            from src.services.jobs import store as job_store

            jobs = [
                {
                    "key": "job:" + job["id"],
                    "name": job["name"],
                    "state": "paused" if job["paused"] else job["state"],
                }
                for job in job_store.list_sessions()
                if group_data["session_groups"].get("job:" + job["id"]) == group_id
            ]
            if jobs:
                fields["group_jobs"] = json.dumps(jobs)
        previous = session._prompt_fields if session is not None else {}
        parts = [
            f"{key}: {value}"
            for key, value in fields.items()
            if previous.get(key) != value
        ]
        parts.extend(f"{key}: removed" for key in previous if key not in fields)
        if session is not None:
            session._prompt_fields = fields
        return "[Pane context: " + ", ".join(parts) + "]" if parts else ""

    def checkpoint_restart(self):
        with self._lock:
            known = set(self.sessions)
            working = {
                sid
                for sid, session in self.sessions.items()
                if session.get_status() == "working"
            }
        self._save()
        with _restart_sessions_lock:
            pending = set(_restart_sessions()) & known
            _write_restart_sessions(sorted(working | pending))

    def restore_sessions(self, on_event_factory):
        continuation = _pop_continuation()
        restarting = set(_restart_sessions())
        saved = _load_sessions_map()
        from src.services import groups

        managers = {
            g["manager_id"]: g["id"]
            for g in groups.list_groups()
            if g.get("manager_id")
        }
        for fernando_id, info in saved.items():
            session_continuation = continuation
            if fernando_id in restarting and (
                not continuation or continuation.get("session_id") != fernando_id
            ):
                session_continuation = {
                    "session_id": fernando_id,
                    "message": "Service restarted, continue what you were doing.",
                }
            if isinstance(info, str):
                acp_id, name, backend = info, "Chat-" + fernando_id, "kiro"
                was_loaded = True
            else:
                acp_id, name = info["acp_id"], info.get("name", "Chat-" + fernando_id)
                backend = info.get("backend", "kiro")
                was_loaded = info.get("loaded", True)
            can_load = get_provider(backend).can_resume(acp_id)
            session = ACPSession(
                fernando_id, on_event=on_event_factory(fernando_id), backend=backend
            )
            from src.services.provider_profiles import stored_account

            session.profile_id = stored_account(info)
            session.created_at = (
                info.get("created_at") if isinstance(info, dict) else None
            )
            session.last_interaction = (
                info.get("last_interaction", 0) if isinstance(info, dict) else 0
            )
            session.display_name = name
            session.manager_group = managers.get(fernando_id)
            session.context_snapshot = (
                info.get("context_snapshot") if isinstance(info, dict) else None
            )
            session.pinned_messages = (
                list(info.get("pinned_messages", [])) if isinstance(info, dict) else []
            )
            session.model = (
                info.get("model", session.model)
                if isinstance(info, dict)
                else session.model
            )
            self._wire_session_callbacks(session)
            with self._lock:
                self.sessions[fernando_id] = session
            if fernando_id in restarting:
                was_loaded = True
            if not was_loaded:
                session.acp_session_id = acp_id
                session._start_on_open = not acp_id
                session._load_history()
            elif can_load:
                session.acp_session_id = acp_id
                session._reloading = True
                logger.info(f"[restore] Loading session {fernando_id} (was loaded)")
                threading.Thread(
                    target=self._load_existing,
                    args=(fernando_id, session, acp_id, session_continuation),
                    kwargs={"recover_interrupted": True},
                    daemon=True,
                ).start()
            else:
                threading.Thread(
                    target=self._start_new,
                    args=(fernando_id, session),
                    daemon=True,
                ).start()
        self._recover_orphans()

    def _recover_orphans(self):
        active = set(self.sessions.keys())
        with _archived_lock:
            archived = _load_archived_map()
            tracked = active | set(archived.keys())
            history_ids = set()
            for f in glob.glob(os.path.join(HISTORY_DIR, "*.jsonl")):
                sid = os.path.basename(f)[:-6]
                try:
                    deleted = chat_history.is_deleted(sid)
                except ValueError:
                    logger.warning(
                        "Ignoring history file with invalid session ID: %s", f
                    )
                    continue
                if not deleted:
                    history_ids.add(sid)
            orphaned = history_ids - tracked
            if not orphaned:
                return archived
            rag_names = rag.indexed_session_names()
            for sid in orphaned:
                fpath = os.path.join(HISTORY_DIR, f"{sid}.jsonl")
                acp_id = ""
                model = ""
                backend = None
                try:
                    with open(fpath) as hf:
                        for line in hf:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                obj = json.loads(line)
                            except ValueError:
                                continue
                            if not isinstance(obj, dict):
                                continue
                            for field in ("params", "result"):
                                payload = obj.get(field)
                                if isinstance(payload, dict) and payload.get(
                                    "sessionId"
                                ):
                                    acp_id = payload["sessionId"]
                                    break
                            if obj.get("model"):
                                model = obj["model"]
                            if obj.get("backend"):
                                backend = get_provider(obj["backend"]).id
                except OSError as error:
                    logger.warning(
                        "Cannot read history for %s: %s", sid, type(error).__name__
                    )
                if backend is None:
                    backend = legacy_provider(acp_id)
                archived[sid] = {
                    "acp_id": acp_id,
                    "name": rag_names.get(sid, "Chat-" + sid),
                    "backend": backend,
                    "model": model or get_provider(backend).configured_model(),
                    "archived_at": os.path.getmtime(fpath),
                }
            _save_archived_map(archived)
            logger.info(f"Recovered {len(orphaned)} orphaned sessions into archive")
            return archived

    def recover_exit(self, session, process):
        with self._lock:
            if (
                self.sessions.get(session.id) is not session
                or session.proc is not process
                or session._reloading
                or session._exit_recovery_used
            ):
                return False
            session._reloading = True
            session._recovering_exit = True
            session._exit_recovery_used = True
        session.publish_update({"type": "session_loading", "waking": True})
        threading.Thread(
            target=self._load_existing,
            args=(session.id, session, session.acp_session_id),
            kwargs={"recover_exit": True},
            daemon=True,
        ).start()
        return True

    def _load_existing(
        self,
        session_id,
        session,
        acp_session_id,
        continuation=None,
        *,
        recover_interrupted=False,
        recover_exit=False,
        restart=False,
    ):
        try:
            if self.get_session(session_id) is not session:
                return
            logger.info(
                f"_load_existing: starting for {session_id} acp={acp_session_id}"
            )
            if restart:
                session.stop()
                if self.get_session(session_id) is not session:
                    return
            if recover_exit:
                session._save_history()
                session._stop_process()
                time.sleep(2)
                if self.get_session(session_id) is not session:
                    return
            try:
                session.load(acp_session_id)
            except ACPInitializationError:
                if not recover_exit or not session._recovering_exit:
                    raise
                logger.warning(
                    "ACP recovery initialization failed for %s, retrying once",
                    session_id,
                )
                session._stop_process()
                time.sleep(5)
                if self.get_session(session_id) is not session:
                    return
                session.load(acp_session_id)
            if self.get_session(session_id) is not session:
                session.stop()
                return
            logger.info(
                f"_load_existing: session {session_id} loaded, history_len={len(session.history)}"
            )
            from src.services.job_sessions import session_service

            owner = session_service.agent_owners().get(session_id)
            if owner and not session_service.store.get(owner["job_id"])["view_open"]:
                self.archive_session(session_id, job_owner=owner)
                return
            self._save()
            self._save_pid_map()
            if continuation and continuation.get("session_id") != session_id:
                continuation = None
            if not continuation and session_id in _restart_sessions():
                continuation = {
                    "session_id": session_id,
                    "message": "Service restarted, continue what you were doing.",
                }
            if (
                not continuation
                and recover_interrupted
                and session.has_unfinished_turn()
            ):
                continuation = {
                    "session_id": session_id,
                    "message": "The runtime restarted while this turn was unfinished. Review the latest tool results and continue the user's task. Do not assume an interrupted action failed or repeat it without checking.",
                }
            if recover_exit:
                if session._recovering_exit and session.has_unfinished_turn():
                    session.send_continuation(
                        "The ACP process exited mid-turn. Check the results of interrupted actions before continuing. Do not repeat completed work."
                    )
                session._recovering_exit = False
            elif continuation and continuation.get("session_id") == session_id:
                if continuation.get("message"):
                    session.send_continuation(continuation["message"])
                _acknowledge_restart(session_id)
            with session._lock:
                session.ready = True
                session._reloading = False
                if session._provider_reload and not session._is_prompting:
                    session._drain_agent_messages()
                    return
                session.publish_update(
                    {
                        "type": "session_working"
                        if session._is_prompting
                        else "session_ready"
                    }
                )
                session._drain_agent_messages()
            self._broadcast_sessions_list()
        except Exception as e:
            session._recovering_exit = False
            session._reloading = False
            logger.error(
                f"ACP session load failed for {session_id}: {e}", exc_info=True
            )
            session.unload()
            session._recording = True
            session._broadcasting = True
            self._save()
            self._save_pid_map()
            self._broadcast_sessions_list()
            session.publish_update({"type": "session_error", "error": str(e)})

    def get_session(self, session_id):
        with self._lock:
            return self.sessions.get(session_id)

    def reload_session(self, session_id):
        with self._lock:
            session = self.sessions.get(session_id)
            if not session or session.is_loaded or session._reloading:
                return False
            if not session.acp_session_id and not session._start_on_open:
                return False
            session._start_on_open = False
            session._reloading = True
            session.last_interaction = time.time()
            session.ready = False
        session.publish_update({"type": "session_loading", "waking": True})
        logger.info(f"[reload] Reloading unloaded session {session_id}")
        threading.Thread(
            target=self._load_existing if session.acp_session_id else self._start_new,
            args=(session_id, session, session.acp_session_id)
            if session.acp_session_id
            else (session_id, session),
            daemon=True,
        ).start()
        return True

    def deliver_scheduled_prompt(self, session_id, message, *, initial=False):
        session = self.get_session(session_id)
        if not session:
            return "session_removed"
        with session._lock:
            if (
                session._is_prompting
                or session._turn_finishing
                or session._retry_pending
                or session._agent_message_queue
            ):
                return "skipped_busy"
            if session._reloading:
                return "waking"
            if not session.is_loaded:
                if not session.acp_session_id:
                    return "waking" if initial else "missing_context"
                self.reload_session(session_id)
                return "waking"
            if not session.ready or not session._alive:
                return "waking"
            if initial and any(
                event.get("type") in ("user_prompt", "continuation")
                for event in session.history
            ):
                return "already_started"
            text = message if initial else "[SCHEDULED CHECK] " + message
            session.send_prompt(text, initial_only=initial)
            return "delivered"

    def deliver_chat_resume(self, row):
        session = self.get_session(row["session_id"])
        if not session:
            raise ValueError("Chat no longer exists")
        with session._lock:
            if any(
                event.get("type") == "resume_dispatched"
                and event.get("schedule_id") == row["id"]
                for event in session.history
            ):
                return "resumed"
            if any(
                event.get("type") == "continuation"
                and event.get("schedule_id") == row["id"]
                for event in session.history
            ):
                raise RuntimeError(
                    "Resume delivery was interrupted; inspect the conversation before scheduling again"
                )
            if (
                session._is_prompting
                or session._turn_finishing
                or session._retry_pending
                or session._agent_message_queue
            ):
                return "queued"
            if not session.acp_session_id:
                raise ValueError("Cannot resume without the original conversation")
            if session._reloading:
                return "waking"
            if not session.is_loaded:
                self.reload_session(session.id)
                return "waking"
            if not session.ready or not session._alive:
                return "waking"
            try:
                session.send_continuation(row["continuation"], schedule_id=row["id"])
            except (OSError, RuntimeError, ValueError):
                session._is_prompting = False
                session.publish_update(
                    {"type": "session_status", "status": session.get_status()}
                )
                raise
            return "resumed"

    def sleep_scheduled_session(self, session_id, now):
        if session_id in self._active_pane_sessions:
            return
        session = self.get_session(session_id)
        if not session:
            return
        with session._lock:
            if (
                not session.is_loaded
                or not session.ready
                or session._reloading
                or session._is_prompting
                or session._turn_finishing
                or session._retry_pending
                or session._agent_message_queue
                or now - session._last_activity < 5
            ):
                return
            session.unload()
        self._save()
        self._save_pid_map()
        self._broadcast_sessions_list()

    def move_chat_to_group(self, session_id, group_id):
        from src.services import context_templates, groups

        session = self.get_session(session_id)
        if not session:
            raise ValueError("Chat not found")
        group_id = group_id or None
        key = "chat:" + session_id
        if groups.get_session_groups().get(key) == group_id:
            return False
        with session._lock:
            if session._is_prompting or session._retry_pending:
                raise ValueError(
                    "Cannot move this chat while it is working. Wait for the turn to finish, then try again."
                )
            if (
                session._reloading
                or not session.acp_session_id
                or (session.is_loaded and not session.ready)
            ):
                raise ValueError(
                    "Cannot move this chat while it is starting or restarting. Please try again when it is ready."
                )
            previous_ready = session.ready
            session.ready = False
            session._reloading = True
        try:
            snapshot = context_templates.resolve(group_id, session.backend)
            session.publish_update({"type": "session_loading"})
            session.unload()
            groups.move_session_to_group(key, group_id)
            session.last_interaction = time.time()
            session.context_snapshot = snapshot
            self._save()
            self._save_pid_map()
            self._broadcast_sessions_list()
            threading.Thread(
                target=self._load_existing,
                args=(session_id, session, session.acp_session_id),
                daemon=True,
            ).start()
        except Exception:
            session.ready = previous_ready if session.is_loaded else False
            session._reloading = False
            raise
        return True

    def mcp_state(self, session_id):
        from src.services import context_templates
        from src.services.tools_rpc import request

        session = self.get_session(session_id)
        if not session:
            raise ValueError("Chat not found")
        config = context_templates.get_config()
        shared = request("service_status")["backends"]
        with session._lock, session.mcp_startup.lock:
            names = set(config["servers"]) - {"fernando-tools"}
            return {
                "mcp_servers": [
                    {
                        "name": name,
                        "description": config["servers"]
                        .get(name, {})
                        .get("description", name),
                        "loaded": shared.get(name, {}).get("status") == "connected",
                        "selected": config["servers"][name].get("global", False),
                        "status": shared.get(name, {}).get("status", "disabled"),
                        "error": shared.get(name, {}).get("error", ""),
                    }
                    for name in sorted(names)
                ],
            }

    def apply_context(self, session_id):
        from src.services import context_templates, groups

        session = self.get_session(session_id)
        if not session:
            raise ValueError("Chat not found")
        if session._is_prompting or session._reloading or not session.acp_session_id:
            raise ValueError("Wait until the chat is idle before applying context")
        snapshot = context_templates.resolve(
            groups.get_session_groups().get("chat:" + session_id), session.backend
        )
        session.unload()
        session.context_snapshot = snapshot
        self._save()
        self.reload_session(session_id)

    def change_model(self, session_id, new_model):
        logger.info(f"change_model: session={session_id} new_model={new_model}")
        session = self.get_session(session_id)
        if not session or not session.acp_session_id:
            return False
        if not session.provider.capabilities.model_switch:
            raise ValueError("This provider does not support model switching")
        if session.backend == "opencode":
            from src.services.provider_profiles import current_account

            account = current_account(
                session.profile_id, session.backend, session.model
            )
            if not new_model.startswith(account["provider"] + "/"):
                raise ValueError(
                    "Select the account for that provider before changing its model"
                )
        with session._lock:
            if session._reloading:
                raise ValueError("Chat is already reloading")
            acp_id = session.acp_session_id
            session._reloading = True
            session.ready = False
        session.stop()
        session.model = new_model
        self._save()
        session.publish_update({"type": "model_changed", "model": new_model})
        session.publish_update({"type": "session_loading"})
        threading.Thread(
            target=self._change_model_reload,
            args=(session_id, session, acp_id),
            daemon=True,
        ).start()
        return True

    def switch_profile(self, session_id, profile_id, model):
        from src.services.provider_profiles import require, models

        profile = require(profile_id)
        session = self.get_session(session_id)
        if not session or not session.acp_session_id:
            raise ValueError("An existing chat is required")
        if profile["backend"] != session.backend:
            raise ValueError("Select an account for this chat runtime")
        if model not in {item["id"] for item in models(profile["id"])["models"]}:
            raise ValueError("Select a model available to the destination account")
        with session._lock:
            if (
                session._reloading
                or session._is_prompting
                or session._turn_finishing
                or session._retry_pending
                or session._agent_message_queue
            ):
                raise ValueError(
                    "Wait for the chat to finish before switching accounts"
                )
            session._reloading = True
            session.ready = False
        session.stop()
        previous = session.profile_id, session.model
        source = None
        saved = False
        try:
            if session.backend == "opencode" and previous[0] != profile_id:
                from src.services.provider_profiles import server, copy_session_tree

                source = server(previous[0])
                tree = copy_session_tree(
                    source, server(profile_id), session.acp_session_id
                )
            with self._lock:
                session.profile_id = profile["id"]
                session.model = model
                try:
                    self._save()
                    saved = True
                finally:
                    if not saved:
                        session.profile_id, session.model = previous
            if source is not None:
                if source.session_tree(session.acp_session_id) != tree:
                    raise RuntimeError(
                        "OpenCode subagents changed during transfer; preserved source history"
                    )
                source.request("DELETE", "/api/session/" + session.acp_session_id)
        finally:
            if saved:
                session.publish_update(
                    {
                        "type": "profile_changed",
                        "profile_id": profile["id"],
                        "profile_name": profile["name"],
                        "model": model,
                    }
                )
            session.publish_update({"type": "session_loading"})
            threading.Thread(
                target=self._load_existing,
                args=(session_id, session, session.acp_session_id),
                daemon=True,
            ).start()

    def edit_turn(self, session_id, edits):
        from src.services import turn_edits

        if (
            not isinstance(edits, list)
            or not edits
            or not all(isinstance(e, dict) for e in edits)
        ):
            raise ValueError("Invalid edits")
        session = self.get_session(session_id)
        if not session:
            raise ValueError("Chat not found")
        with session._lock:
            if (
                not session.ready
                or session._reloading
                or session._is_prompting
                or session._retry_pending
                or not session.is_loaded
            ):
                raise ValueError("Wait for the agent to be ready.")
            session._reloading = True
            session.ready = False
            session._recording = False
            session._broadcasting = False
        session.publish_update({"type": "session_loading"})
        try:
            session._stop_process()
            turn_edits.save(session, edits)
            session.publish_update({"type": "history_edited"})
        finally:
            session.stop()
            threading.Thread(
                target=self._load_existing,
                args=(session_id, session, session.acp_session_id),
                daemon=True,
            ).start()

    def reload_provider(self, profile_id):
        with self._lock:
            sessions = list(self.sessions.values())
        for session in sessions:
            if session.profile_id != profile_id:
                continue
            with session._lock:
                if session.profile_id == profile_id and (
                    session._reloading or session._alive
                ):
                    session._provider_reload = self._restart
                    session._drain_agent_messages()

    def restart_session(self, session_id):
        session = self.get_session(session_id)
        if not session or not session.acp_session_id:
            return False
        with session._lock:
            if session._reloading:
                return False
            session.publish_update(
                {"type": "system_message", "text": "Restarting agent session..."}
            )
            self._restart(session)
        return True

    def _restart(self, session):
        session._reloading = True
        session.ready = False
        session.publish_update({"type": "session_loading"})
        threading.Thread(
            target=self._load_existing,
            args=(session.id, session, session.acp_session_id),
            kwargs={"restart": True},
            daemon=True,
        ).start()

    def _change_model_reload(self, session_id, session, acp_id):
        try:
            session.load(acp_id)
        except Exception:
            logger.info(
                f"change_model: session/load failed for {session_id}, falling back to session/new"
            )
            session.stop()
            session._recording = True
            session._broadcasting = True
            try:
                session.start()
            except Exception as e:
                logger.error(
                    f"change_model: session/new also failed for {session_id}: {e}"
                )
                session.publish_update({"type": "session_error", "error": str(e)})
                self.destroy_session(session_id, delete_history=False)
                return
        session.ready = True
        session._reloading = False
        self._save()
        self._save_pid_map()
        session.publish_update({"type": "session_ready"})
        session._drain_agent_messages()

    def destroy_session(self, session_id, delete_history=True):
        from src.services.subagent_core import cancel_origin_schedule

        cancel_origin_schedule(self, session_id)
        from src.services.chat_resumes import chat_resume_scheduler

        chat_resume_scheduler.cancel_session(session_id)
        from src.services.subagent_schedules import resume_scheduler

        resume_scheduler.cancel(session_id, "terminated")
        with self._lock:
            session = self.sessions.pop(session_id, None)
        if session:
            session.stop()
            if delete_history:
                for removed_id in chat_history.delete(session_id):
                    rag.delete_session(removed_id)
        self._save()
        if session:
            session.publish_update(
                {"type": "session_deleted" if delete_history else "session_ended"}
            )

    def archive_session(self, session_id, *, job_owner=None, archive_all=False):
        with self._lock:
            ids = {session_id}
            if archive_all:
                with _lineage_lock:
                    lineage = _load_lineage()
                pending = [session_id]
                while pending:
                    parent = pending.pop()
                    for child, relation in lineage.items():
                        if relation.get("parent") == parent and child not in ids:
                            ids.add(child)
                            pending.append(child)
            sessions = [self.sessions.pop(sid) for sid in ids if sid in self.sessions]
            if not sessions:
                return False
        self._finish_archiving(sessions, job_owner=job_owner)
        return True

    def _finish_archiving(self, sessions, *, job_owner=None):
        from src.services.subagent_core import cancel_origin_schedule
        from src.services.chat_resumes import chat_resume_scheduler
        from src.services.subagent_schedules import resume_scheduler
        from src.services.jobs import store as job_store

        with _lineage_lock:
            lineage = _load_lineage()
        records = {}
        for session in sessions:
            session_id = session.id
            cancel_origin_schedule(self, session_id, session)
            chat_resume_scheduler.cancel_session(session_id)
            resume_scheduler.cancel(session_id, "archived")
            owner = (
                job_store.agent_owner(session_id) if job_owner is None else job_owner
            )
            relation = lineage.get(session_id, {})
            session_kind = _session_origin(session, relation)[0]
            session.stop()
            if not _has_archive_content(session.history) and not _has_archive_content(
                chat_history.load(session_id)
            ):
                for removed_id in chat_history.delete(session_id):
                    rag.delete_session(removed_id)
                continue
            records[session_id] = {
                "acp_id": session.acp_session_id,
                "name": session.display_name,
                "backend": session.backend,
                "current_account": session.profile_id,
                "model": session.model,
                "parent_id": relation.get("parent"),
                "session_kind": session_kind,
                **(owner or {}),
                "created_at": session.created_at,
                "context_snapshot": session.context_snapshot,
                **(
                    {"pinned_messages": session.pinned_messages}
                    if session.pinned_messages
                    else {}
                ),
                "archived_at": time.time(),
            }
        with _archived_lock:
            archived = _load_archived_map()
            archived.update(records)
            _save_archived_map(archived)
        self._save()

        for session in sessions:
            event = "archived_preview" if session.id in records else "session_deleted"
            session.publish_update({"type": event})

    def list_archived(self):
        signature = tuple(
            (path, os.stat(path).st_mtime_ns, os.stat(path).st_size)
            if os.path.exists(path)
            else (path, None, None)
            for path in (ARCHIVED_FILE, LINEAGE_FILE)
        )
        cached = getattr(self, "_archived_listing", None)
        if cached and cached[0] == signature:
            return [dict(item) for item in cached[1]]
        archived = _load_archived_map()
        items = sorted(
            archived.items(),
            key=lambda x: x[1].get("archived_at", 0),
            reverse=True,
        )
        with _lineage_lock:
            lineage = _load_lineage()
        result = []
        for sid, info in items:
            relation = lineage.get(sid, {})
            parent = info.get("parent_id") or relation.get("parent")
            kind = info.get("session_kind") or relation.get("kind")
            if not kind and parent:
                kind = (
                    "fork"
                    if re.search(r" \(fork(?:@\d+)?\)$", info.get("name", ""))
                    or chat_history.reference(sid)
                    else "subagent"
                )
            result.append(
                {
                    "id": sid,
                    "name": info.get("name", "Chat-" + sid),
                    "parent_id": parent,
                    "session_kind": kind,
                    **{key: info[key] for key in ("job_id", "job_role") if key in info},
                }
            )
        self._archived_listing = (signature, [dict(item) for item in result])
        return result

    def restore_session(self, session_id, on_event=None, sleeping=False):
        with _archived_lock:
            archived = _load_archived_map()
            info = archived.get(session_id)
            if not info:
                return False
            acp_id = info["acp_id"]
            backend = info.get("backend", "kiro")
            can_load = get_provider(backend).can_resume(acp_id)
            archived.pop(session_id)
            _save_archived_map(archived)
        session = ACPSession(session_id, on_event=on_event, backend=backend)
        from src.services.provider_profiles import stored_account

        session.profile_id = stored_account(info)
        session.display_name = info.get("name", "Chat-" + session_id)
        session.created_at = info.get("created_at")
        session.context_snapshot = info.get("context_snapshot")
        session.pinned_messages = list(info.get("pinned_messages", []))
        session.model = info.get("model", session.model)
        session.acp_session_id = acp_id
        session._reloading = not sleeping
        self._wire_session_callbacks(session)
        with self._lock:
            self.sessions[session_id] = session
        session.publish_update({"type": "session_restored"})
        if sleeping:
            session._start_on_open = not acp_id
            session._load_history()
            self._save()
        elif can_load:
            self._save()
            threading.Thread(
                target=self._load_existing,
                args=(session_id, session, acp_id),
                daemon=True,
            ).start()
        else:
            threading.Thread(
                target=self._start_new,
                args=(session_id, session),
                daemon=True,
            ).start()
        return True

    def delete_archived(self, session_id):
        from src.services.subagent_schedules import resume_scheduler

        resume_scheduler.cancel(session_id, "deleted")
        with _archived_lock:
            archived = _load_archived_map()
            archived.pop(session_id, None)
            _save_archived_map(archived)
        for removed_id in chat_history.delete(session_id):
            rag.delete_session(removed_id)
        ACPSession(session_id, on_event=self.default_on_event).publish_update(
            {"type": "session_deleted"}
        )

    def working_agent_count(self):
        with self._lock:
            return sum(s.get_status() == "working" for s in self.sessions.values())

    def list_sessions(self):
        with _lineage_lock:
            lineage = _load_lineage()
        with self._lock:
            result = []
            for sid, s in self.sessions.items():
                relation = lineage.get(sid, {})
                parent = relation.get("parent")
                kind, fork_turn = _session_origin(s, relation)
                result.append(
                    {
                        "id": sid,
                        "name": s.display_name,
                        "backend": s.backend,
                        "profile_id": s.profile_id,
                        "model": s.model,
                        "history_count": len(s.history),
                        "created_at": s.created_at,
                        "applied_templates": [
                            item["name"] for item in s.context_snapshot["templates"]
                        ]
                        if s.context_snapshot
                        else [],
                        "scheduled_resume": getattr(s, "scheduled_resume", None),
                        "loaded": s.is_loaded,
                        "status": s.get_status(),
                        "parent_id": parent,
                        "session_kind": kind,
                        "fork_turn": fork_turn,
                    }
                )
            return result

    def _broadcast_sessions_list(self):
        logger.info(
            "[acp] _broadcast_sessions_list called, callback set: %s",
            self._on_sessions_change is not None,
        )
        if self._on_sessions_change:
            self._on_sessions_change()

    def set_on_sessions_change(self, callback):
        self._on_sessions_change = callback

    def _wire_session_callbacks(self, session):
        session._on_process_change = self._save_pid_map
        session._on_interaction = self._save

    def rename_session(self, session_id, new_name):
        with self._lock:
            session = self.sessions.get(session_id)
        if session:
            with _lineage_lock:
                lineage = _load_lineage()
                relation = lineage.get(session_id, {})
                kind, turn = _session_origin(session, relation)
                if kind and not relation.get("kind"):
                    relation.update(kind=kind, fork_turn=turn)
                    lineage[session_id] = relation
                    _save_lineage(lineage)
            session.display_name = new_name
            session.last_interaction = time.time()
            self._save()
            session.publish_update({"type": "session_renamed", "name": new_name})

    def clone_session(self, source_session_id, on_event=None):
        source = self.get_session(source_session_id)
        if not source:
            logger.warning(f"[clone] Source session {source_session_id} not found")
            return None
        if not source.is_loaded:
            logger.warning(f"[clone] Source session {source_session_id} not loaded")
            return None
        if not source.provider.capabilities.fork:
            raise ValueError("This provider does not support conversation forks")
        new_acp_id = source.provider.fork_session(source)
        if not new_acp_id:
            logger.warning("[clone] No sessionId in fork result")
            return None

        logger.info(
            f"[clone] {source.provider.name} created forked session: {new_acp_id}"
        )

        with chat_history.lock:
            source._save_history()
            boundary = source._flushed
        return self._register_fork(source, new_acp_id, boundary, None, on_event)

    def fork_at_turn(self, source_session_id, turn_index, on_event=None):
        source = self.get_session(source_session_id)
        if not source:
            logger.warning(
                f"[fork_at_turn] Source session {source_session_id} not found"
            )
            return None
        if not source.is_loaded:
            logger.warning(
                f"[fork_at_turn] Source session {source_session_id} not loaded"
            )
            return None
        if type(turn_index) is not int or turn_index < 1:
            raise ValueError("turn_index must be a positive integer")
        if not source.provider.capabilities.fork_at_turn:
            raise ValueError("This provider does not support forking at a turn")
        with chat_history.lock:
            source._save_history()
            snapshot = source.history[: source._flushed]
        boundaries = [
            i for i, event in enumerate(snapshot) if event.get("type") == "user_prompt"
        ]
        if turn_index > len(boundaries):
            raise ValueError("Selected user turn does not exist")
        boundary = boundaries[turn_index - 1]
        new_acp_id = source.provider.fork_session(
            source, snapshot, boundary, turn_index
        )
        if not new_acp_id:
            logger.warning("[fork_at_turn] No sessionId in fork result")
            return None

        logger.info(
            f"[fork_at_turn] {source.provider.name} created forked session: {new_acp_id}"
        )

        return self._register_fork(source, new_acp_id, boundary, turn_index, on_event)

    def _register_fork(self, source, new_acp_id, boundary, turn_index, on_event):
        new_id = str(uuid.uuid4())[:8]
        from src.services import groups

        source_group = groups.get_session_groups().get("chat:" + source.id)
        if source_group:
            groups.move_session_to_group("chat:" + new_id, source_group)
        chat_history.fork(source.id, new_id, boundary)
        session = ACPSession(new_id, on_event=on_event, backend=source.backend)
        session.profile_id = source.profile_id
        session.model = source.model
        session.context_snapshot = copy.deepcopy(source.context_snapshot)
        session.effort = source.effort
        session.display_name = source.display_name + (
            f" (fork@{turn_index})" if turn_index else " (fork)"
        )
        session.acp_session_id = new_acp_id
        session._load_history()
        self._wire_session_callbacks(session)

        with self._lock:
            self.sessions[new_id] = session
        fork_turn = (
            turn_index
            if turn_index is not None
            else sum(event.get("type") == "user_prompt" for event in session.history)
        )
        set_parent(new_id, source.id, kind="fork", fork_turn=fork_turn)
        self._save()
        threading.Thread(
            target=self._load_existing, args=(new_id, session, new_acp_id), daemon=True
        ).start()
        return new_id

    def message_pins(self, session_id, message_key=None, pinned=None):
        if not isinstance(session_id, str) or not re.fullmatch(
            r"[a-f0-9]{8}", session_id
        ):
            return {"error": "Invalid session ID"}
        if message_key is not None and (
            not isinstance(message_key, str)
            or not re.fullmatch(r"(user|assistant):\d{1,9}:\d{1,9}", message_key)
            or type(pinned) is not bool
        ):
            return {"error": "Invalid message pin"}
        from src.services.chat_updates import ChatStream

        with ChatStream.get(session_id).lock:
            session = self.get_session(session_id)
            if session:
                pins = set(session.pinned_messages)
                if message_key is not None:
                    if pinned:
                        pins.add(message_key)
                    else:
                        pins.discard(message_key)
                    session.pinned_messages = sorted(pins)
                    session.last_interaction = time.time()
                    self._save()
                result = {"pins": sorted(pins)}
            else:
                with _archived_lock:
                    archived = _load_archived_map()
                    record = archived.get(session_id)
                    if record is None:
                        return {"error": "Chat not found"}
                    pins = set(record.get("pinned_messages", []))
                    if message_key is not None:
                        if pinned:
                            pins.add(message_key)
                        else:
                            pins.discard(message_key)
                        if pins:
                            record["pinned_messages"] = sorted(pins)
                        else:
                            record.pop("pinned_messages", None)
                        _save_archived_map(archived)
                    result = {"pins": sorted(pins)}
                    session = ACPSession(
                        session_id,
                        on_event=self.default_on_event,
                        backend=record.get("backend", "kiro"),
                    )
            if message_key is not None:
                session.publish_update({"type": "message_pins", **result})
        return result

    def _save(self):
        with self._lock:
            mapping = {
                sid: {
                    "acp_id": s.acp_session_id,
                    "name": s.display_name,
                    "model": s.model,
                    "backend": s.backend,
                    "current_account": s.profile_id,
                    "loaded": s.is_loaded,
                    "last_interaction": s.last_interaction,
                    "created_at": s.created_at,
                    "context_snapshot": s.context_snapshot,
                    **(
                        {"pinned_messages": s.pinned_messages}
                        if s.pinned_messages
                        else {}
                    ),
                }
                for sid, s in self.sessions.items()
                if s.acp_session_id or s._start_on_open
            }
            _save_sessions_map(mapping)

    def _save_pid_map(self):
        with self._lock:
            _save_pid_map(self.sessions)


acp_manager = ACPManager() if os.environ.get("FERNANDO_ROLE") != "web" else None
