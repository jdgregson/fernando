import json
import os
import threading
import uuid

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
GROUPS_FILE = os.path.join(DATA_DIR, "project_groups.json")

_lock = threading.Lock()


def _load():
    try:
        with open(GROUPS_FILE) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"groups": [], "session_groups": {}}


def _save(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = GROUPS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, GROUPS_FILE)


def list_groups(archived=False):
    with _lock:
        data = _load()
        return [
            g for g in data.get("groups", []) if bool(g.get("archived")) == archived
        ]


def get_session_groups():
    with _lock:
        data = _load()
        return data.get("session_groups", {})


def managed_group(session_id):
    if session_id:
        return next(
            (g for g in list_groups() if g.get("manager_id") == session_id), None
        )


def project_parent(session_id):
    state = get_all()
    members = state["session_groups"]
    gid = members.get("chat:" + session_id)
    if not gid:
        return None
    for group in state["groups"]:
        if group["id"] == gid:
            manager = group.get("manager_id")
            if (
                manager
                and manager != session_id
                and members.get("chat:" + manager) == gid
            ):
                return manager
    return None


def get_all():
    with _lock:
        data = _load()
        return {
            "groups": [g for g in data.get("groups", []) if not g.get("archived")],
            "session_groups": data.get("session_groups", {}),
        }


def create_group(name, color="#7ea8e3", template_ids=None):
    if template_ids:
        from src.services.context_templates import get_config, _ids

        template_ids = _ids(template_ids, get_config()["templates"], "template")
    with _lock:
        data = _load()
        group_id = str(uuid.uuid4())[:8]
        group = {
            "id": group_id,
            "name": name,
            "color": color,
            "template_ids": template_ids or [],
        }
        data.setdefault("groups", []).append(group)
        _save(data)
        return group


def set_templates(group_id, template_ids):
    from src.services.context_templates import get_config, _ids

    template_ids = _ids(template_ids, get_config()["templates"], "template")
    with _lock:
        data = _load()
        for group in data["groups"]:
            if group["id"] == group_id:
                group["template_ids"] = template_ids
                _save(data)
                return group
    raise ValueError("Group does not exist")


def rename_group(group_id, new_name):
    with _lock:
        data = _load()
        for g in data.get("groups", []):
            if g["id"] == group_id:
                g["name"] = new_name
                _save(data)
                return g
        return None


def set_auto_archive(group_id, enabled):
    if not isinstance(group_id, str) or type(enabled) is not bool:
        raise ValueError("Invalid automatic archive setting")
    with _lock:
        data = _load()
        for group in data["groups"]:
            if group["id"] == group_id and not group.get("archived"):
                group["auto_archive_sleeping_chats"] = enabled
                _save(data)
                return group
    raise ValueError("Active group does not exist")


def set_group_color(group_id, color):
    with _lock:
        data = _load()
        for g in data.get("groups", []):
            if g["id"] == group_id:
                g["color"] = color
                _save(data)
                return g
        return None


def delete_group(group_id):
    with _lock:
        data = _load()
        data["groups"] = [g for g in data.get("groups", []) if g["id"] != group_id]
        session_groups = data.get("session_groups", {})
        data["session_groups"] = {
            k: v for k, v in session_groups.items() if v != group_id
        }
        _save(data)


def archive_group(group_id, active_chat_ids):
    with _lock:
        data = _load()
        group = next((g for g in data.get("groups", []) if g["id"] == group_id), None)
        if group is None or group.get("archived"):
            return None
        group["archived_members"] = [
            key
            for key, gid in data.get("session_groups", {}).items()
            if gid == group_id
            and (not key.startswith("chat:") or key[5:] in active_chat_ids)
        ]
        group["archived"] = True
        _save(data)
        return group


def restore_group(group_id):
    with _lock:
        data = _load()
        group = next((g for g in data.get("groups", []) if g["id"] == group_id), None)
        if group is None or not group.get("archived"):
            return None
        group.pop("archived")
        group.pop("archived_members", None)
        _save(data)
        return group


def move_session_to_group(session_key, group_id):
    with _lock:
        data = _load()
        session_groups = data.setdefault("session_groups", {})
        if group_id is None or group_id == "":
            session_groups.pop(session_key, None)
        else:
            session_groups[session_key] = group_id
        _save(data)


def move_sessions_to_group(session_keys, group_id):
    with _lock:
        data = _load()
        session_groups = data.setdefault("session_groups", {})
        for key in session_keys:
            if group_id is None or group_id == "":
                session_groups.pop(key, None)
            else:
                session_groups[key] = group_id
        _save(data)
