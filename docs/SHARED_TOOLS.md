# Shared MCP tools

Fernando runs enabled MCP backends once in `fernando-tools.service`. Each ACP
provider loads only `mcp_servers/tools_bridge.py`, exposing four tools:

| Tool | Purpose |
| --- | --- |
| `search_tools` | Paginated keyword discovery or exact-server enumeration, returning names and descriptions |
| `describe_tools` | Full descriptions and schemas for selected tools |
| `call_tool` | Schema-validated invocation of a namespaced backend tool |
| `service_status` | Shared process and backend connection/error status |

Backend names use `server.tool`, such as `system.run_command`. Discovery retrieves
schemas as tool results without installing native tools or reloading chats.
Initial steering context includes the registered backend names in `mcp_servers`.
The list is not repeated in user turns. If the names change, a replacement list is
sent once with the next model turn, including continuations and queued messages.
This list contains names only, not descriptions, schemas, or credentials.
Agents expand a relevant server with `search_tools(server="server-name")`, then inspect selected tools
with `describe_tools` before invoking them with `call_tool`.
Search responses contain `tools`, `total`, and `next_cursor`. Pass `next_cursor`
as `cursor` until it is null to enumerate all matches. `limit` defaults to 20 and
supports up to 100 results. Catalogs reflect current connected backends; discovery
does not wait for other backends to initialize. Use `service_status` to distinguish
starting, failed, and disabled backends from a connected server with no matches.
Provider namespaces can remain in the native protocol; Fernando renders the four
bridge names without that namespace. System command and step invocations appear
as `run_command` and `run_steps`, with their existing progress displays.

The bridge emits compact JSON for discovery and status responses. It also
compacts complete JSON objects and arrays in text blocks from any backend.
Whitespace inside strings, numeric literals, and duplicate keys are preserved.
Other text and non-text content pass through unchanged.

`system.run_command` returns the exit code and nonempty stdout and stderr.
`system.run_steps` returns those results in input order under `steps` in one
response. A nonzero exit stops the pipeline; unexecuted steps have a null
exit code and a skipped or cancelled status. Set `output_on_error: true`
on a command or individual step to omit both streams from successful model
results. Pipeline progress retains full output, labels, status, and timing.

## Configuration and lifecycle

Settings > MCP controls availability in the shared service. Configuration is
checked every two seconds. Enabled backends start, disabled backends stop, and
changed definitions are replaced. Other backend connections remain open. Failures
are visible in `service_status` and Session Info. Transport loss removes the
backend's tools from discovery. Failed backends reconnect automatically with
exponential delay, capped at 60 seconds; status includes the next retry delay.
Changing the definition starts a replacement immediately. Tool calls are never
replayed automatically after a failure.

The bridge is mandatory. Templates contain only context: steering documents and
initial prompts. Obsolete template server selections are removed when settings
are read or saved. Per-chat MCP overrides and reload selection are no longer part
of active session state. Settings is the sole backend availability control.

Local stdio servers and remote Streamable HTTP servers with configured headers
are supported. Provider-managed OAuth sessions are not transferred. Third-party
servers do not need Fernando-specific changes.

`scripts/install_service_split.py` includes the tools unit and scoped restart
permission. It follows Fernando's infrastructure lifecycle and survives web-only
restarts. Reload backend implementation changes with:

```sh
sudo -n /bin/systemctl restart fernando-tools
```

Restarting interrupts in-flight calls and terminates service-owned subprocesses.
Existing bridges reconnect on their next call. Bridge changes require agent
process reloads; runtime changes require a full restart. The private socket is
`data/tools.sock`, mode 0600, protected against duplicate services by a process
lock. `FERNANDO_TOOLS_SOCKET` selects an isolated socket and lock.

Foreground and macOS launches through `run_fernando.py` own a supervised tools
subprocess. It starts with the application and stops during application shutdown.
An unexpected tools-service exit triggers runtime cleanup and terminates that
application launch with a nonzero exit status and logged failure. Systemd
installations supervise the tools service independently.
`run_runtime.py` sets `FERNANDO_ROLE=runtime`, so the split runtime never starts
the local tools supervisor or competes with `fernando-tools.service` for its lock.

From an agent, use `system.mutate(mode="tools")` through the bridge. It acknowledges
the scheduled restart before stopping its own backend. Confirm the new service PID
with `service_status`; do not put a tools-service restart inside a running pipeline.

## Identity and state

The service obtains the bridge PID and UID from Unix peer credentials. The runtime
verifies process creation time and resolves ancestry against live ACP sessions.
Standalone CLI clients receive a separate identity bound to their parent client
process and its creation time. They can discover and invoke shared tools without
claiming an ACP chat. Chat-specific operations, including rename, scheduled resume,
and Job operations, require an authenticated ACP caller. CLI identities are reaped
when their client process exits, including their private Jupyter kernels.
Tool arguments cannot select the caller. Request-scoped MCP metadata carries the
identity under `fernando/caller`. Fernando's identity helper consumes this context
and rejects missing identity. Concurrent handlers retain separate contexts.

Job operations retain runtime role/assignment checks through an authenticated
delegation endpoint. Authenticated manual tool-picker calls use the selected
chat's runtime identity. These internal services trust Fernando's OS account and
API key; this is not isolation from arbitrary code running under that account.

Command PID files are unique per execution and scoped to the caller. Cancelling
one chat's commands does not cancel another chat's commands. Pipeline events keep
their existing session-scoped progress format. Private Jupyter agent kernels are
keyed by caller with serialized execution per kernel; unloaded-session kernels
are reaped. Explicit notebooks and the desktop remain shared resources.

Closing a bridge request cancels its backend MCP request using the MCP cancellation
notification. Cancellation is request-scoped and does not close another chat's
backend connection. Bundled command and pipeline handlers terminate their process
groups on cancellation and do not execute subsequent steps. Cancellation of other
tools follows the backend's MCP implementation and cannot undo completed effects.

MCP content blocks and error results pass through the bridge, including images
and recordings.

## Conversation compatibility

Chat IDs, native conversation IDs, history formats, archive files, and restore
paths are unchanged. History retains original tool events. Fresh process launch
configuration uses the bridge. Legacy MCP fields in old records are ignored and
omitted when active session records are rewritten.

## Verification

```sh
venv/bin/python -m unittest tests.test_tools_service tests.test_shared_tools_lifecycle tests.test_local_tools tests.test_chat_mcp_selection tests.test_context_templates tests.test_tool_catalog tests.test_service_boundary.BoundaryTests
node tests/test_tool_presentation.js
node tests/test_tool_progress.js
```

Integration tests use real backends and bridges with an isolated runtime fixture.
They exercise concurrent identity, command execution, pipeline events, scoped
cancellation, canvas content, private kernels, and hot addition/removal of an
unmodified external server. Rendering tests cover provider names and progress.
Context tests preserve native conversation identity through save, restore,
archive, and wake while removing obsolete selections. Lifecycle tests exercise
backend exit and reconnect, startup independence, pagination, request cancellation,
shell process cleanup, standalone identity, and local service supervision.
