# Pane architecture

## Layout verification

From the repository root, with Node.js and the test dependencies installed, run `node --test tests/test_desktop_layout.js tests/test_pane_contract.js tests/test_pane_native_focus.js`. For the browser fixture, point `PLAYWRIGHT_MODULE` at the installed Playwright module and `CHROMIUM_PATH` at its Chromium executable. Run `node tests/desktop_layout_browser.js` using a disposable browser profile.

Check split, resize, active-pane restoration, drag and focus in each supported layout, including 2×2. Verify mobile layout separately. For touch or native window behavior, exercise the actual target device.

## Shared host and session adapters

`src/static/js/panes.js` owns tab-local pane records, the session registry, opening/dismissal, restoration, sidebar construction and gestures, activation, split transitions, and the validated parent bridge. `src/static/js/session-adapters.js` registers desktop, Jupyter, SilverBullet, terminal, and chat integrations. Both load before the application-specific integrations.

The records replace the separate `paneTypes`, `currentSession1`, `currentSession2`, `paneNotebook`, and `_jupyterPaths` globals. `activeTerminal` and `isSplit` are tab-local compatibility state, declared in this module. `pane-layout.js` owns shared layout operations on every device. Desktop adds left/right splits and positioned rendering; phones retain the original two-pane rendering, native focus/scroll policy, and iOS persistence. There is no server-shared layout.

## Integration boundary

- `register(type, adapter)` validates and registers an integration. Required functions are `matches`, `mount`, `context`, `sessions`, and `sidebar`.
- `open(key)` resolves the adapter, prepares service-specific parameters, transitions the pane, mounts content, and updates shared chrome and URL state. Applications do not call `showBrowser` or `finishOpen` themselves.
- `close(key)` invokes the service-specific close operation and applies the declared dismissal policy. View disposal is distinct from terminating a PTY, archiving a chat, or stopping a container.
- `ready(key)` completes asynchronous mounting and refreshes shared state. `unmount(context)` supplies application-owned view-resource cleanup when content is replaced or disposed. Cleanup remains required whether supplied by this hook or by the shared lifecycle.
- `inventory(data)` obtains sessions from every adapter. `sidebarItem(session)` supplies click/touch handling, inline rename, buttons, context menus, long press, drag-to-group, and mobile sidebar dismissal. Adapters supply presentation and operations rather than wiring those handlers.
- `restore(availableTerminalSessions)` handles both restoration entry points, retaining their distinct availability rules. `prepare` decodes a serialized key before mounting.
- `sessionKey(pane)` supplies sidebar highlighting and borders; `locationKey(pane)` optionally uses the adapter's `serialize(key, state)` for URL persistence.
- `context(pane)` supplies agent-visible pane metadata.
- `installFocusPolicy()` binds the shared iOS completed-click policy to the host document and accessible pane iframe documents. Existing frames are scanned; subsequent loads/navigation bind their current documents automatically.
- `bindContextMenu(element, callback)` implements the existing right-click, 500 ms long-press, touch movement, and cancellation behavior. The callback supplies session-specific actions.

PTY attachment and output routing remain terminal-specific mounting operations. PTY viewer identity is distinct from displayed pane identity. Terminal attachment still moves the single rendered terminal and detaches its old viewer. Chats can still appear in both panes; re-opening the same chat in the same pane reuses its iframe. Notebook startup and Jupyter navigation retain their asynchronous lifecycle. Existing public opening functions are thin delegates to `open`.

## Adding an application

Completion is governed by [SESSION_INTEGRATION.md](SESSION_INTEGRATION.md). Registration alone is not full integration. Load the shared bridge in the actual embedded application and verify the complete session-platform contract. Optional API hooks below do not authorize omission of user-facing features.

Register an adapter in `session-adapters.js` (or load an application-owned registration script before restoration). Its `sessions(data)` returns records with stable `key` and `name` values from the application's backend data. `mount({key, pane, browser, state, options})` mounts application content into the supplied container. Shared opening, sidebar refresh, URL persistence, group placement, focus policy, and mobile controls are automatic. Application backend operations and the source of its session data remain application-specific.

