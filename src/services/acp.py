"""Shared ACP transport, conversation persistence, and agent process lifecycle."""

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
from src.services.provider_errors import is_cyber_policy_rejection, is_policy_rejection, is_quota_exhausted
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
    descriptor, temporary = tempfile.mkstemp(prefix='.chat_sessions-', suffix='.tmp', dir=os.path.dirname(SESSIONS_FILE))
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(sessions_map, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, SESSIONS_FILE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _load_sessions_map():
    try:
        with open(SESSIONS_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


_archived_lock = threading.Lock()


def _save_archived_map(archived_map):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = ARCHIVED_FILE + ".tmp"
    with open(tmp, "w") as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(archived_map, f, indent=2)
    os.replace(tmp, ARCHIVED_FILE)


def _load_archived_map():
    try:
        with open(ARCHIVED_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


_lineage_lock = threading.Lock()


def _load_lineage():
    """Load session lineage map: {session_id: {"parent": parent_id, "children": [child_ids]}}"""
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
    """Record that parent_id spawned child_id."""
    with _lineage_lock:
        lineage = _load_lineage()
        # Set child's parent
        if child_id not in lineage:
            lineage[child_id] = {"parent": None, "children": []}
        lineage[child_id]["parent"] = parent_id
        if kind is not None:
            lineage[child_id]['kind'] = kind
            lineage[child_id]['fork_turn'] = fork_turn
        # Add to parent's children
        if parent_id:
            if parent_id not in lineage:
                lineage[parent_id] = {"parent": None, "children": []}
            if child_id not in lineage[parent_id]["children"]:
                lineage[parent_id]["children"].append(child_id)
        _save_lineage(lineage)


def get_parent(child_id):
    """Get the parent session ID for a child, or None if no parent."""
    with _lineage_lock:
        lineage = _load_lineage()
        return lineage.get(child_id, {}).get("parent")


def _session_origin(session, relation):
    """Prefer persistent origin metadata; recover older forks from name/history."""
    if relation.get('kind'):
        return relation['kind'], relation.get('fork_turn')
    suffix = re.search(r' \(fork(?:@(\d+))?\)$', session.display_name)
    ref = chat_history.reference(session.id)
    if suffix or ref:
        turn = int(suffix[1]) if suffix and suffix[1] else None
        if turn is None and ref:
            turn = sum(event.get('type') == 'user_prompt'
                       for event in session.history[:ref['event_count']])
        return 'fork', turn
    return ('subagent', None) if relation.get('parent') else (None, None)


def get_children(parent_id):
    """Get list of child session IDs for a parent."""
    with _lineage_lock:
        lineage = _load_lineage()
        return lineage.get(parent_id, {}).get("children", [])


def is_child_of(child_id, parent_id):
    """Check if child_id is a direct child of parent_id."""
    with _lineage_lock:
        lineage = _load_lineage()
        return lineage.get(child_id, {}).get("parent") == parent_id


# --- Child message queue ---

def _get_message_queue_path(parent_id):
    """Get path to message queue file for a parent session."""
    return os.path.join(CHILD_MESSAGES_DIR, f"{parent_id}.json")


def queue_child_message(parent_id, child_id, message):
    """Add a message from child to parent's queue. Returns message ID."""
    os.makedirs(CHILD_MESSAGES_DIR, exist_ok=True)
    queue_path = _get_message_queue_path(parent_id)
    with _lineage_lock:  # Reuse lock for simplicity
        try:
            with open(queue_path) as f:
                queue = json.load(f)
        except (OSError, json.JSONDecodeError):
            queue = []
        msg_id = uuid.uuid4().hex[:8]
        queue.append({
            "id": msg_id,
            "from": child_id,
            "message": message,
            "ts": time.time(),
            "read": False,
        })
        tmp = queue_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(queue, f, indent=2)
        os.replace(tmp, queue_path)
    return msg_id


def get_unread_child_messages(parent_id, mark_read=True):
    """Get unread messages from children. Optionally marks them as read."""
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
    """Count unread messages without marking them read."""
    queue_path = _get_message_queue_path(parent_id)
    try:
        with open(queue_path) as f:
            queue = json.load(f)
        return sum(1 for m in queue if not m.get("read"))
    except (OSError, json.JSONDecodeError):
        return 0


def _save_pid_map(sessions):
    """Write the mapping of agent PIDs to Fernando session IDs."""
    pid_map = {}
    for sid, session in sessions.items():
        if session.proc and session.proc.poll() is None:
            pid_map[str(session.proc.pid)] = sid
    temporary = PID_MAP_FILE + '.' + uuid.uuid4().hex + '.tmp'
    with open(temporary, "w") as f:
        json.dump(pid_map, f)
    os.replace(temporary, PID_MAP_FILE)


CONTINUATION_FILE = os.path.join(DATA_DIR, "pending_continuation.json")
RESTART_SESSIONS_FILE = os.path.join(DATA_DIR, 'restart_sessions.json')
_restart_sessions_lock = threading.Lock()


def _restart_sessions():
    if not os.path.exists(RESTART_SESSIONS_FILE):
        return []
    with open(RESTART_SESSIONS_FILE) as stream:
        return json.load(stream)


def _write_restart_sessions(session_ids):
    temporary = RESTART_SESSIONS_FILE + '.' + uuid.uuid4().hex + '.tmp'
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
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
    """Read and delete the pending continuation file, if any."""
    try:
        with open(CONTINUATION_FILE) as f:
            data = json.load(f)
        os.remove(CONTINUATION_FILE)
        return data  # {message, session_id}
    except Exception:
        return None


class ACPSession:
    """Manages a provider subprocess and its ACP session."""

    DEFAULT_MODEL = get_provider('kiro').default_model

    def __init__(self, session_id, on_event=None, backend="kiro"):
        self.id = session_id
        self.on_event = on_event
        self.backend = get_provider(backend).id
        self.context_snapshot = None  # Last applied context, refreshed before every process launch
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
        from src.services.chat_authorization import ChatAuthorization
        self.authorization = ChatAuthorization(self)
        self._agent_message_queue = []
        self._turn_finishing = False
        self._alive = False
        self.history = []
        self.ready = False
        self._recording = True
        self._broadcasting = True  # gate for on_event dispatch
        self._last_activity = time.time()  # track last stdout data for stall detection
        self.last_interaction = time.time()
        self._on_interaction = None
        self._is_prompting = False  # True while waiting for agent response
        self._has_unread = False  # True when agent turn completed but user hasn't viewed
        self._flushed = 0  # number of history entries already written to disk
        self._retry_count = 0  # current consecutive retry attempts for model unavailability
        self._max_retries = 5  # give up after this many consecutive failures
        self._retry_backoff_base = 5  # seconds, doubles each retry
        self._retry_pending = False  # True while a retry is waiting to fire
        self._reloading = False  # True while reload is in progress (prevents race)
        self._start_on_open = False
        self.mcp_startup = MCPStartup(self.publish_update, lock=self._lock)
        self.mcp_overrides = {}
        self.mcp_reload_pending = False

    def publish_update(self, event):
        with self._lock:
            event = dict(event)
            transient = event.get('type') in {
                'mcp_status', 'session_loading', 'session_ready', 'session_working',
                'session_ended', 'session_error', 'session_slept', 'session_restored', 'session_deleted', 'archived_preview',
                'message_pins', 'authorization_request', 'authorization_state', 'session_status', 'session_renamed', 'mcp_selection',
            }
            record = bool(event.get('type')) and not transient
            record = record or event.get('method') == 'session/update' or bool((event.get('result') or {}).get('stopReason'))
            provider_event = not event.get('type')
            if record and (not provider_event or self._recording):
                event.setdefault('ts', time.time())
                event.setdefault('event_id', uuid.uuid4().hex)
                event.setdefault('model', self.model)
                event['backend'] = self.backend
                index = len(self.history)
                self.history.append(event)
                self._save_history(index_rag=bool((event.get('result') or {}).get('stopReason')))
                event = {**event, 'history_start': index, 'history_end': index}
            if not provider_event or self._broadcasting:
                event = {**event, 'sequence': self._stream.sequence}
                self._stream.sequence += 1
                if self.on_event:
                    self.on_event(self.id, event)
                if event.get('type') in {'session_slept', 'session_ready', 'session_ended'} and self._on_interaction:
                    self._on_interaction()

    def subscribe(self, register, offset=0):
        with self._lock:
            register()
            if self._reloading:
                state = {'type': 'session_loading', 'waking': True}
            elif self.is_loaded and (self._is_prompting or self._retry_pending):
                state = {'type': 'session_working', 'retrying': self._retry_pending}
            elif self.ready and self.is_loaded:
                state = {'type': 'session_ready'}
            elif not self.is_loaded:
                state = {'type': 'session_slept' if self.acp_session_id or self._start_on_open else 'session_ended' if self.history else 'session_loading'}
            else:
                state = {'type': 'session_loading'}
            return {
                'history': list(self.history[offset:]), 'history_length': len(self.history),
                'sync_seq': self._stream.sequence, 'model': self.model, 'backend': self.backend,
                'provider': self.provider.metadata(), 'mcp_status': self.mcp_startup.snapshot(),
                'state': state, 'pending_authorizations': list(self.authorization.pending.values()),
                'pins': list(self.pinned_messages),
            }

    @property
    def provider(self):
        return get_provider(self.backend)

    def _check_mcp_startup(self):
        self.provider.check_mcp_startup(self)

    def _spawn_and_init(self):
        """Launch the selected provider and initialize ACP."""
        from src.services import context_templates, groups
        # Resume the same native conversation, but resolve tools and steering from
        # current settings/membership. Persisted snapshots describe the last launch;
        # they must not pin a chat to a deleted template or its previous group.
        group_id = groups.get_session_groups().get('chat:' + self.id)
        snapshot = context_templates.resolve(group_id, self.backend)
        context_templates.apply_server_overrides(snapshot, self.backend, self.mcp_overrides)
        context_env, context_args = context_templates.prepare(self.id, snapshot, self.backend)
        self.context_snapshot = snapshot
        self.mcp_reload_pending = False
        generation = self.mcp_startup.begin(snapshot['servers'])
        timer = threading.Timer(120, self.mcp_startup.unconfirmed, args=(
            generation, 'MCP startup has not been confirmed after 120 seconds. Its tools may be unavailable.',
        ))
        timer.daemon = True
        timer.start()
        logger.info(f"[{self.id}] Resolved context for group={group_id}, servers={list(snapshot['servers'])}")
        launch = self.provider.launch(self, context_env, context_args)
        self.proc = subprocess.Popen(
            launch.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=os.path.expanduser('~/fernando'), env=launch.environment,
        )
        logger.info('[%s] %s pid=%s', self.id, self.provider.name, self.proc.pid)
        self._alive = True
        if self._on_process_change:
            self._on_process_change()
        self._last_activity = time.time()
        self._reader_thread = threading.Thread(target=self._read_loop, args=(self.proc,), daemon=True)
        self._reader_thread.start()
        # Drain stderr to prevent pipe buffer deadlock
        self._stderr_thread = threading.Thread(target=self._stderr_loop, args=(self.proc,), daemon=True)
        self._stderr_thread.start()

        resp = self._request("initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {},
            "clientInfo": {"name": "fernando-chat", "version": "1.0.0"},
        }, timeout=self.provider.initialize_timeout)
        if not resp:
            raise RuntimeError("ACP initialize failed")
        logger.info(f"[{self.id}] ACP initialized successfully")

    def start(self):
        """Create a new ACP session."""
        self._spawn_and_init()
        resp = self._request('session/new', self.provider.session_parameters(self), timeout=120)
        logger.info(f"[{self.id}] session/new response: sessionId={resp.get('sessionId') if resp else 'None'}")
        if resp and "sessionId" in resp:
            self.provider.validate_session(resp)
            self.acp_session_id = resp["sessionId"]
            logger.info(f"[{self.id}] acp_session_id set to {self.acp_session_id}")
        else:
            raise RuntimeError("ACP session/new failed")
        self._check_mcp_startup()

    def load(self, acp_session_id):
        """Load an existing ACP session (resume after restart)."""
        self.provider.prepare_resume(self, acp_session_id)
        self._load_history()
        self._patch_our_incomplete_mutate()
        self._recording = False  # Don't overwrite rich history with kiro's stripped replay
        self._broadcasting = False  # Don't fire on_event for replay events
        self._spawn_and_init()
        self.acp_session_id = acp_session_id

        load_params = self.provider.session_parameters(self, acp_session_id)
        logger.info(f"[{self.id}] Calling session/load for {acp_session_id} (backend={self.backend})")
        resp = self._request("session/load", load_params, timeout=120)
        if not resp:
            raise RuntimeError(f"session/load failed for {acp_session_id}")
        self.provider.validate_session(resp)
        logger.info(f"[{self.id}] session/load succeeded")
        self._recording = True
        self._broadcasting = True

        self._check_mcp_startup()

    def send_prompt(self, text, *, initial_only=False, error_retry=False, queue_id=None):
        with self._lock:
            if not self.acp_session_id or not self.ready or self._reloading:
                logger.warning(f"[{self.id}] send_prompt called but session not ready")
                return
            if error_retry:
                now = time.time()
                retries = sum(
                    event.get('type') == 'user_prompt' and event.get('error_retry', False)
                    and now - event.get('ts', 0) < 300
                    for event in self.history
                )
                if not self._alive or self._is_prompting or retries >= 3:
                    return
            if initial_only and (self._is_prompting or any(
                event.get('type') in ('user_prompt', 'continuation') for event in self.history
            )):
                return
            was_prompting = self._is_prompting
            # Claim the turn before a concurrent group move can claim the restart.
            self._is_prompting = True
        logger.info(f"[{self.id}] send_prompt: {len(text)} chars, alive={self._alive}, proc_poll={self.proc.poll() if self.proc else 'N/A'}, was_prompting={was_prompting}")
        if self._retry_pending:
            self._retry_pending = False
            self._retry_count = 0
        if was_prompting:
            logger.info(f"[{self.id}] cancelling stuck prompt before sending new one")
            self.cancel()
            time.sleep(0.5)
        self._is_prompting = True
        self._has_unread = False  # User is actively engaged, clear unread
        self.publish_update({'type': 'session_status', 'status': self.get_status()})
        self._last_activity = time.time()
        evt = {"type": "user_prompt", "text": text, "ts": time.time()}
        if queue_id:
            evt['queue_id'] = queue_id
        if error_retry:
            evt['error_retry'] = True
        self.publish_update(evt)
        self._send({
            "jsonrpc": "2.0",
            "id": self._get_id(),
            "method": "session/prompt",
            "params": {
                "sessionId": self.acp_session_id,
                "prompt": [{"type": "text", "text": text}],
            },
        })

    def send_continuation(self, text, *, schedule_id=None):
        """Send a prompt that displays as a system message, not a user message.
        Returns True if agent was idle (immediate delivery), False if busy (queued)."""
        if not self.acp_session_id:
            return False
        was_idle = not self._is_prompting
        logger.info(f"[{self.id}] send_continuation: {len(text)} chars, was_idle={was_idle}")
        self._is_prompting = True
        self._has_unread = False
        self.publish_update({'type': 'session_status', 'status': self.get_status()})
        self._last_activity = time.time()
        prefixed = "[CONTINUATION] " + text
        evt = {"type": "continuation", "text": prefixed, "ts": time.time()}
        if schedule_id:
            evt['schedule_id'] = schedule_id
        self.publish_update(evt)
        self._send({
            "jsonrpc": "2.0",
            "id": self._get_id(),
            "method": "session/prompt",
            "params": {
                "sessionId": self.acp_session_id,
                "prompt": [{"type": "text", "text": prefixed}],
            },
        }, strict=bool(schedule_id))
        if schedule_id:
            self.publish_update({'type': 'resume_dispatched', 'schedule_id': schedule_id, 'ts': time.time()})
        return was_idle

    def queue_user_message(self, text):
        with self._lock:
            if (not self._is_prompting and not self._turn_finishing and not self._reloading
                    and not self._retry_pending and self.ready and self._alive
                    and self.acp_session_id and not self._agent_message_queue):
                context = acp_manager._initial_prompt_context(self.id)
                self.send_prompt(context + '\n' + text)
                return True
            for index, pending in enumerate(self._agent_message_queue):
                if pending['type'] == 'user_message_queued':
                    evt = {**pending, 'text': pending['text'] + '\n\n' + text}
                    self._agent_message_queue[index] = evt
                    self.publish_update(evt)
                    return self._drain_agent_messages() == evt['id']
            evt = {'type': 'user_message_queued', 'id': uuid.uuid4().hex,
                   'session_id': self.id, 'text': text, 'ts': time.time()}
            self._agent_message_queue.append(evt)
            self.publish_update(evt)
            return self._drain_agent_messages() == evt['id']

    def receive_child_message(self, child_id, text):
        with self._lock:
            message_id = queue_child_message(self.id, child_id, text)
            self.send_agent_message(
                child_id,
                'Unread subagent messages are available. Use read_child_messages() to read all unread messages.',
                child_message_id=message_id)
            return message_id

    def read_child_messages(self):
        with self._lock:
            messages = get_unread_child_messages(self.id)
            consumed = {message['id'] for message in messages}
            for queued in list(self._agent_message_queue):
                if queued.get('child_message_id') in consumed:
                    self.delete_queued_agent_message(queued['id'])
            return messages

    def read_parent_messages(self):
        with self._lock:
            parent_id = get_parent(self.id)
            if not parent_id:
                return []
            messages = [dict(message) for message in self._agent_message_queue
                        if message['type'] == 'agent_message_queued'
                        and message.get('from') == parent_id
                        and 'child_message_id' not in message
                        and 'inbound_message_id' not in message]
            for message in messages:
                self.delete_queued_agent_message(message['id'])
            return messages

    def send_agent_message(self, from_session, text, child_message_id=None, inbound_message_id=None):
        with self._lock:
            evt = {"type": "agent_message_queued", "id": uuid.uuid4().hex,
                   "session_id": self.id, "from": from_session, "text": text, "ts": time.time()}
            if child_message_id is not None:
                evt['child_message_id'] = child_message_id
            if inbound_message_id is not None:
                evt['inbound_message_id'] = inbound_message_id
            self._agent_message_queue.append(evt)
            self.publish_update(evt)
            return self._drain_agent_messages() == evt['id']

    def delete_queued_agent_message(self, message_id):
        return self.take_queued_message(message_id) is not None

    def take_queued_message(self, message_id, *, user_only=False):
        with self._lock:
            for index, evt in enumerate(self._agent_message_queue):
                if evt['id'] == message_id:
                    if user_only and evt['type'] != 'user_message_queued':
                        return None
                    self._agent_message_queue.pop(index)
                    self.publish_update({
                        'type': 'agent_message_removed', 'id': message_id, 'ts': time.time()})
                    return evt
            return None

    def _drain_agent_messages(self):
        with self._lock:
            if self.mcp_reload_pending and acp_manager.reload_mcp_context(self.id):
                return None
            if (self._is_prompting or self._turn_finishing or self._reloading
                    or self._retry_pending or not self.ready or not self._alive
                    or not self.acp_session_id or not self._agent_message_queue):
                return None
            unread_ids = None
            while self._agent_message_queue:
                pending = self._agent_message_queue[0]
                if 'child_message_id' not in pending:
                    break
                if unread_ids is None:
                    unread_ids = {message['id'] for message in get_unread_child_messages(self.id, mark_read=False)}
                if pending['child_message_id'] in unread_ids:
                    break
                self.delete_queued_agent_message(pending['id'])
            if not self._agent_message_queue:
                return None
            evt = self._agent_message_queue.pop(0)
            if evt['type'] == 'user_message_queued':
                context = acp_manager._initial_prompt_context(self.id)
                self.send_prompt(context + '\n' + evt['text'], queue_id=evt['id'])
            else:
                self._deliver_agent_message(evt)
            return evt['id']

    def _deliver_agent_message(self, queued):
        self._is_prompting = True
        self._has_unread = False
        self.publish_update({'type': 'session_status', 'status': self.get_status()})
        self._last_activity = time.time()
        prefixed = f"[AGENT MESSAGE from {queued['from']}] {queued['text']}"
        if queued['from'] == get_parent(self.id):
            prefixed += '\n\nUse read_parent_messages() to consume any additional queued parent instructions before acting.'
        evt = {**queued, 'type': 'agent_message', 'ts': time.time()}
        self.publish_update(evt)
        self._send({
            "jsonrpc": "2.0",
            "id": self._get_id(),
            "method": "session/prompt",
            "params": {
                "sessionId": self.acp_session_id,
                "prompt": [{"type": "text", "text": prefixed}],
            },
        })

    def cancel(self):
        if not self.acp_session_id:
            return
        if self._is_prompting or self._retry_pending:
            self.publish_update({'type': 'prompt_cancelled', 'ts': time.time()})
        stall_secs = time.time() - self._last_activity
        logger.info(f"[{self.id}] cancel requested, stall={stall_secs:.0f}s, proc_poll={self.proc.poll() if self.proc else 'N/A'}")
        self._send({
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": self.acp_session_id},
        })

    def execute_command(self, command, args=None):
        """Execute a provider's native slash command.
        
        Args:
            command: Command name (with or without leading slash, e.g. "/tangent" or "tangent")
            args: Optional dict of command arguments
        """
        if not self.acp_session_id:
            return {"error": "No ACP session"}
        return self.provider.execute_command(self, command, args)

    def stop(self):
        self._alive = False
        self._is_prompting = False
        self._save_history(index_rag=True)
        self._stop_process()

    def _stop_process(self):
        self.authorization.cancel_pending()
        # Detach first: stale readers must never operate on a replacement process.
        process, self.proc = self.proc, None
        self._alive = False
        self.ready = False
        if process:
            try:
                process.terminate()
                process.wait(timeout=5)
            except Exception:
                try:
                    process.kill()
                    process.wait(timeout=5)
                except Exception:
                    pass
        for thread in (self._reader_thread, self._stderr_thread):
            if thread and thread is not threading.current_thread():
                thread.join(timeout=2)
        if process:
            for stream, reader in ((process.stdin, None), (process.stdout, self._reader_thread),
                                   (process.stderr, self._stderr_thread)):
                if stream and (reader is None or not reader.is_alive()):
                    stream.close()

    @property
    def is_loaded(self):
        return self.proc is not None and self.proc.poll() is None

    def unload(self):
        """Terminate the process but keep session state for later reload."""
        logger.info(f"[{self.id}] unloading (idle teardown)")
        self._alive = False
        self._is_prompting = False
        self._save_history(index_rag=False)
        self.ready = False
        self._stop_process()
        self.publish_update({'type': 'session_slept'})

    def get_stall_info(self):
        """Return diagnostic info about current session state."""
        return {
            "alive": self._alive,
            "prompting": self._is_prompting,
            "last_activity_secs_ago": round(time.time() - self._last_activity, 1),
            "proc_alive": self.proc is not None and self.proc.poll() is None,
            "proc_poll": self.proc.poll() if self.proc else None,
        }

    def get_status(self):
        """Return current status: 'working', 'unread', or 'idle'."""
        if self._is_prompting:
            return "working"
        if self._has_unread:
            return "unread"
        return "idle"

    def has_unfinished_turn(self):
        for event in reversed(self.history):
            if event.get('type') in ('prompt_cancelled', 'acp_error'):
                return False
            result = event.get('result')
            if isinstance(result, dict) and result.get('stopReason'):
                return False
            if event.get('type') in ('user_prompt', 'continuation', 'agent_message'):
                return True
        return False

    def mark_read(self):
        """Clear the unread flag when user views the chat."""
        self.touch_interaction()
        if self._has_unread:
            self._has_unread = False
            self.publish_update({'type': 'session_status', 'status': self.get_status()})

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
            raise RuntimeError('Agent transport is unavailable')
        if self.proc and self.proc.stdin:
            try:
                self.proc.stdin.write((json.dumps(msg) + "\n").encode())
                self.proc.stdin.flush()
            except Exception as e:
                if strict:
                    raise
                logger.error(f"ACP send error: {e}")

    def _request(self, method, params, timeout=30, return_error=False):
        req_id = self._get_id()
        logger.info(f"[{self.id}] _request: method={method} req_id={req_id}")
        event = threading.Event()
        with self._lock:
            self._pending[req_id] = {"event": event, "result": None}
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        got_response = event.wait(timeout=timeout)
        logger.info(f"[{self.id}] _request: req_id={req_id} got_response={got_response}")
        with self._lock:
            entry = self._pending.pop(req_id, {})
        if return_error and entry.get('error'):
            return {'error': entry['error']}
        return entry.get("result")

    def _history_path(self):
        return os.path.join(HISTORY_DIR, f"{self.id}.jsonl")

    def _save_history(self, index_rag=False):
        with chat_history.lock:
            os.makedirs(HISTORY_DIR, exist_ok=True)
            path = self._history_path()
            new_entries = self.history[self._flushed:]
            if new_entries:
                self.last_interaction = max(self.last_interaction, *(entry.get('ts', 0) for entry in new_entries))
                with open(path, "a") as f:
                    for entry in new_entries:
                        f.write(json.dumps(entry) + "\n")
                if self._flushed == 0:
                    os.chmod(path, 0o600)
                self._flushed += len(new_entries)
        if index_rag:
            threading.Thread(
                target=self._index_rag_background, daemon=True
            ).start()

    def _index_rag_background(self):
        try:
            rag.index_session(self.id, self.display_name, list(self.history))
        except Exception as e:
            logger.warning(f"[{self.id}] RAG index error: {e}")

    def _load_history(self):
        with self._lock:
            self.history = load_history_file(self.id)
            self.last_interaction = max(self.last_interaction, *(event.get('ts', 0) for event in self.history), 0) or time.time()
            self._flushed = len(self.history)
            queued = {}
            for evt in self.history:
                if evt.get('type') in ('agent_message_queued', 'user_message_queued') and evt['session_id'] == self.id:
                    queued[evt['id']] = evt
                elif evt.get('type') in ('agent_message', 'agent_message_removed'):
                    queued.pop(evt.get('id'), None)
                elif evt.get('type') == 'user_prompt':
                    queued.pop(evt.get('queue_id'), None)
            self._agent_message_queue = list(queued.values())

    def _patch_our_incomplete_mutate(self):
        """If history has a mutate/reboot tool_call without a completed tool_call_update, append one."""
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
                        "rawOutput": {"items": [{"Json": {"content": [{"type": "text", "text": json.dumps({
                            "status": "restart_complete",
                            "message": "Fernando restarted successfully. This result was backfilled on session reload.",
                        })}], "isError": False}}]},
                    }
                },
                "ts": time.time(),
            }
            self.publish_update(synthetic_event)
            logger.info(f"[{self.id}] Patched incomplete mutate tool call {pending_tool_call_id}")

    def _read_loop(self, process):
        buf = b""
        stall_warned = 0  # last stall warning threshold (seconds)
        while self._alive and self.proc is process and process.poll() is None:
            try:
                ready, _, _ = select.select([process.stdout], [], [], 0.5)
                if not ready:
                    # Stall detection: log warnings at increasing intervals while prompting
                    if self._is_prompting:
                        elapsed = time.time() - self._last_activity
                        if elapsed > 60 and elapsed > stall_warned + 60:
                            stall_warned = int(elapsed)
                            logger.warning(f"[{self.id}] STALL: no stdout data for {elapsed:.0f}s while prompting, proc_poll={process.poll()}")
                    continue
                chunk = process.stdout.read1(65536)
                if not chunk:
                    logger.warning(f"[{self.id}] stdout EOF, proc_poll={process.poll()}")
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
                        logger.warning(f"[{self.id}] non-JSON stdout line: {line[:200]}")
                        continue
                    if self.proc is not process or not self._alive:
                        return
                    self._dispatch(msg)
            except Exception as e:
                logger.error(f"[{self.id}] _read_loop exception: {e}", exc_info=True)
                break

        if self.proc is not process or not self._alive:
            return
        self._alive = False
        self._is_prompting = False
        logger.info(f"[{self.id}] _read_loop exited, proc_poll={self.proc.poll() if self.proc else 'dead'}")
        self.publish_update({"type": "session_ended"})

    def _retry_policy_once(self):
        for event in reversed(self.history):
            if event.get('type') != 'user_prompt':
                continue
            if event.get('error_retry'):
                return
            break
        self.send_prompt('Continue', error_retry=True)

    def _stderr_loop(self, process):
        """Drain stderr to prevent pipe buffer deadlock and log any output."""
        pending = b''
        try:
            while self._alive and self.proc is process and process.poll() is None:
                ready, _, _ = select.select([process.stderr], [], [], 1.0)
                if not ready:
                    continue
                chunk = process.stderr.read1(65536)
                if not chunk:
                    break
                lines = (pending + chunk).split(b'\n')
                pending = lines.pop()
                for raw_line in lines:
                    line = raw_line.decode(errors="replace")
                    if line.strip():
                        logger.warning(f"[{self.id}] {self.provider.name} stderr: {line.rstrip()}")
        except Exception:
            pass

    def _auto_reload(self):
        """Reload the session after MCP transport crash."""
        # Wait for current turn to end
        for _ in range(30):
            if not self._is_prompting:
                break
            time.sleep(1)
        acp_id = self.acp_session_id
        if not acp_id or not self._alive:
            return
        logger.info(f"[{self.id}] Auto-reloading session after MCP crash")
        # Notify user
        self.publish_update({"type": "system_message", "text": "MCP server connection lost. Reloading session..."})
        self.stop()
        try:
            self._recording = True
            self._broadcasting = True
            self._alive = True
            self.load(acp_id)
            self.ready = True
            self.publish_update({"type": "session_ready"})
            self.publish_update({"type": "system_message", "text": "Session reloaded."})
            self.send_prompt("Continue", error_retry=True)
        except Exception as e:
            logger.error(f"[{self.id}] Auto-reload failed: {e}")
            self.publish_update({"type": "system_message", "text": f"Auto-reload failed: {e}"})

    def _retry_after_unavailable(self):
        """Auto-retry the last prompt after model unavailability with exponential backoff."""
        self._retry_count += 1
        self._retry_pending = True
        delay = self._retry_backoff_base * (2 ** (self._retry_count - 1))
        logger.info(f"[{self.id}] Model unavailable, retry {self._retry_count}/{self._max_retries} in {delay}s")
        self.publish_update({
            "type": "system_message",
            "text": f"Model unavailable. Retrying ({self._retry_count}/{self._max_retries}) in {delay}s...",
        })
        time.sleep(delay)
        if not self._alive or not self.acp_session_id or not self._retry_pending:
            self._retry_pending = False
            return
        self._retry_pending = False
        self._is_prompting = True
        self._last_activity = time.time()
        self._send({
            "jsonrpc": "2.0",
            "id": self._get_id(),
            "method": "session/prompt",
            "params": {
                "sessionId": self.acp_session_id,
                "prompt": [{"type": "text", "text": "continue"}],
            },
        })

    def _dispatch(self, msg):
        msg_id = msg.get("id")
        method = msg.get("method", "")
        if self.provider.handle_notification(self, method, msg.get('params', {})):
            return
        
        # Log non-chunk messages for debugging
        if method != "session/update" or (msg.get("params", {}).get("update", {}).get("sessionUpdate") != "agent_message_chunk"):
            logger.info(f"[{self.id}] _dispatch: id={msg_id} method={method} keys={list(msg.keys())}")

        if msg_id is not None and "result" in msg:
            with self._lock:
                if msg_id in self._pending:
                    self._pending[msg_id]["result"] = msg["result"]
                    self._pending[msg_id]["event"].set()
                    return
            # Check for stopReason to track prompting state
            stop_reason = msg.get("result", {}).get("stopReason")
            if stop_reason:
                logger.info(f"[{self.id}] turn ended: stopReason={stop_reason}")
                with self._lock:
                    self._turn_finishing = True
                    self._is_prompting = False
                self._has_unread = True  # Agent finished, mark as unread
                self._retry_count = 0
                self.publish_update({'type': 'session_status', 'status': self.get_status()})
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
            self._is_prompting = False
            self._has_unread = True  # Error is also a turn end
            self.publish_update({'type': 'session_status', 'status': self.get_status()})
            # Prefer message; only use data if it's a string (not a dict)
            err_data = err.get("data")
            err_text = err.get("message", "") if not isinstance(err_data, str) else err_data
            err_json = json.dumps(err)
            cyber_rejection = is_cyber_policy_rejection(err_json)
            quota_exhausted = is_quota_exhausted(err_json)
            if "is not available" in err_text and not cyber_rejection and not quota_exhausted:
                if self._retry_count < self._max_retries:
                    threading.Thread(target=self._retry_after_unavailable, daemon=True).start()
                else:
                    logger.warning(f"[{self.id}] Model unavailable: max retries ({self._max_retries}) exhausted")
                    self._retry_count = 0
                    self.publish_update({"type": "system_message", "text": f"Model unavailable after {self._max_retries} retries. Send any message to try again."})
                    error_evt = {"type": "acp_error", "error": err_text, "ts": time.time()}
                    self.publish_update(error_evt)
                    self.send_prompt("Continue", error_retry=True)
                return
            self._retry_count = 0
            error_evt = {"type": "acp_error", "error": err_text or "Unknown error", "ts": time.time()}
            self.publish_update(error_evt)
            if cyber_rejection or quota_exhausted:
                self._retry_pending = False
                return
            if is_policy_rejection(err_json):
                self._retry_policy_once()
                return
            if "Transport" in err_text and "closed" in err_text:
                logger.error(f"[{self.id}] MCP transport crash detected via ACP error, scheduling auto-reload")
                threading.Thread(target=self._auto_reload, daemon=True).start()
            else:
                self.send_prompt("Continue", error_retry=True)
            return

        # Notification (no id) — log session/update type
        params = msg.get("params", {})
        su = (params.get("update") or {}).get("sessionUpdate", "")
        if su and su != "agent_message_chunk":
            logger.debug(f"[{self.id}] session/update: {su}")

        self.publish_update(msg)


