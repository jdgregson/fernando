#!/usr/bin/env python3
from mcp_servers._mcp_common import read_api_key, find_my_session_id, concurrent_tool

import asyncio
import json
import re
import urllib.request

from src.services.subagent_core import (
    create_workspace,
    resolve_context_path,
    write_task_json,
    write_status_json,
    write_instructions,
    write_spawn_script,
    schedule_at,
    schedule_cron,
    get_subagent_status,
    list_subagents,
)
from mcp.server import Server
from mcp.types import Tool, TextContent


app = Server("subagents")


def create_subagent(
    task_id,
    task,
    additional_context="",
    context_path=None,
    at_schedule=None,
    cron_schedule=None,
    model=None,
    group_id=None,
    parent_session_id=None,
    schedule_mode=None,
    schedule_timezone="America/Los_Angeles",
    wake_message=None,
    backend=None,
    profile_id=None,
):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", task_id):
        return {
            "error": "task_id must contain 1 to 160 letters, digits, underscores or hyphens"
        }
    from src.services.provider_profiles import launch_selection
    from src.services.providers import get_provider

    selection = launch_selection(profile_id, model, backend, "subagent")
    backend, model, profile_id = (
        selection["backend"],
        selection["model"],
        selection["profile_id"],
    )
    provider = get_provider(backend)
    if backend == "claude-code":
        provider.validate_start(profile_id)
    else:
        provider.validate_start()
    if at_schedule and cron_schedule:
        return {"error": "at_schedule and cron_schedule are mutually exclusive"}
    if schedule_mode is None:
        schedule_mode = "resume" if cron_schedule else "spawn"
    if schedule_mode not in ("spawn", "resume"):
        return {"error": "Unknown schedule_mode"}
    if schedule_mode == "resume":
        if not cron_schedule or at_schedule or not parent_session_id:
            return {
                "error": "Resume mode requires cron_schedule and an identified parent session"
            }
        from src.services.subagent_schedules import DEFAULT_MESSAGE, validate_schedule

        if wake_message is None:
            wake_message = DEFAULT_MESSAGE
        try:
            validate_schedule(cron_schedule, schedule_timezone, wake_message)
        except ValueError as error:
            return {"error": str(error)}
        additional_context += '\nThis is a recurring resume subagent. Start the task now. Future scheduled checks resume this same conversation. End each check normally while monitoring is ongoing. When finished, use manage_subagent_schedule(action="cancel") to stop your own schedule, then message_parent with the result. Do not create cron entries or replacement agents.'
    if not group_id and parent_session_id:
        try:
            from src.services.groups import get_session_groups

            session_groups = get_session_groups()
            parent_key = "chat:" + parent_session_id
            parent_group = session_groups.get(parent_key)
            if parent_group:
                group_id = parent_group
        except (OSError, ValueError) as error:
            import logging

            logging.getLogger(__name__).warning(
                "Cannot load parent group: %s", type(error).__name__
            )

    task_id, workspace = create_workspace(task_id)
    if cron_schedule and schedule_mode == "spawn":
        additional_context += f'\nThis task creates a fresh worker on every cron tick. Task ID: {task_id}. When monitoring is complete, call manage_subagent_schedule(action="cancel", task_id="{task_id}") and verify enabled=false before reporting to your parent. Ending this turn does not stop future workers.'
    context_file = resolve_context_path(context_path)
    session_name = f"subagent-{task_id}"

    schedule = at_schedule or cron_schedule
    write_task_json(
        workspace, task_id, task, context_file, additional_context, schedule=schedule
    )
    from src.services.subagent_core import schedule_guard, read_task, save_task

    with schedule_guard():
        task_data = read_task(task_id)
        task_data.update(
            parent_session_id=parent_session_id,
            schedule_mode=schedule_mode,
            cron_schedule=cron_schedule,
            schedule_enabled=bool(schedule),
        )
        save_task(task_id, task_data)
    write_status_json(workspace, scheduled=bool(schedule))
    instructions_file = write_instructions(
        workspace, task_id, task, context_file, additional_context
    )
    if schedule_mode == "spawn":
        script_path = write_spawn_script(
            workspace,
            session_name,
            instructions_file,
            model,
            group_id,
            parent_session_id,
            backend,
            profile_id,
        )

    if at_schedule:
        try:
            schedule_at(script_path, at_schedule)
        except RuntimeError as error:
            return {"error": str(error)}
        return {
            "task_id": task_id,
            "session_name": session_name,
            "workspace": workspace,
            "scheduled_at": at_schedule,
        }

    if cron_schedule and schedule_mode == "spawn":
        schedule_cron(script_path, cron_schedule)
        return {
            "task_id": task_id,
            "session_name": session_name,
            "workspace": workspace,
            "cron": cron_schedule,
            "schedule_mode": "spawn",
            "cancel": {
                "tool": "manage_subagent_schedule",
                "action": "cancel",
                "task_id": task_id,
            },
        }

    prompt = f"Read the instructions from {instructions_file} and execute the task described there."
    api_key = read_api_key()
    payload = {
        "task": prompt,
        "name": session_name,
        "backend": backend,
        "profile_id": profile_id,
    }
    if schedule_mode == "resume":
        payload.update(
            schedule_mode="resume",
            cron_schedule=cron_schedule,
            schedule_timezone=schedule_timezone,
            wake_message=wake_message,
        )
    if model:
        payload["model"] = model
    if group_id:
        payload["group_id"] = group_id
    if parent_session_id:
        payload["parent_session_id"] = parent_session_id
    req = urllib.request.Request(
        "http://localhost:5000/api/spawn_subagent",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": api_key},
    )
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        result = json.loads(resp.read())
        result["task_id"] = task_id
        result["workspace"] = workspace
        if result.get("session_id"):
            with schedule_guard():
                task_data = read_task(task_id)
                task_data.update(
                    session_id=result["session_id"], schedule_mode=schedule_mode
                )
                save_task(task_id, task_data)
        if schedule_mode == "resume":
            result.update(
                schedule_mode="resume",
                cron_schedule=cron_schedule,
                timezone=schedule_timezone,
            )
            if not result.get("schedule"):
                result["error"] = (
                    "The running Fernando server did not register a resume schedule. Restart Fernando to activate this feature. The returned session exists but has no recurring schedule."
                )
        return result
    except Exception as e:
        return {"error": str(e), "task_id": task_id, "workspace": workspace}


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="spawn_subagent",
            description="For a project manager this launches an independent ACP chat in the same group, immediate only, using the chat default. Otherwise spawn now or scheduled; use instead of writing cron. Recurring default resume starts one child now, then wakes that conversation, skipping busy checks. Fresh children require schedule_mode='spawn'. Manage either mode with manage_subagent_schedule; cancel when monitoring ends. Ending a turn does NOT cancel recurrence.",
            inputSchema={
                "type": "object",
                "properties": {
                    "task_id": {
                        "type": "string",
                        "description": "Unique identifier for this task (e.g., 'research-aws-pricing', 'debug-issue-123')",
                    },
                    "task": {
                        "type": "string",
                        "description": "The task description for the subagent",
                    },
                    "additional_context": {
                        "type": "string",
                        "description": "Optional additional context or instructions",
                    },
                    "context_path": {
                        "type": "string",
                        "description": "Optional path to a context file that will be read at task start and updated with progress. File will be created if it doesn't exist.",
                    },
                    "at_schedule": {
                        "type": "string",
                        "description": "Run at specific time using 'at' command (e.g., '14:30', 'now + 1 hour'). Mutually exclusive with cron_schedule.",
                    },
                    "cron_schedule": {
                        "type": "string",
                        "description": "Run on cron schedule (e.g., '*/5 * * * *' for every 5 minutes, '0 * * * *' for hourly). Mutually exclusive with at_schedule.",
                    },
                    "schedule_mode": {
                        "type": "string",
                        "enum": ["spawn", "resume"],
                        "description": "With cron_schedule, defaults to resume, reusing one child. Explicit spawn creates a fresh agent each tick. Without cron_schedule, defaults to a single spawn.",
                    },
                    "schedule_timezone": {
                        "type": "string",
                        "default": "America/Los_Angeles",
                        "description": "IANA timezone for resume schedules, including daylight-saving transitions.",
                    },
                    "wake_message": {
                        "type": "string",
                        "description": "Optional recurring check instructions for resume mode. The original task and history remain in the same session.",
                    },
                    "model": {
                        "type": "string",
                        "description": "Model ID for the selected account. Omit to use its saved default model.",
                    },
                    "backend": {
                        "type": "string",
                        "enum": ["kiro", "opencode", "claude-code"],
                        "description": "Optional runtime constraint. Must match the selected account. Omit to derive it from the account.",
                    },
                    "profile_id": {
                        "type": "string",
                        "description": "Saved account ID from list_agent_accounts. Omit to use the Subagents default account.",
                    },
                    "group_id": {
                        "type": "string",
                        "description": "Optional target group ID (not a group name). If omitted or empty, inherits the calling agent's group when its parent session is identified. Pass another existing group ID to explicitly target a different group. If the caller cannot be identified or has no group, the subagent will be ungrouped.",
                    },
                },
                "required": ["task_id", "task"],
            },
        ),
        Tool(
            name="list_agent_accounts",
            description="List saved agent accounts, their default models, and default accounts for ACP chats, subagents and Jobs. Pass profile_id to list models for one account.",
            inputSchema={
                "type": "object",
                "properties": {"profile_id": {"type": "string"}},
                "additionalProperties": False,
            },
        ),
        Tool(
            name="manage_subagent_schedule",
            description="Manage recurring resume/spawn schedules. No ID: own originating schedule; session_id: child; task_id: scheduled task. Cancel stops future runs, not active workers; verify enabled=false before declaring monitoring complete. Unknown schedule errors. Spawn supports cron_schedule updates; timezone/wake_message require resume.",
            inputSchema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["get", "update", "cancel"]},
                    "session_id": {"type": "string"},
                    "task_id": {
                        "type": "string",
                        "description": "Scheduled task ID; mutually exclusive with session_id",
                    },
                    "cron_schedule": {"type": "string"},
                    "timezone": {
                        "type": "string",
                        "description": "IANA timezone for the updated schedule",
                    },
                    "wake_message": {"type": "string"},
                },
                "required": ["action"],
            },
        ),
        Tool(
            name="get_subagent_status",
            description="Check the status and progress of a subagent task",
            inputSchema={
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "The task ID to check"}
                },
                "required": ["task_id"],
            },
        ),
        Tool(
            name="list_subagents",
            description="List subagent tasks and status. Project managers see all other active and sleeping ACP chats in their group, with session IDs for message_child.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="terminate_subagent",
            description="Cancel originating schedule, then terminate. task_id targets its active workers; session ID targets that worker. Both stop future scheduled runs.",
            inputSchema={
                "type": "object",
                "properties": {
                    "task_id": {
                        "type": "string",
                        "description": "The task ID or session ID to terminate",
                    }
                },
                "required": ["task_id"],
            },
        ),
        Tool(
            name="message_parent",
            description="Report to your parent, or for independent group chats, your current project manager. Does not end your turn.",
            inputSchema={
                "type": "object",
                "properties": {
                    "message": {
                        "type": "string",
                        "description": "The message to send to your parent agent",
                    },
                    "project_manager": {
                        "type": "boolean",
                        "description": "If you also have a direct parent, set true to address the current project manager instead.",
                    },
                },
                "required": ["message"],
            },
        ),
        Tool(
            name="message_child",
            description="Message your child or, as project manager, any other ACP chat in your group. Wakes sleeping chats, queues when busy. Recipients use read_parent_messages.",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "The session ID of the child to message (8-character hex ID)",
                    },
                    "message": {
                        "type": "string",
                        "description": "The message to send to the child agent",
                    },
                },
                "required": ["session_id", "message"],
            },
        ),
        Tool(
            name="read_child_messages",
            description="Read unread child messages with sender IDs/timestamps/content; marks them read.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="read_parent_messages",
            description="Consume queued parent messages in order while working or after a parent message. Removes consumed messages only; leaves user/other senders untouched.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="sleep_subagent",
            description="Unload your child from memory; preserves its session for waking. Rejects non-children.",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "The session ID of the subagent to sleep (8-character hex ID)",
                    },
                },
                "required": ["session_id"],
            },
        ),
        Tool(
            name="wake_subagent",
            description="Reload your sleeping child; blocks until ready. Rejects non-children.",
            inputSchema={
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "The session ID of the subagent to wake (8-character hex ID)",
                    },
                },
                "required": ["session_id"],
            },
        ),
    ]


