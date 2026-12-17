from mcp.types import Tool
from src.services.memory import MemoryStore


PROJECT = {
    "type": "string",
    "description": "Canonical project name or alias. Omit for global memory; empty names are invalid.",
}
PAGING = {
    "limit": {
        "type": "integer",
        "minimum": 1,
        "maximum": 50,
        "description": "Maximum entries per page, default 10; byte limit also applies.",
    },
    "cursor": {
        "type": "string",
        "description": "Opaque next_cursor from the previous page. Keep other arguments unchanged.",
    },
}
STATUS = {"type": "string", "enum": ["active", "historical", "superseded"]}


def tool(name, description, properties, required=()):
    return Tool(
        name=name,
        description=description,
        inputSchema={
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        },
    )


TOOLS = [
    tool(
        "save_memory",
        "Save exact user-requested memory. Use project for project notes; creates ~/projects/<name>/MEMORY.md if unregistered. Exact retries deduplicate. Consult list_memory_projects first.",
        {
            "memory": {
                "type": "string",
                "description": "Exact memory text, up to 16000 UTF-8 bytes",
            },
            "project": PROJECT,
            "status": STATUS,
        },
        ["memory"],
    ),
    tool(
        "search_memory",
        "Search global and all cataloged project memories, including historical records by default. Returns complete entries with provenance/status and pagination. Follow next_cursor until null.",
        {
            "query": {
                "type": "string",
                "description": "Nonempty case-insensitive substring",
            },
            "project": PROJECT,
            "include_history": {
                "type": "boolean",
                "description": "Include historical/superseded entries, default true",
            },
            **PAGING,
        },
        ["query"],
    ),
    tool(
        "list_memory_projects",
        "List canonical project names, aliases and memory paths. Consult before project work or saving project memories.",
        {},
    ),
    tool(
        "register_memory_project",
        "Register an existing absolute project directory, including repositories outside ~/projects. Existing Markdown is imported losslessly with an original backup. Same name/path updates aliases; never moves files.",
        {
            "project": PROJECT,
            "path": {
                "type": "string",
                "description": "Existing absolute directory, with no symlink components",
            },
            "aliases": {"type": "array", "items": {"type": "string"}},
        },
        ["project", "path"],
    ),
    tool(
        "read_memory",
        "Read complete memory entries and file revision. Omit project for global. Defaults to active entries; use include_history for previous states. Follow next_cursor until null.",
        {
            "project": PROJECT,
            "memory_id": {"type": "string"},
            "include_history": {"type": "boolean"},
            **PAGING,
        },
    ),
    tool(
        "update_memory",
        "Update an entry without changing its ID. Requires current file revision from read/search; stale edits fail. Optional supersedes marks another entry superseded. Old file revisions are privately retained.",
        {
            "project": PROJECT,
            "memory_id": {"type": "string"},
            "expected_revision": {"type": "string"},
            "memory": {"type": "string"},
            "status": STATUS,
            "supersedes": {"type": "string"},
        },
        ["memory_id", "expected_revision"],
    ),
    tool(
        "delete_memory",
        "Remove an entry from its memory file and normal search. Requires current file revision. Private revision backups remain for recovery, outside memory search and steering.",
        {
            "project": PROJECT,
            "memory_id": {"type": "string"},
            "expected_revision": {"type": "string"},
        },
        ["memory_id", "expected_revision"],
    ),
]
NAMES = {item.name for item in TOOLS}


def call(name, arguments, session_id=None):
    store = MemoryStore()
    source = f"chat:{session_id}" if session_id else "local memory tool"
    args = dict(arguments)
    if name == "save_memory":
        return store.save(**args, source=source)
    if name == "search_memory":
        args.setdefault("include_history", True)
        return store.retrieve(**args, search=True)
    if name == "list_memory_projects":
        return store.list_projects()
    if name == "register_memory_project":
        return store.register(**args)
    if "memory_id" in args:
        args["entry_id"] = args.pop("memory_id")
    if name == "read_memory":
        return store.retrieve(**args)
    if name in {"update_memory", "delete_memory"}:
        return store.change(**args, source=source, delete=name == "delete_memory")
    raise ValueError(f"Unknown memory tool: {name}")