class ACPManager:
    IDLE_TIMEOUT = 5 * 60  # 5 minutes for testing (change to 60 * 60 for production)
    REAPER_INTERVAL = 60  # check every 60 seconds

    def __init__(self):
        self.sessions = {}
        self._lock = threading.Lock()
        self.default_on_event = None  # Set by websocket.py after register_handlers
        self._reaper_thread = threading.Thread(target=self._idle_reaper_loop, daemon=True)
        self._reaper_thread.start()
        self._active_pane_sessions = set()  # sessions currently open in a UI pane
        self._pane_contexts = {}
        self._on_sessions_change = None  # callback for live UI updates

    def set_active_pane_sessions(self, session_ids):
        """Update the set of sessions currently open in UI panes."""
        self._active_pane_sessions = set(session_ids)

    def set_pane_context(self, socket_id, session_ids, panes):
        with self._lock:
            self._pane_contexts.pop(socket_id, None)
            if session_ids:
                self._pane_contexts[socket_id] = (set(session_ids), {
                    key: value for key, value in panes.items()
                    if key in ('pane1', 'pane2') and isinstance(value, str) and len(value) <= 2048
                })

    def _idle_reaper_loop(self):
        """Periodically check for idle sessions and unload them."""
        while True:
            time.sleep(self.REAPER_INTERVAL)
            self._reap_idle_sessions()
            self._archive_old_sleeping_chats()

    def _archive_old_sleeping_chats(self):
        from src.services.settings import get as get_setting
        from src.services import groups
        ungrouped_enabled = get_setting('auto_archive_sleeping_chats') is True
        enabled_groups = {
            group['id'] for group in groups.list_groups()
            if group.get('auto_archive_sleeping_chats') is True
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
                parent = relation.get('parent')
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
                if all(self._eligible_for_auto_archive(
                        session, cutoff, membership, ungrouped_enabled, enabled_groups
                ) for session in family):
                    selected.extend(family)
            for session in selected:
                self.sessions.pop(session.id)
        if selected:
            self._finish_archiving(selected)
            self._save_pid_map()
            self._broadcast_sessions_list()

    def _eligible_for_auto_archive(self, session, cutoff, membership, ungrouped_enabled, enabled_groups):
        group_id = membership.get('chat:' + session.id)
        allowed = group_id in enabled_groups if group_id else ungrouped_enabled
        return not (
            session.is_loaded or session._reloading or session._is_prompting
            or session._turn_finishing or session._retry_pending
            or session._agent_message_queue or session.id in self._active_pane_sessions
            or not session.last_interaction or session.last_interaction > cutoff
            or not allowed
        )

    def _reap_idle_sessions(self):
        """Unload sessions that have been idle longer than IDLE_TIMEOUT."""
        from src.services.settings import get as get_setting
        timeout = get_setting("idle_session_timeout")
        if timeout is None:
            timeout = self.IDLE_TIMEOUT
        if timeout <= 0:
            return  # disabled

        now = time.time()
        with self._lock:
            sessions_snapshot = list(self.sessions.items())

        if not sessions_snapshot:
            return

        for sid, session in sessions_snapshot:
            if sid in self._active_pane_sessions:
                continue  # don't unload sessions open in a pane
            if not session.is_loaded:
                continue
            idle_time = now - session._last_activity
            if idle_time > timeout:
                logger.info(f"[idle-reaper] Unloading session {sid} (idle {idle_time:.0f}s)")
                session.unload()
                self._save()  # Persist the loaded=False state
                self._save_pid_map()
                self._broadcast_sessions_list()

    def create_session(self, on_event=None, model=None, backend="kiro", group_id=None, use_template_prompt=True):
        from src.services import context_templates, groups
        get_provider(backend).validate_start()
        snapshot = context_templates.resolve(group_id, backend)
        session_id = str(uuid.uuid4())[:8]
        session = ACPSession(session_id, on_event=on_event, backend=backend)
        session.context_snapshot = snapshot
        if group_id:
            groups.move_session_to_group('chat:' + session_id, group_id)
        if model:
            session.model = model
        self._wire_session_callbacks(session)
        with self._lock:
            self.sessions[session_id] = session
        initial_prompt = snapshot['initial_prompt'] if use_template_prompt else None
        threading.Thread(target=self._start_new, args=(session_id, session, initial_prompt), daemon=True).start()
        return session_id

    def _start_new(self, session_id, session, initial_prompt=None):
        try:
            if self.get_session(session_id) is not session:
                return
            session._load_history()
            session.start()
            if self.get_session(session_id) is not session:
                session.stop()
                return
            session.ready = True
            session._reloading = False
            self._save()
            self._save_pid_map()
            session.publish_update({"type": "session_ready"})
            if initial_prompt:
                session.send_prompt(self._initial_prompt_context(session_id) + '\n' + initial_prompt, initial_only=True)
            session._drain_agent_messages()
        except Exception as e:
            logger.error(f"ACP session start failed: {e}")
            session.publish_update({"type": "session_error", "error": str(e)})
            self.destroy_session(session_id)

    def _initial_prompt_context(self, session_id):
        from src.services import groups
        from src.services.notebooks import list_notebooks
        from src.services.pty_service import pty_service
        from src.routes.websocket import _open_jupyter

        parts = [f'chat_id: {session_id}']
        with self._lock:
            for sessions, panes in reversed(list(self._pane_contexts.values())):
                if session_id in sessions:
                    parts.extend(f'{key}: {value}' for key, value in panes.items())
                    break
        unread = count_unread_child_messages(session_id)
        if unread:
            parts.append(f'subagent_messages: {unread} unread')
        group_data = groups.get_all()
        group_id = group_data['session_groups'].get('chat:' + session_id)
        group = next((g for g in group_data['groups'] if g['id'] == group_id), None)
        if group:
            color = group['color']
            if not color.startswith('#'):
                color = '#' + color
            parts.append(f'group_name: "{group["name"]}", group_id: {group_id}, group_color: {color}')
            chats = {'chat:' + chat['id']: chat['loaded'] for chat in self.list_sessions()}
            from src.services.jobs import store as job_store
            jobs = job_store.list_sessions()
            active_keys = set(pty_service.list_sessions()) | set(chats)
            active_keys.update('job:' + job['id'] for job in jobs)
            active_keys.update('notebook:' + nb['name'] for nb in list_notebooks() if nb['running'])
            active_keys.update('jupyter:' + name for name in _open_jupyter.copy())
            members = [
                key + (' (sleeping)' if key in chats and chats[key] is False else '')
                for key, gid in group_data['session_groups'].items()
                if gid == group_id and key in active_keys
            ]
            if members:
                parts.append('group_members: ' + ', '.join(members))
            group_jobs = [{'key': 'job:' + job['id'], 'name': job['name'], 'state': 'paused' if job['paused'] else job['state']}
                          for job in jobs if group_data['session_groups'].get('job:' + job['id']) == group_id]
            if group_jobs:
                parts.append('group_jobs: ' + json.dumps(group_jobs))
        return '[Pane context: ' + ', '.join(parts) + ']'

    def checkpoint_restart(self):
        with self._lock:
            known = set(self.sessions)
            working = {sid for sid, session in self.sessions.items() if session.get_status() == 'working'}
        self._save()
        with _restart_sessions_lock:
            pending = set(_restart_sessions()) & known
            _write_restart_sessions(sorted(working | pending))

    def restore_sessions(self, on_event_factory):
        """Restore sessions from disk after restart."""
        continuation = _pop_continuation()
        restarting = set(_restart_sessions())
        saved = _load_sessions_map()
        for fernando_id, info in saved.items():
            session_continuation = continuation
            if fernando_id in restarting and (not continuation or continuation.get('session_id') != fernando_id):
                session_continuation = {'session_id': fernando_id, 'message': 'Service restarted, continue what you were doing.'}
            # Support old format (string) and new format (dict)
            if isinstance(info, str):
                acp_id, name, backend = info, "Chat-" + fernando_id, "kiro"
                was_loaded = True  # Old format, assume loaded
            else:
                acp_id, name = info["acp_id"], info.get("name", "Chat-" + fernando_id)
                backend = info.get("backend", "kiro")
                was_loaded = info.get("loaded", True)  # Default to loaded for backwards compat
            can_load = get_provider(backend).can_resume(acp_id)
            session = ACPSession(fernando_id, on_event=on_event_factory(fernando_id), backend=backend)
            session.last_interaction = info.get('last_interaction', 0) if isinstance(info, dict) else 0
            session.display_name = name
            session.context_snapshot = info.get('context_snapshot') if isinstance(info, dict) else None
            session.mcp_overrides = info.get('mcp_overrides', {}) if isinstance(info, dict) else {}
            session.mcp_reload_pending = info.get('mcp_reload_pending', False) if isinstance(info, dict) else False
            session.pinned_messages = list(info.get('pinned_messages', [])) if isinstance(info, dict) else []
            session.model = info.get('model', session.model) if isinstance(info, dict) else session.model
            self._wire_session_callbacks(session)
            with self._lock:
                self.sessions[fernando_id] = session
            # Only load sessions that were loaded before restart
            if fernando_id in restarting:
                was_loaded = True
            if not was_loaded:
                session.acp_session_id = acp_id
                session._start_on_open = not acp_id
                session._load_history()
            elif can_load:
                session.acp_session_id = acp_id
                logger.info(f"[restore] Loading session {fernando_id} (was loaded)")
                threading.Thread(
                    target=self._load_existing,
                    args=(fernando_id, session, acp_id, session_continuation),
                    kwargs={'recover_interrupted': True},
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
        """Auto-archive history files not in active or archived maps."""
        active = set(self.sessions.keys())
        with _archived_lock:
            archived = _load_archived_map()
            tracked = active | set(archived.keys())
            history_ids = set()
            for f in glob.glob(os.path.join(HISTORY_DIR, "*.jsonl")):
                sid = os.path.basename(f)[:-6]  # strip .jsonl
                try:
                    deleted = chat_history.is_deleted(sid)
                except ValueError:
                    logger.warning("Ignoring history file with invalid session ID: %s", f)
                    continue
                if not deleted:
                    history_ids.add(sid)
            orphaned = history_ids - tracked
            if not orphaned:
                return archived
            # Get names from RAG
            rag_names = {}
            try:
                coll = rag._get_collection()
                results = coll.get(include=["metadatas"])
                for meta in results["metadatas"]:
                    sid = meta.get("session_id", "")
                    name = meta.get("session_name", "")
                    if sid and name:
                        rag_names.setdefault(sid, name)
            except Exception:
                pass
            for sid in orphaned:
                fpath = os.path.join(HISTORY_DIR, f"{sid}.jsonl")
                # Extract ACP session ID from history events so restore can reload context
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
                            except (json.JSONDecodeError, ValueError):
                                continue
                            # session/update notifications contain sessionId in params
                            sid_val = (obj.get("params") or {}).get("sessionId", "")
                            if not sid_val:
                                # session/prompt results contain sessionId in result
                                sid_val = (obj.get("result") or {}).get("sessionId", "")
                            if sid_val:
                                acp_id = sid_val
                            # Also extract model from history events
                            if not model and obj.get("model"):
                                model = obj["model"]
                            if obj.get('backend'):
                                backend = get_provider(obj['backend']).id
                            if acp_id and model:
                                break
                except OSError:
                    pass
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

    def _load_existing(self, session_id, session, acp_session_id, continuation=None, *, recover_interrupted=False):
        try:
            if self.get_session(session_id) is not session:
                return
            logger.info(f"_load_existing: starting for {session_id} acp={acp_session_id}")
            session.load(acp_session_id)
            if self.get_session(session_id) is not session:
                session.stop()
                return
            logger.info(f"_load_existing: session {session_id} loaded, history_len={len(session.history)}")
            from src.services.job_sessions import session_service
            owner = session_service.agent_owners().get(session_id)
            if owner and not session_service.store.get(owner['job_id'])['view_open']:
                self.archive_session(session_id, job_owner=owner)
                return
            self._save()  # Persist the loaded=True state
            self._save_pid_map()
            if continuation and continuation.get('session_id') != session_id:
                continuation = None
            if not continuation and session_id in _restart_sessions():
                continuation = {'session_id': session_id, 'message': 'Service restarted, continue what you were doing.'}
            if not continuation and recover_interrupted and session.has_unfinished_turn():
                continuation = {
                    'session_id': session_id,
                    'message': "The runtime restarted while this turn was unfinished. Review the latest tool results and continue the user's task. Do not assume an interrupted action failed or repeat it without checking.",
                }
            if continuation and continuation.get("session_id") == session_id:
                if continuation.get('message'):
                    session.send_continuation(continuation['message'])
                _acknowledge_restart(session_id)
            session.ready = True
            session._reloading = False
            self._broadcast_sessions_list()
            session.publish_update({'type': 'session_working' if session._is_prompting else 'session_ready'})
            session._drain_agent_messages()
        except Exception as e:
            session._reloading = False
            logger.error(f"ACP session load failed for {session_id}: {e}", exc_info=True)
            # A failed restart is not a request to close/archive the conversation.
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
        """Reload an unloaded session. Returns True if reload started, False if already loaded or not found."""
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
            args=(session_id, session, session.acp_session_id) if session.acp_session_id else (session_id, session),
            daemon=True,
        ).start()
        return True

    def deliver_scheduled_prompt(self, session_id, message, *, initial=False):
        session = self.get_session(session_id)
        if not session:
            return 'session_removed'
        with session._lock:
            if (session._is_prompting or session._turn_finishing
                    or session._retry_pending or session._agent_message_queue):
                return 'skipped_busy'
            if session._reloading:
                return 'waking'
            if not session.is_loaded:
                if not session.acp_session_id:
                    return 'waking' if initial else 'missing_context'
                self.reload_session(session_id)
                return 'waking'
            if not session.ready or not session._alive:
                return 'waking'
            if initial and any(event.get('type') in ('user_prompt', 'continuation') for event in session.history):
                return 'already_started'
            text = message if initial else '[SCHEDULED CHECK] ' + message
            session.send_prompt(text, initial_only=initial)
            return 'delivered'

    def deliver_chat_resume(self, row):
        session = self.get_session(row['session_id'])
        if not session:
            raise ValueError('Chat no longer exists')
        with session._lock:
            if any(event.get('type') == 'resume_dispatched' and event.get('schedule_id') == row['id'] for event in session.history):
                return 'resumed'
            if any(event.get('type') == 'continuation' and event.get('schedule_id') == row['id'] for event in session.history):
                raise RuntimeError('Resume delivery was interrupted; inspect the conversation before scheduling again')
            if (session._is_prompting or session._turn_finishing
                    or session._retry_pending or session._agent_message_queue):
                return 'queued'
            if not session.acp_session_id:
                raise ValueError('Cannot resume without the original conversation')
            if session._reloading:
                return 'waking'
            if not session.is_loaded:
                self.reload_session(session.id)
                return 'waking'
            if not session.ready or not session._alive:
                return 'waking'
            try:
                session.send_continuation(row['continuation'], schedule_id=row['id'])
            except (OSError, RuntimeError, ValueError):
                session._is_prompting = False
                session.publish_update({'type': 'session_status', 'status': session.get_status()})
                raise
            return 'resumed'

    def sleep_scheduled_session(self, session_id, now):
        if session_id in self._active_pane_sessions:
            return
        session = self.get_session(session_id)
        if not session:
            return
        with session._lock:
            if (not session.is_loaded or not session.ready or session._reloading
                    or session._is_prompting or session._turn_finishing
                    or session._retry_pending or session._agent_message_queue
                    or now - session._last_activity < 5):
                return
            session.unload()
        self._save()
        self._save_pid_map()
        self._broadcast_sessions_list()

    def move_chat_to_group(self, session_id, group_id):
        """Reject active work; move idle chats and resume the same conversation."""
        from src.services import context_templates, groups
        session = self.get_session(session_id)
        if not session:
            raise ValueError('Chat not found')
        group_id = group_id or None
        key = 'chat:' + session_id
        if groups.get_session_groups().get(key) == group_id:
            return False
        with session._lock:
            if session._is_prompting or session._retry_pending:
                raise ValueError('Cannot move this chat while it is working. Wait for the turn to finish, then try again.')
            if session._reloading or not session.acp_session_id or (session.is_loaded and not session.ready):
                raise ValueError('Cannot move this chat while it is starting or restarting. Please try again when it is ready.')
            previous_ready = session.ready
            session.ready = False
            session._reloading = True
        try:
            # Validate before stopping or changing membership; launch resolves again.
            snapshot = context_templates.resolve(group_id, session.backend)
            session.publish_update({'type': 'session_loading'})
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
        session = self.get_session(session_id)
        if not session:
            raise ValueError('Chat not found')
        config = context_templates.get_config()
        with session._lock, session.mcp_startup.lock:
            selected = (session.context_snapshot or {}).get('servers', {})
            names = set(config['servers']) | set(selected)
            return {
                'mcp_servers': [
                    {'name': name,
                     'description': config['servers'].get(name, {}).get('description', name),
                     'loaded': session.is_loaded and session.mcp_startup.servers.get(name, {}).get('status') == 'connected',
                     'selected': session.mcp_overrides.get(name, name in selected),
                     'status': session.mcp_startup.servers.get(name, {}).get('status', 'not loaded') if session.is_loaded else 'sleeping',
                     'error': session.mcp_startup.servers.get(name, {}).get('error', '')}
                    for name in sorted(names)
                ],
                'mcp_reload_pending': session.mcp_reload_pending,
                'reloading': session._reloading,
            }

    def set_mcp_server(self, session_id, name, enabled):
        if not isinstance(name, str):
            raise ValueError('Invalid MCP server selection')
        return self.set_mcp_servers(session_id, {name: enabled})

    def load_mcp_servers(self, session_id, names):
        if (not isinstance(names, list) or not names
                or any(not isinstance(name, str) for name in names)):
            raise ValueError('servers must be a nonempty list of registered server names')
        return self.set_mcp_servers(session_id, dict.fromkeys(names, True), resume=True)

    def set_mcp_servers(self, session_id, selections, *, resume=False):
        from src.services import context_templates
        session = self.get_session(session_id)
        if not session:
            raise ValueError('Chat not found')
        config = context_templates.get_config()
        if any(not isinstance(name, str) or name not in config['servers'] or type(enabled) is not bool
               for name, enabled in selections.items()):
            raise ValueError('Invalid MCP server selection')
        for name in selections:
            context_templates.server_config(config['servers'][name], session.backend)
        with session._lock:
            if session._reloading or not session.acp_session_id or (session.is_loaded and not session.ready):
                raise ValueError('Wait until the chat finishes starting or reloading')
            if resume and not session._is_prompting:
                raise ValueError('Agent-requested MCP loading requires an active chat turn')
            if resume:
                state = {item['name']: item for item in self.mcp_state(session_id)['mcp_servers']}
                if all(state[name]['loaded'] and state[name]['selected'] for name in selections):
                    return {'ok': True, 'queued': False, 'already_loaded': True, **self.mcp_state(session_id)}
            session.mcp_overrides.update(selections)
            session.last_interaction = time.time()
            session.mcp_reload_pending = True
            self._save()
            if resume and not any(event.get('mcp_load_resume') for event in session._agent_message_queue):
                event = {
                    'type': 'agent_message_queued', 'id': uuid.uuid4().hex,
                    'session_id': session.id, 'from': session.id, 'ts': time.time(),
                    'mcp_load_resume': True,
                    'text': 'MCP selection reload completed. Call list_mcp_servers to verify actual connections, then continue the task that required additional tools. Failed or unconfirmed servers are not loaded; report errors rather than repeatedly reloading.',
                }
                session._agent_message_queue.append(event)
                session.publish_update(event)
            session.publish_update({'type': 'mcp_selection', 'overrides': dict(session.mcp_overrides), 'reload_pending': True})
            started = self.reload_mcp_context(session_id)
        result = {'ok': True, 'queued': not started}
        if resume:
            result.update(self.mcp_state(session_id))
            result['next_action'] = 'End this turn now. Fernando reloads the same conversation after the turn finishes and automatically resumes your task.'
        return result

    def reload_mcp_context(self, session_id):
        session = self.get_session(session_id)
        if not session:
            return False
        with session._lock:
            if (not session.mcp_reload_pending or session._is_prompting or session._turn_finishing
                    or session._retry_pending or session._reloading or not session.acp_session_id):
                return False
            session._reloading = True
            session.ready = False
        threading.Thread(target=self._reload_mcp_context, args=(session,), daemon=True).start()
        return True

    def _reload_mcp_context(self, session):
        session.publish_update({'type': 'session_loading'})
        session.unload()
        self._load_existing(session.id, session, session.acp_session_id)

    def apply_context(self, session_id):
        from src.services import context_templates, groups
        session = self.get_session(session_id)
        if not session:
            raise ValueError('Chat not found')
        if session._is_prompting or session._reloading or not session.acp_session_id:
            raise ValueError('Wait until the chat is idle before applying context')
        snapshot = context_templates.resolve(groups.get_session_groups().get('chat:' + session_id), session.backend)
        session.unload()
        session.context_snapshot = snapshot
        self._save()
        self.reload_session(session_id)

    def change_model(self, session_id, new_model):
        """Change a session's model through process restart and native resume."""
        logger.info(f"change_model: session={session_id} new_model={new_model}")
        session = self.get_session(session_id)
        if not session or not session.acp_session_id:
            return False
        if not session.provider.capabilities.model_switch:
            raise ValueError('This provider does not support model switching')
        with session._lock:
            if session._reloading:
                raise ValueError('Chat is already reloading')
            acp_id = session.acp_session_id
            session._reloading = True
            session.ready = False
        session.stop()
        session.model = new_model
        self._save()
        session.publish_update({'type': 'model_changed', 'model': new_model})
        session.publish_update({'type': 'session_loading'})
        threading.Thread(
            target=self._change_model_reload,
            args=(session_id, session, acp_id),
            daemon=True,
        ).start()
        return True

    def restart_session(self, session_id):
        session = self.get_session(session_id)
        if not session or not session.acp_session_id:
            return False
        with session._lock:
            if session._reloading:
                return False
            native_id = session.acp_session_id
            session._reloading = True
            session.ready = False
        session.stop()
        session.publish_update({'type': 'system_message', 'text': 'Restarting agent session...'})
        session.publish_update({'type': 'session_loading'})
        threading.Thread(target=self._load_existing, args=(session_id, session, native_id), daemon=True).start()
        return True

    def _change_model_reload(self, session_id, session, acp_id):
        """Try to reload existing session; fall back to new session if load fails."""
        try:
            session.load(acp_id)
        except Exception:
            logger.info(f"change_model: session/load failed for {session_id}, falling back to session/new")
            session.stop()
            session._recording = True
            session._broadcasting = True
            try:
                session.start()
            except Exception as e:
                logger.error(f"change_model: session/new also failed for {session_id}: {e}")
                session.publish_update({"type": "session_error", "error": str(e)})
                self.destroy_session(session_id, delete_history=False)
                return
        session.ready = True
        session._reloading = False
        self._save()
        self._save_pid_map()
        session.publish_update({"type": "session_ready"})

    def destroy_session(self, session_id, delete_history=True):
        from src.services.subagent_core import cancel_origin_schedule
        cancel_origin_schedule(self, session_id)
        from src.services.chat_resumes import chat_resume_scheduler
        chat_resume_scheduler.cancel_session(session_id)
        from src.services.subagent_schedules import resume_scheduler
        resume_scheduler.cancel(session_id, 'terminated')
        with self._lock:
            session = self.sessions.pop(session_id, None)
        if session:
            session.stop()
            if delete_history:
                for removed_id in chat_history.delete(session_id):
                    rag.delete_session(removed_id)
        self._save()
        if session:
            session.publish_update({'type': 'session_deleted' if delete_history else 'session_ended'})

    def archive_session(self, session_id, *, job_owner=None, archive_all=False):
        """Stop the process and move session from active to archived. History is preserved."""
        with self._lock:
            ids = {session_id}
            if archive_all:
                with _lineage_lock:
                    lineage = _load_lineage()
                pending = [session_id]
                while pending:
                    parent = pending.pop()
                    for child, relation in lineage.items():
                        if relation.get('parent') == parent and child not in ids:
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
            resume_scheduler.cancel(session_id, 'archived')
            owner = job_store.agent_owner(session_id) if job_owner is None else job_owner
            relation = lineage.get(session_id, {})
            session_kind = _session_origin(session, relation)[0]
            session.stop()
            records[session_id] = {
                "acp_id": session.acp_session_id,
                "name": session.display_name,
                "backend": session.backend,
                "model": session.model,
                "parent_id": relation.get('parent'),
                "session_kind": session_kind,
                **(owner or {}),
                "context_snapshot": session.context_snapshot,
                "mcp_overrides": session.mcp_overrides,
                "mcp_reload_pending": session.mcp_reload_pending,
                **({'pinned_messages': session.pinned_messages} if session.pinned_messages else {}),
                "archived_at": time.time()
            }
        with _archived_lock:
            archived = _load_archived_map()
            archived.update(records)
            _save_archived_map(archived)
        self._save()

        for session in sessions:
            session.publish_update({'type': 'archived_preview'})

    def list_archived(self):
        with self._lock:
            active_ids = tuple(sorted(self.sessions))
        signature = tuple(
            (path, os.stat(path).st_mtime_ns, os.stat(path).st_size) if os.path.exists(path) else (path, None, None)
            for path in (ARCHIVED_FILE, LINEAGE_FILE, HISTORY_DIR)
        ) + (active_ids,)
        cached = getattr(self, '_archived_listing', None)
        if cached and cached[0] == signature:
            return [dict(item) for item in cached[1]]
        archived = self._recover_orphans()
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
            parent = info.get('parent_id') or relation.get('parent')
            kind = info.get('session_kind') or relation.get('kind')
            if not kind and parent:
                kind = 'fork' if re.search(r' \(fork(?:@\d+)?\)$', info.get('name', '')) or chat_history.reference(sid) else 'subagent'
            result.append({'id': sid, 'name': info.get('name', 'Chat-' + sid), 'parent_id': parent, 'session_kind': kind, **{key: info[key] for key in ('job_id', 'job_role') if key in info}})
        self._archived_listing = (signature, [dict(item) for item in result])
        return result

    def restore_session(self, session_id, on_event=None, sleeping=False):
        """Restore an archived session back to active."""
        # Run orphan recovery first in case this session has a history file but isn't tracked
        self._recover_orphans()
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
        session.display_name = info.get("name", "Chat-" + session_id)
        session.context_snapshot = info.get('context_snapshot')
        session.mcp_overrides = info.get('mcp_overrides', {})
        session.mcp_reload_pending = info.get('mcp_reload_pending', False)
        session.pinned_messages = list(info.get('pinned_messages', []))
        session.model = info.get('model', session.model)
        self._wire_session_callbacks(session)
        with self._lock:
            self.sessions[session_id] = session
        session.publish_update({'type': 'session_restored'})
        if sleeping:
            session.acp_session_id = acp_id
            session._start_on_open = not acp_id
            session._load_history()
            self._save()
        elif can_load:
            session.acp_session_id = acp_id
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
        """Permanently delete an archived session and its history."""
        from src.services.subagent_schedules import resume_scheduler
        resume_scheduler.cancel(session_id, 'deleted')
        with _archived_lock:
            archived = _load_archived_map()
            archived.pop(session_id, None)
            _save_archived_map(archived)
        for removed_id in chat_history.delete(session_id):
            rag.delete_session(removed_id)
        ACPSession(session_id, on_event=self.default_on_event).publish_update({'type': 'session_deleted'})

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
                parent = relation.get('parent')
                kind, fork_turn = _session_origin(s, relation)
                result.append({
                    "id": sid,
                    "name": s.display_name,
                    "history_count": len(s.history),
                    "scheduled_resume": getattr(s, 'scheduled_resume', None),
                    "loaded": s.is_loaded,
                    "status": s.get_status(),
                    "parent_id": parent,
                    "session_kind": kind,
                    "fork_turn": fork_turn,
                })
            return result

    def _broadcast_sessions_list(self):
        """Notify websocket layer to broadcast updated sessions list to all clients."""
        logger.info("[acp] _broadcast_sessions_list called, callback set: %s", self._on_sessions_change is not None)
        if self._on_sessions_change:
            self._on_sessions_change()

    def set_on_sessions_change(self, callback):
        """Set callback to be invoked when session list changes (for live UI updates)."""
        self._on_sessions_change = callback

    def _wire_session_callbacks(self, session):
        session._on_process_change = self._save_pid_map
        session._on_interaction = self._save

    def rename_session(self, session_id, new_name):
        with self._lock:
            session = self.sessions.get(session_id)
        if session:
            # Preserve legacy name-based origin information before a rename.
            with _lineage_lock:
                lineage = _load_lineage()
                relation = lineage.get(session_id, {})
                kind, turn = _session_origin(session, relation)
                if kind and not relation.get('kind'):
                    relation.update(kind=kind, fork_turn=turn)
                    lineage[session_id] = relation
                    _save_lineage(lineage)
            session.display_name = new_name
            session.last_interaction = time.time()
            self._save()
            session.publish_update({'type': 'session_renamed', 'name': new_name})

    def clone_session(self, source_session_id, on_event=None):
        """Fork native conversation state and reference its rich history."""
        source = self.get_session(source_session_id)
        if not source:
            logger.warning(f"[clone] Source session {source_session_id} not found")
            return None
        if not source.is_loaded:
            logger.warning(f"[clone] Source session {source_session_id} not loaded")
            return None
        if not source.provider.capabilities.fork:
            raise ValueError('This provider does not support conversation forks')
        new_acp_id = source.provider.fork_session(source)
        if not new_acp_id:
            logger.warning(f"[clone] No sessionId in fork result")
            return None
        
        logger.info(f"[clone] {source.provider.name} created forked session: {new_acp_id}")
        
        with chat_history.lock:
            source._save_history()
            boundary = source._flushed
        return self._register_fork(source, new_acp_id, boundary, None, on_event)

    def fork_at_turn(self, source_session_id, turn_index, on_event=None):
        """Fork before the UI's one-based user turn using native provider history."""
        source = self.get_session(source_session_id)
        if not source:
            logger.warning(f"[fork_at_turn] Source session {source_session_id} not found")
            return None
        if not source.is_loaded:
            logger.warning(f"[fork_at_turn] Source session {source_session_id} not loaded")
            return None
        if type(turn_index) is not int or turn_index < 1:
            raise ValueError('turn_index must be a positive integer')
        if not source.provider.capabilities.fork_at_turn:
            raise ValueError('This provider does not support forking at a turn')
        with chat_history.lock:
            source._save_history()
            snapshot = source.history[:source._flushed]
        boundaries = [i for i, event in enumerate(snapshot) if event.get('type') == 'user_prompt']
        if turn_index > len(boundaries):
            raise ValueError('Selected user turn does not exist')
        boundary = boundaries[turn_index - 1]
        new_acp_id = source.provider.fork_session(source, snapshot, boundary, turn_index)
        if not new_acp_id:
            logger.warning(f"[fork_at_turn] No sessionId in fork result")
            return None
        
        logger.info(f"[fork_at_turn] {source.provider.name} created forked session: {new_acp_id}")
        
        return self._register_fork(source, new_acp_id, boundary, turn_index, on_event)

    def _register_fork(self, source, new_acp_id, boundary, turn_index, on_event):
        new_id = str(uuid.uuid4())[:8]
        from src.services import groups
        source_group = groups.get_session_groups().get('chat:' + source.id)
        if source_group:
            groups.move_session_to_group('chat:' + new_id, source_group)
        chat_history.fork(source.id, new_id, boundary)
        session = ACPSession(new_id, on_event=on_event, backend=source.backend)
        session.model = source.model
        session.context_snapshot = copy.deepcopy(source.context_snapshot)
        session.mcp_overrides = copy.deepcopy(source.mcp_overrides)
        session.effort = source.effort
        session.display_name = source.display_name + (f" (fork@{turn_index})" if turn_index else ' (fork)')
        session.acp_session_id = new_acp_id
        session._load_history()
        self._wire_session_callbacks(session)
        
        with self._lock:
            self.sessions[new_id] = session
        fork_turn = turn_index if turn_index is not None else sum(
            event.get('type') == 'user_prompt' for event in session.history)
        set_parent(new_id, source.id, kind='fork', fork_turn=fork_turn)
        self._save()
        threading.Thread(target=self._load_existing, args=(new_id, session, new_acp_id), daemon=True).start()
        return new_id

    def message_pins(self, session_id, message_key=None, pinned=None):
        if not isinstance(session_id, str) or not re.fullmatch(r'[a-f0-9]{8}', session_id):
            return {'error': 'Invalid session ID'}
        if message_key is not None and (
            not isinstance(message_key, str)
            or not re.fullmatch(r'(user|assistant):\d{1,9}:\d{1,9}', message_key)
            or type(pinned) is not bool
        ):
            return {'error': 'Invalid message pin'}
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
                result = {'pins': sorted(pins)}
            else:
                with _archived_lock:
                    archived = _load_archived_map()
                    record = archived.get(session_id)
                    if record is None:
                        return {'error': 'Chat not found'}
                    pins = set(record.get('pinned_messages', []))
                    if message_key is not None:
                        if pinned:
                            pins.add(message_key)
                        else:
                            pins.discard(message_key)
                        if pins:
                            record['pinned_messages'] = sorted(pins)
                        else:
                            record.pop('pinned_messages', None)
                        _save_archived_map(archived)
                    result = {'pins': sorted(pins)}
                    session = ACPSession(session_id, on_event=self.default_on_event, backend=record.get('backend', 'kiro'))
            if message_key is not None:
                session.publish_update({'type': 'message_pins', **result})
        return result

    def _save(self):
        with self._lock:
            mapping = {
                sid: {
                    "acp_id": s.acp_session_id,
                    "name": s.display_name,
                    "model": s.model,
                    "backend": s.backend,
                    "loaded": s.is_loaded,
                    "last_interaction": s.last_interaction,
                    "context_snapshot": s.context_snapshot,
                    "mcp_overrides": s.mcp_overrides,
                    "mcp_reload_pending": s.mcp_reload_pending,
                    **({'pinned_messages': s.pinned_messages} if s.pinned_messages else {}),
                }
                for sid, s in self.sessions.items()
                if s.acp_session_id or s._start_on_open
            }
            _save_sessions_map(mapping)

    def _save_pid_map(self):
        with self._lock:
            _save_pid_map(self.sessions)


acp_manager = ACPManager() if os.environ.get('FERNANDO_ROLE') != 'web' else None