@concurrent_tool(app)
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    from src.services import groups

    if name in ("list_subagents", "spawn_subagent") and groups.managed_group(
        find_my_session_id()
    ):
        actor = find_my_session_id(require_acp=True)
        req = urllib.request.Request(
            "http://localhost:5000/api/acp/project_chat",
            data=json.dumps({**arguments, "actor": actor, "action": name}).encode(),
            headers={"Content-Type": "application/json", "X-API-Key": read_api_key()},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                result = json.load(response)
        except urllib.error.HTTPError as error:
            result = json.load(error)
        return [TextContent(type="text", text=json.dumps(result))]
    if name == "list_agent_accounts":
        from src.services.provider_profiles import public_profiles, models

        result = (
            models(arguments["profile_id"])
            if arguments.get("profile_id")
            else public_profiles()
        )
        return [TextContent(type="text", text=json.dumps(result))]
    if name == "spawn_subagent":
        my_session = find_my_session_id()
        if my_session:
            from src.services.acp import get_parent
            from src.services.settings import get as get_setting

            if get_parent(my_session) and not get_setting("subagents_can_spawn"):
                return [
                    TextContent(
                        type="text",
                        text=json.dumps(
                            {
                                "error": "Subagents cannot spawn other subagents (subagents_can_spawn setting is disabled)"
                            }
                        ),
                    )
                ]
        result = create_subagent(
            arguments["task_id"],
            arguments["task"],
            arguments.get("additional_context", ""),
            arguments.get("context_path"),
            arguments.get("at_schedule"),
            arguments.get("cron_schedule"),
            arguments.get("model"),
            arguments.get("group_id"),
            parent_session_id=my_session,
            schedule_mode=arguments.get("schedule_mode"),
            schedule_timezone=arguments.get("schedule_timezone", "America/Los_Angeles"),
            wake_message=arguments.get("wake_message"),
            backend=arguments.get("backend"),
            profile_id=arguments.get("profile_id"),
        )
    elif name == "manage_subagent_schedule":
        my_session = find_my_session_id()
        if not my_session:
            result = {"error": "Could not determine your session ID"}
        else:
            payload = {
                key: arguments[key]
                for key in (
                    "action",
                    "session_id",
                    "task_id",
                    "cron_schedule",
                    "timezone",
                    "wake_message",
                )
                if key in arguments
            }
            payload["actor_session_id"] = my_session
            req = urllib.request.Request(
                "http://localhost:5000/api/acp/subagent_schedule",
                data=json.dumps(payload).encode(),
                headers={
                    "Content-Type": "application/json",
                    "X-API-Key": read_api_key(),
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as response:
                    result = json.load(response)
            except urllib.error.HTTPError as error:
                result = json.loads(error.read())
    elif name == "get_subagent_status":
        result = get_subagent_status(arguments["task_id"])
    elif name == "list_subagents":
        result = list_subagents()
    elif name == "terminate_subagent":
        actor = find_my_session_id()
        if not actor:
            return [
                TextContent(
                    type="text",
                    text=json.dumps({"error": "Could not determine your session ID"}),
                )
            ]
        api_key = read_api_key()
        req = urllib.request.Request(
            "http://localhost:5000/api/acp/terminate",
            data=json.dumps(
                {"task_id": arguments["task_id"], "actor_session_id": actor}
            ).encode(),
            headers={"Content-Type": "application/json", "X-API-Key": api_key},
        )
        try:
            resp = urllib.request.urlopen(req, timeout=10)
            result = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode() if e.fp else ""
            try:
                result = json.loads(body)
            except (json.JSONDecodeError, ValueError):
                result = {"error": f"HTTP {e.code}: {body}"}
        except Exception as e:
            result = {"error": str(e)}
    elif name == "message_parent":
        my_session = find_my_session_id()
        if not my_session:
            result = {"error": "Could not determine your session ID"}
        else:
            req = urllib.request.Request(
                "http://localhost:5000/api/acp/child_messages",
                data=json.dumps(
                    {
                        "session_id": my_session,
                        "message": arguments["message"],
                        "project_manager": arguments.get("project_manager") is True,
                    }
                ).encode(),
                headers={
                    "Content-Type": "application/json",
                    "X-API-Key": read_api_key(),
                },
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                result = json.load(response)
    elif name == "message_child":
        my_session = find_my_session_id()
        if not my_session:
            result = {"error": "Could not determine your session ID"}
        else:
            from src.services.acp import message_parents

            child_id = arguments["session_id"]
            if my_session not in message_parents(child_id):
                result = {"error": f"Session {child_id} is not your child"}
            else:
                api_key = read_api_key()
                req = urllib.request.Request(
                    "http://localhost:5000/api/acp/agent_message",
                    data=json.dumps(
                        {
                            "session_id": child_id,
                            "from_session": my_session,
                            "message": arguments["message"],
                        }
                    ).encode(),
                    headers={"Content-Type": "application/json", "X-API-Key": api_key},
                )
                try:
                    resp = urllib.request.urlopen(req, timeout=10)
                    result = json.loads(resp.read())
                    if result.get("ok"):
                        result["child_session"] = child_id
                except urllib.error.HTTPError as e:
                    body = e.read().decode() if e.fp else ""
                    try:
                        err_result = json.loads(body)
                    except (json.JSONDecodeError, ValueError):
                        err_result = {"error": body}
                    if e.code == 503 and "not ready" in err_result.get("error", ""):
                        wake_req = urllib.request.Request(
                            "http://localhost:5000/api/acp/wake",
                            data=json.dumps(
                                {"session_id": child_id, "wait": True}
                            ).encode(),
                            headers={
                                "Content-Type": "application/json",
                                "X-API-Key": api_key,
                            },
                        )
                        try:
                            urllib.request.urlopen(wake_req, timeout=120)
                            retry_req = urllib.request.Request(
                                "http://localhost:5000/api/acp/agent_message",
                                data=json.dumps(
                                    {
                                        "session_id": child_id,
                                        "from_session": my_session,
                                        "message": arguments["message"],
                                    }
                                ).encode(),
                                headers={
                                    "Content-Type": "application/json",
                                    "X-API-Key": api_key,
                                },
                            )
                            resp = urllib.request.urlopen(retry_req, timeout=10)
                            result = json.loads(resp.read())
                            if result.get("ok"):
                                result["child_session"] = child_id
                                result["woke_agent"] = True
                        except Exception as wake_err:
                            result = {"error": f"Failed to wake agent: {wake_err}"}
                    else:
                        result = err_result
                except Exception as e:
                    result = {"error": str(e)}
    elif name in ("read_child_messages", "read_parent_messages"):
        my_session = find_my_session_id()
        if not my_session:
            result = {"error": "Could not determine your session ID"}
        else:
            route = (
                "child_messages" if name == "read_child_messages" else "parent_messages"
            )
            req = urllib.request.Request(
                f"http://localhost:5000/api/acp/{route}/read",
                data=json.dumps({"session_id": my_session}).encode(),
                headers={
                    "Content-Type": "application/json",
                    "X-API-Key": read_api_key(),
                },
            )
            with urllib.request.urlopen(req, timeout=10) as response:
                result = json.load(response)
    elif name == "sleep_subagent":
        my_session = find_my_session_id()
        if not my_session:
            result = {"error": "Could not determine your session ID"}
        else:
            from src.services.acp import is_child_of

            child_id = arguments["session_id"]
            if not is_child_of(child_id, my_session):
                result = {"error": f"Session {child_id} is not your child"}
            else:
                api_key = read_api_key()
                req = urllib.request.Request(
                    "http://localhost:5000/api/acp/sleep",
                    data=json.dumps({"session_id": child_id}).encode(),
                    headers={"Content-Type": "application/json", "X-API-Key": api_key},
                )
                try:
                    resp = urllib.request.urlopen(req, timeout=10)
                    result = json.loads(resp.read())
                    if result.get("ok"):
                        result["child_session"] = child_id
                except urllib.error.HTTPError as e:
                    body = e.read().decode() if e.fp else ""
                    try:
                        result = json.loads(body)
                    except (json.JSONDecodeError, ValueError):
                        result = {"error": f"HTTP {e.code}: {body}"}
                except Exception as e:
                    result = {"error": str(e)}
    elif name == "wake_subagent":
        my_session = find_my_session_id()
        if not my_session:
            result = {"error": "Could not determine your session ID"}
        else:
            from src.services.acp import is_child_of

            child_id = arguments["session_id"]
            if not is_child_of(child_id, my_session):
                result = {"error": f"Session {child_id} is not your child"}
            else:
                api_key = read_api_key()
                req = urllib.request.Request(
                    "http://localhost:5000/api/acp/wake",
                    data=json.dumps({"session_id": child_id, "wait": True}).encode(),
                    headers={"Content-Type": "application/json", "X-API-Key": api_key},
                )
                try:
                    resp = urllib.request.urlopen(req, timeout=120)
                    result = json.loads(resp.read())
                    if result.get("ok"):
                        result["child_session"] = child_id
                except urllib.error.HTTPError as e:
                    body = e.read().decode() if e.fp else ""
                    try:
                        result = json.loads(body)
                    except (json.JSONDecodeError, ValueError):
                        result = {"error": f"HTTP {e.code}: {body}"}
                except Exception as e:
                    result = {"error": str(e)}
    else:
        return [TextContent(type="text", text=f"Unknown tool: {name}")]
    return [TextContent(type="text", text=json.dumps(result, indent=2))]


async def main():
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
