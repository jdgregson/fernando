#!/usr/bin/env python3
from mcp_servers._mcp_common import (
    PROJECT_ROOT,
    read_api_key,
    find_my_session_id,
    save_continuation,
    concurrent_tool,
)

import asyncio
import json
import os
import secrets
import signal
import subprocess
import time
import urllib.parse
import urllib.request

from mcp.server import Server
from mcp.types import Tool, TextContent
from mcp_servers import repository_tools
from src.services.service_boundary import runtime_url

app = Server("system")

OUTPUT_ON_ERROR = {
    "type": "boolean",
    "description": "Omit stdout and stderr on exit 0. Use only when success needs no inspection.",
}


def _command_result(execution, options):
    code = execution["exit_code"]
    result = {"exit_code": code}
    if execution.get("status") in {"timeout", "cancelled", "skipped"}:
        result["status"] = execution["status"]
    if code != 0 or not options.get("output_on_error"):
        for stream in ("stdout", "stderr"):
            if execution[stream]:
                result[stream] = execution[stream]
    return result


def _step_progress_emit(
    api_key, session_id, pipeline_id, steps, results, running_index
):
    if not session_id:
        return
    payload = json.dumps(
        {
            "session_id": session_id,
            "pipeline_id": pipeline_id,
            "steps": [s["label"] for s in steps],
            "commands": [s["command"] for s in steps],
            "timeouts": [s.get("timeout", 30) for s in steps],
            "results": results,
            "running_index": running_index,
        }
    ).encode()
    req = urllib.request.Request(
        runtime_url() + "/api/step_progress",
        data=payload,
        headers={"Content-Type": "application/json", "X-API-Key": api_key},
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        response.read()


def _health_check():
    import multiprocessing

    health = {}

    load1, load5, load15 = os.getloadavg()
    cpus = multiprocessing.cpu_count()
    health["load_average"] = {
        "1min": round(load1, 2),
        "5min": round(load5, 2),
        "15min": round(load15, 2),
        "cpu_count": cpus,
    }

    try:
        with open("/proc/meminfo") as f:
            meminfo = {}
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    meminfo[parts[0].rstrip(":")] = int(parts[1])
        total = meminfo.get("MemTotal", 0)
        available = meminfo.get("MemAvailable", 0)
        used = total - available
        health["memory"] = {
            "total_mb": round(total / 1024),
            "used_mb": round(used / 1024),
            "available_mb": round(available / 1024),
            "percent_used": round(used / total * 100, 1) if total else 0,
        }
    except Exception as e:
        health["memory"] = {"error": str(e)}

    log_files = [
        ("/tmp/fernando-flask.log", "flask"),
        ("/tmp/fernando-mutate.log", "mutate"),
        ("/tmp/fernando-update-backends.log", "update-backends"),
        ("/tmp/fernando-update-desktop.log", "update-desktop"),
    ]
    health["logs"] = {}
    for log_path, log_name in log_files:
        try:
            with open(log_path, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                read_size = min(size, 50000)
                f.seek(size - read_size)
                chunk = f.read().decode(errors="replace")
            lines = chunk.splitlines()[-50:]
            health["logs"][log_name] = lines
        except OSError:
            pass

    try:
        load_times = []
        starts = {}
        with open("/tmp/fernando-flask.log", "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            read_size = min(size, 500000)
            f.seek(size - read_size)
            flask_tail = f.read().decode(errors="replace")
        for line in flask_tail.splitlines():
            if "_load_existing: starting for" in line:
                parts = line.split("starting for ")
                if len(parts) > 1:
                    sid = parts[1].split()[0]
                    ts = line[:23]
                    starts[sid] = ts
            elif "_load_existing: session" in line and "ready" in line:
                parts = line.split("session ")
                if len(parts) > 1:
                    sid = parts[1].split()[0]
                    ts = line[:23]
                    if sid in starts:
                        from datetime import datetime

                        t0 = datetime.strptime(starts[sid], "%Y-%m-%d %H:%M:%S,%f")
                        t1 = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S,%f")
                        dur = (t1 - t0).total_seconds()
                        load_times.append({"session": sid, "seconds": round(dur, 1)})
        load_times.sort(key=lambda x: x["seconds"], reverse=True)
        health["session_load_times"] = load_times[:10]
    except Exception as e:
        health["session_load_times"] = [{"error": str(e)}]

    return health


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="run_command",
            description="Run a shell command with required timeout; returns stdout/stderr/exit code. Timeout kills the process group. Use for individual commands.",
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Maximum seconds the command may run before being killed (required)",
                    },
                    "working_dir": {
                        "type": "string",
                        "description": "Working directory (optional, defaults to project root)",
                    },
                    "output_on_error": OUTPUT_ON_ERROR,
                },
                "required": ["command", "timeout"],
            },
        ),
        Tool(
            name="run_daemon",
            description="Start a persistent, fully detached server/watcher/process; returns PID immediately. Use instead of shell tools for long-lived processes.",
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The command to run (e.g., 'jupyter notebook --no-browser --port=9999')",
                    },
                    "working_dir": {
                        "type": "string",
                        "description": "Optional working directory for the command",
                    },
                },
                "required": ["command"],
            },
        ),
        Tool(
            name="run_steps",
            description="Run sequential commands with per-step timeouts and live status/duration/cancel UI. Nonzero exit skips remaining steps; explicitly normalize expected nonzero exits (e.g. grep pattern file || true). Use instead of separate sequential shell calls. Remote persistent processes MUST detach inside the SSH command and redirect stdin/stdout/stderr; inherited FDs otherwise block completion. Example: ssh host 'bash -c \"cmd > /dev/null 2>&1 < /dev/null & disown\"'. disown requires Bash; nohup/setsid or backgrounding outside SSH alone is insufficient.",
            inputSchema={
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {
                                    "type": "string",
                                    "description": "Human-readable description of the step",
                                },
                                "command": {
                                    "type": "string",
                                    "description": "Shell command to execute",
                                },
                                "timeout": {
                                    "type": "integer",
                                    "description": "Optional timeout in seconds for this step (default: 30). Set higher for long-running commands.",
                                },
                                "output_on_error": OUTPUT_ON_ERROR,
                            },
                            "required": ["label", "command"],
                        },
                        "description": "List of steps to run in order",
                    },
                },
                "required": ["steps"],
            },
        ),
        Tool(
            name="mutate",
            description="Restart Fernando: flask (default) restarts only the web process. tools schedules a shared backend restart and preserves agent connections; confirm the changed PID with service_status. Runtime or bridge changes require all with force=true. Full restart kills this agent: supply continuation and stop responding after success. Standalone CLIs require separate reloads for bridge changes.",
            inputSchema={
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["flask", "tools", "all"],
                        "default": "flask",
                        "description": "Restart the web process, shared tools service, or the full application.",
                    },
                    "force": {
                        "type": "boolean",
                        "default": False,
                        "description": "Required for mode=all regardless of working-agent count. Not needed for mode=flask.",
                    },
                    "continuation": {
                        "type": "string",
                        "description": "Optional continuation message sent only to this calling chat after a full restart, so it can resume its own next steps. Never sent to other agents. Not used for Flask-only restarts.",
                    },
                },
            },
        ),
        Tool(
            name="reboot",
            description="Host sudo reboot terminates all sessions. More than one working agent blocks it unless force=true; blocked requests do not reboot.",
            inputSchema={
                "type": "object",
                "properties": {
                    "force": {
                        "type": "boolean",
                        "default": False,
                        "description": "Override the reboot block when more than one agent is working.",
                    },
                    "continuation": {
                        "type": "string",
                        "description": "Optional continuation message sent only to this calling chat after reboot, so it can resume its own next steps. Never sent to other agents.",
                    },
                },
            },
        ),
        Tool(
            name="health_check",
            description="Fernando health: load/CPU, memory, recent Flask errors and session load times.",
            inputSchema={
                "type": "object",
                "properties": {},
            },
        ),
    ] + repository_tools.TOOLS


