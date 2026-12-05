# ACP error consolidation, 2026-12-05

## Original failure

Reviewed chats da98e799 and the final turns of 56354378, then inspected the original stored events and runtime journal.

Chat 56354378 received four ACP errors between 13:03:45 and 13:07:43 America/Los_Angeles:

```json
{"code": -32603, "message": "Internal error: The usage limit has been reached", "data": {"service": "session", "errorName": "APIError"}}
```

The first three were followed by recorded `user_prompt` events with `text: Continue` and `error_retry: true`. The fourth exhausted the existing rolling continuation limit. These were automatic retries, not manual user prompts.

The stderr lines contained `error.error="AI_APICallError: The usage limit has been reached"`. The removed OpenCode parser required `error.error.error.message`, so it did not handle these lines.

## Deployment evidence

Commit e2caf6285d90b9419ddb7085fd25b4b00fbb880a was created December 4 at 22:00:20 PST. Before this task's activation, runtime PID 2363487 had started December 3 at 22:42:04 PST. Both systemd and the actual process start timestamp agreed.

Original chat da98e799 tool result events `6ff81726113f484ab9b20110e3b373d3` and `daeaf745d42f4599b4403a73c23ed315` show both attempted deployments returned `mode: flask` and explicitly stated that the agent runtime was not restarted. The first quota fix and subsequent stderr patch were not activated in that runtime.

## Changes

- Retained the original central ACP quota classification, which matches the actual error.
- Removed OpenCode stderr parsing, the base provider stderr hook, and `report_provider_error`, including the later speculative quota patch there.
- Removed stderr-triggered transport reloads.
- Removed deferred policy-retry state used exclusively by stderr cancellation.
- Removed the alternate reload continuation branch used by stderr recovery. ACP reloads retain their existing bounded error-retry path.
- Retained stderr draining/logging and process-exit handling.

## Verification

Replayed the four original stored errors against the pre-fix dispatch function from `e2caf62^` and the corrected current function, using isolated session objects with mocked outgoing transport and history persistence:

| Dispatch | ACP errors | Automatic continuations |
| --- | ---: | ---: |
| Pre-fix | 4 | 3 |
| Current | 4 | 0 |

All 12 error-handling tests passed, including actual pipe draining and all three registered provider adapters. Tests cover exact quota error preservation, stopped state, cleared retry state, stderr-only diagnostics, and one ACP error/recovery decision after duplicate stderr output. Existing policy, ordinary error, retry-window, cancellation, and pending-RPC behavior remains covered.

All 19 provider and restart-lifecycle tests passed across runs. The template test initially failed because the test environment lacked NODE, then passed using `/tmp/opencode/node-v22.23.4-linux-x64/bin/node`. Python compilation and `git diff --check` passed.

These are transport/dispatch regression tests, not fresh model API quota-exhaustion experiments. No provider request was made to deliberately exhaust an account.

## Activation

Full runtime restart completed December 5 at 13:37:34 PST. Runtime PID changed from 2363487 to 1693458; web PID is 1693459. Both services are active/running, and this chat resumed through the restarted runtime. The reviewed source remained unchanged across restart.

Activated source SHA256:

```text
edb5e24a7934f107cd4afdd00fb19e3ed7072bcde076450e90692e0a6c392aac  src/services/acp.py
e82b7d56454a0f3d011778c6f4b86befb51fdd22953593a08efe0ebe6d4bec44  src/services/providers/base.py
6a6d70ffe66c98355052f1cc55931f7fa4a9ad6654fadee6ef79b26974eb82d6  src/services/providers/opencode.py
e010be3cc44aa7caa179e81daa2f62e03bd581dbb0699bfff2ad7bb7f1bf9f16  src/services/provider_errors.py
```

No commit or push performed. Unrelated template edits preserved.
