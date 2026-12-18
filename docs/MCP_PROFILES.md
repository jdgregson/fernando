# MCP exposure profiles

The `microsoft` server exposes 39 Microsoft 365 tools for account status, mail, attachments, shared mailboxes, calendars, contacts, To Do, OneNote and OneDrive. Omit `connector` to use the default account or pass a connector ID from Settings > Connectors > Microsoft 365. Named requests use the runtime vault and never switch accounts on failure.

Settings merges `microsoft-mail` and `microsoft-extras` into one global switch. If either server was enabled, the switch stays on. The tools service checks every two seconds and runs the enabled server only while at least one Microsoft connector is connected and unlocked.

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
