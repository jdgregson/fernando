# MCP exposure profiles

Microsoft tools share `mcp_servers/microsoft_mcp.py`, the authentication implementation in `src/services/microsoft_auth.py`, and the existing private `data/microsoft/config.json` and `tokens.json` files.

| Server | Tools | Selection |
|---|---:|---|
| `microsoft-mail` | 9 | Email list/read/search/send/reply, attachment list/download, shared-mailbox list/send |
| `microsoft-extras` | 32 | Authentication setup/login/status, calendars, contacts, To Do, OneNote, OneDrive |

Both invoke the same script with `--profile mail` or `--profile extras`. Profile selection filters tool discovery and rejects calls outside the selected profile before dispatch. It controls agent exposure, not operating-system isolation or Microsoft Graph permissions. There is no second account, login, token store or duplicated Microsoft implementation. The shared authentication code serializes token refresh and callback writes with a process lock and atomically publishes private state files.

Existing global Microsoft enablement becomes global mail enablement; extras defaults off. Explicit template selections of the original server become both profiles. Explicit per-chat overrides migrate to both while preserving any newer individual choices. Context settings synchronize Kiro and OpenCode's global MCP configuration. Session-specific configuration is regenerated through the ordinary chat reload path. Standalone clients need restarting after configuration changes.

Select extras through MCP settings, chat server selection, or the Chat MCP tools below.

## Agent discovery and loading

`list_mcp_servers()` returns registered server names, capability descriptions, selection, confirmed connection status, errors and pending reload state for the calling chat. It reads the same state as Session Info and never exposes server credentials or launch configuration.

`load_mcp_servers(servers=[...])` enables registered servers for the calling chat. Batch related servers in one call. The entire selection is validated before changes; unknown names cannot partially update a chat. It cannot register arbitrary commands or URLs. Already selected and connected servers are a no-op.

When the result says queued, the agent must end its turn. Fernando finishes the tool response and turn before reloading the same native conversation. A durable, coalesced continuation resumes the pending task afterward and instructs the agent to verify connections. Queued user messages retain their ordering. Startup failures remain visible and do not become successful load claims or automatic retry loops.

Session Info uses the same selection and connection state. It refreshes on selection, loading, readiness and MCP status events, and whenever opened. A checked box means confirmed connected; selected-but-pending servers are indeterminate, and failure details remain visible. Capability descriptions appear in tooltips.

## Description policy

Descriptions use concise natural language. Preserve prerequisites, input units and formats, output meaning, side effects, ownership restrictions, limits, sequencing, failure behavior and security instructions. Avoid repeating names and schema constraints or restating the same rule several times. Do not mechanically remove stopwords or replace precise explanations with ambiguous keywords.

Shorter text alone does not prove unchanged tool-selection accuracy across models. Validate schema preservation, review operational constraints, and assess actual agent behavior separately. Tool schemas and built-in client instructions also consume context; reducing description words by a percentage does not imply the same reduction in the whole prompt.

## Verification

`venv/bin/python -m unittest tests.test_microsoft_profiles tests.test_microsoft_attachments tests.test_context_templates tests.test_initial_prompt_context tests.test_context_native`

Profile tests cover complete/disjoint inventories, hidden-tool rejection, shared authentication, concurrent refresh-token rotation, provider/template migration, and per-chat override preservation. Native context tests require their opt-in environment.