```js
paneController.register('example', {
    matches: key => key.startsWith('example:'),
    sessions: data => (data.example_sessions || []).map(name => ({key: 'example:' + name, name})),
    sidebar: () => ({}),
    context: key => ({type: 'example', description: 'Example ' + key.slice(8)}),
    mount({key, browser}) {
        const frame = document.createElement('iframe');
        frame.src = '/example/' + encodeURIComponent(key.slice(8));
        browser.replaceChildren(frame);
    },
    close: key => emitWithCsrf('example_close', {name: key.slice(8)}),
});
```

Authentication of the example application route is its application's responsibility; existing integrations continue to provide the API key required by their routes.

Sidebar descriptor extension points: `icon` (trusted application SVG), `label` (returns `{element, title}`), `className`, `labelClass`, `dataset`, `rename(name)`, `optimisticRename`, `closeLabel`, `sleep`, `clone`, `collapse`, and `button: {icon, run}`. Omit type-specific callbacks that do not apply: a non-chat session does not need ACP sleep, fork or archival behavior. Shared pane, focus, group and view behavior remains mandatory. Session records can be `pinned` or `hidden`. Default close dismissal removes matching browser views and synchronizes the URL. Existing adapters explicitly override this where legacy behavior differs.

Adapter hooks/policies include `prepare`, `beforeMount`, `afterOpen`, `beforeLeave`, `ready`, `firstReadyOnly`, `unmount`, `serialize`, `navigate`, `selectInactiveOnly`, `activateExisting`, `selectionKey`, `toggle`, and `dismiss`. Verify required shared behavior through the actual application, including behavior implemented entirely by defaults. `beforeLeave` can await saving an embedded editor before its document is replaced; a failure keeps the current view open. `mobileClass` declares existing control styling; new embedded applications default to hiding terminal controls. `priority` resolves overlapping matchers; the legacy unprefixed terminal matcher has the lowest priority. `description` in context supplies agent-readable text for a new type without a chat-template branch.

## Application-to-host bridge contract

Load `/static/js/pane-bridge.js` from the Fernando host. The script URL fixes the parent origin; the destination is always `window.parent`. Both ends validate the sender window and exact origin. The host resolves pane identity from the live registered iframe, never an application-supplied pane number or session ID. Removed frames and unrelated windows cannot activate a pane or request its context.

For ordinary document interaction, the entire application-side wiring is:

```html
<script src="/static/js/pane-bridge.js" data-activate-on="click"></script>
```

Use the integration's event timing: chat uses `mousedown`; notebooks and Jupyter use `click`. Desktop uses `pointerdown` with `data-activate-capture="true"`: Kasm's canvas cancels touch events and does not deliver ordinary document clicks. Its old `enable_audio` message also triggered activation before the bridge migration. Capture-phase pointer activation replaces that dependency. New document-based applications should use completed `click`; applications with a custom interaction surface can omit the attribute and call `FernandoPane.activate()` at the equivalent user-interaction point. Passive/programmatic focus must not be reported as a user activation.

On iOS, adapters can supply `focusOnTap(pane)` to focus their native input synchronously on a completed stationary touch. The terminal uses this because waiting for a synthesized click can require a second tap when transferring focus from an iframe. The host excludes movement, cancellation, multiple touches, long presses, active text selection, and replaced views. This does not replace the completed-click `preventScroll` policy or change its timers/offsets. Native keyboard behavior requires physical phone verification.

- `FernandoPane.activate()` reports direct user interaction. The host owns active-pane state, highlights, URL changes, and focus policy.
- `FernandoPane.navigate({name, path})` reports application navigation to the registered adapter's `navigate(pane, location)` hook. Service-specific navigation interpretation belongs there.
- `FernandoPane.requestContext()` requests a fresh pane/group context.
- `FernandoPane.layoutAction(action)` requests a host-validated chat pane action. The host derives the target pane from the live iframe and rejects actions unavailable in its current layout. Workspace layout controls call the controller directly with the active pane.
- `FernandoPane.on('context', callback)` and `.on('state', callback)` subscribe to host updates; the returned function unsubscribes. State contains `active`, `split`, and `group`.
- The bridge automatically emits `ready` on load. The host responds with context and state. Listener lifetime is the application document's lifetime; callers unsubscribe temporary listeners.

