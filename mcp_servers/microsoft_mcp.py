#!/usr/bin/env python3

if __name__ == "__main__" and not __package__:
    from _mcp_common import concurrent_tool
else:
    from mcp_servers._mcp_common import concurrent_tool

import asyncio
import json
from pathlib import Path

import requests
from mcp.server import Server
from mcp.types import Tool, TextContent

from src.services import microsoft365


async def list_tools() -> list[Tool]:
    tools = [
        Tool(
            name="microsoft_status",
            description="Check if Microsoft 365 authentication is configured and working.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="microsoft_mail_list",
            description="List recent emails from inbox.",
            inputSchema={
                "type": "object",
                "properties": {
                    "count": {
                        "type": "integer",
                        "description": "Number of emails to fetch (default 10, max 50)",
                    },
                    "folder": {
                        "type": "string",
                        "description": "Mail folder (default: Inbox)",
                    },
                    "unread_only": {
                        "type": "boolean",
                        "description": "Only show unread emails",
                    },
                },
            },
        ),
        Tool(
            name="microsoft_mail_read",
            description="Read a specific email by ID.",
            inputSchema={
                "type": "object",
                "properties": {
                    "message_id": {
                        "type": "string",
                        "description": "The email message ID",
                    },
                },
                "required": ["message_id"],
            },
        ),
        Tool(
            name="microsoft_mail_attachments_list",
            description="List received-email attachments, including inline images; returns IDs for microsoft_mail_attachment_download. Optional shared mailbox.",
            inputSchema={
                "type": "object",
                "properties": {
                    "message_id": {"type": "string", "description": "Email message ID"},
                    "mailbox": {
                        "type": "string",
                        "description": "Shared mailbox email address; omit for own mailbox",
                    },
                },
                "required": ["message_id"],
            },
        ),
        Tool(
            name="microsoft_mail_attachment_download",
            description="Download file/inline-image/Outlook-item attachment to private temp storage; returns path. No cloud references. Retained until explicit deletion or temp cleanup.",
            inputSchema={
                "type": "object",
                "properties": {
                    "message_id": {"type": "string", "description": "Email message ID"},
                    "attachment_id": {
                        "type": "string",
                        "description": "Attachment ID from microsoft_mail_attachments_list",
                    },
                    "mailbox": {
                        "type": "string",
                        "description": "Shared mailbox email address; omit for own mailbox",
                    },
                },
                "required": ["message_id", "attachment_id"],
            },
        ),
        Tool(
            name="microsoft_mail_send",
            description="Send email with optional local-file attachment.",
            inputSchema={
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "Recipient email address"},
                    "subject": {"type": "string", "description": "Email subject"},
                    "body": {
                        "type": "string",
                        "description": "Email body (plain text or HTML if html=true)",
                    },
                    "html": {
                        "type": "boolean",
                        "description": "Send body as HTML (default: false)",
                    },
                    "attachment_path": {
                        "type": "string",
                        "description": "Local file path to attach (optional)",
                    },
                },
                "required": ["to", "subject", "body"],
            },
        ),
        Tool(
            name="microsoft_calendar_list",
            description="List upcoming calendar events.",
            inputSchema={
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "description": "Number of days ahead to look (default 7)",
                    },
                    "count": {
                        "type": "integer",
                        "description": "Max events to return (default 20)",
                    },
                },
            },
        ),
        Tool(
            name="microsoft_calendar_create",
            description="Create a calendar event.",
            inputSchema={
                "type": "object",
                "properties": {
                    "subject": {"type": "string", "description": "Event subject"},
                    "start": {
                        "type": "string",
                        "description": "Start time in ISO 8601 format (e.g. 2026-03-25T09:00:00)",
                    },
                    "end": {
                        "type": "string",
                        "description": "End time in ISO 8601 format",
                    },
                    "body": {
                        "type": "string",
                        "description": "Event body/description (optional)",
                    },
                    "attendees": {
                        "type": "string",
                        "description": "Comma-separated email addresses of attendees (optional)",
                    },
                    "timezone": {
                        "type": "string",
                        "description": "Timezone (default: America/Los_Angeles)",
                    },
                    "recurrence": {
                        "type": "string",
                        "description": "Recurrence pattern: 'daily', 'weekly', 'monthly', 'yearly', or 'weekdays' (Mon-Fri). Optionally add interval e.g. 'weekly:2' for every 2 weeks.",
                    },
                    "recurrence_end": {
                        "type": "string",
                        "description": "Recurrence end date in YYYY-MM-DD format. Required if recurrence is set.",
                    },
                },
                "required": ["subject", "start", "end"],
            },
        ),
        Tool(
            name="microsoft_calendar_update",
            description="Update calendar event; supply changed fields only.",
            inputSchema={
                "type": "object",
                "properties": {
                    "event_id": {
                        "type": "string",
                        "description": "The event ID to update",
                    },
                    "subject": {"type": "string", "description": "New event subject"},
                    "start": {
                        "type": "string",
                        "description": "New start time in ISO 8601 format",
                    },
                    "end": {
                        "type": "string",
                        "description": "New end time in ISO 8601 format",
                    },
                    "body": {
                        "type": "string",
                        "description": "New event body/description",
                    },
                    "attendees": {
                        "type": "string",
                        "description": "Comma-separated email addresses of attendees",
                    },
                    "timezone": {
                        "type": "string",
                        "description": "Timezone (default: America/Los_Angeles)",
                    },
                },
                "required": ["event_id"],
            },
        ),
        Tool(
            name="microsoft_calendar_delete",
            description="Delete a calendar event.",
            inputSchema={
                "type": "object",
                "properties": {
                    "event_id": {
                        "type": "string",
                        "description": "The event ID to delete",
                    },
                },
                "required": ["event_id"],
            },
        ),
        Tool(
            name="microsoft_calendar_get",
            description="Read full calendar-event details by ID.",
            inputSchema={
                "type": "object",
                "properties": {
                    "event_id": {
                        "type": "string",
                        "description": "The event ID to retrieve",
                    },
                },
                "required": ["event_id"],
            },
        ),
        Tool(
            name="microsoft_mail_reply",
            description="Reply to an email in the same conversation thread.",
            inputSchema={
                "type": "object",
                "properties": {
                    "message_id": {
                        "type": "string",
                        "description": "The message ID to reply to",
                    },
                    "body": {
                        "type": "string",
                        "description": "Reply body (plain text)",
                    },
                },
                "required": ["message_id", "body"],
            },
        ),
        Tool(
            name="microsoft_mail_search",
            description="Search emails by keyword across subject, body, and sender.",
            inputSchema={
                "type": "object",
                "properties": {
                    "search": {"type": "string", "description": "Search query string"},
                    "count": {
                        "type": "integer",
                        "description": "Max results to return (default 10, max 50)",
                    },
                },
                "required": ["search"],
            },
        ),
        Tool(
            name="microsoft_calendars_list",
            description="List available own/shared/delegated calendars.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="microsoft_calendar_shared_events",
            description="List upcoming own/shared calendar events by calendar ID.",
            inputSchema={
                "type": "object",
                "properties": {
                    "microsoft_calendar_id": {
                        "type": "string",
                        "description": "Calendar ID (get from microsoft_calendars_list)",
                    },
                    "days": {
                        "type": "integer",
                        "description": "Days ahead to look (default 7)",
                    },
                    "count": {
                        "type": "integer",
                        "description": "Max events (default 20)",
                    },
                },
                "required": ["microsoft_calendar_id"],
            },
        ),
        Tool(
            name="microsoft_shared_mailbox_list",
            description="List recent emails from a shared mailbox.",
            inputSchema={
                "type": "object",
                "properties": {
                    "mailbox": {
                        "type": "string",
                        "description": "Shared mailbox email address",
                    },
                    "count": {
                        "type": "integer",
                        "description": "Number of emails (default 10, max 50)",
                    },
                    "folder": {
                        "type": "string",
                        "description": "Mail folder (default: Inbox)",
                    },
                },
                "required": ["mailbox"],
            },
        ),
        Tool(
            name="microsoft_shared_mailbox_send",
            description="Send an email from a shared mailbox.",
            inputSchema={
                "type": "object",
                "properties": {
                    "mailbox": {
                        "type": "string",
                        "description": "Shared mailbox email address (send as)",
                    },
                    "to": {"type": "string", "description": "Recipient email address"},
                    "subject": {"type": "string", "description": "Email subject"},
                    "body": {
                        "type": "string",
                        "description": "Email body (plain text)",
                    },
                },
                "required": ["mailbox", "to", "subject", "body"],
            },
        ),
        Tool(
            name="microsoft_contacts_list",
            description="List contacts from the user's address book.",
            inputSchema={
                "type": "object",
                "properties": {
                    "count": {
                        "type": "integer",
                        "description": "Max contacts to return (default 20)",
                    },
                    "search": {
                        "type": "string",
                        "description": "Search by name or email (optional)",
                    },
                },
            },
        ),
        Tool(
            name="microsoft_contact_create",
            description="Create a new contact.",
            inputSchema={
                "type": "object",
                "properties": {
                    "given_name": {"type": "string", "description": "First name"},
                    "surname": {"type": "string", "description": "Last name"},
                    "email": {"type": "string", "description": "Email address"},
                    "phone": {
                        "type": "string",
                        "description": "Phone number (optional)",
                    },
                    "company": {
                        "type": "string",
                        "description": "Company name (optional)",
                    },
                },
                "required": ["given_name", "email"],
            },
        ),
        Tool(
            name="microsoft_contact_delete",
            description="Delete a contact by ID.",
            inputSchema={
                "type": "object",
                "properties": {
                    "microsoft_contact_id": {
                        "type": "string",
                        "description": "Contact ID to delete",
                    },
                },
                "required": ["microsoft_contact_id"],
            },
        ),
        Tool(
            name="microsoft_task_lists",
            description="List all Microsoft To Do task lists.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="microsoft_tasks_list",
            description="List tasks in a specific To Do task list.",
            inputSchema={
                "type": "object",
                "properties": {
                    "list_id": {"type": "string", "description": "Task list ID"},
                    "count": {
                        "type": "integer",
                        "description": "Max tasks (default 20)",
                    },
                    "include_completed": {
                        "type": "boolean",
                        "description": "Include completed tasks (default false)",
                    },
                },
                "required": ["list_id"],
            },
        ),
        Tool(
            name="microsoft_task_create",
            description="Create a new task in a To Do list.",
            inputSchema={
                "type": "object",
                "properties": {
                    "list_id": {"type": "string", "description": "Task list ID"},
                    "title": {"type": "string", "description": "Task title"},
                    "due_date": {
                        "type": "string",
                        "description": "Due date in YYYY-MM-DD format (optional)",
                    },
                    "body": {
                        "type": "string",
                        "description": "Task notes/body (optional)",
                    },
                },
                "required": ["list_id", "title"],
            },
        ),
        Tool(
            name="microsoft_task_update",
            description="Update task title/status/due date; status='completed' completes it.",
            inputSchema={
                "type": "object",
                "properties": {
                    "list_id": {"type": "string", "description": "Task list ID"},
                    "microsoft_task_id": {"type": "string", "description": "Task ID"},
                    "title": {"type": "string", "description": "New title (optional)"},
                    "status": {
                        "type": "string",
                        "description": "Status: 'notStarted', 'inProgress', 'completed'",
                    },
                    "due_date": {
                        "type": "string",
                        "description": "Due date YYYY-MM-DD (optional)",
                    },
                    "body": {
                        "type": "string",
                        "description": "Task notes/body (optional)",
                    },
                },
                "required": ["list_id", "microsoft_task_id"],
            },
        ),
        Tool(
            name="microsoft_task_delete",
            description="Delete a task from a To Do list.",
            inputSchema={
                "type": "object",
                "properties": {
                    "list_id": {"type": "string", "description": "Task list ID"},
                    "microsoft_task_id": {"type": "string", "description": "Task ID"},
                },
                "required": ["list_id", "microsoft_task_id"],
            },
        ),
        Tool(
            name="onenote_notebooks_list",
            description="List OneNote notebooks.",
            inputSchema={"type": "object", "properties": {}},
        ),
        Tool(
            name="onenote_notebook_create",
            description="Create a new OneNote notebook.",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Notebook display name"},
                },
                "required": ["name"],
            },
        ),
        Tool(
            name="onenote_sections",
            description="List sections in a OneNote notebook.",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook_id": {"type": "string", "description": "Notebook ID"},
                },
                "required": ["notebook_id"],
            },
        ),
        Tool(
            name="onenote_section_create",
            description="Create a new section in a OneNote notebook.",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook_id": {"type": "string", "description": "Notebook ID"},
                    "name": {"type": "string", "description": "Section name"},
                },
                "required": ["notebook_id", "name"],
            },
        ),
        Tool(
            name="onenote_pages",
            description="List pages in a OneNote section.",
            inputSchema={
                "type": "object",
                "properties": {
                    "section_id": {"type": "string", "description": "Section ID"},
                    "count": {
                        "type": "integer",
                        "description": "Max pages (default 20)",
                    },
                },
                "required": ["section_id"],
            },
        ),
        Tool(
            name="onenote_page_read",
            description="Read the content of a OneNote page.",
            inputSchema={
                "type": "object",
                "properties": {
                    "page_id": {"type": "string", "description": "Page ID"},
                },
                "required": ["page_id"],
            },
        ),
        Tool(
            name="onenote_page_create",
            description="Create a new page in a OneNote section.",
            inputSchema={
                "type": "object",
                "properties": {
                    "section_id": {"type": "string", "description": "Section ID"},
                    "title": {"type": "string", "description": "Page title"},
                    "content": {
                        "type": "string",
                        "description": "Page content (plain text, will be wrapped in HTML)",
                    },
                },
                "required": ["section_id", "title", "content"],
            },
        ),
        Tool(
            name="onenote_notebook_delete",
            description="Delete a OneNote notebook.",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook_id": {"type": "string", "description": "Notebook ID"},
                },
                "required": ["notebook_id"],
            },
        ),
        Tool(
            name="onenote_section_delete",
            description="Delete a section from a OneNote notebook.",
            inputSchema={
                "type": "object",
                "properties": {
                    "section_id": {"type": "string", "description": "Section ID"},
                },
                "required": ["section_id"],
            },
        ),
        Tool(
            name="onenote_page_delete",
            description="Delete a page from a OneNote section.",
            inputSchema={
                "type": "object",
                "properties": {
                    "page_id": {"type": "string", "description": "Page ID"},
                },
                "required": ["page_id"],
            },
        ),
        Tool(
            name="onedrive_files_list",
            description="List files and folders in OneDrive. Omit path for root.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Folder path (e.g. '/Documents'). Omit for root.",
                    },
                    "count": {
                        "type": "integer",
                        "description": "Max items (default 20)",
                    },
                },
            },
        ),
        Tool(
            name="onedrive_file_read",
            description="Read OneDrive file: text content or download URL for non-text.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path in OneDrive (e.g. '/Documents/notes.txt')",
                    },
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="onedrive_file_upload",
            description="Upload/create OneDrive file, <=4MB: content for text OR local_path for binary.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Destination path in OneDrive (e.g. '/Documents/notes.txt')",
                    },
                    "content": {
                        "type": "string",
                        "description": "File content as text (for text files)",
                    },
                    "local_path": {
                        "type": "string",
                        "description": "Local file path to upload (for binary files like images, PDFs)",
                    },
                },
                "required": ["path"],
            },
        ),
        Tool(
            name="onedrive_file_delete",
            description="Delete a file or folder from OneDrive.",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path to delete (e.g. '/Documents/old.txt')",
                    },
                },
                "required": ["path"],
            },
        ),
    ]

    for tool in tools:
        tool.inputSchema.setdefault("properties", {})["connector"] = {
            "type": "string",
            "minLength": 1,
            "maxLength": 40,
            "default": "default",
            "description": "Exact Microsoft connector name from Settings. Omit for default. Never substitute another name when locked.",
        }
    return tools


def named_request(name, arguments):
    from src.services.service_boundary import runtime_url

    with requests.Session() as client:
        client.trust_env = False
        response = client.post(
            runtime_url() + "/api/runtime/microsoft365",
            headers={"X-API-Key": Path("/tmp/fernando-api-key").read_text().strip()},
            json={"name": name, "arguments": arguments},
            timeout=120,
            allow_redirects=False,
        )
        response.raise_for_status()
        return response.json()


async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    result = await asyncio.to_thread(named_request, name, arguments)
    return [TextContent(type="text", text=json.dumps(result, indent=2))]


async def create_app():
    tools = await list_tools()
    names = {tool.name for tool in tools}
    app = Server("microsoft")

    @app.list_tools()
    async def exposed_tools():
        return tools

    @concurrent_tool(app)
    async def exposed_call(name, arguments):
        if name not in names:
            raise ValueError(f"Tool unavailable in microsoft: {name}")
        return await call_tool(name, arguments)

    return app


async def main():
    from mcp.server.stdio import stdio_server

    app = await create_app()
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
