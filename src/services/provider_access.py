import secrets
import threading
import time

from src.services import api_keys, microsoft_auth, ssh_keys

_lock = threading.RLock()
_pending = {}


def providers():
    result = []
    for kind, rows in (
        ("microsoft365", microsoft_auth.connector_action("list", {})["rows"]),
        ("apiKey", api_keys.inventory()),
        ("sshKey", ssh_keys.inventory()),
    ):
        for row in rows:
            result.append(
                dict(
                    kind=kind,
                    id=row["id"],
                    name=row.get("name", row["id"]),
                    is_default=row.get("is_default", False),
                    locked=row["locked"],
                    encrypted=row.get("encrypted", False),
                    seconds=row.get("seconds", 0),
                    **({"account": row["account"]} if kind == "sshKey" else {}),
                    **row.get("openssh", {}),
                )
            )
    return result


def _find(rows, data):
    return next(
        (p for p in rows if p["kind"] == data["kind"] and p["id"] == data["target_id"]),
        None,
    )


def _prune(rows):
    for key, item in list(_pending.items()):
        provider = _find(rows, item)
        if (
            time.monotonic() >= item["deadline"]
            or not provider
            or not provider["locked"]
            or provider["name"] != item["name"]
        ):
            del _pending[key]


def tool(data):
    with _lock:
        rows = providers()
        _prune(rows)
        if not data:
            return {"providers": rows}
        provider = _find(rows, data)
        if not provider:
            return {"status": "not_found"}
        if not provider["locked"]:
            return {"status": "unlocked", "provider": provider}
        if "request_id" in data:
            item = _pending.get(data["request_id"])
            if not item or _find(rows, item) != provider:
                return {"status": "not_granted"}
            return {"status": "pending", "request_id": item["id"]}
        reason = data["reason"]
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError("Provide a reason of 1 to 1000 characters.")
        key = secrets.token_hex(16)
        _pending[key] = dict(
            id=key,
            kind=provider["kind"],
            target_id=provider["id"],
            name=provider["name"],
            encrypted=provider["encrypted"],
            chat_id=data["chat_id"],
            reason=reason,
            deadline=time.monotonic() + 300,
        )
        return {"status": "pending", "request_id": key}


def owner(data):
    with _lock:
        if _pending:
            _prune(providers())
        if data["action"] == "list":
            return {"requests": list(_pending.values())}
        item = _pending.get(data["request_id"])
        if data["action"] == "dismiss":
            _pending.pop(data["request_id"], None)
            return {"dismissed": True}
        if not item or data["action"] != "unlock":
            return {"error": "Request expired or no longer active."}
        payload = dict(
            action="unlock", connector=item["target_id"], password=data["password"]
        )
        if item["kind"] == "microsoft365":
            result = microsoft_auth.connector_action("unlock", payload)
        else:
            result = {"apiKey": api_keys, "sshKey": ssh_keys}[item["kind"]].action(
                payload
            )
        if result.get("error"):
            return {"error": result["error"]}
        _prune(providers())
        return {"unlocked": True}
