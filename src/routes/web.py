from flask import Blueprint, render_template, Response, request, current_app, make_response
import json
import os
import signal
import sys
import threading
import time
import requests
import msal
from jinja2.utils import htmlsafe_json_dumps
from src.services.pty_service import pty_service
from src.services.docker import docker_service
from src.services.acp import acp_manager

bp = Blueprint("web", __name__)


def _check_api_key():
    key = request.headers.get("X-API-Key") or request.form.get("api_key") or request.args.get("api_key")
    try:
        with open("/tmp/fernando-api-key") as f:
            return key == f.read().strip()
    except Exception:
        return False

_project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_ms_config_dir = os.path.join(_project_root, "data", "microsoft")
_ms_config_file = os.path.join(_ms_config_dir, "config.json")
_ms_token_file = os.path.join(_ms_config_dir, "tokens.json")

def _auth_page(title, message):
    from html import escape
    t, m = escape(str(title)), escape(str(message))
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<style>body{{background:#26364b;color:#d4d4d4;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;display:flex;justify-content:center;align-items:center;height:100vh;margin:0}}
.c{{text-align:center}}h2{{font-weight:400}}</style></head>
<body><div class="c"><h2>{t}</h2><p>{m}</p></div></body></html>"""

from src.microsoft_scopes import SCOPES, REDIRECT_URI
from src.services.microsoft_auth import save_tokens


@bp.route("/")
def index():
    from src.services.settings import get_provider_settings
    if current_app.config.get('FERNANDO_ROLE') == 'web':
        from src.services.service_boundary import runtime_status
        sessions = runtime_status()['terminals']
    else:
        sessions = pty_service.list_sessions()
    # Read API key
    try:
        with open("/tmp/fernando-api-key", "r") as f:
            api_key = f.read().strip()
    except:
        api_key = ""
    from src.services.provider_profiles import get as get_account
    account = get_account()
    launch_account = {key: account[key] for key in ('id', 'name', 'backend', 'default_model')}
    return render_template("index.html", sessions=sessions, api_key=api_key, provider_settings=get_provider_settings(), launch_account=launch_account)


@bp.get("/api/chats/<session_id>/cache")
def api_chat_cache(session_id):
    from src.services.chat_cache import metrics

    if not _check_api_key():
        return {"error": "Unauthorized"}, 401
    return metrics(session_id), 200, {"Cache-Control": "no-store"}


@bp.get('/api/chats/<session_id>/download')
def api_download_chat(session_id):
    from src.services import chat_history
    import re

    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    if not re.fullmatch(r'[a-f0-9]{8}', session_id):
        return {'error': 'Invalid chat ID'}, 400
    if chat_history.is_deleted(session_id) or not chat_history.path_for(session_id).is_file():
        return {'error': 'Chat not found'}, 404
    events = chat_history.load(session_id)
    content = ''.join(json.dumps(event, ensure_ascii=False) + '\n' for event in events)
    return Response(content, mimetype='application/x-ndjson', headers={
        'Content-Disposition': f'attachment; filename="fernando-chat-{session_id}.jsonl"',
        'X-Content-Type-Options': 'nosniff',
    })


@bp.route("/api/agents/working")
def api_working_agents():
    if not _check_api_key():
        return {"error": "Unauthorized"}, 401
    return {"working_count": acp_manager.working_agent_count()}, 200, {"Cache-Control": "no-store"}


@bp.route("/api/mutating", methods=["POST"])
def api_mutating_notify():
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict) or type(payload.get("force", False)) is not bool:
        return {"error": "force must be a boolean"}, 400
    if payload.get('mode') == 'flask':
        phase = payload.get('phase')
        if phase not in {'starting', 'ready', 'failed'}:
            return {'error': 'Invalid web mutation phase'}, 400
        from src import socketio
        socketio.emit('web_mutating', {'phase': phase})
        return {'ok': True}, 200
    working_count = acp_manager.working_agent_count()
    if working_count > 1 and not payload.get("force", False):
        return {"error": f"Restart blocked: {working_count} agents are currently working. Wait until at most one agent is working, or explicitly use force=true (scripts: --force).", "working_count": working_count}, 409
    from src import socketio
    socketio.emit("mutating", {})
    return {"ok": True, "working_count": working_count}, 200


@bp.route("/api/auth_check")
def api_auth_check():
    """API key validation endpoint."""
    if _check_api_key():
        return "", 200
    return "", 401


def _provider_models_response(backend, normalized=False):
    from src.services.providers import get_provider
    from src.services.providers.models import list_models, normalized_models
    import subprocess
    if not _check_api_key():
        return json.dumps({'error': 'Unauthorized'}), 401, {'Content-Type': 'application/json'}
    try:
        get_provider(backend)
    except ValueError as error:
        return json.dumps({'error': str(error)}), 404, {'Content-Type': 'application/json'}
    try:
        data = normalized_models(backend) if normalized else list_models(backend)
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
        current_app.logger.error('Provider model discovery failed for %s: %s', backend, type(error).__name__)
        return json.dumps({'error': 'Could not fetch models'}), 502, {'Content-Type': 'application/json'}
    return json.dumps(data), 200, {'Content-Type': 'application/json'}


@bp.route('/api/providers')
def api_providers():
    from src.services.settings import get_provider_settings
    if not _check_api_key():
        return json.dumps({'error': 'Unauthorized'}), 401, {'Content-Type': 'application/json'}
    return json.dumps(get_provider_settings()), 200, {'Content-Type': 'application/json'}


@bp.route('/api/providers/<backend>/models')
def api_provider_models(backend):
    return _provider_models_response(backend, normalized=True)


@bp.route("/api/models")
def api_models():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    from agent_backends import default_backend
    return _provider_models_response(default_backend())


@bp.route("/api/test_acp_command", methods=["POST"])
def api_test_acp_command():
    """Test endpoint to execute ACP slash commands."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json() or {}
    session_id = data.get("session_id")
    command = data.get("command")
    args = data.get("args")
    if not session_id or not command:
        return json.dumps({"error": "Missing session_id or command"}), 400, {"Content-Type": "application/json"}
    session = acp_manager.get_session(session_id)
    if not session:
        return json.dumps({"error": "Session not found"}), 404, {"Content-Type": "application/json"}
    if not session.is_loaded:
        return json.dumps({"error": "Session not loaded"}), 400, {"Content-Type": "application/json"}
    result = session.execute_command(command, args)
    return json.dumps({"result": result}), 200, {"Content-Type": "application/json"}


@bp.route("/api/opencode_models")
def api_opencode_models():
    return _provider_models_response('opencode')


@bp.route("/api/spawn_subagent", methods=["POST"])
def api_spawn_subagent():
    """Create an ACP chat session and send a task as the first prompt."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    from src.services.subagent_core import schedule_guard, prepare_scheduled_spawn
    with schedule_guard():
        try:
            task_id = prepare_scheduled_spawn(data.get('name', ''), data.get('parent_session_id'))
        except ValueError as error:
            return {'error': str(error)}, 409
        return _spawn_subagent(data, task_id)


def _spawn_subagent(data, task_id=None):
    task = data.get("task", "")
    name = data.get("name", "")
    model = data.get("model")
    backend = data.get("backend")
    group_id = data.get("group_id")
    parent_session_id = data.get("parent_session_id")  # Optional: who spawned this agent
    schedule_mode = data.get('schedule_mode', 'resume' if data.get('cron_schedule') else 'spawn')
    if schedule_mode not in ('spawn', 'resume'):
        return {'error': 'Unknown schedule_mode'}, 400
    if schedule_mode == 'resume':
        from src.services.subagent_schedules import DEFAULT_MESSAGE, DEFAULT_TIMEZONE, validate_schedule
        if not parent_session_id or not acp_manager.get_session(parent_session_id):
            return {'error': 'Scheduled resume requires an active parent session'}, 400
        expression = data.get('cron_schedule')
        timezone = data.get('schedule_timezone', DEFAULT_TIMEZONE)
        wake_message = data.get('wake_message', DEFAULT_MESSAGE)
        try:
            validate_schedule(expression, timezone, wake_message)
        except ValueError as error:
            return {'error': str(error)}, 400
    if not task:
        return json.dumps({"error": "Missing task"}), 400, {"Content-Type": "application/json"}
    startup_failed = threading.Event()
    startup_errors = []

    def on_event(child_id, event):
        if event.get('type') == 'session_error':
            startup_errors.append(event['error'])
            startup_failed.set()
        if acp_manager.default_on_event:
            acp_manager.default_on_event(child_id, event)
    if not group_id and parent_session_id:
        from src.services import groups
        group_id = groups.get_session_groups().get('chat:' + parent_session_id)
    try:
        session_id = acp_manager.create_session(on_event=on_event, model=model, backend=backend, group_id=group_id, use_template_prompt=False, profile_id=data.get('profile_id'), purpose='subagent')
    except (ValueError, OSError) as error:
        return {'error': str(error)}, 400
    if name:
        acp_manager.rename_session(session_id, name)
    from src.services.acp import set_parent
    set_parent(session_id, parent_session_id, kind='subagent')
    from src.services.subagent_core import register_task_session
    register_task_session(task_id, session_id, parent_session_id)

    def _send_when_ready():
        from src.services.subagent_core import report_startup_failure
        for _ in range(120):
            if startup_failed.is_set():
                report_startup_failure(acp_manager, session_id, parent_session_id, name, startup_errors[0])
                return
            session = acp_manager.get_session(session_id)
            if session and session.ready:
                session.send_prompt(task)
                return
            startup_failed.wait(1)
        report_startup_failure(acp_manager, session_id, parent_session_id, name,
                               startup_errors[0] if startup_errors else 'Session did not become ready within 120 seconds')
        acp_manager.destroy_session(session_id)
    result = {'session_id': session_id}
    if schedule_mode == 'resume':
        from src.services.subagent_schedules import resume_scheduler
        result['schedule'] = resume_scheduler.create(session_id, parent_session_id, expression, timezone, wake_message, task)
    else:
        threading.Thread(target=_send_when_ready, daemon=True).start()

    return json.dumps(result), 200, {"Content-Type": "application/json"}


@bp.route('/api/acp/subagent_schedule', methods=['POST'])
def api_subagent_schedule():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    from src.services.subagent_core import manage_schedule
    data = request.get_json(force=True)
    changes = {key: data[key] for key in ('cron_schedule', 'timezone', 'wake_message') if key in data}
    try:
        return {'schedule': manage_schedule(acp_manager, data.get('actor_session_id'), data.get('action', 'get'),
                                            session_id=data.get('session_id'), task_id=data.get('task_id'), **changes)}
    except PermissionError as error:
        return {'error': str(error)}, 403
    except ValueError as error:
        return {'error': str(error)}, 400
    except (OSError, RuntimeError) as error:
        return {'error': str(error)}, 500


@bp.route('/api/acp/chat_resume', methods=['POST'])
def api_chat_resume():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    from src.services.chat_resumes import chat_resume_scheduler
    data = request.get_json()
    if not isinstance(data, dict) or not isinstance(data.get('session_id'), str):
        return {'error': 'Missing session_id'}, 400
    try:
        if data.get('action') == 'schedule':
            row = chat_resume_scheduler.create(data['session_id'], data.get('delay_seconds'),
                                               data.get('reason'), data.get('continuation'))
        elif data.get('action') == 'cancel':
            row = chat_resume_scheduler.change(data['session_id'], data.get('schedule_id'), 'cancel')
        else:
            return {'error': 'Unknown scheduled resume action'}, 400
    except ValueError as error:
        return {'error': str(error)}, 400
    return {'schedule': row}


@bp.route("/api/send_continuation", methods=["POST"])
def api_send_continuation():
    """Send a continuation message to an ACP session (wakes idle agents)."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    message = data.get("message", "")
    if not session_id or not message:
        return json.dumps({"error": "Missing session_id or message"}), 400, {"Content-Type": "application/json"}
    session = acp_manager.get_session(session_id)
    if not session:
        return json.dumps({"error": "Session not found"}), 404, {"Content-Type": "application/json"}
    if not session.ready:
        return json.dumps({"error": "Session not ready"}), 503, {"Content-Type": "application/json"}
    was_idle = session.send_continuation(message)
    return json.dumps({"ok": True, "session_id": session_id, "delivered_immediately": was_idle, "queued": not was_idle}), 200, {"Content-Type": "application/json"}


@bp.route("/api/acp/cancel", methods=["POST"])
def api_acp_cancel():
    """Cancel/stop an ACP session's current generation."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    if not session_id:
        return json.dumps({"error": "Missing session_id"}), 400, {"Content-Type": "application/json"}
    session = acp_manager.get_session(session_id)
    if not session:
        return json.dumps({"error": "Session not found"}), 404, {"Content-Type": "application/json"}
    session.cancel()
    return json.dumps({"ok": True, "session_id": session_id}), 200, {"Content-Type": "application/json"}


@bp.route("/api/acp/sleep", methods=["POST"])
def api_acp_sleep():
    """Put an ACP session to sleep (unload from memory)."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    if not session_id:
        return json.dumps({"error": "Missing session_id"}), 400, {"Content-Type": "application/json"}
    session = acp_manager.get_session(session_id)
    if not session:
        return json.dumps({"error": "Session not found"}), 404, {"Content-Type": "application/json"}
    session.unload()
    from src.routes.websocket import socketio
    return json.dumps({"ok": True, "session_id": session_id}), 200, {"Content-Type": "application/json"}


@bp.route("/api/acp/wake", methods=["POST"])
def api_acp_wake():
    """Wake a sleeping ACP session (load it back into memory)."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    wait = data.get("wait", False)  # If true, block until session is ready
    if not session_id:
        return json.dumps({"error": "Missing session_id"}), 400, {"Content-Type": "application/json"}
    session = acp_manager.get_session(session_id)
    if not session:
        return json.dumps({"error": "Session not found"}), 404, {"Content-Type": "application/json"}
    if session.is_loaded and session.ready:
        return json.dumps({"ok": True, "session_id": session_id, "was_sleeping": False}), 200, {"Content-Type": "application/json"}
    # Get acp_session_id before loading
    acp_id = session.acp_session_id
    if not acp_id:
        return json.dumps({"error": "Session has no acp_session_id - cannot wake"}), 500, {"Content-Type": "application/json"}
    session._recording = True
    session._broadcasting = True
    session._alive = True
    session.load(acp_id)
    session.ready = True
    acp_manager._save_pid_map()
    session._drain_agent_messages()
    if wait:
        import time
        for _ in range(60):  # Wait up to 60 seconds
            if session.ready:
                break
            time.sleep(1)
        if not session.ready:
            return json.dumps({"error": "Session failed to become ready", "session_id": session_id}), 503, {"Content-Type": "application/json"}
    return json.dumps({"ok": True, "session_id": session_id, "was_sleeping": True, "ready": session.ready}), 200, {"Content-Type": "application/json"}


@bp.route("/api/acp/terminate", methods=["POST"])
def api_acp_terminate():
    """Terminate/archive an ACP session."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    if 'task_id' in data:
        from src.services.subagent_core import terminate_subagent, read_task, task_for_session, task_session_ids, schedule_guard
        from src.services.acp import is_child_of
        target = data.get('task_id')
        actor = data.get('actor_session_id')
        if not isinstance(target, str) or not isinstance(actor, str):
            return {'error': 'Missing task_id or actor_session_id'}, 400
        with schedule_guard():
            record = read_task(target)
            own_task, _ = task_for_session(acp_manager, actor)
            allowed = actor == target or is_child_of(target, actor)
            if record:
                ids = task_session_ids(acp_manager, target, record)
                allowed = actor == record.get('parent_session_id') or own_task == target or any(is_child_of(sid, actor) for sid in ids)
            if not allowed:
                return {'error': 'Only the task owner or its own worker can terminate it'}, 403
            try:
                return terminate_subagent(target, manager=acp_manager)
            except ValueError as error:
                return {'error': str(error)}, 400
            except (OSError, RuntimeError) as error:
                return {'error': str(error)}, 500
    session_id = data.get("session_id")
    if not session_id:
        return json.dumps({"error": "Missing session_id"}), 400, {"Content-Type": "application/json"}
    session = acp_manager.get_session(session_id)
    if not session:
        return json.dumps({"error": "Session not found"}), 404, {"Content-Type": "application/json"}
    acp_manager.archive_session(session_id)
    return json.dumps({"ok": True, "session_id": session_id, "terminated": True}), 200, {"Content-Type": "application/json"}


@bp.route("/api/acp/child_messages", methods=["POST"])
def api_acp_child_messages():
    if not _check_api_key():
        return {"error": "Unauthorized"}, 401
    from src.services.acp import get_parent
    data = request.get_json(force=True)
    child_id = data.get('session_id')
    message = data.get('message')
    if not isinstance(child_id, str) or not isinstance(message, str) or not message:
        return {"error": "Missing session_id or message"}, 400
    parent_id = get_parent(child_id)
    if not parent_id:
        return {"error": "Session has no parent"}, 403
    session = acp_manager.get_session(parent_id)
    if not session:
        return {"error": "Parent session not found"}, 404
    message_id = session.receive_child_message(child_id, message)
    return {"ok": True, "message_id": message_id, "parent_session": parent_id}


@bp.route("/api/acp/child_messages/read", methods=["POST"])
def api_acp_read_child_messages():
    if not _check_api_key():
        return {"error": "Unauthorized"}, 401
    data = request.get_json(force=True)
    session_id = data.get('session_id')
    if not isinstance(session_id, str) or not session_id:
        return {"error": "Missing session_id"}, 400
    session = acp_manager.get_session(session_id)
    if not session:
        return {"error": "Session not found"}, 404
    messages = session.read_child_messages()
    return {"messages": messages, "count": len(messages)}


@bp.route("/api/acp/parent_messages/read", methods=["POST"])
def api_acp_read_parent_messages():
    if not _check_api_key():
        return {"error": "Unauthorized"}, 401
    data = request.get_json(force=True)
    session_id = data.get('session_id')
    if not isinstance(session_id, str) or not session_id:
        return {"error": "Missing session_id"}, 400
    session = acp_manager.get_session(session_id)
    if not session:
        return {"error": "Session not found"}, 404
    messages = session.read_parent_messages()
    return {"messages": messages, "count": len(messages)}


@bp.route("/api/acp/agent_message", methods=["POST"])
def api_acp_agent_message():
    """Send a message from one agent to another (parent-child messaging)."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    from_session = data.get("from_session")
    message = data.get("message", "")
    if not session_id or not from_session or not message:
        return json.dumps({"error": "Missing session_id, from_session, or message"}), 400, {"Content-Type": "application/json"}
    session = acp_manager.get_session(session_id)
    if not session:
        return json.dumps({"error": "Session not found"}), 404, {"Content-Type": "application/json"}
    if not session.ready:
        return json.dumps({"error": "Session not ready"}), 503, {"Content-Type": "application/json"}
    was_idle = session.send_agent_message(from_session, message)
    return json.dumps({"ok": True, "session_id": session_id, "delivered_immediately": was_idle, "queued": not was_idle}), 200, {"Content-Type": "application/json"}


@bp.route('/api/tools/resolve-caller', methods=['POST'])
def api_tools_resolve_caller():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    import psutil
    from src.services.tool_callers import resolve
    data = request.get_json()
    if not isinstance(data, dict) or type(data.get('pid')) is not int or type(data.get('created')) not in (int, float):
        return {'error': 'Expected process identity'}, 400
    try:
        return resolve(acp_manager, data['pid'], data['created'])
    except (PermissionError, psutil.NoSuchProcess, psutil.AccessDenied) as error:
        return {'error': str(error)}, 403


@bp.route('/api/tools/job', methods=['POST'])
def api_tools_job():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    from src.services.jobs import controller
    data = request.get_json()
    session = acp_manager.get_session(data.get('session_id'))
    if not session or not session.proc or session.proc.poll() is not None:
        return {'error': 'Caller is not a live ACP session'}, 403
    try:
        return {'result': controller.store.agent(session.id, data['action'], data['data'], list(session.history))}
    except (ValueError, PermissionError, KeyError) as error:
        return {'error': str(error)}, 403


@bp.route('/api/tools/live-sessions')
def api_tools_live_sessions():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    from src.services.tool_callers import live_sessions
    return {'sessions': live_sessions(acp_manager)}


@bp.route("/api/rename_chat", methods=["POST"])
def api_rename_chat():
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    sid = data.get("session_id")
    name = data.get("name", "")
    if not sid or not name:
        return json.dumps({"error": "Missing session_id or name"}), 400, {"Content-Type": "application/json"}
    acp_manager.rename_session(sid, name)
    return json.dumps({"ok": True}), 200, {"Content-Type": "application/json"}


@bp.route("/api/mcp/tools")
def api_mcp_tools():
    """List all available MCP tools from configured servers."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.mcp_client import list_tools
    server = request.args.get("server")
    try:
        tools = list_tools(server=server)
    except Exception as error:
        current_app.logger.error('MCP discovery failed for %s: %s', server, error)
        return {'error': 'Unable to discover tools from this server'}, 502
    return json.dumps({"tools": tools}), 200, {"Content-Type": "application/json"}


@bp.route("/api/mcp/servers")
def api_mcp_servers():
    """List configured MCP server names (no spawning)."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.mcp_client import list_servers
    return json.dumps({"servers": list_servers()}), 200, {"Content-Type": "application/json"}


@bp.route("/api/mcp/bundled")
def api_mcp_bundled():
    """List Fernando-bundled MCP servers with enabled state."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.mcp_client import list_bundled_servers
    return json.dumps({"servers": list_bundled_servers()}), 200, {"Content-Type": "application/json"}


@bp.route("/api/mcp/toggle", methods=["POST"])
def api_mcp_toggle():
    """Enable or disable a bundled MCP server."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.mcp_client import set_server_enabled
    data = request.get_json(force=True)
    name = data.get("name")
    enabled = data.get("enabled")
    if not name or enabled is None:
        return json.dumps({"error": "Missing name or enabled"}), 400, {"Content-Type": "application/json"}
    try:
        result = set_server_enabled(name, bool(enabled))
    except (ValueError, OSError) as error:
        return {'error': str(error)}, 400
    if "error" in result:
        return json.dumps(result), 400, {"Content-Type": "application/json"}
    return json.dumps(result), 200, {"Content-Type": "application/json"}


@bp.route("/api/prompts", methods=["GET", "POST"])
@bp.route("/api/prompts/<prompt_id>", methods=["PUT", "DELETE"])
def api_prompts(prompt_id=None):
    if not _check_api_key():
        return {"error": "Unauthorized"}, 401
    from src.services import prompts
    if request.method == "DELETE":
        if not prompts.delete_prompt(prompt_id):
            return {"error": "Prompt not found"}, 404
        return {"deleted": prompt_id}
    if request.method == "GET":
        return {"prompts": prompts.list_prompts()}
    data = request.get_json()
    if not isinstance(data, dict):
        return {"error": "Expected a JSON object"}, 400
    text = data.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 100000:
        return {"error": "Prompt must contain between 1 and 100,000 characters"}, 400
    title = data.get("title", "")
    if not isinstance(title, str) or len(title) > 200:
        return {"error": "Prompt title must be a string of at most 200 characters"}, 400
    if request.method == "PUT":
        prompt = prompts.update_prompt(prompt_id, text, title.strip())
        if prompt is None:
            return {"error": "Prompt not found"}, 404
        return {"prompt": prompt}
    return {"prompt": prompts.add_prompt(text, title.strip())}, 201


@bp.route("/api/settings")
def api_settings_get():
    """Get all Fernando settings."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.settings import get_all, get_provider_settings
    return json.dumps({**get_all(), **get_provider_settings()}), 200, {"Content-Type": "application/json"}


@bp.route('/api/context')
def api_context():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    from src.services import context_templates
    try:
        return context_templates.get_config()
    except (ValueError, OSError) as error:
        return {'error': str(error)}, 400


@bp.route('/api/chats/<session_id>/context')
def api_chat_context(session_id):
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    from src.services import context_templates
    session = acp_manager.get_session(session_id)
    if not session:
        return {'error': 'Chat not found'}, 404
    result = context_templates.summary(session.context_snapshot)
    result.update(acp_manager.mcp_state(session_id))
    return result


@bp.route("/api/settings", methods=["POST"])
def api_settings_set():
    """Update a Fernando setting."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.settings import set as set_setting
    data = request.get_json(force=True)
    key = data.get("key")
    value = data.get("value")
    if not key:
        return json.dumps({"error": "Missing key"}), 400, {"Content-Type": "application/json"}
    from agent_backends import PROVIDERS, enabled, read_settings
    provider_settings = read_settings()
    if key == 'default_backend':
        return {'error': 'Select default accounts for ACP chats, Subagents and Jobs in Settings > Providers'}, 400
    if key.startswith('providers_'):
        backend = next((name for name, item in PROVIDERS.items() if item['setting'] == key), None)
        if backend is None or type(value) is not bool:
            return {'error': 'Invalid provider setting'}, 400
        if value is False:
            from src.services.provider_profiles import get as get_account, PURPOSES
            if any(get_account(purpose=purpose)['backend'] == backend for purpose in PURPOSES):
                return {'error': 'Select default accounts on another runtime before disabling this runtime'}, 400
    if key == 'provider_installations':
        return {'error': 'Manage executable paths with scripts/configure-providers.py'}, 400
    if key == 'file_browser_view' and value not in ('list', 'tile'):
        return {'error': 'File browser view must be list or tile'}, 400
    if key == 'file_browser_hidden' and not isinstance(value, bool):
        return {'error': 'Hidden files setting must be a boolean'}, 400
    if key == 'health_defender_enabled' and not isinstance(value, bool):
        return {'error': 'Defender integration setting must be a boolean'}, 400
    if key == 'auto_archive_sleeping_chats' and type(value) is not bool:
        return {'error': 'Automatic chat archival setting must be a boolean'}, 400
    if key.startswith('cleanup_'):
        from src.services.disk_cleanup import COMMANDS
        if key not in COMMANDS or type(value) is not bool:
            return {'error': 'Invalid disk cleanup setting'}, 400
    if key.startswith('health_defender_target_'):
        from src.services.defender import valid_target
        if not valid_target(key.removeprefix('health_defender_target_'), value):
            return {'error': 'Invalid Defender target'}, 400
    set_setting(key, value)
    return json.dumps({"ok": True}), 200, {"Content-Type": "application/json"}


@bp.route("/api/mcp/call", methods=["POST"])
def api_mcp_call():
    """Execute a tool call on an MCP server."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.mcp_client import call_tool
    data = request.get_json(force=True)
    server = data.get("server")
    tool = data.get("tool")
    arguments = data.get("arguments", {})
    if not server or not tool:
        return json.dumps({"error": "Missing server or tool"}), 400, {"Content-Type": "application/json"}
    session_id = data.get('session_id')
    if session_id and not acp_manager.get_session(session_id):
        return {'error': 'Unknown chat'}, 404
    try:
        result = call_tool(server, tool, arguments, session_id=session_id)
    except (RuntimeError, OSError) as error:
        return {'content': [{'type': 'text', 'text': str(error)}], 'isError': True}, 502
    return json.dumps(result), 200, {"Content-Type": "application/json"}


@bp.route('/api/desktop/status')
def api_desktop_status():
    from src.services import desktop_update
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    return desktop_update.status(include_log=request.args.get('logs') != '0'), 200, {'Cache-Control': 'no-store'}


@bp.route('/api/desktop/update', methods=['POST'])
def api_desktop_update():
    from src.services import desktop_update
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    try:
        return desktop_update.launch(), 202
    except ValueError as error:
        return {'error': str(error)}, 409
    except OSError as error:
        return {'error': str(error)}, 503


@bp.route("/kasm/", defaults={"path": ""})
@bp.route("/kasm/<path:path>")
def kasm_proxy(path):
    # Auth: API key in URL (initial load) OR kasm_auth cookie (sub-resources)
    api_key_valid = _check_api_key()
    cookie_valid = False
    if not api_key_valid:
        cookie = request.cookies.get("kasm_auth")
        if cookie:
            try:
                with open("/tmp/fernando-api-key") as f:
                    cookie_valid = cookie == f.read().strip()
            except Exception:
                pass
    if not api_key_valid and not cookie_valid:
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    with open("/tmp/fernando-api-key") as stream:
        authenticated_key = stream.read().strip()
    from src.services import desktop_update
    desktop_status = desktop_update.status()
    if not desktop_status['ready']:
        if path:
            return {'error': desktop_status['message']}, 503, {'Retry-After': '3'}
        return render_template('desktop_waiting.html', api_key=authenticated_key, desktop_status=desktop_status), 200, {'Cache-Control': 'no-store'}
    if not docker_service.is_kasm_running():
        return "Kasm desktop is not running. Use the restart button in the sidebar.", 503

    # Read VNC password
    try:
        with open("/tmp/fernando-vnc-password", "r") as f:
            vnc_password = f.read().strip()
    except:
        return "VNC password not found", 500

    try:
        url = f"https://localhost:6901/{path}"
        headers = {
            k: v
            for k, v in request.headers
            if k.lower() not in ["host", "connection", "upgrade"]
        }

        resp = requests.request(
            method=request.method,
            url=url,
            headers=headers,
            data=request.get_data(),
            cookies=request.cookies,
            allow_redirects=False,
            stream=False,
            timeout=5,
            verify=False,
            auth=("kasm_user", vnc_password),
        )

        excluded_headers = [
            "content-encoding",
            "content-length",
            "transfer-encoding",
            "connection",
        ]
        response_headers = [
            (k, v) for k, v in resp.headers.items() if k.lower() not in excluded_headers
        ]

        content = resp.content
        content_type = resp.headers.get("content-type", "")

        # Rewrite paths in HTML/JS/CSS
        if (
            "text/html" in content_type
            or "javascript" in content_type
            or "text/css" in content_type
        ):
            content = content.decode("utf-8", errors="ignore")
            # Fix absolute paths to go through /kasm/ proxy
            content = content.replace('="/', '="/kasm/')
            content = content.replace("='/", "='/kasm/")
            content = content.replace("url(/", "url(/kasm/")
            # Inject WebSocket interceptor and focus notification
            if "text/html" in content_type:
                # CSS overrides: link to external stylesheet
                style = '<link rel="stylesheet" href="/static/css/kasm-overrides.css">'
                inject = (
                    f'<script>'
                    f'(function(){{'
                    f'const ak="api_key="+encodeURIComponent({htmlsafe_json_dumps(authenticated_key)});'
                    f'const _WS=window.WebSocket;'
                    f'window.WebSocket=function(u,p){{if(typeof u==="string"&&u.includes("websockify")){{u=u.replace("/kasm/websockify","/websockify");u+=(u.includes("?")?"&":"?")+ak}}return p!==undefined?new _WS(u,p):new _WS(u)}};'
                    f'window.WebSocket.prototype=_WS.prototype;'
                    f'window.WebSocket.CONNECTING=_WS.CONNECTING;'
                    f'window.WebSocket.OPEN=_WS.OPEN;'
                    f'window.WebSocket.CLOSING=_WS.CLOSING;'
                    f'window.WebSocket.CLOSED=_WS.CLOSED;'
                    f'}})()'
                    f'</script>'
                    '<script src="/static/js/pane-bridge.js" data-activate-on="pointerdown" data-activate-capture="true"></script>'
                )
                content = content.replace('<head>', '<head>' + style + inject, 1)
            content = content.encode("utf-8")

        response = Response(content, resp.status_code, response_headers)
        # Set auth cookie on first authenticated request (API key in URL)
        if api_key_valid and request.args.get("api_key"):
            response.set_cookie("kasm_auth", authenticated_key, httponly=True, samesite="Strict", path="/kasm/")
        return response
    except Exception as e:
        return f"Kasm desktop error: {str(e)}", 503


@bp.route("/notes/<notebook>/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
@bp.route("/notes/<notebook>/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
def notes_proxy(notebook, path):
    # Auth: API key in URL (initial load) OR notes_auth cookie (sub-resources)
    api_key_valid = _check_api_key()
    cookie_valid = False
    if not api_key_valid:
        cookie = request.cookies.get("notes_auth")
        if cookie:
            try:
                with open("/tmp/fernando-api-key") as f:
                    cookie_valid = cookie == f.read().strip()
            except Exception:
                pass
    if not api_key_valid and not cookie_valid:
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}

    # Validate notebook name and get port
    import re as _re
    if not _re.match(r'^[a-z0-9][a-z0-9_-]{0,62}$', notebook):
        return json.dumps({"error": "Invalid notebook name"}), 400, {"Content-Type": "application/json"}

    from src.services.notebooks import get_notebook_port
    port = get_notebook_port(notebook)
    if not port:
        return json.dumps({"error": f"Notebook '{notebook}' is not running"}), 503, {"Content-Type": "application/json"}

    base_href = f"/notes/{notebook}/"

    try:
        url = f"http://localhost:{port}/{path}"
        if request.query_string:
            qs = request.query_string.decode("utf-8")
            # Strip api_key from forwarded query string
            import re
            qs = re.sub(r'(^|&)api_key=[^&]*', '', qs).lstrip('&')
            if qs:
                url += f"?{qs}"

        headers = {
            k: v for k, v in request.headers
            if k.lower() not in ["host", "connection", "upgrade"]
        }

        resp = requests.request(
            method=request.method,
            url=url,
            headers=headers,
            data=request.get_data(),
            cookies=request.cookies,
            allow_redirects=False,
            stream=False,
            timeout=10,
        )

        excluded_headers = ["content-encoding", "content-length", "transfer-encoding", "connection"]
        response_headers = [
            (k, v) for k, v in resp.headers.items() if k.lower() not in excluded_headers
        ]

        content = resp.content
        content_type = resp.headers.get("content-type", "")

        # SilverBullet uses <base href="/"> for relative paths — rewrite to /notes/
        # Also disable service worker registration (fails behind reverse proxy, not needed)
        if "text/html" in content_type:
            content = content.decode("utf-8", errors="ignore")
            content = content.replace('<base href="/"', f'<base href="{base_href}"', 1)
            sw_kill = "<script>Object.defineProperty(navigator,'serviceWorker',{get:()=>({register:()=>Promise.resolve(),ready:Promise.resolve(),addEventListener:()=>{},removeEventListener:()=>{},controller:null})});</script>"
            # iOS PWA iframes: IndexedDB is completely unavailable.
            # iOS PWA iframes: Safari blocks IndexedDB in iframes. Use fake-indexeddb,
            # a pure JS in-memory implementation of the full IndexedDB API.
            # Only installs if native IndexedDB doesn't work. Data persists to
            # localStorage via fake-idb-persist.js so it survives iframe reloads.
            idb_fix = """<script src="/static/js/fake-idb-bundle.js"></script>
<script>
window.alert=function(){var a=[].slice.call(arguments);console.log('[SB alert]',a.join(' '))};
(function(){
  var works=false;
  try{var t=indexedDB.open('__test');if(t&&typeof t.addEventListener==='function')works=true;try{indexedDB.deleteDatabase('__test')}catch(e){}}catch(e){}
  if(works)return;
  var f=window.__fakeIDB;if(!f)return;
  window.indexedDB=f.fakeIndexedDB;
  window.IDBCursor=f.IDBCursor;window.IDBCursorWithValue=f.IDBCursorWithValue;
  window.IDBDatabase=f.IDBDatabase;window.IDBFactory=f.IDBFactory;
  window.IDBIndex=f.IDBIndex;window.IDBKeyRange=f.IDBKeyRange;
  window.IDBObjectStore=f.IDBObjectStore;window.IDBOpenDBRequest=f.IDBOpenDBRequest;
  window.IDBRequest=f.IDBRequest;window.IDBTransaction=f.IDBTransaction;
  window.IDBVersionChangeEvent=f.IDBVersionChangeEvent;
  if(typeof globalThis!=='undefined'){globalThis.indexedDB=f.fakeIndexedDB;globalThis.IDBKeyRange=f.IDBKeyRange}
})();
</script>
<script src="/static/js/fake-idb-persist.js"></script>"""
            focus_script = '<script src="/static/js/pane-bridge.js" data-activate-on="click"></script>'
            # Clickable breadcrumbs for SilverBullet.
            #
            # SilverBullet's developers made the page path in the top bar an editable
            # CodeMirror text field. Not a link. Not a breadcrumb. A text editor. For a
            # file path. Their idea of navigation is: click the path, delete part of it,
            # type a new path, and press Enter. Like an animal.
            #
            # Hansel and Gretel dropped breadcrumbs to RETRACE THEIR STEPS, not to
            # rename the forest. Every file manager, every IDE, every browser, every OS
            # since the 1990s has understood that path segments are clickable navigation.
            # SilverBullet decided that was too intuitive and made them editable instead.
            #
            # Since we can't fix their judgment, we fix their UI: when the current page
            # is in a subdirectory, we hide their CodeMirror abomination entirely and
            # replace it with actual clickable HTML links. Clicking the last segment
            # (current page name) reveals the original editor for the rare case where
            # you actually want to type a path like a caveman.
            breadcrumb_script = """<script>
(function(){
  var nbName='""" + notebook + """';
  var lastPage='',bc=null;
  // Inject persistent CSS — SilverBullet wipes <style> tags from <head> on boot
  function ensureStyles(){
    if(document.getElementById('f-styles'))return;
    var s=document.createElement('style');s.id='f-styles';
    s.textContent='#sb-main .sb-panel{flex:1 1 50%!important;min-width:0!important}#sb-main #sb-editor{flex:1 1 50%!important;min-width:0!important}#sb-main .cm-editor .sb-header-inside{text-indent:0!important}.cm-editor .cm-content{font-size:14px!important}.sb-top{font-size:13px!important}.sb-top .sb-mini-editor .cm-content{font-size:13px!important}#f-bc{font-size:13px!important}#sb-root #sb-top .main .inner{max-width:100%}#sb-root #sb-main .cm-editor .cm-content{padding:20px 20px}@media (max-width:600px){#sb-root #sb-main .sb-panel{flex:0 0 100%!important;min-width:100%!important}#sb-root #sb-top .main .inner .wrapper{padding:0 10px}#sb-root #sb-main .cm-editor .cm-content{padding:10px 10px!important}}.panel[style="flex: 1 1 0%;"]{display:none}';
    document.head.appendChild(s);
  }
  function nav(path){
    if(window.client&&client.navigate){client.navigate({path:path+'.md'},false,false)}
  }
  function update(){
    ensureStyles();
    var el=document.querySelector('#sb-top .sb-mini-editor');
    if(!el)return;
    if(document.querySelector('.sb-modal-box[open]')){if(bc)bc.style.display='none';el.style.display='';return}
    var val=(el.querySelector('.cm-line')||{}).textContent||'';
    if(!val||val===lastPage)return;
    lastPage=val;
    window.FernandoPane.navigate({name:nbName,path:val});
    var parts=val.split('/');
    if(!bc){bc=document.createElement('div');bc.id='f-bc';
      bc.style.cssText='display:none;align-items:center;gap:0;height:100%;padding:0 4px;font:14px/1 ui-sans-serif,system-ui,sans-serif';
      el.parentNode.insertBefore(bc,el)}
    if(parts.length<=1){el.style.display='none';bc.style.display='flex';bc.innerHTML='';
      if(val==='index'){var lbl=document.createElement('span');lbl.textContent=nbName;lbl.style.cssText='color:#d4d4d4';bc.appendChild(lbl)}
      else{var home=document.createElement('a');home.textContent=nbName;home.href='#';home.style.cssText='color:#5a9fd4;text-decoration:none;cursor:pointer';home.onclick=function(e){e.preventDefault();nav('index')};bc.appendChild(home);var sep=document.createElement('span');sep.textContent=' / ';sep.style.cssText='color:#6a7a8a;margin:0 2px';bc.appendChild(sep);var lbl=document.createElement('span');lbl.textContent=val;lbl.style.cssText='color:#d4d4d4';bc.appendChild(lbl)}
      return}
    el.style.display='none';bc.style.display='flex';bc.innerHTML='';
    var home=document.createElement('a');home.textContent=nbName;home.href='#';
    home.style.cssText='color:#5a9fd4;text-decoration:none;cursor:pointer';
    home.onclick=function(e){e.preventDefault();nav('index')};
    bc.appendChild(home);
    var hsep=document.createElement('span');hsep.textContent=' / ';hsep.style.cssText='color:#6a7a8a;margin:0 2px';bc.appendChild(hsep);
    for(var i=0;i<parts.length;i++){
      if(i>0){var sep=document.createElement('span');sep.textContent=' / ';sep.style.cssText='color:#6a7a8a;margin:0 2px';bc.appendChild(sep)}
      var a=document.createElement('a');a.textContent=parts[i];a.href='#';
      if(i<parts.length-1){a.style.cssText='color:#5a9fd4;text-decoration:none;cursor:pointer';
        (function(p){a.onclick=function(e){e.preventDefault();nav(p)}})(parts.slice(0,i+1).join('/'));
      } else {a.style.cssText='color:#d4d4d4;text-decoration:none;cursor:default';
        a.onclick=function(e){e.preventDefault()};
      }
      bc.appendChild(a);
    }
  }
  setInterval(update,300);
})();
</script>"""
            # Force TOC/widget refresh when page content changes externally.
            # SilverBullet's TOC widget only updates when you type in the editor.
            # External writes via the /.fs/ API change the content but don't trigger
            # a widget refresh, leaving the TOC stale. We watch the editor content
            # and call index.refreshWidgets when it changes.
            toc_refresh_script = """<script>
(function(){
  var lastContent='',timer=null;
  function check(){
    if(!window.client)return;
    var ed=client.editorView;
    if(!ed)return;
    var c=ed.state.sliceDoc(0,2000);
    if(lastContent&&c!==lastContent){
      clearTimeout(timer);
      timer=setTimeout(function(){
        client.clientSystem.localSyscall('system.invokeFunction',['index.refreshWidgets']).catch(function(){});
      },500);
    }
    lastContent=c;
  }
  setInterval(check,1000);
})();
</script>"""
            # Graph view toggle button — adds a clickable button to the SB top bar
            graph_btn_script = """<script>
(function(){
  function isPanelOpen(){
    var panel=document.querySelector('.sb-panel');
    if(!panel)return false;
    return panel.offsetWidth>10;
  }
  function updateIndicator(){
    var btn=document.getElementById('f-graph-btn');
    if(!btn)return;
    if(isPanelOpen()){btn.classList.add('f-active')}else{btn.classList.remove('f-active')}
  }
  function addBtn(){
    var actions=document.querySelector('.sb-actions');
    if(!actions||document.getElementById('f-graph-btn'))return;
    var btn=document.createElement('button');btn.id='f-graph-btn';btn.type='button';
    btn.innerHTML='<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="5" cy="6" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="12" cy="18" r="2"/><circle cx="19" cy="18" r="2"/><line x1="6.7" y1="7.5" x2="10.5" y2="16.5"/><line x1="17.3" y1="7.5" x2="13.5" y2="16.5"/><line x1="14" y1="18" x2="17" y2="18"/><line x1="19" y1="8" x2="19" y2="16"/></svg>';
    btn.title='Toggle Graph View';
    btn.onclick=function(e){e.preventDefault();e.stopPropagation();
      if(window.client){client.runCommandByName('Atlas: Toggle Graph View').catch(function(err){console.error('Atlas toggle failed',err)})}
      setTimeout(updateIndicator,300);setTimeout(updateIndicator,600)};
    actions.prepend(btn);
    updateIndicator();
  }
  setInterval(addBtn,1000);
  setInterval(updateIndicator,1000);
  var sbMain=document.getElementById('sb-main');
  if(sbMain){new MutationObserver(updateIndicator).observe(sbMain,{childList:true,attributes:true,subtree:true})}
  else{var mo=new MutationObserver(function(){
    var el=document.getElementById('sb-main');
    if(el){mo.disconnect();new MutationObserver(updateIndicator).observe(el,{childList:true,attributes:true,subtree:true})}
  });mo.observe(document.body,{childList:true,subtree:true})}
})();
</script>
<script>
(function(){
  var modalEl=null;
  function getModal(){
    if(modalEl)return modalEl;
    modalEl=document.createElement('div');
    modalEl.id='f-new-page-modal';
    modalEl.innerHTML='<div class="f-np-backdrop"></div><div class="f-np-card"><div class="f-np-title">New Page</div><input class="f-np-input" type="text" placeholder="Page name" autocomplete="off"><div class="f-np-buttons"><button class="f-np-btn f-np-cancel">Cancel</button><button class="f-np-btn f-np-create">Create</button></div></div>';
    var style=document.createElement('style');
    style.textContent='.f-np-backdrop{position:fixed;inset:0;background:rgba(0,0,0,0.7);z-index:9998}'
      +'.f-np-card{position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);z-index:9999;background:#0d2848;border:1px solid #143151;border-radius:8px;max-width:400px;width:90%;padding:20px;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}'
      +'.f-np-title{color:#d4d4d4;font-size:16px;font-weight:600;margin-bottom:16px}'
      +'.f-np-input{width:100%;padding:8px;background:#0a1d35;color:#d4d4d4;border:1px solid #143151;border-radius:4px;font-size:14px;margin-bottom:16px;box-sizing:border-box;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}'
      +'.f-np-input:focus{outline:none;border-color:#3465a3}'
      +'.f-np-buttons{display:flex;gap:10px}'
      +'.f-np-btn{flex:1;padding:10px;border:1px solid #143151;border-radius:6px;cursor:pointer;font-family:"SF Mono",Menlo,Consolas,"DejaVu Sans Mono",monospace;color:#fff;font-size:13px}'
      +'.f-np-create{background:#3465a3}.f-np-create:hover{background:#143151}'
      +'.f-np-cancel{background:#143151}.f-np-cancel:hover{background:#3465a3}';
    modalEl.appendChild(style);
    document.body.appendChild(modalEl);
    return modalEl;
  }
  function showNewPageModal(){
    var m=getModal();
    m.style.display='block';
    var input=m.querySelector('.f-np-input');
    input.value='';
    setTimeout(function(){input.focus()},50);
    function close(){m.style.display='none';cleanup()}
    function submit(){
      var name=input.value.trim();
      if(name&&window.client){client.navigate({path:name+'.md'},false,false)}
      close();
    }
    function onKey(e){if(e.key==='Enter')submit();if(e.key==='Escape')close()}
    function onBackdrop(e){if(e.target.classList.contains('f-np-backdrop'))close()}
    function cleanup(){
      input.removeEventListener('keydown',onKey);
      m.querySelector('.f-np-cancel').removeEventListener('click',close);
      m.querySelector('.f-np-create').removeEventListener('click',submit);
      m.removeEventListener('click',onBackdrop);
    }
    input.addEventListener('keydown',onKey);
    m.querySelector('.f-np-cancel').addEventListener('click',close);
    m.querySelector('.f-np-create').addEventListener('click',submit);
    m.addEventListener('click',onBackdrop);
  }
  function addNewBtn(){
    var actions=document.querySelector('.sb-actions');
    if(!actions||document.getElementById('f-new-btn'))return;
    var btn=document.createElement('button');btn.id='f-new-btn';btn.type='button';
    btn.innerHTML='<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/></svg>';
    btn.title='New Page';
    btn.onclick=function(e){e.preventDefault();e.stopPropagation();showNewPageModal()};
    actions.prepend(btn);
  }
  setInterval(addNewBtn,1000);
})();
</script>
<style>
/* Custom scrollbar — matches Fernando scroll-pill visuals */
* { scrollbar-color: rgba(255,255,255,0.3) transparent !important; }
*::-webkit-scrollbar { width: 6px !important; height: 6px !important; background: transparent !important; }
*::-webkit-scrollbar-track { background: transparent !important; }
*::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.3) !important; border-radius: 3px !important; }
*::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.5) !important; }
/* Graph toggle active state */
#f-graph-btn.f-active { background: #3465a3; border-radius: 4px; }
/* Force RHS panel to 50% width and prevent overflow */
#sb-main { overflow: hidden !important; }
#sb-main .sb-panel { flex: 1 1 50% !important; min-width: 0 !important; }
#sb-main #sb-editor { flex: 1 1 50% !important; min-width: 0 !important; overflow: hidden !important; --editor-width: 100% !important; }
#sb-main #sb-editor .cm-editor { position: relative !important; }
#sb-main #sb-editor .cm-scroller { overflow-x: hidden !important; }
#sb-main #sb-editor .cm-content { overflow-wrap: break-word !important; word-break: break-word !important; }
#sb-main #sb-editor .cm-line { overflow-wrap: break-word !important; word-break: break-word !important; }
/* Mobile: graph panel goes full-width */
@media (max-width: 600px) {
  #sb-root #sb-main .sb-panel { flex: 0 0 100% !important; min-width: 100% !important; }
  #sb-root #sb-top .main .inner .wrapper { padding: 0 10px; }
  #sb-root #sb-top .main .inner { max-width: 100%; }
  #sb-root #sb-main .cm-editor .cm-content { padding: 5px 10px; }
}
.panel[style="flex: 1 1 0%;"] { display: none; }
</style>"""
            content = content.replace('<html ', '<html data-theme="dark" style="background:#0d2848" ', 1)
            content = content.replace("<head>", "<head><style>html,body{background:#0d2848!important}</style>" + idb_fix + sw_kill + focus_script + breadcrumb_script + toc_refresh_script + graph_btn_script, 1)
            content = content.encode("utf-8")

        response = Response(content, resp.status_code, response_headers)
        if api_key_valid and request.args.get("api_key"):
            response.set_cookie("notes_auth", request.args["api_key"], httponly=True, samesite="Strict", path=f"/notes/{notebook}/")
        return response
    except Exception as e:
        return f"Notes error: {str(e)}", 503


# --- Jupyter Notebook Proxy ---
@bp.route("/jupyter/", defaults={"path": ""}, methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
@bp.route("/jupyter/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
def jupyter_proxy(path):
    # Auth: API key in URL (initial load) OR jupyter_auth cookie (sub-resources)
    api_key_valid = _check_api_key()
    cookie_valid = False
    if not api_key_valid:
        cookie = request.cookies.get("jupyter_auth")
        if cookie:
            try:
                with open("/tmp/fernando-api-key") as f:
                    cookie_valid = cookie == f.read().strip()
            except Exception:
                pass
    if not api_key_valid and not cookie_valid:
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}

    from src.services.jupyter import is_running, get_port, start
    with open("/tmp/fernando-api-key") as stream:
        authenticated_key = stream.read().strip()
    if not is_running():
        ok, err = start()
        if not ok:
            return json.dumps({"error": f"Jupyter not available: {err}"}), 503, {"Content-Type": "application/json"}

    port = get_port()

    # Map /jupyter/X to Jupyter's /nbclassic/X for tree/notebook views,
    # but pass /api/, /static/, /custom/, /nbextensions/, /kernelspecs/, /files/ paths through directly
    if path.startswith(("api/", "static/", "nbextensions/", "custom/", "custom-preload", "kernelspecs/", "files/")):
        upstream_path = path
    elif path == "" or path.startswith("tree") or path.startswith("notebooks/"):
        upstream_path = f"nbclassic/{path}" if path else "nbclassic/tree/"
    else:
        upstream_path = f"nbclassic/{path}"

    try:
        url = f"http://127.0.0.1:{port}/{upstream_path}"
        if request.query_string:
            qs = request.query_string.decode("utf-8")
            import re
            qs = re.sub(r'(^|&)api_key=[^&]*', '', qs).lstrip('&')
            if qs:
                url += f"?{qs}"

        headers = {
            k: v for k, v in request.headers
            if k.lower() not in ["host", "connection", "upgrade"]
        }

        resp = requests.request(
            method=request.method,
            url=url,
            headers=headers,
            data=request.get_data(),
            cookies=request.cookies,
            allow_redirects=False,
            stream=False,
            timeout=30,
        )

        # Handle redirects — rewrite Location header
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location", "")
            if location.startswith("/nbclassic/"):
                location = location.replace("/nbclassic/", "/jupyter/", 1)
            elif location.startswith("/"):
                location = "/jupyter" + location
            flask_resp = make_response("", resp.status_code)
            flask_resp.headers["Location"] = location
            if api_key_valid:
                flask_resp.set_cookie("jupyter_auth", authenticated_key, httponly=True, samesite="Strict", path="/jupyter/")
            return flask_resp

        excluded_headers = ["content-encoding", "content-length", "transfer-encoding", "connection"]
        response_headers = [
            (k, v) for k, v in resp.headers.items() if k.lower() not in excluded_headers
        ]

        content = resp.content
        content_type = resp.headers.get("content-type", "")

        if "text/html" in content_type:
            content = content.decode("utf-8", errors="ignore")
            # Rewrite absolute paths to go through /jupyter/ proxy
            content = content.replace("'/nbclassic'", "'/jupyter'")
            content = content.replace('"/nbclassic/', '"/jupyter/')
            content = content.replace("'/nbclassic/", "'/jupyter/")
            content = content.replace('"/static/', '"/jupyter/static/')
            content = content.replace("'/static/", "'/jupyter/static/")
            content = content.replace('"/custom/', '"/jupyter/custom/')
            content = content.replace("'/custom/", "'/jupyter/custom/")
            # RequireJS paths use absolute paths without trailing slash
            content = content.replace("'/custom'", "'/jupyter/custom'")
            content = content.replace("'/custom-preload'", "'/jupyter/custom/custom-preload'")
            content = content.replace("'/nbextensions'", "'/jupyter/nbextensions'")
            content = content.replace("'/kernelspecs'", "'/jupyter/kernelspecs'")
            content = content.replace('"/files/', '"/jupyter/files/')
            content = content.replace("'/files/", "'/jupyter/files/")
            # Rewrite wsUrl to use the direct WS proxy path with api_key
            # Also intercept XHR/fetch to rewrite absolute /api/ paths to /jupyter/api/
            ak = str(htmlsafe_json_dumps(authenticated_key))
            intercept = (
                "<script>"
                # Store api_key in sessionStorage on initial load, read it back on subsequent pages
                "sessionStorage.setItem('_jAk'," + ak + ");"
                "var _ak=sessionStorage.getItem('_jAk')||'';"
                # Rewrite function for URLs
                "function _jRw(u){"
                "if(typeof u!=='string')return u;"
                "if(u.startsWith('/api/'))return '/jupyter'+u;"
                "if(u.startsWith('/nbclassic/'))return '/jupyter/'+u.slice(11);"
                "if(u.startsWith('/nbextensions/'))return '/jupyter'+u;"
                "if(u.startsWith('/kernelspecs/'))return '/jupyter'+u;"
                "if(u.startsWith('/custom/'))return '/jupyter'+u;"
                "if(u.startsWith('/files/'))return '/jupyter'+u;"
                "return u;}"
                # Patch XMLHttpRequest.open
                "var _xo=XMLHttpRequest.prototype.open;"
                "XMLHttpRequest.prototype.open=function(m,u){arguments[1]=_jRw(u);return _xo.apply(this,arguments)};"
                # Patch fetch
                "var _ft=window.fetch;"
                "window.fetch=function(u,o){if(typeof u==='string')u=_jRw(u);return _ft.call(this,u,o)};"
                # Patch WebSocket for kernel connections
                "var _WS=window.WebSocket;"
                "window.WebSocket=function(u,p){"
                "if(typeof u==='string'){"
                "u=u.replace('/nbclassic/','/jupyter-ws/nbclassic/');"
                "if(u.includes('/api/'))u=u.replace('/api/','/jupyter-ws/api/');"
                "u+=(u.includes('?')?'&':'?')+'api_key='+_ak;"
                "}"
                "return p!==undefined?new _WS(u,p):new _WS(u)};"
                "window.WebSocket.prototype=_WS.prototype;"
                "window.WebSocket.CONNECTING=_WS.CONNECTING;"
                "window.WebSocket.OPEN=_WS.OPEN;"
                "window.WebSocket.CLOSING=_WS.CLOSING;"
                "window.WebSocket.CLOSED=_WS.CLOSED;"
                # Prevent links from opening in new tabs — stay in iframe
                "var _wo=window.open;"
                "window.open=function(u,t,f){"
                "var _p={closed:false,close:function(){}};"
                "Object.defineProperty(_p,'location',{set:function(v){v=_jRw(v);window.location.href=v;},get:function(){return window.location;}});"
                "if(u&&typeof u==='string'&&u!=='#'&&u!=='about:blank'){_jRw(u);window.location.href=_jRw(u);}"
                "return _p;};"
                "document.addEventListener('click',function(e){"
                "var a=e.target.closest('a');"
                "if(a&&a.target==='_blank')a.target='_self';"
                "},true);"
                # Autosave every 10s, suppress "Notebook saved" toast, kill beforeunload dialog
                "(function(){var nb=window.Jupyter&&Jupyter.notebook;"
                "if(nb&&nb._fully_loaded){"
                "nb._update_autosave_interval=function(){};"
                "nb.events.off('notebook_saved.Notebook');"
                "nb.set_autosave_interval(10000);"
                "window.onbeforeunload=null;}"
                "else{setTimeout(arguments.callee,1000);}})();"
                # Listen for cell commands from parent Fernando window via postMessage
                "window.addEventListener('message',function(e){"
                "if(!e.source||e.source!==window.parent)return;"
                "var d=e.data;if(!d||d.type!=='jupyter-cmd')return;"
                "function run(){"
                "var nb=window.Jupyter&&Jupyter.notebook;"
                "if(!nb){setTimeout(function(){run()},500);return;}"
                "if(d.action==='insert_and_run'){"
                "if(d.position==='top'){nb.select(0);var cell=nb.insert_cell_above('code');}"
                "else if(d.position!==undefined&&d.position!=='bottom'&&!isNaN(Number(d.position))){nb.select(Number(d.position));var cell=nb.insert_cell_below('code');}"
                "else{nb.select(nb.ncells()-1);var cell=nb.insert_cell_below('code');}"
                "cell.set_text(d.source);"
                "nb.select(nb.find_cell_index(cell));"
                "var h=function(_,data){if(data.cell===cell){"
                "nb.events.off('finished_execute.CodeCell',h);"
                "nb.save_notebook();}};"
                "nb.events.on('finished_execute.CodeCell',h);"
                "nb.execute_cell();"
                "}"
                "if(d.action==='insert'){"
                "var cell=nb.insert_cell_below(d.cell_type||'code');"
                "cell.set_text(d.source);"
                "nb.select(nb.find_cell_index(cell));"
                "}"
                "if(d.action==='edit_cell'){"
                "nb.select(d.index||0);"
                "var cell=nb.get_selected_cell();"
                "if(cell)cell.set_text(d.source);"
                "}"
                "if(d.action==='run_selected'){"
                "var sc=nb.get_selected_cell();"
                "var h2=function(_,data){if(data.cell===sc){"
                "nb.events.off('finished_execute.CodeCell',h2);"
                "nb.save_notebook();}};"
                "nb.events.on('finished_execute.CodeCell',h2);"
                "nb.execute_cell();"
                "}"
                "if(d.action==='run_cell'){"
                "nb.select(d.index||0);"
                "var sc2=nb.get_selected_cell();"
                "var h3=function(_,data){if(data.cell===sc2){"
                "nb.events.off('finished_execute.CodeCell',h3);"
                "nb.save_notebook();}};"
                "nb.events.on('finished_execute.CodeCell',h3);"
                "nb.execute_cell();"
                "}"
                "if(d.action==='run_all'){"
                "nb.execute_all_cells();"
                "nb.events.one('notebook_save_success.Notebook',function(){});"
                "var pending=nb.get_cells().filter(function(c){return c.cell_type==='code';}).length;"
                "var h4=function(){pending--;if(pending<=0){"
                "nb.events.off('finished_execute.CodeCell',h4);"
                "nb.save_notebook();}};"
                "nb.events.on('finished_execute.CodeCell',h4);"
                "}"
                "if(d.action==='get_cells'){"
                "var cells=nb.get_cells().map(function(c,i){"
                "return{index:i,type:c.cell_type,source:c.get_text(),outputs:c.output_area?c.output_area.outputs:[]};"
                "});"
                "window.parent.postMessage({type:'jupyter-resp',id:d.id,cells:cells},'*');"
                "}"
                "}"
                "run();"
                "});"
                # Focus messaging — tell parent Fernando when this pane is clicked
                # Report current notebook name to parent for sidebar label
                "setInterval(function(){"
                "var name='Jupyter';"
                "var jpath=decodeURIComponent(window.location.pathname);"
                "var nb=window.Jupyter&&Jupyter.notebook;"
                "if(nb&&nb.notebook_name)name=nb.notebook_name.replace('.ipynb','');"
                "else if(jpath.indexOf('/tree/')!==-1){name=decodeURIComponent(jpath.split('/tree/')[1]||'').replace(/\\/+$/,'');if(!name)name='Jupyter';}"
                "else if(jpath.indexOf('/edit/')!==-1){name=decodeURIComponent(jpath.split('/edit/')[1]||'').replace(/\\/+$/,'');}"
                "else if(document.title&&document.title!=='Home'&&document.title!=='Jupyter Notebook')name=document.title;"
                "FernandoPane.navigate({name:name,path:jpath});"
                "},1000);"
                "</script>"
            )
            bridge = '<script src="/static/js/pane-bridge.js" data-activate-on="click"></script>'
            theme = '<script src="/static/js/jupyter-theme.js"></script>'
            content = content.replace("</head>", bridge + theme + intercept + "</head>", 1)
            content = content.encode("utf-8")

        flask_resp = make_response(content, resp.status_code)
        for k, v in response_headers:
            flask_resp.headers[k] = v
        if api_key_valid:
            flask_resp.set_cookie("jupyter_auth", authenticated_key, httponly=True, samesite="Strict", path="/jupyter/")
        return flask_resp

    except Exception as e:
        return f"Jupyter error: {str(e)}", 503


@bp.route("/chat/<session_id>")
def chat_page(session_id):
    if not _check_api_key():
        return "Unauthorized", 401
    try:
        with open("/tmp/fernando-api-key", "r") as f:
            api_key = f.read().strip()
    except:
        api_key = ""
    return render_template("chat.html", acp_session_id=session_id, api_key=api_key,
                           home_dir=os.path.expanduser("~"),
                           agent_cwd=os.path.expanduser("~/fernando"))


@bp.route("/api/files/<path:filepath>")
def serve_file(filepath):
    """Serve files, caching images per-session for persistence."""
    if not _check_api_key():
        return "Unauthorized", 401
    import hashlib
    import mimetypes
    import shutil
    from flask import request, send_file

    session_id = request.args.get("session")
    home = os.path.realpath(os.path.expanduser("~"))
    cache_dir = os.path.join(os.path.dirname(__file__), "..", "..", "data", "image_cache")

    # Resolve the requested path
    if filepath.startswith("tmp/"):
        full_path = os.path.realpath("/" + filepath)
    else:
        full_path = os.path.realpath(os.path.join(home, filepath))

    mime = mimetypes.guess_type(full_path)[0] or "application/octet-stream"
    is_image = mime.startswith("image/")

    # For images with a session, check cache first then copy on serve
    if is_image and session_id:
        ext = os.path.splitext(full_path)[1]
        file_hash = hashlib.sha256(full_path.encode()).hexdigest()[:16]
        session_cache = os.path.join(cache_dir, session_id)
        cached_path = os.path.join(session_cache, file_hash + ext)
        if os.path.isfile(cached_path):
            return send_file(cached_path, mimetype=mime)
        if os.path.isfile(full_path):
            os.makedirs(session_cache, exist_ok=True)
            shutil.copy2(full_path, cached_path)
            return send_file(cached_path, mimetype=mime)
        return "Not found", 404

    if not os.path.isfile(full_path):
        return "Not found", 404
    response = send_file(full_path, mimetype=mime)
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    disposition = "inline" if mime == "video/mp4" and request.args.get("inline") == "1" else "attachment"
    response.headers["Content-Disposition"] = f"{disposition}; filename=\"{os.path.basename(full_path)}\""
    return response


@bp.route("/api/upload", methods=["POST"])
def upload_file():
    """Handle file uploads from chat UI. Saves to ~/uploads/ and returns the path."""
    from flask import jsonify
    if not _check_api_key():
        return jsonify(error="Unauthorized"), 401
    import uuid
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="No file"), 400
    upload_dir = os.path.join(os.path.expanduser("~"), "uploads")
    os.makedirs(upload_dir, exist_ok=True)
    safe_name = f"{uuid.uuid4().hex[:8]}_{os.path.basename(f.filename)}"
    dest = os.path.join(upload_dir, safe_name)
    f.save(dest)
    return jsonify(path=dest, name=f.filename)


@bp.route("/auth/callback")
def auth_callback():
    code = request.args.get("code")
    if not code:
        return _auth_page("Missing authorization code", ""), 400

    try:
        with open(_ms_config_file) as f:
            config = json.load(f)
    except Exception:
        return "Microsoft not configured", 500

    msal_app = msal.ConfidentialClientApplication(
        config["client_id"],
        authority=f"https://login.microsoftonline.com/{config['tenant_id']}",
        client_credential=config.get("client_secret"),
    )

    result = msal_app.acquire_token_by_authorization_code(
        code,
        scopes=SCOPES,
        redirect_uri=config.get("redirect_uri", REDIRECT_URI),
    )

    if "access_token" in result:
        tokens = {
            "access_token": result["access_token"],
            "refresh_token": result.get("refresh_token", ""),
        }
        save_tokens(tokens)
        return _auth_page("Authenticated successfully!", "You can close this tab.")
    else:
        error = result.get("error_description", result.get("error", "Unknown error"))
        return _auth_page("Authentication failed", error), 400


@bp.route("/api/stl-viewer")
def stl_viewer():
    """Serve the Three.js STL viewer page. Requires API key and a file path."""
    if not _check_api_key():
        return "Unauthorized", 401
    filepath = request.args.get("file", "")
    if not filepath:
        return "Missing 'file' parameter", 400
    full_path = os.path.realpath(filepath)
    allowed = ["/tmp"]
    home = os.path.realpath(os.path.expanduser("~"))
    allowed += [os.path.join(home, d) for d in ("Documents", "Downloads", "Desktop", "uploads", "fernando/data/file_cache")]
    if not any(full_path.startswith(d + "/") or full_path == d for d in allowed):
        return "Forbidden", 403
    if not os.path.isfile(full_path):
        return "Not found", 404
    try:
        with open("/tmp/fernando-api-key") as f:
            api_key = f.read().strip()
    except:
        api_key = ""
    stl_url = f"/api/stl-file?file={full_path}&api_key={api_key}"
    return render_template("stl_viewer.html", stl_url=stl_url, filename=os.path.basename(full_path))


@bp.route("/api/stl-file")
def stl_file():
    """Serve raw STL file bytes. Requires API key."""
    from flask import send_file as _send_file
    if not _check_api_key():
        return "Unauthorized", 401
    filepath = request.args.get("file", "")
    if not filepath:
        return "Missing 'file' parameter", 400
    full_path = os.path.realpath(filepath)
    allowed = ["/tmp"]
    home = os.path.realpath(os.path.expanduser("~"))
    allowed += [os.path.join(home, d) for d in ("Documents", "Downloads", "Desktop", "uploads", "fernando/data/file_cache")]
    if not any(full_path.startswith(d + "/") or full_path == d for d in allowed):
        return "Forbidden", 403
    if not os.path.isfile(full_path):
        return "Not found", 404
    return _send_file(full_path, mimetype="application/octet-stream")


@bp.route("/api/step_progress", methods=["POST"])
def api_step_progress():
    """Receive step progress from MCP run_steps tool and broadcast to chat subscribers."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    from src.services.acp import acp_manager
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    if not session_id:
        return json.dumps({"error": "missing session_id"}), 400, {"Content-Type": "application/json"}
    # Persist and broadcast via the ACP event system.
    # Persist every progress event so on reload the latest state is always visible,
    # even if the pipeline hung mid-way (bounded: ~2 events per step).
    session = acp_manager.get_session(session_id)
    if session:
        data["running_started_at"] = time.time()
        for previous in reversed(session.history):
            if previous.get("type") != "step_progress":
                continue
            progress = previous.get("data") or {}
            if progress.get("pipeline_id") != data.get("pipeline_id"):
                continue
            if progress.get("running_index") == data.get("running_index"):
                data["running_started_at"] = progress.get("running_started_at", data["running_started_at"])
            break
        evt = {"type": "step_progress", "data": data}
        session.publish_update(evt)
    return json.dumps({"ok": True}), 200, {"Content-Type": "application/json"}


@bp.route("/api/cancel_pipeline", methods=["POST"])
def api_cancel_pipeline():
    """Send SIGTERM to the running process group of a pipeline step."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    pipeline_id = data.get("pipeline_id", "")
    from src.services.acp import acp_manager
    session = acp_manager.get_session(data.get('session_id'))
    if not session or not any(event.get('type') == 'step_progress' and (event.get('data') or {}).get('pipeline_id') == pipeline_id for event in session.history):
        return {'error': 'Pipeline not found in this chat'}, 404
    # Validate pipeline_id is a hex string to prevent path traversal
    if not pipeline_id or not all(c in "0123456789abcdef" for c in pipeline_id):
        return json.dumps({"error": "invalid pipeline_id"}), 400, {"Content-Type": "application/json"}
    pid_path = f"/tmp/fernando-pipeline-{pipeline_id}.pid"
    try:
        with open(pid_path) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return json.dumps({"error": "no active step or invalid PID file"}), 404, {"Content-Type": "application/json"}
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return {'error': 'Pipeline process has already exited'}, 409
    session.publish_update({'type': 'pipeline_cancelled', 'pipeline_id': pipeline_id})
    return json.dumps({"ok": True}), 200, {"Content-Type": "application/json"}


@bp.route("/api/cancel_commands", methods=["POST"])
def api_cancel_commands():
    """Kill any active run_command subprocesses via their PID files."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    import glob
    killed = 0
    session_id = (request.get_json() or {}).get('session_id')
    if not session_id or not acp_manager.get_session(session_id):
        return {'error': 'Unknown chat'}, 404
    for pid_path in glob.glob(f"/tmp/fernando-cmd-{session_id}-*.pid"):
        try:
            with open(pid_path) as f:
                pid = int(f.read().strip())
            os.killpg(pid, signal.SIGKILL)
            killed += 1
        except (OSError, ValueError):
            pass
    return json.dumps({"ok": True, "killed": killed}), 200, {"Content-Type": "application/json"}


@bp.route("/api/authorization/request", methods=["POST"])
def api_authorization_request():
    """MCP server calls this to emit an auth prompt to the chat UI."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    from src.services.acp import acp_manager
    session = acp_manager.get_session(session_id)
    if not session:
        return {"error": "Chat not found"}, 404
    try:
        session.authorization.request(data)
    except ValueError as error:
        return {"error": str(error)}, 400
    return json.dumps({"ok": True}), 200, {"Content-Type": "application/json"}


@bp.route("/api/authorization/grant", methods=["POST"])
def api_authorization_grant():
    """Chat UI calls this to approve an authorization."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    from src.services.acp import acp_manager
    session = acp_manager.get_session(session_id)
    if not session:
        return {"error": "Chat not found"}, 404
    try:
        return session.authorization.resolve(data)
    except ValueError as error:
        return {"error": str(error)}, 409


@bp.route("/api/authorization/state")
def api_authorization_state():
    """Get current authorization grant state for a session."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    session_id = request.args.get("session_id", "")
    if not session_id:
        return json.dumps({"error": "Missing session_id"}), 400, {"Content-Type": "application/json"}
    from src.services.acp import acp_manager
    session = acp_manager.get_session(session_id)
    if not session:
        return {"error": "Chat not found"}, 404
    state = session.authorization.state()
    return json.dumps({"session_id": session_id, "authorizations": state}), 200, {"Content-Type": "application/json"}


@bp.route("/api/authorization/config", methods=["GET", "POST"])
def api_authorization_config():
    """View or update the authorization configuration."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    auth_config_path = os.path.join(os.path.dirname(__file__), "..", "..", "data", "authorization.json")
    if request.method == "GET":
        try:
            with open(auth_config_path) as f:
                return f.read(), 200, {"Content-Type": "application/json"}
        except OSError:
            return json.dumps({"authorizations": {}}), 200, {"Content-Type": "application/json"}
    else:
        data = request.get_json(force=True)
        with open(auth_config_path, "w") as f:
            json.dump(data, f, indent=2)
        return json.dumps({"ok": True}), 200, {"Content-Type": "application/json"}


@bp.route("/api/authorization/revoke", methods=["POST"])
@bp.route("/api/authorization/consume", methods=["POST"])
def api_authorization_revoke():
    """Revoke an active authorization grant."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    data = request.get_json(force=True)
    session_id = data.get("session_id")
    action = data.get("action")
    if not session_id or not action:
        return json.dumps({"error": "Missing session_id or action"}), 400, {"Content-Type": "application/json"}
    from src.services.acp import acp_manager
    session = acp_manager.get_session(session_id)
    if not session:
        return {"error": "Chat not found"}, 404
    try:
        if request.path.endswith('/consume'):
            session.authorization.consume(action)
        else:
            session.authorization.revoke(action)
    except ValueError as error:
        return {"error": str(error)}, 400
    return json.dumps({"ok": True, "revoked": action}), 200, {"Content-Type": "application/json"}


_CF_CAPACITY_KEYS = (
    "kCFURLVolumeTotalCapacityKey",
    "kCFURLVolumeAvailableCapacityForImportantUsageKey",
)


def _macos_volume_capacity(path):
    """Read volume capacity from CoreFoundation, matching what macOS itself reports.

    Returns (total, available) in bytes.

    statvfs is not usable for this on APFS: it reports whole-container block counts,
    so `total - free` charges every volume in the container to the given mount point.
    Finder and System Settings use kCFURLVolumeAvailableCapacityForImportantUsageKey,
    so read that same key here.
    """
    import ctypes

    cf = ctypes.cdll.LoadLibrary(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )

    kCFStringEncodingUTF8 = 0x08000100
    kCFURLPOSIXPathStyle = 0
    kCFNumberSInt64Type = 4

    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32
    ]
    cf.CFURLCreateWithFileSystemPath.restype = ctypes.c_void_p
    cf.CFURLCreateWithFileSystemPath.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long, ctypes.c_bool
    ]
    cf.CFURLCopyResourcePropertyForKey.restype = ctypes.c_bool
    cf.CFURLCopyResourcePropertyForKey.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
    ]
    cf.CFNumberGetValue.restype = ctypes.c_bool
    cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]

    cfpath = cf.CFStringCreateWithCString(
        None, path.encode(), kCFStringEncodingUTF8
    )
    url = cf.CFURLCreateWithFileSystemPath(
        None, cfpath, kCFURLPOSIXPathStyle, True
    )
    try:
        values = []
        for key_name in _CF_CAPACITY_KEYS:
            out = ctypes.c_void_p()
            err = ctypes.c_void_p()
            ok = cf.CFURLCopyResourcePropertyForKey(
                url,
                ctypes.c_void_p.in_dll(cf, key_name),
                ctypes.byref(out),
                ctypes.byref(err),
            )
            if not ok or not out.value:
                raise OSError(f"CFURLCopyResourcePropertyForKey failed for {key_name}")
            number = ctypes.c_int64()
            got = cf.CFNumberGetValue(out, kCFNumberSInt64Type, ctypes.byref(number))
            cf.CFRelease(out)
            if not got:
                raise OSError(f"CFNumberGetValue failed for {key_name}")
            values.append(number.value)
        return tuple(values)
    finally:
        cf.CFRelease(url)
        cf.CFRelease(cfpath)


