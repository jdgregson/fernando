import json
import logging
from pathlib import Path
import subprocess
import threading
import time

from src.services import settings


ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "data/disk_cleanup.json"
COMMANDS = {
    "cleanup_docker_build_cache": ["docker", "builder", "prune", "--all", "--force"],
    "cleanup_docker_dangling_images": ["docker", "image", "prune", "--force"],
    "cleanup_pip_cache": [str(ROOT / "venv/bin/python"), "-m", "pip", "cache", "purge"],
}
INTERVAL = 24 * 60 * 60
_lock = threading.Lock()
logger = logging.getLogger(__name__)


def run_due():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    configured = settings.get_all()
    for key, command in COMMANDS.items():
        now = time.time()
        if (
            configured.get(key) is not True
            or now - state.get(key, {}).get("attempted_at", 0) < INTERVAL
        ):
            continue
        state[key] = {"attempted_at": now, "status": "running"}
        _save(state)
        try:
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=1800
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            state[key] = {"attempted_at": now, "status": "failed", "error": str(error)}
            _save(state)
            logger.exception("Disk cleanup %s could not complete", key)
            continue
        state[key] = {
            "attempted_at": now,
            "status": "failed" if result.returncode else "completed",
            "exit_code": result.returncode,
            "stdout": result.stdout[-8192:],
            "stderr": result.stderr[-8192:],
        }
        _save(state)
        if result.returncode:
            logger.error("Disk cleanup %s failed: %s", key, result.stderr)
        else:
            logger.info("Disk cleanup %s: %s", key, result.stdout)


def _save(state):
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2))
    temporary.replace(STATE)


def _worker():
    try:
        run_due()
    finally:
        _lock.release()


def schedule():
    if _lock.acquire(blocking=False):
        threading.Thread(target=_worker, name="disk-cleanup", daemon=True).start()
