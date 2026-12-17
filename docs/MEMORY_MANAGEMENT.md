# Memory management

## Scope and discovery

Global memory contains user-requested personal facts, preferences and cross-project rules. Project memory contains project-specific knowledge and handoffs. Project memories are not automatically injected into unrelated chats.

Use `list_memory_projects` to discover canonical names, aliases and paths. Project lookup is case-insensitive. Unknown projects are errors on reads; saving to a new name creates `~/projects/<name>/MEMORY.md`. Empty names, traversal, punctuation outside letters/digits/hyphens/underscores, and case-colliding directories are rejected.

The catalog is stored in `data/memory/catalog.json`. Initial discovery registers immediate `~/projects/*/MEMORY.md` files and the Fernando repository. Register other repositories, nested projects, or remote-project documentation directories explicitly with `register_memory_project`. Registration requires an existing absolute local directory. Registering the same name and path updates its aliases; changing the registered path is rejected. Aliases cannot collide with another canonical name or alias. `global` is reserved.

The catalog deliberately avoids recursively scanning the filesystem. All memory search means global memory plus every registered project, including registered paths outside `~/projects`. Unregistered files are not included.

## Reading and searching

- `read_memory`: reads global memory when project is omitted, otherwise the selected project. Active entries are returned by default. Supply `include_history=true` for historical and superseded entries, or `memory_id` to select an entry.
- `search_memory`: case-insensitive substring search over complete entry text. Omitted project searches global and every registered project. Historical and superseded entries are included by default. Empty queries are rejected; use read to browse.
- Results contain complete text, ID, status, creation/update timestamps, source provenance, supersession link, project, path and current file revision.
- Results are paginated by entry count and encoded size. Follow `next_cursor` until null with the same query and filters. A concurrent memory change invalidates the cursor instead of silently skipping or duplicating results.

Historical records describe earlier state. A preserved connection ID, deployment result, instruction or unfinished task does not establish its current validity. Consult active notes, later records and the actual project.

## Saving and maintenance

`save_memory` preserves exact text, including whitespace and multiline Markdown. Text is limited to 16,000 UTF-8 bytes per entry. NUL and carriage returns are rejected; use LF newlines. Sources are recorded from the calling chat. An identical text/status save returns the existing entry rather than duplicating it.

`update_memory` and `delete_memory` require the entry ID and file revision returned by read/search. Stale revisions fail. Updating preserves the ID and creation time. Supplying `supersedes` marks the referenced entry superseded and links it to the replacement. Deleting removes the entry from the live file and ordinary retrieval; it does not insert a tombstone into steering.

Deleted and edited content can remain in private recovery revisions. These revisions are not searched or injected. Deleting an entry is therefore not a secure-erasure operation.

Do not directly edit managed memory files. Manual edits bypass revision checks and can invalidate their structured format.

## Markdown format and context

Global memory lives in `~/.config/fernando/steering/memory.md`. Cataloged projects use `MEMORY.md`. The `# Fernando Memory v1` format uses an ID heading, JSON metadata and an indented Markdown list item for each entry. Indented continuation lines preserve arbitrary multiline content without interpreting headings inside an entry as record boundaries.

The Markdown file is authoritative; the catalog stores locations and aliases, not a second copy of memory content. Ordinary legacy Markdown is imported on first access, preserving original source bytes in revision storage and complete entry text. Entries exceeding the size limit require an explicit migration rather than truncation.

Managed Fernando context generation renders only active entries from selected memory documents, omitting storage metadata and historical records. Other steering documents retain their existing rendering. Selecting a project document explicitly is supported, but normal project retrieval uses the memory tools to avoid inflating every chat's context.

## Integrity and recovery

All operations use a process-shared file lock. Writes use private temporary files, fsync and atomic replacement. Concurrent first saves cannot truncate one another. Files are mode 0600; newly created storage directories are mode 0700.

Directory traversal uses no-follow directory descriptors. Symlink components, symlink memory files, hard-linked files, and nonregular files are rejected. Explicit registration is the supported way to store memory outside the default project root.

Before replacement, the previous file is stored under `data/memory/history/<path-hash>/<content-hash>.md`. Recovery revisions are content-addressed and excluded from normal discovery. An interruption before replacement leaves the old live file; an interruption afterward leaves a complete new file. The global catalog lock serializes memory and catalog updates across MCP processes.

For a migration, preserve source snapshots and an entry-level disposition ledger. Each original entry must resolve to an exact destination, an explicitly approved reformulation/deletion, or a documented equivalent. Historical originals and active instructions must be distinguished. Never treat reduced byte counts or generated summaries as proof of preservation.