@bp.route('/api/health/logs')
def api_health_logs():
    if not _check_api_key():
        return {'error': 'Unauthorized'}, 401
    import subprocess
    from src.services.health_logs import read_logs, sources, redact_payload, flask_log_page
    source = request.args.get('source', 'flask')
    try:
        if request.args.get('list') == '1':
            result = {'sources': sources(source)}
        elif source == 'flask':
            result = flask_log_page(request.args.get('before'), request.args.get('after'))
        else:
            result = {'records': read_logs(source, request.args.get('target', ''))}
    except ValueError as error:
        return redact_payload({'error': str(error)}), 400, {'Cache-Control': 'no-store'}
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        return redact_payload({'error': str(error)}), 503, {'Cache-Control': 'no-store'}
    return redact_payload(result), 200, {'Cache-Control': 'no-store'}


@bp.route("/api/health")
def api_health():
    """Return system health metrics for the status indicator."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}
    import multiprocessing
    import subprocess
    health = {}
    from src.services.health_logs import error_index, FILES
    try:
        health['backend_errors'] = error_index.snapshot(FILES['flask'])
    except OSError:
        health['backend_errors'] = {'recent_count': None}

    # Load average + CPU count
    load1, load5, load15 = os.getloadavg()
    cpus = multiprocessing.cpu_count()
    health["load"] = {
        "1min": round(load1, 2),
        "5min": round(load5, 2),
        "15min": round(load15, 2),
        "cpu_count": cpus,
        "per_core_1min": round(load1 / cpus, 2) if cpus else 0,
    }

    # Memory - psutil is cross-platform; fall back to /proc/meminfo on Linux
    try:
        import psutil
        vm = psutil.virtual_memory()
        used = vm.total - vm.available
        health["memory"] = {
            "total_mb": round(vm.total / (1024**2)),
            "used_mb": round(used / (1024**2)),
            "available_mb": round(vm.available / (1024**2)),
            "percent": round(used / vm.total * 100, 1) if vm.total else 0,
        }
    except Exception:
        try:
            with open("/proc/meminfo") as f:
                meminfo = {}
                for line in f:
                    parts = line.split()
                    if len(parts) >= 2:
                        meminfo[parts[0].rstrip(":")] = int(parts[1])
            total = meminfo.get("MemTotal", 0)
            available = meminfo.get("MemAvailable", 0)
            used = total - available
            health["memory"] = {
                "total_mb": round(total / 1024),
                "used_mb": round(used / 1024),
                "available_mb": round(available / 1024),
                "percent": round(used / total * 100, 1) if total else 0,
            }
        except Exception as e:
            health["memory"] = {"error": str(e), "percent": 0}

    # Disk usage for root filesystem.
    # On macOS, statvfs reports APFS *container* blocks, which does not match what
    # the system reports as available (it excludes purgeable space). Finder and
    # System Settings read kCFURLVolumeAvailableCapacityForImportantUsageKey, so we
    # read the same CoreFoundation key to stay consistent with the OS.
    try:
        if sys.platform == "darwin":
            total, available = _macos_volume_capacity("/")
            used = total - available
            health["disk"] = {
                # macOS reports capacity in decimal GB, so match that here
                "total_gb": round(total / (1000**3), 1),
                "used_gb": round(used / (1000**3), 1),
                "free_gb": round(available / (1000**3), 1),
                "percent": round(used / total * 100, 1) if total else 0,
            }
        else:
            statvfs = os.statvfs("/")
            total = statvfs.f_blocks * statvfs.f_frsize
            free = statvfs.f_bfree * statvfs.f_frsize
            used = total - free
            health["disk"] = {
                "total_gb": round(total / (1024**3), 1),
                "used_gb": round(used / (1024**3), 1),
                "free_gb": round(free / (1024**3), 1),
                "percent": round(used / total * 100, 1) if total else 0,
            }
    except Exception as e:
        health["disk"] = {"error": str(e), "percent": 0}

    # CPU usage - psutil is cross-platform; fall back to /proc/stat on Linux
    try:
        import psutil
        health["cpu"] = {"percent": round(psutil.cpu_percent(interval=0.1), 1)}
    except Exception:
        try:
            def read_cpu():
                with open("/proc/stat") as f:
                    line = f.readline()
                parts = line.split()[1:]
                return [int(p) for p in parts]
            cpu1 = read_cpu()
            time.sleep(0.1)
            cpu2 = read_cpu()
            delta = [cpu2[i] - cpu1[i] for i in range(len(cpu1))]
            idle = delta[3] if len(delta) > 3 else 0
            total_delta = sum(delta)
            cpu_percent = round((1 - idle / total_delta) * 100, 1) if total_delta else 0
            health["cpu"] = {"percent": cpu_percent}
        except Exception as e:
            health["cpu"] = {"error": str(e), "percent": 0}

    # Process summary
    try:
        ps_out = subprocess.run(
            ["ps", "aux"], capture_output=True, text=True, timeout=5
        ).stdout
        kiro_chat = sum(1 for l in ps_out.splitlines() if "kiro-cli-chat" in l)
        kiro_cli = sum(1 for l in ps_out.splitlines() if "kiro-cli acp" in l and "kiro-cli-chat" not in l)
        mcp_servers = sum(1 for l in ps_out.splitlines() if "mcp_servers/" in l)
        python_total = sum(1 for l in ps_out.splitlines() if "python" in l.lower() and "grep" not in l)
        health["processes"] = {
            "kiro_cli_sessions": kiro_chat,
            "kiro_cli_wrappers": kiro_cli,
            "mcp_servers": mcp_servers,
            "python_total": python_total,
        }
    except Exception as e:
        health["processes"] = {"error": str(e)}

    # Determine overall health status using configurable thresholds
    from src.services.settings import get as get_setting
    mem_warning = get_setting("health_memory_warning")
    mem_critical = get_setting("health_memory_critical")
    disk_warning = get_setting("health_disk_warning")
    disk_critical = get_setting("health_disk_critical")
    cpu_warning = get_setting("health_cpu_warning")
    cpu_critical = get_setting("health_cpu_critical")
    load_warning = get_setting("health_load_warning")
    load_critical = get_setting("health_load_critical")

    unhealthy = False
    warning = False
    reasons = []
    mem_pct = health["memory"].get("percent", 0)
    if mem_pct >= mem_critical:
        unhealthy = True
        reasons.append(f"Memory {mem_pct}%")
    elif mem_pct >= mem_warning:
        warning = True
    disk_pct = health["disk"].get("percent", 0)
    if disk_pct >= disk_critical:
        unhealthy = True
        reasons.append(f"Disk {disk_pct}%")
    elif disk_pct >= disk_warning:
        warning = True
    cpu_pct = health["cpu"].get("percent", 0)
    if cpu_pct >= cpu_critical:
        unhealthy = True
        reasons.append(f"CPU {cpu_pct}%")
    elif cpu_pct >= cpu_warning:
        warning = True
    load_per_core = health["load"].get("per_core_1min", 0)
    if load_per_core > load_critical:
        unhealthy = True
        reasons.append(f"Load {health['load']['1min']} ({load_per_core}/core)")
    elif load_per_core > load_warning:
        warning = True

    if get_setting("health_defender_enabled") is True:
        from src.services.defender import TARGET_FIELDS, evaluate_targets, get_health as get_defender_health
        health["defender"] = dict(get_defender_health())
        if 'report' in health['defender']:
            targets = {field: get_setting('health_defender_target_' + field) for field in TARGET_FIELDS}
            health['defender']['mismatches'] = evaluate_targets(health['defender']['report'], targets)
            mismatched_fields = {item['field'] for item in health['defender']['mismatches']}
            health['defender']['matches'] = [field for field, target in targets.items()
                                           if target is not None and field not in mismatched_fields]
            if health['defender']['mismatches']:
                unhealthy = True
                reasons.extend('Microsoft Defender: ' + mismatch['label'] + ' differs from target'
                               for mismatch in health['defender']['mismatches'])
        if "error" in health["defender"]:
            warning = True
            reasons.append("Microsoft Defender health unavailable")
        elif health["defender"]["report"]["healthy"] is False:
            unhealthy = True
            reasons.append("Microsoft Defender reports unhealthy")

    health["status"] = "unhealthy" if unhealthy else ("warning" if warning else "healthy")
    health["reasons"] = reasons

    return json.dumps(health), 200, {"Content-Type": "application/json"}


_openai_quota_cache = {}


@bp.route("/api/openai_quota")
def api_openai_quota():
    """Fetch OpenAI usage quota from OpenCode's auth.json using the ChatGPT API."""
    if not _check_api_key():
        return json.dumps({"error": "Unauthorized"}), 401, {"Content-Type": "application/json"}

    now = time.time()
    from src.services.provider_profiles import credentials, require
    profile = require(request.args.get('profile_id'))
    cache = _openai_quota_cache.setdefault(profile['id'], {'data': None, 'ts': 0})
    if cache['data'] and now - cache['ts'] < 60:
        return json.dumps(cache['data']), 200, {'Content-Type': 'application/json'}
    auth_data = credentials(profile['id'])

    if not auth_data:
        return json.dumps({"error": "OpenCode auth.json not found"}), 404, {"Content-Type": "application/json"}

    openai_auth = None
    for key in ("openai", "codex", "chatgpt", "opencode"):
        entry = auth_data.get(key)
        if entry and entry.get("type") == "oauth" and entry.get("access"):
            openai_auth = entry
            break

    if not openai_auth:
        return json.dumps({"error": "No OpenAI OAuth credentials found"}), 404, {"Content-Type": "application/json"}

    access_token = openai_auth["access"]
    account_id = openai_auth.get("accountId")

    headers = {
        "Authorization": f"Bearer {access_token}",
        "User-Agent": "fernando/1.0",
    }
    if account_id:
        headers["ChatGPT-Account-Id"] = account_id

    resp = requests.get("https://chatgpt.com/backend-api/wham/usage", headers=headers, timeout=15)

    if resp.status_code == 401:
        return json.dumps({"error": "OpenAI authentication expired"}), 401, {"Content-Type": "application/json"}
    if resp.status_code == 403:
        return json.dumps({"error": "OpenAI quota request forbidden"}), 403, {"Content-Type": "application/json"}
    if resp.status_code == 429:
        return json.dumps({"error": "OpenAI rate limited"}), 429, {"Content-Type": "application/json"}
    if not resp.ok:
        return json.dumps({"error": f"OpenAI API error: HTTP {resp.status_code}"}), resp.status_code, {"Content-Type": "application/json"}

    data = resp.json()

    windows = []
    rate_limit = data.get("rate_limit")
    if rate_limit:
        primary = rate_limit.get("primary_window")
        if primary:
            windows.append({
                "label": _quota_window_label(primary.get("limit_window_seconds")),
                "used_percent": primary.get("used_percent", 0),
                "remaining_percent": max(0, 100 - primary.get("used_percent", 0)),
                "reset_at": primary.get("reset_at"),
                "reset_after_seconds": primary.get("reset_after_seconds"),
            })
        secondary = rate_limit.get("secondary_window")
        if secondary:
            windows.append({
                "label": _quota_window_label(secondary.get("limit_window_seconds")),
                "used_percent": secondary.get("used_percent", 0),
                "remaining_percent": max(0, 100 - secondary.get("used_percent", 0)),
                "reset_at": secondary.get("reset_at"),
                "reset_after_seconds": secondary.get("reset_after_seconds"),
            })

    code_review = data.get("code_review_rate_limit")
    if code_review and code_review.get("primary_window"):
        cr_window = code_review["primary_window"]
        windows.append({
            "label": "Code Review",
            "used_percent": cr_window.get("used_percent", 0),
            "remaining_percent": max(0, 100 - cr_window.get("used_percent", 0)),
            "reset_at": cr_window.get("reset_at"),
            "reset_after_seconds": cr_window.get("reset_after_seconds"),
        })

    result = {
        "plan_type": data.get("plan_type", "unknown"),
        "email": data.get("email"),
        "limit_reached": rate_limit.get("limit_reached", False) if rate_limit else False,
        "windows": windows,
        "fetched_at": now,
    }

    cache['data'] = result
    cache['ts'] = now

    return json.dumps(result), 200, {"Content-Type": "application/json"}


def _quota_window_label(seconds):
    if not seconds or seconds <= 0:
        return "Unknown"
    if seconds % 86400 == 0:
        days = seconds // 86400
        return "Daily" if days == 1 else f"{days}d"
    if seconds % 3600 == 0:
        hours = seconds // 3600
        return "Hourly" if hours == 1 else f"{hours}h"
    if seconds % 60 == 0:
        minutes = seconds // 60
        return f"{minutes}m"
    return f"{seconds}s"