@concurrent_tool(app)
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name in {tool.name for tool in repository_tools.TOOLS}:
        result = await asyncio.to_thread(repository_tools.call, name, arguments)
        return [TextContent(type="text", text=json.dumps(result, indent=2))]
    if name == "run_command":
        cmd = arguments["command"]
        timeout_secs = arguments["timeout"]
        cwd = arguments.get("working_dir", PROJECT_ROOT)

        session_id = find_my_session_id() or "unknown"

        from mcp_servers.command_execution import execute

        cmd_pid_path = f"/tmp/fernando-cmd-{session_id}-{secrets.token_hex(8)}.pid"
        result = await asyncio.to_thread(execute, cmd, timeout_secs, cwd, cmd_pid_path)
        result = _command_result(result, arguments)
    elif name == "run_daemon":
        cmd = arguments["command"]
        cwd = arguments.get("working_dir", PROJECT_ROOT)
        proc = subprocess.Popen(
            ["bash", "-c", f"nohup {cmd} > /dev/null 2>&1 &"],
            cwd=cwd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        proc.wait()
        time.sleep(0.5)
        try:
            ps = subprocess.run(
                ["pgrep", "-f", cmd[:60]], capture_output=True, text=True, timeout=5
            )
            pids = [p for p in ps.stdout.strip().split("\n") if p]
            result = {
                "status": "started",
                "command": cmd,
                "pids": pids,
                "working_dir": cwd,
            }
        except Exception:
            result = {"status": "started", "command": cmd, "working_dir": cwd}
    elif name == "run_steps":
        steps = arguments["steps"]
        session_id = find_my_session_id() or ""

        api_key = read_api_key()
        pipeline_id = secrets.token_hex(8)
        pid_path = f"/tmp/fernando-pipeline-{pipeline_id}.pid"
        results = []
        cancelled = False
        _step_progress_emit(api_key, session_id, pipeline_id, steps, results, -1)
        for i, step in enumerate(steps):
            _step_progress_emit(api_key, session_id, pipeline_id, steps, results, i)
            from mcp_servers.command_execution import execute

            try:
                execution = await asyncio.to_thread(
                    execute,
                    step["command"],
                    step.get("timeout", 30),
                    PROJECT_ROOT,
                    pid_path,
                )
            except asyncio.CancelledError:
                for pending in steps[i:]:
                    results.append(
                        {
                            "label": pending["label"],
                            "status": "cancelled",
                            "exit_code": None,
                            "stdout": "",
                            "stderr": "Caller cancelled",
                            "duration": 0,
                        }
                    )
                _step_progress_emit(
                    api_key, session_id, pipeline_id, steps, results, -2
                )
                raise
            cancelled = execution["exit_code"] == -signal.SIGKILL
            status = (
                "cancelled"
                if cancelled
                else "succeeded"
                if execution["exit_code"] == 0
                else "failed"
            )
            results.append({**execution, "label": step["label"], "status": status})
            _step_progress_emit(api_key, session_id, pipeline_id, steps, results, i)
            if results[-1]["status"] in {"failed", "cancelled"}:
                for j in range(i + 1, len(steps)):
                    results.append(
                        {
                            "label": steps[j]["label"],
                            "status": "cancelled" if cancelled else "skipped",
                            "exit_code": None,
                            "stdout": "",
                            "stderr": "",
                            "duration": 0,
                        }
                    )
                _step_progress_emit(api_key, session_id, pipeline_id, steps, results, i)
                break
        try:
            os.unlink(pid_path)
        except OSError:
            pass
        _step_progress_emit(api_key, session_id, pipeline_id, steps, results, -2)
        result = {
            "steps": [
                _command_result(r, s) for r, s in zip(results, steps, strict=True)
            ]
        }
    elif name == "mutate":
        if type(arguments.get("force", False)) is not bool:
            return [TextContent(type="text", text="force must be a boolean")]
        mode = arguments.get("mode", "flask")
        if mode not in {"flask", "tools", "all"}:
            return [TextContent(type="text", text="mode must be flask, tools or all")]
        if mode == "all" and not arguments.get("force", False):
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {
                            "status": "blocked",
                            "message": "Full restart requires force=true.",
                        }
                    ),
                )
            ]
        command = [
            "bash",
            os.path.join(PROJECT_ROOT, "scripts", "mutate.sh"),
            "--mode",
            mode,
        ]
        if arguments.get("force", False):
            command.append("--force")
        restart = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=100,
        )
        if restart.returncode != 0:
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {
                            "status": "blocked",
                            "message": restart.stderr.strip() or restart.stdout.strip(),
                        }
                    ),
                )
            ]
        if mode == "all":
            save_continuation(arguments.get("continuation"))
        result = json.loads(restart.stdout)
    elif name == "reboot":
        if type(arguments.get("force", False)) is not bool:
            return [TextContent(type="text", text="force must be a boolean")]
        command = ["python3", os.path.join(PROJECT_ROOT, "scripts", "restart_guard.py")]
        if arguments.get("force", False):
            command.append("--force")
        guard = subprocess.run(command, capture_output=True, text=True, timeout=15)
        if guard.returncode != 0:
            return [
                TextContent(
                    type="text",
                    text=json.dumps(
                        {
                            "status": "blocked",
                            "message": guard.stderr.strip() or guard.stdout.strip(),
                        }
                    ),
                )
            ]
        save_continuation(arguments.get("continuation"))
        subprocess.Popen(
            ["nohup", "bash", "-c", "sleep 5 && sudo reboot"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        result = {"status": "rebooting", "message": "Host will reboot in 5 seconds."}
    elif name == "health_check":
        result = _health_check()
    else:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]
    return [TextContent(type="text", text=json.dumps(result, indent=2))]


async def main():
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
