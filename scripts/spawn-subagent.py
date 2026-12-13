import json
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.services.providers.base import configured_environment


def main():
    payload = json.loads(Path(sys.argv[1]).read_text())
    port = int(configured_environment().get('FLASK_PORT', '5000'))
    request = urllib.request.Request(
        f'http://127.0.0.1:{port}/api/spawn_subagent',
        data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json', 'X-API-Key': Path('/tmp/fernando-api-key').read_text().strip()},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        print(response.read().decode())


if __name__ == '__main__':
    main()