The wire envelope is `{type: 'fernando-pane', version: 1, event, payload}`. Application code uses the SDK methods, not handwritten `postMessage` calls. Native iOS completed-click handling remains host-owned and independent of activation-event timing. Jupyter's existing service-specific command protocol remains application-owned; pane activation, navigation, context, and state use the shared bridge.

The public `setActiveTerminal` and `toggleSplit` functions delegate to the controller. Existing callers do not need to understand the content type. The former function wrapper has been replaced with an explicit delegate preserving its update order, including highlight/border updates after a rejected indirect activation.

## Session and resource references

`session-references.js` provides `SessionReferences(bridge, root)` for inline reference chips. Load `session-reference-target.js`, `session-references.js`, `pane-bridge.js`, and `chat-references.css` in an embedded application, instantiate the component with its content root, and call `enhance(root)` after rendering content. `destroy()` releases its listeners and subscriptions. The renderer uses text nodes for labels and preserves fenced code blocks and existing links.

The host resolver in `session-reference-host.js` uses the shared adapter inventory. Every registered session type supports `session:<URL-encoded native session key>` without additional adapter code. Types also support `<type>:<URL-encoded identity>` through their inventory. Terminal identities omit the prefix in their native keys, for example `terminal:Shell-2` or `session:Shell-2`. Desktop can be referenced as `session:desktop`. Existing `chat:xxxxxxxx` references retain active/archived sidebar reveal behavior.

Resource adapters expose `reference(value, session)` to validate and describe a target with `{key, name, resource, path}`. An optional asynchronous `resolveReference(target, {pane, groupId})` returns the native session/location key to open. Rendering and metadata lookup never start applications. Resource resolution happens on click, directional opening, or a completed drop.

Supported resources:

* `files:/absolute/path`: open a directory or file with Files. Percent-encode spaces and punctuation belonging to the path. Paths are checked before creating a session. Matching visible locations reuse their existing session without changing its group; other locations create a session in the source group.
* `notebook:name`: start and open an existing SilverBullet notebook.
* `notebook:name#Page%20Name`: start the notebook and open its named page. Notebook page locations are included in pane URL restoration.
* `jupyter:/jupyter/notebooks/example.ipynb`: open a Jupyter document. `/jupyter/tree/` and `/jupyter/edit/` locations are also supported.

Clicking an existing session reference reveals it in the sidebar. Clicking a resource opens it in the originating pane. Dragging a reference onto a pane or choosing a directional context-menu action opens the target there. Existing-session drags also retain the sidebar group-move payload. Resource drags use a separate payload so a path cannot be mistaken for a group member. Opening in a new tab uses a credential-free `reference` URL parameter, which is consumed into the ordinary serialized pane layout.

The shared bridge validates the live source iframe and exact origin. Hidden/replaced documents cannot initiate reference actions. Pane drop surfaces require a matching locally initiated drag payload. Asynchronous resource resolution is fenced against subsequent opens in its destination pane.

New sessions opened from resource references inherit the originating session's group for clicks, directional opens, and drag/drop, regardless of the destination pane's group. Existing sessions retain their assignment, including being ungrouped. Drag initiation captures the source group from the validated source pane. The shared opening lifecycle passes group context to adapters and suppresses reassignment of identities already present in inventory, pane state, or group mappings, including identities normalized during mounting.

The workspace connects its socket after the adapter, reference, and app handlers are installed. Reference URL restoration waits for session inventory. Files captures completed clicks so editor controls that stop event bubbling still activate their owning pane. SilverBullet page navigation updates the notebook's serialized location through the shared bridge.

Run `node --test tests/test_session_references.js tests/test_chat_references.js tests/test_pane_contract.js tests/test_desktop_layout.js tests/test_file_browser_ui.js` for reference rendering, adapter resolution, bridge validation, lifecycle, and placement regressions.

## Compatibility boundaries

