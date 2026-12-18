import json
import urllib.request

from mcp_servers._mcp_common import read_api_key
from src.services.service_boundary import runtime_url


def rename_chat(session_id, name):
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("Missing authenticated caller identity")
    request = urllib.request.Request(
        runtime_url() + "/api/rename_chat",
        data=json.dumps({"session_id": session_id, "name": name}).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": read_api_key()},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        json.load(response)
    return {"status": "renamed", "type": "acp", "session_id": session_id, "name": name}
