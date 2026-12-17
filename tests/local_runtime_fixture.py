import os
from pathlib import Path
import runpy
import signal
import sys
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.services.local_tools import local_tools


os.environ.pop("FERNANDO_ROLE", None)


def serve(*args, **kwargs):
    while True:
        signal.pause()


with (
    patch("src.create_app"),
    patch("src.services.pty_service.pty_service.restore_all"),
    patch(
        "src.services.pty_service.pty_service.cleanup_all",
        side_effect=lambda: print("runtime cleanup completed", flush=True),
    ),
    patch("src.services.logging_config.configure_logging"),
    patch("src.services.acp.acp_manager.checkpoint_restart"),
    patch("src.services.jupyter.stop"),
    patch(
        "src.services.local_tools.local_tools",
        side_effect=lambda: local_tools([sys.executable, "-c", "raise SystemExit(7)"]),
    ),
    patch("src.socketio.run", side_effect=serve),
):
    runpy.run_module("run_fernando", run_name="__main__")
