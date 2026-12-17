from contextlib import contextmanager
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading


ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger("fernando.tools")


@contextmanager
def local_tools(command=None, on_failure=None):
    process = subprocess.Popen(
        command or [sys.executable, str(ROOT / "mcp_servers/tools_service.py")],
        start_new_session=True,
    )
    stopped = threading.Event()
    failed = threading.Event()

    def monitor():
        while not stopped.wait(0.5):
            if process.poll() is not None:
                failed.set()
                logger.error(
                    "Shared tools service exited with status %s", process.returncode
                )
                if on_failure is not None:
                    on_failure(process.returncode)
                else:
                    os.kill(os.getpid(), signal.SIGTERM)
                return

    watcher = threading.Thread(target=monitor, daemon=True)
    watcher.start()
    try:
        yield process
    finally:
        stopped.set()
        watcher.join(timeout=2)
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
        if failed.is_set():
            raise RuntimeError("Shared tools service exited unexpectedly")
