import asyncio
import os
from pathlib import Path
import signal
import subprocess
import time

from mcp_servers._mcp_common import tool_cancelled


def execute(command, timeout, cwd, pid_path):
    started = time.monotonic()
    cancellation = tool_cancelled.get()
    if cancellation is not None and cancellation.is_set():
        raise asyncio.CancelledError()
    process = subprocess.Popen(
        ["bash", "-c", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
        start_new_session=True,
    )
    completed = False
    try:
        Path(pid_path).write_text(str(process.pid))
        while True:
            if cancellation is not None and cancellation.is_set():
                raise asyncio.CancelledError()
            remaining = timeout - (time.monotonic() - started)
            if remaining <= 0:
                return {
                    "status": "timeout",
                    "exit_code": -1,
                    "stdout": "",
                    "stderr": f"Killed: exceeded {timeout}s timeout",
                    "duration": round(time.monotonic() - started, 1),
                }
            try:
                stdout, stderr = process.communicate(timeout=min(0.2, remaining))
            except subprocess.TimeoutExpired:
                continue
            completed = True
            return {
                "exit_code": process.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "duration": round(time.monotonic() - started, 1),
            }
    finally:
        if not completed:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate(timeout=5)
        Path(pid_path).unlink(missing_ok=True)
