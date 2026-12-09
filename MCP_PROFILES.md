# MCP exposure profiles

Microsoft tools share `mcp_servers/microsoft_mcp.py`, the authentication implementation in `src/services/microsoft_auth.py`, and the existing private `data/microsoft/config.json` and `tokens.json` files.

| Server | Tools | Selection |
|---|---:|---|
| `microsoft-mail` | 9 | Email list/read/search/send/reply, attachment list/download, shared-mailbox list/send |
| `microsoft-extras` | 32 | Authentication setup/login/status, calendars, contacts, To Do, OneNote, OneDrive |

Both invoke the same script with `--profile mail` or `--profile extras`. Profile selection filters tool discovery and rejects calls outside the selected profile before dispatch. It controls agent exposure, not operating-system isolation or Microsoft Graph permissions. There is no second account, login, token store or duplicated Microsoft implementation. The shared authentication code serializes token refresh and callback writes with a process lock and atomically publishes private state files.

Existing Microsoft registration migrates to mail and extras profiles. Mail preserves the former enablement; extras defaults off. Enabled profiles run in the shared tools service. Templates supply context only; profiles are enabled globally in Settings.

Enable extras in MCP settings to make its tools available through the shared service.

## Agent discovery and shared execution

All ACP providers load the four-tool Fernando bridge. `search_tools` returns matching names and descriptions; `describe_tools` returns exact schemas; `call_tool` invokes a namespaced tool; `service_status` reports backend connections and errors.

Settings enablement controls backend availability in the host service. Changes are applied without reloading chats. Disabled backends are not exposed. The bridge cannot register or enable arbitrary servers.

Caller identity is resolved by the runtime from the connecting bridge process and passed as request context. No conversation-history or archive-format migration is required.

Session Info displays shared backend status. Its checkboxes are read-only; manage availability in Settings. See `SHARED_TOOLS.md` for lifecycle, supported transports, and verification.

## Description policy

Descriptions use concise natural language. Preserve prerequisites, input units and formats, output meaning, side effects, ownership restrictions, limits, sequencing, failure behavior and security instructions. Avoid repeating names and schema constraints or restating the same rule several times. Do not mechanically remove stopwords or replace precise explanations with ambiguous keywords.

Shorter text alone does not prove unchanged tool-selection accuracy across models. Validate schema preservation, review operational constraints, and assess actual agent behavior separately. Tool schemas and built-in client instructions also consume context; reducing description words by a percentage does not imply the same reduction in the whole prompt.

## Verification

`venv/bin/python -m unittest tests.test_microsoft_profiles tests.test_microsoft_attachments tests.test_context_templates tests.test_initial_prompt_context tests.test_context_native`

Profile tests cover complete/disjoint inventories, hidden-tool rejection, shared authentication, concurrent refresh-token rotation, and provider migration. Context tests cover removal of obsolete template selections. Native context tests require their opt-in environment.
