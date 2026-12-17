import json
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.services.providers.base import configured_environment


def main():
    path = Path(sys.argv[1])
    payload = json.loads(path.read_text())
    if payload.get("backend") and not payload.get("profile_id"):
        from src.services.provider_profiles import migrate_selection, _write

        payload = migrate_selection(payload)
        _write(path, payload)
    port = int(configured_environment().get("FLASK_PORT", "5000"))
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/spawn_subagent",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "X-API-Key": Path("/tmp/fernando-api-key").read_text().strip(),
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        print(response.read().decode())


if __name__ == "__main__":
    main()