The shared-host refactor preserved the DOM, styles, two-pane arrangement, URL format, restoration entry points, timing, and focus rules. Desktop layout extensions are described below. Mobile viewport/keyboard positioning remains unchanged. A subsequent terminal bug fix makes focus and scrolling resolve the terminal's current pane after a move, preserving the existing 300 ms delay and scroll offsets.

The existing URL decoder behavior, retained hidden iframe behavior, identifier compatibility rules, close-path metadata retention, and service-specific restart/error handling are intentionally preserved. They are not normalized into new behavior during this refactor. Changing those semantics requires a separately approved change.

The sidebar and socket-connected restoration paths retain their terminal availability rules within the shared restoration method. Existing service-specific restart/error scopes and legacy notebook/chat close metadata are preserved explicitly rather than silently corrected.

## Verification

Run `node --test tests/test_pane_contract.js` from the repository root. It registers an otherwise unknown type and verifies automatic sidebar construction, opening/closing, cleanup, URL restoration, context, mobile controls, and authenticated bridge activation. It also covers current adapters' chat reuse, duplicate views, terminal movement, asynchronous notebook readiness, archive actions, and SDK origin/source validation.

The earlier `test_pane_compatibility.js` is a first-refactor characterization harness against `be229fa121501eb6f1c6fbb9a10b5972435be219`. Its exact old wire-message, adapter-API, and handcrafted DOM expectations predate this contract and are not the current contract acceptance check. The existing native-focus, terminal-focus, composer, chat-context/error, and group-archive regression checks remain applicable.

This is a behavior characterization suite, not a physical iPhone rendering test. Hardware-specific rendering remains subject to Jonathan's validation.

## Shared split layout

`pane-layout.js` represents the layout as a binary tree on every device. Leaves are stable positive pane IDs. Branches store `axis` (`x` for left/right, `y` for top/bottom), `ratio`, `first`, and `second`. Pane DOM containers remain children of the existing host; geometry changes never reparent embedded documents. Both devices use the same split/unsplit, activation, lifecycle, controls, and restoration operations. The controller's pane registry continues to own session state and adapter lifecycles.

Fernando's top bar exposes state-aware layout controls targeting the selected pane for every session type. A single pane offers split top/bottom, keeping the original pane on top. Once split, that control becomes unsplit, retaining the selected pane. On desktop a second control splits the selected row left/right, or closes the selected pane when its row is already split into columns. Closing one side leaves its neighbor filling the row. Each row can be split left/right once, producing at most a 2×2 grid. Left/right splits open the session picker for the new pane. Closing a pane closes its view, not its underlying session; document saves must finish before closure. Unsplit retains hidden views in the current tab.

Sidebar session and reference drags show a placement preview over the content area. On desktop, left/right edge drops split an unsplit row; center drops open in place. Desktop top/bottom edge splits and recursive splits are unavailable. On phones, top/bottom edge drops create a row when only one pane is visible and minimum height permits it. With two rows already visible, the entire destination pane opens in place. Changes occur only on drop, and cancellation removes the preview. Sidebar group drops keep their existing behavior. Iframe-covering drop surfaces exist only during native drags; resize surfaces remain desktop-only. Incoming external drag data cannot create a session placement without a matching locally started sidebar or reference drag.

Dividers support pointer dragging and arrow-key resizing. Splits require at least 240 pixels per leaf horizontally and 160 pixels vertically, plus a 1-pixel divider. Layouts scroll if the browser becomes smaller than their aggregate minimum size. Four panes in two rows and two columns is the maximum supported arrangement. Unsupported saved recursive layouts display an explicit error without closing sessions or overwriting their URL.

The versioned `layout` URL parameter stores the tree, each visible session's serialized location, and the active pane on every device. Restoration validates identities, branch axes, ratios, depth, and active-pane membership before creating containers. Legacy session parameters remain supported. iOS persistence includes the shared layout parameter. A saved column layout on a device without column support reports an explicit error rather than silently dropping sessions. Backend pane context and chat context presentation accept additional pane IDs.

### Mobile compatibility boundary

