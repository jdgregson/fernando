import os
_REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MCP_DIR = os.path.join(_REPO_DIR, "mcp_servers")

# Registry of Fernando-bundled MCP servers.
# "default_enabled" means setup will enable them on fresh install.
BUNDLED_SERVERS = {
    "fernando-tools": {
        "description": "Shared tool discovery, schema lookup, execution and backend status",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "tools_bridge.py")],
        "default_enabled": False,
    },
    "desktop": {
        "description": "Kasm desktop automation (screenshots, mouse, keyboard, browser)",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "desktop_mcp.py")],
        "default_enabled": True,
    },
    "subagents": {
        "description": "Subagent orchestration (spawn, status, list, terminate)",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "subagents_mcp.py")],
        "default_enabled": True,
    },
    "system": {
        "description": "System & process control (run_command, run_steps, run_daemon, authorize, mutate, reboot)",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "system_mcp.py")],
        "default_enabled": True,
    },
    "web": {
        "description": "Web search & fetch (fetch, brave/bing search, brave answers)",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "web_mcp.py")],
        "default_enabled": True,
    },
    "notes": {
        "description": "SilverBullet notebooks & notes",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "notes_mcp.py")],
        "default_enabled": True,
    },
    "jupyter": {
        "description": "Jupyter integration (list, read, execute, live cell ops)",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "jupyter_mcp.py")],
        "default_enabled": True,
    },
    "automation": {
        "description": "Inbound email automation rules",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "automation_mcp.py")],
        "default_enabled": True,
    },
    "docs": {
        "description": "Document generation (PDF, DOCX)",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "docs_mcp.py")],
        "default_enabled": True,
    },
    "chat": {
        "description": "Chat/session utilities (scheduled resumes, set_chat_name, save_memory, attach_file, live_canvas, conversation search)",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "chat_mcp.py")],
        "default_enabled": True,
    },
    "microsoft-mail": {
        "description": "Microsoft 365 email, attachments and shared mailboxes",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "microsoft_mcp.py"), "--profile", "mail"],
        "default_enabled": True,
    },
    "microsoft-extras": {
        "description": "Microsoft 365 authentication, calendars, contacts, OneDrive, OneNote and To Do",
        "command": "python3",
        "args": [os.path.join(_MCP_DIR, "microsoft_mcp.py"), "--profile", "extras"],
        "default_enabled": False,
    },
    "govee": {
        "description": "Govee smart home device control (lights, sensors)",
        "command": "python3",
        "args": [os.path.expanduser("~/projects/govee-mcp/govee_mcp.py")],
        "default_enabled": False,
    },
}

def list_servers():
    from src.services.context_templates import registered_server_names
    return registered_server_names()


def list_bundled_servers():
    from src.services.context_templates import get_config
    return [{'name': name, 'description': item.get('description', name),
             'enabled': item.get('global', False)}
            for name, item in get_config()['servers'].items() if name != 'fernando-tools']


def set_server_enabled(name, enabled):
    from src.services.context_templates import get_config, save_config
    config = get_config()
    if name not in config['servers']:
        return {'error': f'Unknown server: {name}'}
    config['servers'][name]['global'] = bool(enabled)
    save_config(config)
    return {"ok": True, "name": name, "enabled": enabled}


def list_tools(server=None):
    from src.services.tools_rpc import request
    tools = request('catalog')
    return [tool for tool in tools if server is None or tool['server'] == server]


def call_tool(server_name, tool_name, arguments, session_id=None):
    from src.services.tools_rpc import request
    caller = {'session_id': session_id, 'kind': 'acp'} if session_id else {}
    return request('call_tool', {'name': server_name + '.' + tool_name, 'arguments': arguments}, caller=caller)
