# Fernando

A persistent, single-user workspace for AI agents, terminals, a Linux desktop and integrated services. See [Agent providers](docs/PROVIDERS.md) for installation, detection, defaults and updates.

## Features

- **ACP chat interface**: Full GUI chat with Kiro, OpenCode, or Claude Code agents from any browser or mobile device
- **Integrated desktop**: Kasm Linux desktop environment with browser, accessible via VNC proxy
- **Terminal sessions**: Tmux-based shell, Kiro CLI, and Kiro Unchained sessions
- **Subagent management**: Spawn, schedule, and manage autonomous agents using the selected provider
- **Microsoft 365 integration**: Email, calendar, contacts, OneDrive, OneNote, and To Do
- **Integrated notes**: SilverBullet markdown notebook with live sync, graph view, and iOS PWA support
- **Inbound email automation**: Rule-based email monitoring that dispatches subagents on matching messages
- **Conversation memory**: Semantic search (RAG) across past chat sessions for persistent context
- **Self-mutation**: Agents can modify and restart Fernando to evolve their own runtime
- **Mobile-responsive PWA**: Touch-optimized, installable, works on phone and laptop

## Access and authentication

Anyone who can load the main page can control the workspace. The page supplies the startup API key used by the browser. API-key checks and Socket.IO CSRF tokens protect requests but do not authenticate individual users. Keep Fernando on localhost or put an authenticated access gateway in front of the entire application, including WebSockets and desktop traffic. Block direct access around the gateway.

Set `ALLOWED_ORIGINS` to the exact browser origins you use, including scheme and port. Never use `*`.

## Installation

The Linux installer requires a fresh Ubuntu Server 24.04 system. Download and review the script before running it as root. It provisions a service account, clones Fernando, configures providers and installs the systemd units.

```bash
curl -fsSL https://raw.githubusercontent.com/jdgregson/fernando/refs/heads/master/setup.sh -o setup.sh
sudo bash setup.sh
sudo systemctl start fernando
systemctl is-active fernando fernando-web fernando-runtime fernando-tools
```

Open http://localhost:8080 on the host. See [service lifecycle](docs/SERVICE_LIFECYCLE.md) for startup, recovery and service-specific restarts.

## Configuration

Fernando can be configured using either a config file or environment variables. Environment variables take precedence over the config file.

**Config file (recommended):**
```bash
cp -n config.example config
vim config
```

**Environment variables:**
```bash
export ALLOWED_ORIGINS=https://fernando.yourdomain.com
export NGINX_PORT=8080
```

### Configuration Options

| Variable | Default | Description |
|----------|---------|-------------|
| `ALLOWED_ORIGINS` | `http://localhost:8080` | Comma-separated list of allowed WebSocket origins |
| `NGINX_HOST` | `127.0.0.1` | nginx bind address |
| `NGINX_PORT` | `8080` | User-facing nginx port |
| `FLASK_HOST` | `127.0.0.1` | Flask backend bind address |
| `FLASK_PORT` | `5000` | Flask backend port (nginx proxies to this) |
| `DEBUG` | `true` | Enable debug mode |
| `TMUX_HISTORY_LINES` | `32768` | Number of lines to keep in tmux history |

## Usage

```bash
sudo systemctl start fernando    # Start
sudo systemctl stop fernando     # Stop
sudo systemctl restart fernando  # Restart
```

## Session Types

Open chats, terminals, the desktop, [Files](docs/FILE_BROWSER.md), SilverBullet notebooks, Jupyter and [Jobs](docs/JOBS.md) in the workspace. See [desktop sharing](docs/DESKTOP_SHARING.md) for host files and [repository access](docs/REPOSITORIES.md) for Git credentials.

## Recurring subagents

Use `spawn_subagent` with `cron_schedule` and `schedule_mode: "resume"` for a monitor that retains its conversation:

```json
{
  "task_id": "monitor-build",
  "task": "Monitor the build until it completes, then report the result to me and cancel your schedule.",
  "cron_schedule": "*/5 * * * *",
  "schedule_mode": "resume",
  "schedule_timezone": "America/Los_Angeles"
}
```

Resume mode starts one child immediately and sends subsequent checks to that same session. It preserves the workspace, parent relationship, and native conversation. Busy ticks are skipped, idle children sleep between checks unless open in a pane, and schedules survive application restarts without replaying missed checks. Resume schedules are stored in `data/subagent_schedules.json`; they do not install user-crontab entries. Expressions use five cron fields and an IANA timezone. `wake_message` optionally supplies the recurring prompt.

The child can call `manage_subagent_schedule` with `action: "get"`, `"update"`, or `"cancel"`, omitting `session_id` to target itself. The parent supplies the child's session ID. Updates accept `cron_schedule`, `timezone`, and `wake_message`. Cancelling stops future checks but preserves the conversation; ending a turn alone does not stop monitoring. Terminating, archiving, or deleting the child cancels its schedule. Schedule status includes the next run, last result, and any wake-up error, and is also included in task status for resume-mode tasks.

The existing `schedule_mode: "spawn"` remains the default: `at_schedule` launches once later, and `cron_schedule` launches a fresh child on each tick. Resume mode requires an identified parent and `cron_schedule`; it cannot be combined with `at_schedule`.

## Architecture

nginx fronts the application and desktop. The runtime owns Socket.IO, agents, terminals, scheduling and stateful HTTP. It forwards stateless HTTP to the web service. Agent-local bridges connect to the [shared tools service](docs/SHARED_TOOLS.md). [MCP profiles](docs/MCP_PROFILES.md) control tool exposure.

For development, start with [AGENTS.md](AGENTS.md). The root npm package provides formatting commands. Application dependencies are listed in `requirements.txt`.