The shared layout controller initializes on every device. Its extra column capability is disabled on iOS/iPadOS, Android, and windows no wider than 500 pixels at page load. The mobile top bar exposes one layout button: split top/bottom when alone, or unsplit keeping the selected pane when split. Phones use the original flex rendering, native focus policy, keyboard handling, 300 ms activation-scroll delay, and scroll offsets. They receive no positioned pane layout styles or resize dividers. Native drag/drop uses live pane bounding rectangles so targeting follows scrolling and viewport changes. The host becomes a positioning container only while its drop surface exists. Hovering does not activate panes; completed drops use shared opening and activation. Column capability is selected at page initialization, not by keyboard-driven viewport resize events.

### Workspace OpenAI usage

`openai-usage.js` displays one usage monitor in the main header when an enabled provider has the quota capability. It is independent of the active pane or chat provider. Authenticated quota requests are shared across the workspace and refreshed at one-minute intervals; provider configuration changes update visibility immediately. The monitor opens the usage details dialog. Individual chat pages no longer fetch or render account quota information.

Run `node --test tests/test_desktop_layout.js` for layout, restoration, native drag-event wiring, cancellation, minimum-size, stale-frame, and mobile DOM compatibility checks. `tests/desktop_layout_browser.js` exercises real chat templates, their shared bridge, native sidebar drag/drop, resizing, terminal input routing, and restoration in Chromium with fixture transports. Set `PLAYWRIGHT_MODULE` and `CHROMIUM_PATH` to installed verification dependencies. Physical phone keyboard/scroll acceptance remains required for release approval.

## Native focus-scroll follow-up

The initial mousedown-based opt-out failed on Jonathan's iPhone. Captured traces show the correct upper input focused with preventScroll, followed by approximately 155 px of native keyboard-centering movement before Fernando's existing correction. The input's document center was y=353 and the keyboard-reduced viewport was 397 px high, consistent with centering by 154.5 px. One trace showed native movement 95 ms after focus, before any JavaScript scroll call.

WebKit source shows the default mouse-focus path can refocus the same element with default options, replacing the pending focus options. Requesting native `focus({preventScroll: true})` on the completed click, after native focus and caret placement, fixed the chat issue on Jonathan's iPhone. Three subsequent traces confirmed zero native scroll when the keyboard opened, followed only by Fernando's intended 31 px positioning. Full evidence and WebKit source references are in the Fernando notebook's Pane Architecture page.

The policy now belongs entirely to the pane host, with no chat-specific hookup. It binds local and accessible nested iframe documents, recognizes text-entry inputs and contenteditable surfaces, and resolves the live owning pane/surface at click time. This covers terminal-style hidden inputs newly focused by a gesture as well as direct editor clicks. The scope remains the upper pane in an iOS split layout. It neither cancels taps nor changes caret placement, CSS, or scrolling. Detached documents, hidden views, unrelated clicks, and noneditable controls are excluded. Cross-origin/opaque documents are not accessible; the desktop integration concerns browser-side viewer inputs. Duplicate binding is prevented with a WeakSet, without retaining replaced documents. Temporary tracing and its backend handler have been removed.

Run `npm ci --prefix tests --ignore-scripts` once, then `npm --prefix tests run test:pane-focus`. The 12 jsdom tests cover input kinds, nested/loaded/navigated frames, moved inputs, stale/hidden documents, open shadow roots, source boundaries, native selection, and gesture scope. Shared DOM lifecycle behavior is tested automatically; chat is the physically confirmed iPhone case so far.

## Input follow-up

Jonathan reported that iOS classified this conversation's composer as a contact autofill field, and that a terminal moved to the top pane could still focus/scroll the bottom pane. The latter was traced to a captured creation-time pane number; the listener now reads the terminal entry's current pane. The composer now has its own labeled form, an explicit chat-message field identity and associated label, and explicit autocomplete/correction attributes. Safari's native classification still requires iPhone validation; the precise triggering signal in this conversation has not been established.

`node tests/test_terminal_pane_focus.js` exercises movement in both directions before/after terminal initialization, delayed scrolling after a move, and matching input/resize routing. `node tests/test_chat_composer.js` checks the form/label boundary, prevents native form navigation, and exercises the existing iOS/desktop Enter and per-session draft behavior.
