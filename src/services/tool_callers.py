import os
import threading

import psutil


_lock = threading.Lock()
_clients = {}


def resolve(manager, pid, created):
    peer = psutil.Process(pid)
    if peer.uids().real != os.getuid() or peer.create_time() != created:
        raise PermissionError("Process identity mismatch")
    process = peer
    for _ in range(32):
        for session in list(manager.sessions.values()):
            if (
                session.proc
                and session.proc.poll() is None
                and session.proc.pid == process.pid
            ):
                return {"session_id": session.id, "kind": "acp"}
        process = process.parent()
        if process is None or process.pid <= 1:
            break
    parent = peer.parent()
    if parent is None or parent.pid <= 1 or parent.uids().real != os.getuid():
        raise PermissionError("Caller has no live same-user client process")
    client_created = parent.create_time()
    session_id = f"cli-{parent.pid}-{int(client_created * 1000000)}"
    with _lock:
        _clients[session_id] = parent
    return {"session_id": session_id, "kind": "cli"}


def live_sessions(manager):
    live = [
        session.id
        for session in list(manager.sessions.values())
        if session.proc and session.proc.poll() is None
    ]
    with _lock:
        for session_id, process in list(_clients.items()):
            try:
                running = (
                    process.is_running() and process.status() != psutil.STATUS_ZOMBIE
                )
            except psutil.NoSuchProcess:
                running = False
            if running:
                live.append(session_id)
            else:
                del _clients[session_id]
    return live
