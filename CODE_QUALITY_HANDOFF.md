# Fernando code quality cleanup

Source: chat:cb340a0b, 2026-12-16. Preliminary inspection only. Start with `AGENTS.md` and the current working tree. This handoff authorizes no deployment by itself.

## First pass: make comments unnecessary

Remove ordinary explanatory comments nearly everywhere in first-party code, including tests, templates, scripts, styles and embedded code. **Preserve the SilverBullet breadcrumb rant verbatim** in `src/routes/web.py` (search for `rename the forest`). Jonathan specifically liked it. Keep it with the implementation if that moves.

1. Inventory tracked source by language, excluding vendored and generated output. The initial sample counted 432 Python comment tokens and 143 JS comment starts. The JS count missed inline comments and embedded scripts. Recount with language-aware tools; these figures are not targets.
2. Before deleting a claim, check it against callers, tests and observed behavior. If the two disagree, record the discrepancy with file, symbol and evidence. Determine which behavior is intended before changing it. Transfer real invariants to behavioral tests, durable design rationale to the relevant developer document, and unresolved work to the findings list.
3. Delete redundant narration, obsolete history, section banners and dead commented-out code. Where a comment explains confusing logic, improve names, extract a cohesive operation or make the condition explicit. Do not replace comments with prose docstrings.
4. Preserve functional content: interpreter and encoding directives, required notices, tool directives, runtime-consumed docstrings, templates, fixtures and strings. Verify suppressions individually. Do not strip comments with regex across languages. Check token boundaries, JS line breaks and rendered output.
5. Separate mechanical deletions from structural edits and bug fixes. Compare parsed structure where practical, review diffs and run affected tests. Report remaining comments by purpose and any unresolved contradictions.

## Review queue

Recheck these starting points against the current checkout. Line counts and lint scores flag review candidates; they do not establish defects.

| Priority | Starting point | Work and acceptance evidence |
| --- | --- | --- |
| 1 | `src/routes/websocket.py`, `_git_dirty_check` | A nonzero Git exit with empty stdout can report clean. Trace through the UI. Test clean, dirty, nonzero exit, timeout and recovery. Failed checks must be observable and never signal clean. |
| 1 | `src/services/{acp,automation,rag}.py` and other exception handlers | Inspect broad catches and bare `except` across the tree. Distinguish expected shutdown from lost work. Trace failed task metadata reads, history recovery and indexing. Catch only expected failures at the owning boundary and surface actionable errors without exposing secrets. Test failure and recovery. |
| 2 | `src/routes/web.py`, `notes_proxy`, `jupyter_proxy` | Compare repeated proxy blocks for actual shared contracts. Extract substantial JS strings into independently checkable assets. Review private Jupyter hooks, `arguments.callee`, indefinite retries and event removal. Verify real notebook edits, autosave, navigation, breadcrumbs and pane interaction. |
| 2 | `mcp_servers/microsoft_mcp.py`, `desktop_mcp.py` | Separate tool behavior from dispatch where branches mix responsibilities. Compare declared schemas with actual handlers. Preserve tool identity, validation, authorization, results and error semantics. Test representative calls and unknown tools. |
| 2 | `src/routes/websocket.py`, `register_handlers`, `acp_subscribe` | The enclosing function includes nested handlers. Review individual ownership, shared state and registration lifetime before splitting. Verify reconnect, replay, cancellation and no duplicate subscriptions. |
| 3 | Remaining first-party source and tests | Trace duplicate state, inconsistent provider or session paths, stale compatibility branches, race conditions, unchecked subprocess results, hardcoded deployment assumptions and tests that assert source text instead of behavior. Verify dynamic callers and persisted formats before removing anything. |

## Working method and completion

Work one subsystem at a time. Record baseline failures and unrelated edits first. For each finding capture path and symbol, observed consequence, proposed correction, regression evidence and disposition. Prefer one implementation per contract. Preserve service ownership, live data and external interfaces. Raise changes to supported behavior separately.

Run relevant Python and JS tests, format changed Python with repository Ruff and validate syntax. Follow `AGENTS.md` for activation and integration checks. Keep a coverage ledger of reviewed, excluded and unverified areas. Finish with before/after comment counts by language, justified exceptions, defects fixed, verification results and outstanding risks. Do not claim repository-wide completion from the initial sample or a clean lint run.
