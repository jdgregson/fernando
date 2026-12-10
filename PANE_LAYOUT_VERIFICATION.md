# Desktop pane layout verification

## Scope

Desktop binary split tree, left/right and top/bottom splits, resizing, sidebar edge/center drops, arbitrary pane identities, URL restoration, and pane context. Existing phone single/two-pane behavior is the compatibility requirement.

## Implementation audit

| Area | Implementation |
| --- | --- |
| Layout and placement | `src/static/js/desktop-layout.js`, `src/static/css/desktop-layout.css` |
| Registry, focus, source validation and context | `src/static/js/panes.js` |
| Sidebar drag source, highlights, groups, restoration and reconnect | `src/static/js/sessions.js` |
| Terminal movement, input, output and resize | `src/static/js/terminal.js`, `sessions.js`; existing backend viewer IDs accept additional pane numbers |
| Runtime context | `src/services/acp.py` |
| Chat context labels | `src/templates/chat.html` |
| Page integration | `src/templates/index.html` |

## Verification records

Work performed in chat `8b39e768`.

- Existing pane contract, native focus, terminal focus and composer regression run: 26 checks passed.
- Final JavaScript regression suite: 35 checks passed, including seven new layout tests. Coverage includes four-pane geometry/restoration, untouched mobile host markup/styles, sidebar drag preview/drop/cancellation, minimum size/close semantics/stale-frame rejection, invalid persisted trees, document-save races, and extra-pane terminal movement/reconnect.
- Runtime prompt/context suite: five tests passed, including additional pane identities and rejection of invalid context keys/values.
- Chromium fixture run uses the actual host markup/styles, pane controller/adapters, chat templates, shared iframe bridge, and WTerm implementation. Only service transports and backend data are fixtures.
- Actual browser clicks inside third/fourth chat composers activated their owning panes. Draft text survived pointer resizing. Existing iframe elements were retained. Reload restored the layout and sessions.
- Native sidebar dragging created a fifth pane containing a terminal. Actual keyboard input was routed to terminal viewer 5.
- At 1440 by 1000, four chat panes formed two columns and two rows within the viewport. Each pane was 592 by 480.5 pixels. No browser JavaScript errors occurred.
- An iPhone-user-agent browser fixture kept two original containers, no desktop controls, and no inline desktop width styles. This is not physical iPhone keyboard or scroll verification.

## Release gates

- JavaScript/Python syntax and patch whitespace checks passed.
- Full runtime activation completed on December 10, 2026 at 01:29 PST. Runtime, web, and tools services are running. Authenticated HTTP checks confirmed the index's stylesheet/script integration and exact deployed-content hashes for the layout JavaScript/CSS, pane controller, session integration, and terminal integration.
- Jonathan approved the product and requested commit/shipping. Physical phone-specific test results were not separately reported.
- Approval-stage Semgrep scan ran `p/security-audit` and `p/secrets` against all eight changed application source/template files. Its only finding was the pre-existing provider-settings `tojson` expression in `index.html`. Git blame confirmed it predates this feature; an adversarial closing-script value confirmed Jinja's `tojson` escapes HTML-significant characters. This is a false positive, with no unresolved findings from the scan.

## Browser runner

The browser runner needs an installed Playwright module and Chromium executable. On this host, the existing desktop image supplies Chromium's shared libraries; a disposable container runs the fixture without accessing the live desktop browser or its profile:

```bash
docker run --rm --entrypoint /test-node \
  -v /home/fernando/.local/share/kiro-cli/node:/test-node:ro \
  -v /home/fernando/fernando:/workspace:ro \
  -v /home/fernando/projects/cloud-browser/node_modules:/test-modules:ro \
  -v /home/fernando/.cache/ms-playwright:/browsers:ro \
  -w /workspace -e NODE_PATH=/test-modules \
  -e PLAYWRIGHT_MODULE=/test-modules/playwright \
  -e CHROMIUM_PATH=/browsers/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell \
  fernando-desktop:latest tests/desktop_layout_browser.js
```
