import json
from pathlib import Path
import re
import time


CONFIG = Path(__file__).resolve().parents[2] / "data" / "authorization.json"
GRANTS = Path("/tmp/agent_authorization")


class ChatAuthorization:
    def __init__(self, session):
        self.session = session
        self.pending = {}
        self.resolved = {}

    def request(self, data):
        action = data.get("action")
        auth_id = data.get("auth_id")
        if not isinstance(action, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", action):
            raise ValueError("Invalid authorization action")
        if not isinstance(auth_id, str) or not re.fullmatch(r"[a-f0-9]{16}", auth_id):
            raise ValueError("Invalid authorization request ID")
        if not isinstance(data.get("reason", ""), str) or not isinstance(
            data.get("description", action), str
        ):
            raise ValueError("Invalid authorization description")
        with self.session._lock:
            event = {
                "type": "authorization_request",
                "session_id": self.session.id,
                "auth_id": auth_id,
                "action": action,
                "reason": data.get("reason", ""),
                "description": data.get("description", action),
            }
            self.pending[action] = event
            self.session.publish_update(event)

    def resolve(self, data):
        action = data.get("action")
        auth_id = data.get("auth_id")
        approved = data.get("approved")
        if (
            type(approved) is not bool
            or not isinstance(auth_id, str)
            or not isinstance(action, str)
        ):
            raise ValueError("Invalid authorization decision")
        if not isinstance(data.get("deny_reason", ""), str):
            raise ValueError("Invalid authorization reason")
        with self.session._lock:
            if auth_id in self.resolved:
                return self.resolved[auth_id]
            pending = self.pending.get(action)
            if not pending or pending["auth_id"] != auth_id:
                raise ValueError("Authorization request is no longer pending")
            config = (
                json.loads(CONFIG.read_text()).get("authorizations", {})
                if CONFIG.exists()
                else {}
            )
            directory = GRANTS / self.session.id
            directory.mkdir(parents=True, exist_ok=True)
            reason = data.get("deny_reason", "")
            if approved:
                auto = data.get("auto_approve") is True
                grant = {
                    "granted_at": time.time(),
                    "expires_at": None
                    if auto
                    else time.time()
                    + config.get(action, {}).get("timeout_seconds", 300),
                }
                if auto:
                    grant["auto_approve"] = True
                (directory / action).write_text(json.dumps(grant))
            else:
                (directory / (action + ".denied")).write_text(
                    json.dumps({"denied": True, "reason": reason, "at": time.time()})
                )
            del self.pending[action]
            result = {"ok": True, "approved": approved}
            self.resolved[auth_id] = result
            if len(self.resolved) > 256:
                del self.resolved[next(iter(self.resolved))]
            self.session.publish_update(
                {
                    "type": "authorization_resolved",
                    "auth_id": auth_id,
                    "action": action,
                    "approved": approved,
                    "text": ("Approved: " if approved else "Denied: ")
                    + action
                    + (": " + reason if reason else ""),
                }
            )
            return result

    def revoke(self, action):
        if not isinstance(action, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", action):
            raise ValueError("Invalid authorization action")
        with self.session._lock:
            (GRANTS / self.session.id / action).unlink(missing_ok=True)
            self.session.publish_update(
                {"type": "authorization_state", "action": action, "granted": False}
            )

    def consume(self, action):
        with self.session._lock:
            config = (
                json.loads(CONFIG.read_text()).get("authorizations", {})
                if CONFIG.exists()
                else {}
            )
            if action not in config:
                raise ValueError("Unknown authorization")
            path = GRANTS / self.session.id / action
            if not config[action].get("expire_on_use") or not path.exists():
                return
            grant = json.loads(path.read_text())
            if not grant.get("auto_approve"):
                self.revoke(action)

    def state(self):
        with self.session._lock:
            config = (
                json.loads(CONFIG.read_text()).get("authorizations", {})
                if CONFIG.exists()
                else {}
            )
            state = {}
            for name, definition in config.items():
                entry = {
                    "description": definition.get("description", name),
                    "expire_on_use": definition.get("expire_on_use", False),
                    "timeout_seconds": definition.get("timeout_seconds", 300),
                    "granted": False,
                }
                path = GRANTS / self.session.id / name
                if path.exists():
                    grant = json.loads(path.read_text())
                    if grant.get("expires_at") and time.time() > grant["expires_at"]:
                        self.revoke(name)
                    else:
                        entry.update(
                            granted=True,
                            expires_at=grant.get("expires_at"),
                            granted_at=grant.get("granted_at"),
                        )
                state[name] = entry
            return state

    def cancel_pending(self):
        with self.session._lock:
            for pending in list(self.pending.values()):
                self.session.publish_update(
                    {
                        "type": "authorization_resolved",
                        "auth_id": pending["auth_id"],
                        "action": pending["action"],
                        "approved": False,
                        "text": "Authorization cancelled: " + pending["action"],
                    }
                )
            self.pending.clear()
