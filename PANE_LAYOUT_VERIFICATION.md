# Desktop pane layout verification

## Scope

Desktop two-row layout, one left/right split per row, resizing, sidebar left/right edge and center drops, stable pane identities, URL restoration, and pane context. The maximum layout is 2×2. Existing phone single/two-pane behavior is the compatibility requirement.

## Implementation audit

| Area | Implementation |
| --- | --- |
| Layout and placement | `src/static/js/pane-layout.js`, `src/static/css/pane-layout.css` |
| Registry, focus, source validation and context | `src/static/js/panes.js` |
| Sidebar drag source, highlights, groups, restoration and reconnect | `src/static/js/sessions.js` |
| Terminal movement, input, output and resize | `src/static/js/terminal.js`, `sessions.js`; existing backend viewer IDs accept additional pane numbers |
| Runtime context | `src/services/acp.py` |
| Chat context labels | `src/templates/chat.html` |
| Page integration | `src/templates/index.html` |
| Workspace OpenAI usage | `src/static/js/openai-usage.js`, `src/static/css/openai-usage.css`, provider-settings updates in `core.js` |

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

### Mac browser corner correction

Removed the layout's forced zero-radius override. Desktop outer-corner ownership now follows the current layout instead of assuming pane 2 occupies the bottom of the window. Preserved the existing Mac Edge 16-pixel and Mac Chrome 21-pixel values, including bottom-left rounding only when the sidebar is hidden. Existing non-positioned layout selectors retain their original values.

Chromium computed-style verification with the application's Mac Edge and Mac Chrome classes passed for four-pane, three-pane, and single-pane layouts with the sidebar expanded and collapsed. Interior and top corners remain square. This verifies the application's CSS rules, not physical browser-window chrome on macOS.

The approval-stage Semgrep security-audit and secrets scan was repeated over all eight changed application JavaScript/template files, including the new shared layout and workspace usage modules. Its only finding remains the previously verified, unchanged Jinja `tojson` false positive. No new unresolved findings were reported.

### Shared-controller and workspace-usage correction

Removed the separate desktop split/activation path. `pane-layout.js` initializes on every device and owns the same layout state, split/unsplit actions, activation, controls, and restoration. Desktop column capability adds left/right splitting and positioned geometry; phones retain flex rendering and the native focus/keyboard/scroll policy. The global Split button is removed; chat status-bar controls and non-chat host controls invoke the shared actions.

Moved OpenAI account usage fetching, display, and its details dialog out of chat pages into one main-header monitor. Provider enablement governs visibility regardless of the displayed chat. Requests are authenticated and cached, and disabled-provider responses cannot restore a stale monitor.

The final regression suite passed 41 tests, including the shared-row identity and activation-scroll timing check. Chromium exercised actual phone and desktop chat-header controls, resizing, sidebar drag/drop, terminal routing, reload restoration, the workspace quota popup, and provider-disable visibility. All three quota windows fit a 390-pixel phone header without changing its 33-pixel height or overflowing. Embedded chats contain no quota pill. No browser errors occurred. Physical phone keyboard behavior is not claimed by browser emulation.

### 2×2 scope correction

Jonathan rejected recursive subdivision. Removed the per-pane top/bottom split action and restricted left/right splits to unsplit rows. Split children cannot be split again. The existing header toggle supplies the two top/bottom rows. Unsupported saved recursive layouts report an error without closing sessions or overwriting the original URL.

Correction verification: 23 layout/native-focus/terminal-focus checks passed. Chromium verified the four-pane ceiling, absence of the top/bottom action, native sidebar drag into a reopened row slot, terminal routing, chat activation, draft preservation, restoration, and unchanged phone layout. No browser errors occurred. Earlier fifth-pane results above describe the superseded implementation.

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
