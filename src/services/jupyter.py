import logging
import os
import signal
import subprocess
import threading
import time

import requests

logger = logging.getLogger("fernando.jupyter")

_project_root = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
_NOTEBOOKS_DIR = os.path.join(_project_root, "data", "jupyter")
_PORT = 9999
_process = None
_lifecycle = threading.RLock()


def _venv_python():
    return os.path.join(_project_root, "venv", "bin", "python")


def _ensure_dir():
    os.makedirs(_NOTEBOOKS_DIR, exist_ok=True)


def notebook_dir(name):
    d = os.path.join(_NOTEBOOKS_DIR, name)
    os.makedirs(d, exist_ok=True)
    return d


def get_port():
    return _PORT


def is_running():
    with _lifecycle:
        return _process is not None and _process.poll() is None


def start():
    with _lifecycle:
        if is_running():
            return True, None
        return _start_server()


def _start_server():
    global _process
    _ensure_dir()
    try:
        with open("/tmp/fernando-jupyter.log", "a") as log:
            _process = subprocess.Popen(
                [
                    _venv_python(),
                    "-m",
                    "notebook",
                    "--no-browser",
                    f"--port={_PORT}",
                    "--ip=127.0.0.1",
                    f"--notebook-dir={_NOTEBOOKS_DIR}",
                    "--ServerApp.token=",
                    "--ServerApp.password=",
                    "--ServerApp.disable_check_xsrf=True",
                    "--ServerApp.allow_origin=*",
                    "--ServerApp.base_url=/",
                ],
                stdout=subprocess.DEVNULL,
                stderr=log,
                start_new_session=True,
            )
        for _ in range(30):
            if _process.poll() is not None:
                logger.error(
                    "Jupyter exited during startup with status %s", _process.returncode
                )
                break
            try:
                resp = requests.get(
                    f"http://127.0.0.1:{_PORT}/nbclassic/tree/", timeout=1
                )
                if resp.status_code == 200:
                    logger.info(f"Jupyter started on port {_PORT} (PID {_process.pid})")
                    return True, None
            except (requests.ConnectionError, requests.Timeout):
                logger.debug("Waiting for Jupyter on port %s", _PORT)
            time.sleep(0.5)
        stop()
        return False, "Jupyter started but didn't become ready"
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


def stop():
    global _process
    with _lifecycle:
        if _process is None:
            return
        if _process.poll() is None:
            try:
                os.killpg(_process.pid, signal.SIGTERM)
            except ProcessLookupError:
                logger.debug("Jupyter already exited")
            except OSError as error:
                logger.error("Cannot stop Jupyter: %s", type(error).__name__)
                return
        _process = None
        logger.info("Jupyter stopped")
