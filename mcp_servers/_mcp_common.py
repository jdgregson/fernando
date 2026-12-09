#!/usr/bin/env python3
"""Shared plumbing for the Fernando MCP servers.

Importing this module first activates the project venv (so third-party deps
resolve even under a bare system python) and exposes a handful of benign
helpers used across the split servers. Deliberately contains NO process-exec,
network-scraping, or system-control code — those live only in the servers that
need them (fernando_system, fernando_web).
"""
import os
import subprocess
import sys

# Activate the project venv so transitive deps (Flask etc.) are available
# even when launched by a bare system python (e.g. from MCP config).
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_venv_site = os.path.join(
    PROJECT_ROOT, "venv", "lib",
    f"python{sys.version_info.major}.{sys.version_info.minor}", "site-packages",
)
if os.path.isdir(_venv_site) and _venv_site not in sys.path:
    sys.path.insert(0, _venv_site)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import json
import urllib.request
from contextvars import ContextVar
import threading


tool_cancelled = ContextVar('tool_cancelled', default=None)


def concurrent_tool(app):
    import asyncio

    def register(handler):
        async def dispatch(name, arguments):
            cancelled = threading.Event()
            token = tool_cancelled.set(cancelled)
            try:
                return await asyncio.to_thread(lambda: asyncio.run(handler(name, arguments)))
            except asyncio.CancelledError:
                cancelled.set()
                raise
            finally:
                tool_cancelled.reset(token)
        app.call_tool()(dispatch)
        return handler
    return register


def read_api_key():
    """Read the Fernando API key, or '' if unavailable."""
    try:
        return open("/tmp/fernando-api-key").read().strip()
    except Exception:
        return ""


def find_my_session_id(*, require_acp=False):
    from mcp.server.lowlevel.server import request_ctx
    context = request_ctx.get()
    metadata = context.meta.model_dump() if context.meta else {}
    caller = metadata.get('fernando/caller', {})
    session_id = caller.get('session_id')
    if not isinstance(session_id, str) or not session_id:
        raise PermissionError('Missing authenticated Fernando caller identity')
    if require_acp and caller.get('kind') != 'acp':
        raise PermissionError('This tool requires a Fernando ACP chat')
    return session_id


def save_continuation(continuation):
    """Save a continuation message for the calling chat session."""
    session_id = find_my_session_id(require_acp=True)
    if not session_id:
        raise RuntimeError('Cannot identify the calling chat for restart continuation')
    with open(os.path.join(PROJECT_ROOT, "data", "pending_continuation.json"), "w") as f:
        json.dump({"message": continuation, "session_id": session_id}, f)


def get_config(key, default=None):
    """Read a config value from env first, then the Fernando config file."""
    val = os.environ.get(key)
    if val is not None:
        return val
    cfg = os.path.join(PROJECT_ROOT, "config")
    if os.path.exists(cfg):
        with open(cfg) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() == key:
                        return v.strip()
    return default
