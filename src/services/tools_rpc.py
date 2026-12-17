import json
import os
from pathlib import Path
import socket


ROOT = Path(__file__).resolve().parents[2]
SOCKET = Path(
    os.environ.get("FERNANDO_TOOLS_SOCKET", str(ROOT / "data" / "tools.sock"))
)
LIMIT = 64 * 1024 * 1024


def request(operation, arguments=None, caller=None):
    payload = {
        "operation": operation,
        "arguments": arguments or {},
        "service_key": Path("/tmp/fernando-api-key").read_text().strip(),
    }
    if caller is not None:
        payload["caller"] = caller
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(300)
        connection.connect(str(SOCKET))
        connection.sendall(json.dumps(payload).encode() + b"\n")
        with connection.makefile("rb") as stream:
            raw = stream.readline(LIMIT + 1)
    if len(raw) > LIMIT or not raw.endswith(b"\n"):
        raise ValueError("Invalid tools-service response")
    response = json.loads(raw)
    if "error" in response:
        raise RuntimeError(response["error"])
    return response["result"]
