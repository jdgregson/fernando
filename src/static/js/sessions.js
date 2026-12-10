const persistentLayoutEnabled = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const persistentLayoutKey = 'fernando_ios_layout_v1';
const persistentLayoutParams = ['session', 'session2', 'split', 'active', 'collapsed'];

function persistIosLayout() {
    if (!persistentLayoutEnabled) return;
    const current = new URLSearchParams(window.location.search);
    const saved = new URLSearchParams();
    for (const name of persistentLayoutParams) {
        if (current.has(name)) saved.set(name, current.get(name));
    }
    localStorage.setItem(persistentLayoutKey, saved.toString());
}

if (persistentLayoutEnabled) {
    const current = new URLSearchParams(window.location.search);
    if (persistentLayoutParams.some(name => current.has(name))) {
        persistIosLayout();
    } else {
        const saved = new URLSearchParams(localStorage.getItem(persistentLayoutKey) || '');
        for (const name of persistentLayoutParams) {
            if (saved.has(name)) current.set(name, saved.get(name));
        }
        const query = current.toString();
        history.replaceState(null, '', window.location.pathname + (query ? '?' + query : '') + window.location.hash);
    }
}

// --- Foreground / Reconnect ---
document.addEventListener('visibilitychange', () => {
    if (!document.hidden) handleForeground();
});
window.addEventListener('pageshow', (event) => {
    if (event.persisted) handleForeground();
});

let _fgDebounce = null;
function handleForeground() {
    clearTimeout(_fgDebounce);
    _fgDebounce = setTimeout(_doForeground, 50);
}
function _doForeground() {
    if (!socket.connected) { socket.connect(); return; }
    for (const pane of paneController.visibleIds()) {
        if (pane <= 2 || paneController.get(pane).surface !== 'terminal' || !paneController.get(pane).terminalSession) continue;
        setTimeout(() => {
            const session = paneController.get(pane).terminalSession;
            _paneSession[pane] = session;
            showTermInPane(session, pane);
            emitWithCsrf('attach_session', {terminal: pane, session, skip_replay: true});
            setTimeout(doFit, 100);
        }, 200);
    }
    if (paneController.get(1).terminalSession && paneController.get(1).surface === 'terminal' && (!(typeof desktopLayout !== 'undefined' && desktopLayout.enabled) || paneController.visibleIds().includes(1))) {
        setTimeout(() => {
            _paneSession[1] = paneController.get(1).terminalSession;
            showTermInPane(paneController.get(1).terminalSession, 1);
            emitWithCsrf('attach_session', { terminal: 1, session: paneController.get(1).terminalSession, skip_replay: true });
            setTimeout(doFit, 100);
        }, 200);
    }
    if (paneController.get(2).terminalSession && paneController.get(2).surface === 'terminal' && (typeof desktopLayout !== 'undefined' && desktopLayout.enabled ? paneController.visibleIds().includes(2) : isSplit)) {
        setTimeout(() => {
            _paneSession[2] = paneController.get(2).terminalSession;
            showTermInPane(paneController.get(2).terminalSession, 2);
            emitWithCsrf('attach_session', { terminal: 2, session: paneController.get(2).terminalSession, skip_replay: true });
            setTimeout(doFit, 100);
        }, 200);
    }
    setTimeout(() => {
        const activeTerm = getTermForPane(activeTerminal);
        if (paneController.get(activeTerminal).surface === 'terminal' && activeTerm) activeTerm.focus();
        // iOS: re-toggle spacers after returning from background
        if (/iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) {
            document.querySelectorAll('.ios-spacer').forEach(s => {
                s.style.display = 'none';
                setTimeout(() => { s.style.display = ''; }, 100);
            });
        }
    }, 400);
}

function syncActiveChatPanes() {
    // Collect chat session IDs from both panes and tell backend which are active
    const chatIds = [];
    for (const pane of paneController.contextIds()) {
        if (paneController.get(pane).surface !== 'browser') continue;
        const iframe = document.querySelector(`#browser${pane} iframe`);
        if (!iframe || !iframe.src) continue;
        const m = iframe.src.match(/\/chat\/([^/?#]+)/);
        if (m) chatIds.push(m[1]);
    }
    const panes = {};
    for (const pane of paneController.contextIds()) {
        const v = paneController.context(pane);
        let description = v.description;
        if (v.type === 'chat') description = 'this chat';
        else if (v.type === 'jupyter') description = `Jupyter notebook "${v.notebook}"`;
        else if (v.type === 'notebook') description = `SilverBullet notebook "${v.notebook}"`;
        else if (v.type === 'terminal') description = `terminal session "${v.session || 'none'}"`;
        else if (v.type === 'desktop') description = 'Kasm desktop';
        if (description) panes['pane' + pane] = description;
    }
    emitWithCsrf('acp_set_active_panes', { session_ids: chatIds, panes });
}

// Called from core.js on socket 'connected'
function onSocketConnected() {
    // Re-register active panes on every connect/reconnect to prevent idle reaper killing them
    syncActiveChatPanes();
    emitWithCsrf('get_sessions');
    if (window._urlParamsProcessed) { handleForeground(); return; }
    if (!paneController.restore() && paneController.get(1).terminalSession) {
        handleForeground();
    }
}

// --- Desktop ---
function ensureDesktopIframe(browser) {
    let iframe = browser.querySelector('iframe');
    if (!iframe) {
        iframe = document.createElement('iframe');
        iframe.src = '/kasm/?resize=remote&enable_ime=1&api_key=' + encodeURIComponent(window.FERNANDO_API_KEY) + '#show_control_bar=1';
        iframe.allow = 'autoplay; clipboard-read; clipboard-write';
        iframe.setAttribute('allowfullscreen', '');
        iframe.setAttribute('webkitallowfullscreen', '');
        iframe.setAttribute('mozallowfullscreen', '');
        browser.appendChild(iframe);
    }
    monitorDesktopUpdate();
    return iframe;
}

let desktopUpdateTimer = null;
function monitorDesktopUpdate() {
    if (desktopUpdateTimer !== null) return;
    desktopUpdateTimer = setTimeout(async () => {
        const frames = [...document.querySelectorAll('iframe')].filter(frame => frame.src.startsWith(window.location.origin + '/kasm/'));
        if (frames.length) {
            try {
                const response = await fetch('/api/desktop/status?logs=0', {headers: {'X-API-Key': window.FERNANDO_API_KEY}, cache: 'no-store'});
                if (response.ok) {
                    const state = await response.json();
                    for (const frame of frames) {
                        const waiting = frame.contentDocument?.getElementById('desktopUpdatePage');
                        const updateId = state.id || 'not-started';
                        if (!state.ready && !waiting && frame.dataset.desktopUpdate !== updateId) {
                            frame.dataset.desktopUpdate = updateId;
                            frame.src = frame.src;
                        }
                        if (state.ready) delete frame.dataset.desktopUpdate;
                    }
                }
            } catch (error) {
                console.error('Desktop status check failed', error);
            }
        }
        desktopUpdateTimer = null;
        if (frames.length) monitorDesktopUpdate();
    }, 3000);
}

function toggleKasmKeyboard() {
    for (const pn of paneController.panes.keys()) {
        if (paneController.get(pn).surface !== 'browser') continue;
        const iframe = document.getElementById('browser' + pn).querySelector('iframe');
        if (!iframe || !iframe.src.includes('/kasm/')) continue;
        try {
            const btn = iframe.contentDocument.getElementById('noVNC_keyboard_button');
            if (btn) { btn.click(); return; }
        } catch(e) {}
    }
}

function updateKbdBtn() {
    const hasDesktop = [...paneController.sessionTypes.values()].some(adapter => adapter.keyboardButton && [...paneController.panes.keys()].some(pn => paneController.isEmbedded(pn, adapter.type)));
    document.getElementById('kbdBtn').classList.toggle('kbdVisible', hasDesktop);
    const selectedPane = paneController.get(activeTerminal);
    const hasTerminal = selectedPane.surface === 'terminal' && Boolean(selectedPane.terminalSession);
    document.getElementById('resizeBtn').classList.toggle('resizeBtnVisible', hasTerminal);
    updateMobileControls();
}

function toggleDesktop() {
    return paneController.open('desktop');
}

// --- Jupyter ---
let _jupyterCounter = 0;
let _jupyterNamePaths = {}; // Track path by session name for sidebar restoration

// Get the group of the session in the active pane (used for default placement)
// Returns null if the active pane has no session or an ungrouped session
function getActivePaneGroupId() {
    const paneSession = paneController.get(activeTerminal).contentKey;
    const termSession = paneController.get(activeTerminal).terminalSession;
    const sessionKey = paneSession || termSession;
    if (sessionKey) {
        const groupId = _cachedSessionGroups[sessionKey];
        if (groupId !== undefined && groupId !== null) {
            return groupId;
        }
    }
    return null;
}

function openJupyter(name) {
    return paneController.open(name ? 'jupyter:' + name : 'jupyter');
}

function mountJupyter({ name, pane: activePane, browser }) {
    browser.innerHTML = '';
    browser.style.background = '#0d2848';
    const iframe = document.createElement('iframe');
    // Restore from URL-encoded path, or saved name→path map, otherwise construct from name
    let jpath = null;
    paneController.get(activePane).jupyterPath = null;
    if (name.startsWith('/jupyter/')) {
        jpath = name;
        // Extract display name from path
        if (jpath.includes('/notebooks/')) name = decodeURIComponent(jpath.split('/notebooks/')[1] || '').replace('.ipynb', '');
        else if (jpath.includes('/tree/')) name = decodeURIComponent(jpath.split('/tree/')[1] || '').replace(/\/+$/, '') || 'Jupyter';
        else if (jpath.includes('/edit/')) name = decodeURIComponent(jpath.split('/edit/')[1] || '').replace(/\/+$/, '');
        else name = 'Jupyter';
        paneController.get(activePane).contentKey = 'jupyter:' + name;
        _jupyterNamePaths[name] = jpath;
    } else if (_jupyterNamePaths[name]) {
        jpath = _jupyterNamePaths[name];
    }
    if (jpath) {
        iframe.src = jpath + (jpath.includes('?') ? '&' : '?') + 'api_key=' + encodeURIComponent(window.FERNANDO_API_KEY);
    } else {
        const isTreeView = name === 'Jupyter' || name === 'Jupyter Notebook' || name === 'Home' || name.match(/^Jupyter-\d+$/);
        const path = isTreeView ? '' : 'notebooks/' + encodeURIComponent(name) + '.ipynb';
        iframe.src = `/jupyter/${path}?api_key=` + encodeURIComponent(window.FERNANDO_API_KEY);
    }
    iframe.style.cssText = 'width:100%;height:100%;border:none;background:#0d2848';
    browser.appendChild(iframe);
    return { name };
}

// --- Notes (Notebooks) ---
function ensureNotebookIframe(browser, notebook) {
    browser.innerHTML = '';
    browser.style.background = '#0d2848';
    const iframe = document.createElement('iframe');
    iframe.src = `/notes/${encodeURIComponent(notebook)}/?api_key=` + encodeURIComponent(window.FERNANDO_API_KEY);
    iframe.style.cssText = 'width:100%;height:100%;border:none;background:#0d2848';
    iframe.allow = 'storage-access';
    browser.appendChild(iframe);
    return iframe;
}

function openNotebook(notebook) {
    return paneController.open('notebook:' + notebook);
}

function showNotebookPicker() {
    // Preserve target group from new session modal before closing it
    window._notebookTargetGroupId = newSessionTargetGroupId;
    closeNewSessionModal();
    document.getElementById('notebookPickerModal').classList.add('open');
    emitWithCsrf('list_notebooks');
}

function closeNotebookPicker() {
    document.getElementById('notebookPickerModal').classList.remove('open');
    window._notebookTargetGroupId = null;
}

function openSelectedNotebook() {
    const sel = document.getElementById('notebookSelect');
    const name = sel.value;
    if (!name) return;
    const savedGroupId = window._notebookTargetGroupId;
    closeNotebookPicker();
    window._notebookTargetGroupId = savedGroupId;
    openNotebook(name);
}

function promptCreateNotebook() {
    // Preserve target group through to create modal
    const savedGroupId = window._notebookTargetGroupId;
    document.getElementById('notebookPickerModal').classList.remove('open');
    window._notebookTargetGroupId = savedGroupId;
    const modal = document.getElementById('notebookCreateModal');
    const input = document.getElementById('notebookNameInput');
    input.value = '';
    modal.classList.add('open');
    input.focus();
}

function closeCreateNotebook() {
    document.getElementById('notebookCreateModal').classList.remove('open');
    window._notebookTargetGroupId = null;
}

let pendingNotebookOpen = null;

function submitCreateNotebook() {
    const name = document.getElementById('notebookNameInput').value.trim().toLowerCase();
    if (!name) return;
    pendingNotebookOpen = { name, groupId: window._notebookTargetGroupId };
    emitWithCsrf('create_notebook', { name: name });
    closeCreateNotebook();
}

function deleteSelectedNotebook() {
    const sel = document.getElementById('notebookSelect');
    const name = sel.value;
    if (!name) return;
    showConfirm('Delete notebook "' + name + '"? This cannot be undone.').then(confirmed => {
        if (!confirmed) return;
        emitWithCsrf('delete_notebook', { name: name });
    });
}

socket.on('notebook_deleted', (data) => {
    emitWithCsrf('list_notebooks');
    for (const pn of paneController.panes.keys()) {
        if (paneController.get(pn).contentKey === data.name) {
            paneController.get(pn).contentKey = null;
            document.getElementById(`browser${pn}`).innerHTML = '';
        }
    }
});

socket.on('notebooks_list', (data) => {
    const sel = document.getElementById('notebookSelect');
    sel.innerHTML = '';
    (data.notebooks || []).forEach(nb => {
        const opt = document.createElement('option');
        opt.value = nb.name;
        opt.textContent = nb.name + (nb.running ? ' (running)' : '');
        sel.appendChild(opt);
    });
    if (sel.options.length === 0) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = 'No notebooks — create one';
        sel.appendChild(opt);
    }
});

// Forward Jupyter commands from websocket to the Jupyter iframe
socket.on('jupyter_cmd', (data) => {
    const receivers = [];
    const target = (data.notebook || '').replace(/\.ipynb$/i, '');
    for (const pn of paneController.panes.keys()) {
        const iframe = document.querySelector(`#browser${pn} iframe`);
        if (iframe && iframe.src && iframe.src.includes('/jupyter/') && iframe.contentWindow) {
            // Extract notebook name from iframe URL (e.g. /jupyter/notebooks/Untitled4.ipynb or /jupyter/notebooks/sub/dir/ee44.ipynb)
            const m = iframe.src.match(/\/notebooks\/(.+?)\.ipynb/);
            const iframeName = m ? decodeURIComponent(m[1]).split('/').pop() : '';
            if (target && iframeName !== target) continue;
            iframe.contentWindow.postMessage({type: 'jupyter-cmd', ...data}, window.location.origin);
            receivers.push(pn);
        }
    }
    // Emit an ack so MCP knows how many iframes received the command
    emitWithCsrf('jupyter_cmd_ack', {
        id: data.id || '',
        receivers: receivers.length,
    });
});

socket.on('notebook_created', (data) => {
    emitWithCsrf('list_notebooks');
    const name = data.notebook && data.notebook.name;
    if (pendingNotebookOpen && name === pendingNotebookOpen.name) {
        window._notebookTargetGroupId = pendingNotebookOpen.groupId;
        pendingNotebookOpen = null;
        openNotebook(name);
    }
});

socket.on('notebook_started', (data) => {
    paneController.ready('notebook:' + data.name);
});

socket.on('notebook_error', (data) => {
    showAlert('Notebook error: ' + data.error);
    // Revert pane if it was waiting
    for (const pn of paneController.panes.keys()) {
        if (paneController.get(pn).surface === 'browser' && paneController.get(pn).contentKey) {
            const browser = document.getElementById(`browser${pn}`);
            if (browser.querySelector('iframe') === null) {
                paneController.showTerminal(pn);
            }
        }
    }
});

function restartDesktop() {
    showConfirm('Restart the desktop container? This will kill all running desktop applications.').then(confirmed => {
        if (!confirmed) return;
        emitWithCsrf('restart_desktop');
    });
}

socket.on('desktop_restart_error', (data) => { showAlert('Error: ' + data.error); });
socket.on('desktop_restarted', () => {
    [...paneController.panes.keys()].forEach(n => {
        const frame = document.getElementById(`browser${n}`)?.querySelector('iframe');
        if (frame?.src.startsWith(window.location.origin + '/kasm/')) frame.src = frame.src;
    });
});

function setPaneType(paneNum, type) {
    paneController.get(paneNum).surface = type;
    const terminal = document.getElementById(`terminal${paneNum}`);
    const browser = document.getElementById(`browser${paneNum}`);
    if (type === 'terminal') {
        terminal.classList.remove('hidden');
        browser.classList.add('hidden');
        setTimeout(doFit, 100);
    } else {
        terminal.classList.add('hidden');
        browser.classList.remove('hidden');
        ensureDesktopIframe(browser);
    }
    updateKbdBtn();
}

// --- Session List ---
function highlightSidebarItem(sessionKey, isSecondary, fast = false) {
    const item = document.querySelector(`.session-item[data-session="${sessionKey}"]`);
    
    if (isSecondary) {
        document.querySelectorAll('.session-item').forEach(el => el.classList.remove('secondary'));
        if (item) item.classList.add('secondary');
    } else {
        const currentActive = document.querySelector('.session-item.active');
        const isFocusSwitch = fast || (item && item.classList.contains('secondary'));
        const duration = isFocusSwitch ? 50 : 100;
        
        if (currentActive && currentActive !== item) {
            if (isFocusSwitch) currentActive.classList.add('fast');
            currentActive.classList.add('deselecting');
            currentActive.classList.remove('active');
            setTimeout(() => currentActive.classList.remove('deselecting', 'fast'), duration);
        } else if (currentActive === item) {
            return;
        }
        document.querySelectorAll('.session-item:not(.deselecting)').forEach(el => el.classList.remove('active'));
        if (item) {
            item.classList.remove('secondary', 'deselecting');
            if (isFocusSwitch) item.classList.add('fast');
            item.classList.add('active');
            if (isFocusSwitch) setTimeout(() => item.classList.remove('fast'), duration);
        }
    }
}

// Refresh both active and secondary highlights for split mode
function refreshSidebarHighlights() {
    if (typeof desktopLayout !== 'undefined' && desktopLayout.enabled) {
        const active = paneController.sessionKey(activeTerminal);
        const secondary = new Set(paneController.visibleIds().filter(id => id !== activeTerminal).map(id => paneController.sessionKey(id)));
        document.querySelectorAll('.session-item').forEach(item => {
            item.classList.toggle('active', item.dataset.session === active);
            item.classList.toggle('secondary', item.dataset.session !== active && secondary.has(item.dataset.session));
        });
        return;
    }
    const s1 = paneController.sessionKey(1);
    const s2 = paneController.sessionKey(2);
    
    if (isSplit) {
        if (activeTerminal === 1) {
            if (s1) highlightSidebarItem(s1, false);
            if (s2) highlightSidebarItem(s2, true);
        } else {
            if (s2) highlightSidebarItem(s2, false);
            if (s1) highlightSidebarItem(s1, true);
        }
    } else {
        const s = activeTerminal === 1 ? s1 : s2;
        if (s) highlightSidebarItem(s, false);
    }
}

function updatePaneBorders() {
    const c1 = document.getElementById('terminal1-container');
    const c2 = document.getElementById('terminal2-container');
    
    // Reset borders
    c1.style.removeProperty('border-color');
    c2.style.removeProperty('border-color');
    
    // Get session keys for both panes
    const s1 = paneController.sessionKey(1);
    const s2 = paneController.sessionKey(2);
    
    const defaultColor = '#3465a3';
    
    // Apply group colors to pane borders (or default blue for ungrouped)
    function applyColor(container, sessionKey, isActive) {
        const groupId = _cachedSessionGroups[sessionKey];
        const group = groupId ? _cachedGroups.find(g => g.id === groupId) : null;
        container.toggleAttribute('data-group-selection', !!group);
        if (group) {
            container.style.setProperty('--group-selection-background', group.color);
            container.style.setProperty('--group-selection-foreground', groupColorForeground(group.color));
        } else {
            container.style.removeProperty('--group-selection-background');
            container.style.removeProperty('--group-selection-foreground');
        }
        if (!sessionKey || !isSplit) return;
        let color = defaultColor;
        if (groupId) {
            const group = _cachedGroups.find(g => g.id === groupId);
            if (group && group.color) {
                color = group.color;
            }
        }
        container.style.borderColor = isActive ? color : color + '60';
    }
    
    for (const pane of paneController.panes.keys()) {
        const container = paneController.elements(pane).container;
        container.style.removeProperty('border-color');
        applyColor(container, paneController.sessionKey(pane), activeTerminal === pane);
    }
}

let sessionListInitialized = false;
let lastSessionsKey = '';
let _cachedChatSessions = [];
let _cachedSessions = [];
let _cachedData = {};

// --- Project Groups ---
// Per-browser expand state: localStorage key -> expanded group IDs set
// Per-browser group order: localStorage key -> ordered group IDs array
const GROUP_ORDER_KEY = 'fernando_group_order';

function getCollapsedGroups() {
    const params = new URLSearchParams(window.location.search);
    const collapsed = params.get('collapsed');
    if (!collapsed) return new Set();
    return new Set(collapsed.split(',').filter(id => id));
}
function setCollapsedGroups(collapsed) {
    const params = new URLSearchParams(window.location.search);
    params.set('collapsed', [...collapsed].join(','));
    const newUrl = window.location.pathname + (params.toString() ? '?' + params.toString() : '');
    history.replaceState(null, '', newUrl);
    persistIosLayout();
}
function isGroupExpanded(groupId) {
    return !getCollapsedGroups().has(groupId);
}
function toggleGroupExpanded(groupId) {
    const collapsed = getCollapsedGroups();
    if (collapsed.has(groupId)) {
        collapsed.delete(groupId);
    } else {
        collapsed.add(groupId);
    }
    setCollapsedGroups(collapsed);
    return !collapsed.has(groupId);
}

// Parent agent collapse state (localStorage)
const COLLAPSED_PARENTS_KEY = 'fernando_collapsed_parents';
function getCollapsedParents() {
    try {
        const raw = localStorage.getItem(COLLAPSED_PARENTS_KEY) || '[]';
        return new Set(JSON.parse(raw));
    } catch { return new Set(); }
}
function setCollapsedParents(collapsed) {
    localStorage.setItem(COLLAPSED_PARENTS_KEY, JSON.stringify([...collapsed]));
}
function isParentExpanded(parentId) {
    return !getCollapsedParents().has(parentId);
}
function toggleParentExpanded(parentId) {
    const collapsed = getCollapsedParents();
    if (collapsed.has(parentId)) {
        collapsed.delete(parentId);
    } else {
        collapsed.add(parentId);
    }
    setCollapsedParents(collapsed);
    if (_cachedData && _cachedSessions !== undefined && _cachedChatSessions !== undefined) {
        updateSessionList(_cachedSessions, _cachedChatSessions, _cachedData);
    } else {
        emitWithCsrf('get_sessions');
    }
    return !collapsed.has(parentId);
}

function getGroupOrder() {
    try {
        return JSON.parse(localStorage.getItem(GROUP_ORDER_KEY) || '[]');
    } catch { return []; }
}
function setGroupOrder(order) {
    localStorage.setItem(GROUP_ORDER_KEY, JSON.stringify(order));
}

// Cached group data from server
let _cachedGroups = [];
let _cachedSessionGroups = {};

// Pastel color palette for groups
const GROUP_COLORS = [
    '#263fce', // blue (default) - vibrant blue
    '#3d8b40', // green - darker for white text
    '#b8860b', // yellow/gold - dark goldenrod
    '#c45c26', // orange - darker
    '#a62c2c', // red - crimson
    '#8b4dab', // purple - darker
    '#2a8a8a', // cyan/teal - darker
    '#a85d8a', // rose - darker
    '#64748b',
    '#b52b83',
    '#594237',
];

function chatSidebarLabel(chat) {
    const suffix = chat.name.match(/ \(fork(?:@(\d+))?\)$/);
    const kind = chat.session_kind || (suffix ? 'fork' : chat.parent_id ? 'subagent' : null);
    if (kind === 'fork') {
        const turn = chat.fork_turn ?? (suffix && suffix[1]) ?? '?';
        return { prefix: `FORK@${turn}:`, name: chat.name.replace(/(?: \(fork(?:@\d+)?\))+$/, '') };
    }
    return { prefix: kind === 'subagent' ? 'SUBAGENT:' : '', name: chat.name };
}

// Draw only relationships that are contiguous and visible in this group.
// Rows stay flat so selection, drag/drop, and collapse keep their existing behavior.
function connectSessionTree(sessionItems) {
    const stack = [];
    const nodes = [];
    sessionItems.forEach(item => {
        const parentIndex = stack.findIndex(node => node.id === item.dataset.treeParent);
        stack.length = parentIndex < 0 ? 0 : parentIndex + 1;
        const parent = stack[stack.length - 1] || null;
        const node = { item, id: item.dataset.treeId, parent, children: [], depth: stack.length };
        node.root = parent ? parent.root : node;
        if (parent) parent.children.push(node);
        nodes.push(node);
        if (node.id) stack.push(node);
    });
    nodes.forEach((node, index) => {
        // Only fade separators inside one agent's contiguous descendant tree.
        const next = nodes[index + 1];
        node.item.classList.toggle('tree-joined', !!(node.id && next && next.root === node.root));
        if (!node.id) return;
        node.item.style.setProperty('--tree-depth', node.depth);
        const gutter = document.createElement('span');
        gutter.className = 'session-tree';
        gutter.setAttribute('aria-hidden', 'true');
        function segment(level, kind) {
            const line = document.createElement('span');
            line.className = 'session-tree-line ' + kind;
            line.style.setProperty('--tree-level', level);
            gutter.appendChild(line);
        }
        if (node.parent) {
            const siblings = node.parent.children;
            segment(node.depth - 1, siblings[siblings.length - 1] === node ? 'branch last' : 'branch');
        }
        for (let ancestor = node.parent; ancestor && ancestor.parent; ancestor = ancestor.parent) {
            const siblings = ancestor.parent.children;
            if (siblings[siblings.length - 1] !== ancestor) segment(ancestor.depth - 1, 'continuation');
        }
        if (node.children.length) segment(node.depth, 'stem');
        node.item.appendChild(gutter);
    });
}

function createGroupElement(group, sessionItems, isExpanded, isFirst) {
    const wrapper = document.createElement('div');
    wrapper.className = 'group-wrapper';
    wrapper.dataset.groupId = group.id;
    
    const isUngrouped = group.id === '__ungrouped__';
    
    // Apply group color as subtle background tint (not for Ungrouped)
    const color = group.color || '#7ea8e3';
    if (!isUngrouped) {
        wrapper.style.setProperty('--group-color', color);
        wrapper.style.setProperty('--group-foreground', groupColorForeground(color));
        wrapper.setAttribute('data-group-selection', '');
        wrapper.style.setProperty('--group-selection-background', color);
        wrapper.style.setProperty('--group-selection-foreground', groupColorForeground(color));
        wrapper.style.background = color + '33'; // ~20% opacity tint
    }
    
    const header = document.createElement('div');
    header.className = 'group-header';
    header.draggable = !isUngrouped; // Can't drag the Ungrouped group
    header.dataset.groupId = group.id;
    
    // First group gets top border for transition from Desktop
    if (isFirst) {
        const borderColor = color ? `color-mix(in srgb, ${color} 25%, transparent)` : '#143151';
        header.style.borderTop = `1px solid ${borderColor}`;
    }
    
    const chevron = document.createElement('span');
    chevron.className = 'group-chevron' + (isExpanded ? ' expanded' : '');
    chevron.innerHTML = '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><polyline points="3 2 7 5 3 8"/></svg>';
    
    // Only show color dot for real groups
    const colorDot = document.createElement('span');
    colorDot.className = 'group-color-dot';
    if (!isUngrouped) {
        colorDot.style.background = color;
    } else {
        colorDot.style.display = 'none';
    }
    
    const nameSpan = document.createElement('span');
    nameSpan.className = 'group-name';
    nameSpan.textContent = group.name;
    
    header.appendChild(chevron);
    header.appendChild(colorDot);
    header.appendChild(nameSpan);
    
    const body = document.createElement('div');
    body.className = 'group-body' + (isExpanded ? ' expanded' : '');
    connectSessionTree(sessionItems);
    sessionItems.forEach(item => {
        // Apply group color to session items (not for Ungrouped)
        if (!isUngrouped) {
            item.style.setProperty('--group-color', color);
        }
        body.appendChild(item);
    });
    
    // Click to expand/collapse
    header.addEventListener('click', (e) => {
        if (e.target.closest('.group-color-dot')) return; // handled separately
        const nowExpanded = toggleGroupExpanded(group.id);
        chevron.classList.toggle('expanded', nowExpanded);
        body.classList.toggle('expanded', nowExpanded);
    });
    
    // Double-click to rename (not for Ungrouped)
    let clickTimer = null;
    nameSpan.addEventListener('click', (e) => {
        e.stopPropagation();
        if (e.detail === 2 && !isUngrouped) {
            clearTimeout(clickTimer);
            startGroupRename(group.id, nameSpan);
        } else {
            clickTimer = setTimeout(() => {
                const nowExpanded = toggleGroupExpanded(group.id);
                chevron.classList.toggle('expanded', nowExpanded);
                body.classList.toggle('expanded', nowExpanded);
            }, 250);
        }
    });
    
    // Color picker on dot click (not for Ungrouped)
    if (!isUngrouped) {
        colorDot.addEventListener('click', (e) => {
            e.stopPropagation();
            showGroupColorPicker(group.id, colorDot);
        });
        colorDot.addEventListener('touchend', (e) => {
            e.stopPropagation();
            e.preventDefault();
            showGroupColorPicker(group.id, colorDot);
        });
    }
    
    // Context menu (right-click) for rename/delete
    header.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        showGroupContextMenu(group.id, e.clientX, e.clientY, sessionItems.length);
    });
    
    // Long-press for mobile
    let holdTimer = null;
    header.addEventListener('touchstart', (e) => {
        holdTimer = setTimeout(() => {
            holdTimer = 'fired';
            showGroupContextMenu(group.id, e.touches[0].clientX, e.touches[0].clientY, sessionItems.length);
        }, 500);
    }, {passive: true});
    header.addEventListener('touchend', () => { if (holdTimer !== 'fired') clearTimeout(holdTimer); holdTimer = null; });
    header.addEventListener('touchmove', () => { 
        if (holdTimer === 'fired') dismissContextMenus();
        else clearTimeout(holdTimer); 
    });
    
    // Drag-and-drop for group reordering
    header.addEventListener('dragstart', (e) => {
        e.dataTransfer.setData('application/x-group-id', group.id);
        e.dataTransfer.effectAllowed = 'move';
        header.classList.add('dragging');
    });
    header.addEventListener('dragend', () => header.classList.remove('dragging'));
    
    wrapper.appendChild(header);
    wrapper.appendChild(body);
    
    // Drop zone for sessions - on the whole wrapper so it works even when collapsed
    setupDropZone(wrapper, group.id);
    setupGroupDropZone(wrapper, group.id);
    
    return wrapper;
}

function startGroupRename(groupId, nameSpan) {
    const oldName = nameSpan.textContent;
    const input = document.createElement('input');
    input.value = oldName;
    input.className = 'group-rename-input';
    nameSpan.replaceWith(input);
    input.focus();
    input.select();
    function commit() {
        if (!input.parentNode) return;
        const newName = input.value.trim();
        nameSpan.textContent = newName || oldName;
        input.replaceWith(nameSpan);
        if (newName && newName !== oldName) {
            emitWithCsrf('group_rename', { group_id: groupId, name: newName });
        }
    }
    input.addEventListener('keydown', (e) => {
        e.stopPropagation();
        if (e.key === 'Enter') { e.preventDefault(); commit(); }
        if (e.key === 'Escape') {
            nameSpan.textContent = oldName;
            input.replaceWith(nameSpan);
        }
    });
    input.addEventListener('blur', commit);
    input.addEventListener('click', (e) => e.stopPropagation());
}

function groupColorForeground(color) {
    const channels = color.slice(1).match(/../g).map(channel => {
        const value = parseInt(channel, 16) / 255;
        return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    });
    const luminance = channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722;
    return luminance > 0.179 ? '#000000' : '#ffffff';
}

let groupColorPickerCleanup = null;

function showGroupColorPicker(groupId, anchor) {
    if (groupColorPickerCleanup) groupColorPickerCleanup();
    
    const picker = document.createElement('div');
    picker.className = 'group-color-picker';
    const anchorRect = anchor.getBoundingClientRect();
    let customPanel = null;
    let dismissTimer = null;
    const controller = new AbortController();
    const close = () => {
        clearTimeout(dismissTimer);
        controller.abort();
        picker.remove();
        if (customPanel) customPanel.remove();
        groupColorPickerCleanup = null;
    };
    groupColorPickerCleanup = close;
    const position = () => {
        const viewport = window.visualViewport;
        const left = (viewport ? viewport.offsetLeft : 0) + 8;
        const top = (viewport ? viewport.offsetTop : 0) + 8;
        const right = left + (viewport ? viewport.width : window.innerWidth) - 16;
        const bottom = top + (viewport ? viewport.height : window.innerHeight) - 16;
        const rect = anchorRect;
        picker.style.left = Math.max(left, Math.min(rect.left, right - picker.offsetWidth)) + 'px';
        picker.style.top = Math.max(top, Math.min(rect.bottom + 4, bottom - picker.offsetHeight)) + 'px';
        if (!customPanel) return;
        customPanel.style.maxWidth = (right - left) + 'px';
        customPanel.style.maxHeight = (bottom - top) + 'px';
        const menu = picker.getBoundingClientRect();
        const width = customPanel.offsetWidth;
        const height = customPanel.offsetHeight;
        let x = menu.right + 6;
        let y = menu.top;
        if (x + width > right) {
            if (menu.left - width - 6 >= left) {
                x = menu.left - width - 6;
            } else {
                x = menu.left;
                y = menu.bottom + 6;
                if (y + height > bottom && menu.top - height - 6 >= top) y = menu.top - height - 6;
            }
        }
        customPanel.style.left = Math.max(left, Math.min(x, right - width)) + 'px';
        customPanel.style.top = Math.max(top, Math.min(y, bottom - height)) + 'px';
    };
    
    GROUP_COLORS.forEach(color => {
        const swatch = document.createElement('button');
        swatch.type = 'button';
        swatch.setAttribute('aria-label', color);
        swatch.className = 'color-swatch';
        swatch.style.background = color;
        swatch.addEventListener('click', () => {
            emitWithCsrf('group_set_color', { group_id: groupId, color: color });
            close();
        });
        picker.appendChild(swatch);
    });

    const custom = document.createElement('button');
    custom.type = 'button';
    custom.setAttribute('aria-label', 'Custom color');
    custom.className = 'color-swatch custom-color-swatch';
    custom.title = 'Custom color';
    const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    icon.setAttribute('viewBox', '0 0 24 24');
    icon.setAttribute('fill', 'none');
    icon.setAttribute('stroke', 'currentColor');
    icon.setAttribute('stroke-width', '1.5');
    icon.setAttribute('aria-hidden', 'true');
    const outline = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    outline.setAttribute('d', 'M12 3a9 9 0 1 0 0 18h1a2 2 0 0 0 1.4-3.4 1.5 1.5 0 0 1 1.1-2.6H17a4 4 0 0 0 4-4c0-4.4-4-8-9-8Z');
    icon.appendChild(outline);
    for (const [cx, cy] of [[7, 10], [10, 6.5], [15, 7], [18, 10.5]]) {
        const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        dot.setAttribute('cx', cx);
        dot.setAttribute('cy', cy);
        dot.setAttribute('r', '1');
        dot.setAttribute('fill', 'currentColor');
        icon.appendChild(dot);
    }
    custom.append(icon);
    custom.addEventListener('click', () => {
        if (customPanel) return;
        const panel = document.createElement('div');
        panel.className = 'group-custom-panel';
        customPanel = panel;
        const wheel = document.createElement('div');
        wheel.className = 'group-color-wheel';
        const ring = document.createElement('div');
        ring.className = 'group-color-ring';
        ring.setAttribute('aria-label', 'Hue');
        ring.setAttribute('role', 'slider');
        ring.setAttribute('aria-valuemin', '0');
        ring.setAttribute('aria-valuemax', '360');
        ring.tabIndex = 0;
        const hueMarker = document.createElement('span');
        hueMarker.className = 'group-hue-marker';
        ring.append(hueMarker);
        const field = document.createElement('div');
        field.className = 'group-color-field';
        field.setAttribute('aria-label', 'Saturation and brightness; enter an exact color in the hex input');
        const marker = document.createElement('span');
        field.append(marker);
        let hue = 0, saturation = 0, brightness = 0;
        const hex = document.createElement('input');
        hex.type = 'text';
        hex.className = 'settings-input';
        hex.maxLength = 7;
        hex.spellcheck = false;
        hex.setAttribute('aria-label', 'Hex color');
        const controls = document.createElement('div');
        controls.className = 'group-color-controls';
        const selectButton = document.createElement('button');
        selectButton.type = 'button';
        selectButton.className = 'sa-btn';
        selectButton.textContent = 'Select';
        const save = () => {
            if (!/^#[0-9a-f]{6}$/i.test(hex.value)) return;
            emitWithCsrf('group_set_color', { group_id: groupId, color: hex.value.toLowerCase() });
            close();
        };
        selectButton.addEventListener('click', save);
        const render = () => {
            const h = hue / 60;
            const s = saturation / 100;
            const v = brightness / 100;
            const channel = n => {
                const k = (n + h) % 6;
                return Math.round(255 * (v - v * s * Math.max(0, Math.min(k, 4 - k, 1)))).toString(16).padStart(2, '0');
            };
            hex.value = '#' + channel(5) + channel(3) + channel(1);
            hex.setAttribute('aria-invalid', 'false');
            selectButton.disabled = false;
            field.style.backgroundColor = `hsl(${hue} 100% 50%)`;
            ring.setAttribute('aria-valuenow', String(Math.round(hue)));
            const angle = hue * Math.PI / 180;
            hueMarker.style.left = (50 + 44 * Math.sin(angle)) + '%';
            hueMarker.style.top = (50 - 44 * Math.cos(angle)) + '%';
            marker.style.left = saturation + '%';
            marker.style.top = (100 - brightness) + '%';
        };
        const loadHex = color => {
            const [r, g, b] = color.slice(1).match(/../g).map(value => parseInt(value, 16) / 255);
            const max = Math.max(r, g, b), min = Math.min(r, g, b), delta = max - min;
            hue = delta === 0 ? 0 : (60 * (max === r ? (g - b) / delta : max === g ? (b - r) / delta + 2 : (r - g) / delta + 4) + 360) % 360;
            saturation = max === 0 ? 0 : delta / max * 100;
            brightness = max * 100;
            render();
            hex.value = color.toLowerCase();
        };
        hex.addEventListener('input', () => {
            const valid = /^#[0-9a-f]{6}$/i.test(hex.value);
            hex.setAttribute('aria-invalid', String(!valid));
            selectButton.disabled = !valid;
            if (valid) {
                loadHex(hex.value);
            }
        });
        const select = e => {
            const rect = field.getBoundingClientRect();
            saturation = Math.max(0, Math.min(100, (e.clientX - rect.left) / rect.width * 100));
            brightness = Math.max(0, Math.min(100, 100 - (e.clientY - rect.top) / rect.height * 100));
            render();
        };
        const selectHue = e => {
            const rect = ring.getBoundingClientRect();
            hue = (Math.atan2(e.clientX - rect.left - rect.width / 2, rect.top + rect.height / 2 - e.clientY) * 180 / Math.PI + 360) % 360;
            render();
        };
        ring.addEventListener('pointerdown', e => {
            if (e.button !== 0) return;
            ring.setPointerCapture(e.pointerId);
            selectHue(e);
        });
        ring.addEventListener('pointermove', e => {
            if (ring.hasPointerCapture(e.pointerId)) selectHue(e);
        });
        ring.addEventListener('pointerup', e => {
            if (!ring.hasPointerCapture(e.pointerId)) return;
            selectHue(e);
            ring.releasePointerCapture(e.pointerId);
        });
        ring.addEventListener('keydown', e => {
            if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
            e.preventDefault();
            hue = (hue + (['ArrowRight', 'ArrowUp'].includes(e.key) ? 1 : -1) + 360) % 360;
            render();
        });
        field.addEventListener('pointerdown', e => {
            if (e.button !== 0) return;
            field.setPointerCapture(e.pointerId);
            select(e);
        });
        field.addEventListener('pointermove', e => {
            if (field.hasPointerCapture(e.pointerId)) select(e);
        });
        field.addEventListener('pointerup', e => {
            if (!field.hasPointerCapture(e.pointerId)) return;
            select(e);
            field.releasePointerCapture(e.pointerId);
        });
        controls.append(hex, selectButton);
        wheel.append(ring, field);
        panel.append(wheel, controls);
        document.body.append(panel);
        loadHex(_cachedGroups.find(group => group.id === groupId).color);
        position();
    });
    picker.appendChild(custom);
    
    document.body.appendChild(picker);
    position();
    document.addEventListener('pointerdown', e => {
        if (!picker.contains(e.target) && !(customPanel && customPanel.contains(e.target)) && !anchor.contains(e.target)) close();
    }, { signal: controller.signal });
    document.addEventListener('pointermove', e => {
        if (e.pointerType === 'touch' || !window.matchMedia('(hover: hover)').matches) return;
        if (e.buttons || picker.contains(e.target) || (customPanel && customPanel.contains(e.target)) || anchor.contains(e.target)) {
            clearTimeout(dismissTimer);
            dismissTimer = null;
        } else if (dismissTimer === null) {
            dismissTimer = setTimeout(close, 250);
        }
    }, { signal: controller.signal });
    document.addEventListener('pointerout', e => {
        if (e.pointerType !== 'touch' && (!e.relatedTarget || e.relatedTarget.tagName === 'IFRAME') && dismissTimer === null) {
            dismissTimer = setTimeout(close, 250);
        }
    }, { signal: controller.signal });
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape') close();
    }, { signal: controller.signal });
    window.addEventListener('resize', position, { signal: controller.signal });
    if (window.visualViewport) {
        window.visualViewport.addEventListener('resize', position, { signal: controller.signal });
        window.visualViewport.addEventListener('scroll', position, { signal: controller.signal });
    }
}

let contextMenuCleanup = null;

function dismissContextMenus() {
    if (contextMenuCleanup) {
        contextMenuCleanup();
        contextMenuCleanup = null;
    }
    closeActiveSubmenu();
    document.querySelectorAll('.group-context-menu').forEach(m => m.remove());
}

function trackContextMenu(menu, templatesBtn = null, groupId = null) {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    let dismissTimer = null;
    let openTimer = null;
    let submenuTimer = null;
    let templatesRequested = false;
    const cancelOpen = () => {
        clearTimeout(openTimer);
        openTimer = null;
    };
    const scheduleDismiss = () => {
        cancelOpen();
        if (dismissTimer === null) dismissTimer = setTimeout(dismissContextMenus, 250);
    };
    const openTemplates = () => {
        cancelOpen();
        templatesRequested = true;
        clearTimeout(submenuTimer);
        submenuTimer = null;
        const rect = templatesBtn.getBoundingClientRect();
        showGroupTemplatesSubmenu(groupId, menu, rect.right, rect.top);
    };
    document.addEventListener('pointermove', e => {
        if (e.pointerType === 'touch') return;
        const inSubmenu = activeSubmenu && activeSubmenu.contains(e.target);
        if (menu.contains(e.target) || inSubmenu) {
            clearTimeout(dismissTimer);
            dismissTimer = null;
        } else {
            scheduleDismiss();
        }
        if (templatesBtn && (templatesBtn.contains(e.target) || inSubmenu)) {
            clearTimeout(submenuTimer);
            submenuTimer = null;
            if (!templatesRequested && openTimer === null && templatesBtn.contains(e.target)) {
                openTimer = setTimeout(openTemplates, 200);
            }
        } else {
            cancelOpen();
            if (submenuTimer === null) submenuTimer = setTimeout(() => {
                closeActiveSubmenu();
                templatesRequested = false;
                submenuTimer = null;
            }, 250);
        }
    }, options);
    document.addEventListener('pointerout', e => {
        if (e.pointerType !== 'touch' && (!e.relatedTarget || e.relatedTarget.tagName === 'IFRAME')) scheduleDismiss();
    }, options);
    document.addEventListener('pointerdown', e => {
        if (!menu.contains(e.target) && !(activeSubmenu && activeSubmenu.contains(e.target))) dismissContextMenus();
    }, options);
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape') dismissContextMenus();
    }, options);
    window.addEventListener('resize', dismissContextMenus, options);
    menu.addEventListener('click', e => {
        if (templatesBtn && templatesBtn.contains(e.target)) openTemplates();
        else dismissContextMenus();
    }, options);
    contextMenuCleanup = () => {
        controller.abort();
        clearTimeout(dismissTimer);
        clearTimeout(submenuTimer);
        cancelOpen();
    };
}

function appendPageTitleAction(menu, label) {
    const button = document.createElement('div');
    button.className = 'context-menu-item';
    button.textContent = 'Set page title';
    button.onclick = () => {
        paneController.setPageTitle(label.textContent);
        menu.remove();
    };
    menu.appendChild(button);
}

function showSessionContextMenu(sessionKey, x, y, onRename, onClose, onSleep, onClone, onCollapse) {
    dismissContextMenus();
    
    const menu = document.createElement('div');
    menu.className = 'group-context-menu';
    
    const sidebarItem = [...document.querySelectorAll('.session-item')].find(item => item.dataset.session === sessionKey);

    if (sessionKey.startsWith('chat:')) {
        const chatId = sessionKey.slice(5);
        const idRow = document.createElement('div');
        idRow.className = 'context-menu-item context-menu-id-row';
        idRow.style.cssText = 'display:flex;align-items:center;gap:8px;font-family:monospace;font-size:12px;cursor:default;';
        
        const idText = document.createElement('span');
        idText.textContent = chatId;
        idText.style.color = '#7aa2f7';
        
        const copyBtn = document.createElement('button');
        copyBtn.type = 'button';
        copyBtn.className = 'context-menu-copy-btn';
        copyBtn.style.cssText = 'background:none;border:none;padding:2px;cursor:pointer;display:flex;align-items:center;color:#666;';
        copyBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>';
        copyBtn.title = 'Copy chat ID';
        copyBtn.onclick = async (e) => {
            e.stopPropagation();
            await navigator.clipboard.writeText(chatId);
            copyBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#4ade80" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
            setTimeout(() => {
                copyBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>';
            }, 1500);
        };
        
        idRow.appendChild(idText);
        idRow.appendChild(copyBtn);
        menu.appendChild(idRow);
        appendPageTitleAction(menu, sidebarItem.querySelector('.session-name'));
        const downloadBtn = document.createElement('a');
        downloadBtn.className = 'context-menu-item';
        downloadBtn.textContent = 'Download chat';
        downloadBtn.style.cssText = 'display:block;color:inherit;text-decoration:none;';
        downloadBtn.href = '/api/chats/' + encodeURIComponent(chatId) + '/download?api_key=' + encodeURIComponent(window.FERNANDO_API_KEY);
        downloadBtn.download = 'fernando-chat-' + chatId + '.jsonl';
        menu.appendChild(downloadBtn);
    }

    if (onRename) {
        const renameBtn = document.createElement('div');
        renameBtn.className = 'context-menu-item';
        renameBtn.textContent = 'Rename';
        renameBtn.onclick = () => { menu.remove(); onRename(); };
        menu.appendChild(renameBtn);
    }
    
    if (onClone) {
        const cloneBtn = document.createElement('div');
        cloneBtn.className = 'context-menu-item';
        cloneBtn.textContent = 'Fork';
        cloneBtn.onclick = () => { menu.remove(); onClone(); };
        menu.appendChild(cloneBtn);
    }
    
    if (onCollapse) {
        const collapseBtn = document.createElement('div');
        collapseBtn.className = 'context-menu-item';
        collapseBtn.textContent = onCollapse.isCollapsed ? 'Expand Subagents' : 'Collapse Subagents';
        collapseBtn.onclick = () => { menu.remove(); onCollapse.toggle(); };
        menu.appendChild(collapseBtn);
    }
    
    if (!sessionKey.startsWith('chat:')) {
        appendPageTitleAction(menu, sidebarItem.querySelector('.session-name'));
    }

    if (onSleep) {
        const chat = _cachedChatSessions.find(c => 'chat:' + c.id === sessionKey);
        const sleeping = chat && !chat.loaded;
        const sleepBtn = document.createElement('div');
        sleepBtn.className = 'context-menu-item';
        sleepBtn.textContent = sleeping ? 'Wake' : 'Sleep';
        sleepBtn.onclick = () => {
            menu.remove();
            if (sleeping) emitWithCsrf('acp_wake', { session_id: chat.id });
            else onSleep();
        };
        menu.appendChild(sleepBtn);
    }
    
    if (onClose) {
        const chatParent = sessionKey.startsWith('chat:') && chatHasDescendants(sessionKey);
        const closeBtn = document.createElement('div');
        closeBtn.className = 'context-menu-item danger';
        closeBtn.textContent = chatParent ? 'Archive parent' : paneController.adapter(sessionKey)?.closeLabel || 'Close';
        closeBtn.onclick = () => { menu.remove(); if (chatParent) archiveChatSelection(sessionKey, false); else onClose(); };
        menu.appendChild(closeBtn);
        if (chatParent) {
            const archiveAll = document.createElement('div');
            archiveAll.className = 'context-menu-item danger';
            archiveAll.textContent = 'Archive all';
            archiveAll.onclick = () => { menu.remove(); archiveChatSelection(sessionKey, true); };
            menu.appendChild(archiveAll);
        }
    }
    
    document.body.appendChild(menu);
    menu.style.left = x + 'px';
    menu.style.top = y + 'px';
    
    const menuRect = menu.getBoundingClientRect();
    if (menuRect.right > window.innerWidth) menu.style.left = (window.innerWidth - menuRect.width - 10) + 'px';
    if (menuRect.bottom > window.innerHeight) menu.style.top = (window.innerHeight - menuRect.height - 10) + 'px';
    
    trackContextMenu(menu);
}

function showGroupContextMenu(groupId, x, y, sessionCount, archived = false) {
    dismissContextMenus();

    const menu = document.createElement('div');
    menu.className = 'group-context-menu';

    const sidebarGroup = [...document.querySelectorAll('.group-wrapper')].find(item => item.dataset.groupId === groupId);

    const searchBtn = document.createElement('div');
    searchBtn.className = 'context-menu-item';
    searchBtn.textContent = 'Search group';
    searchBtn.onclick = () => {
        menu.remove();
        searchConversationGroup(groupId);
    };

    const newSessionBtn = document.createElement('div');
    newSessionBtn.className = 'context-menu-item';
    newSessionBtn.textContent = 'New Session';
    newSessionBtn.onclick = () => {
        menu.remove();
        openNewSessionModal(groupId);
    };
    if (!archived) menu.appendChild(newSessionBtn);

    if (groupId === '__ungrouped__' || archived) {
        menu.appendChild(searchBtn);
        appendPageTitleAction(menu, sidebarGroup.querySelector('.group-name'));
        document.body.appendChild(menu);
        const menuRect = menu.getBoundingClientRect();
        menu.style.left = Math.max(0, Math.min(x, window.innerWidth - menuRect.width - 10)) + 'px';
        menu.style.top = Math.max(0, Math.min(y, window.innerHeight - menuRect.height - 10)) + 'px';
        trackContextMenu(menu);
        return;
    }

    const templatesBtn = document.createElement('div');
    templatesBtn.className = 'context-menu-item has-submenu';
    templatesBtn.textContent = 'Context templates';
    const arrow = document.createElement('span');
    arrow.className = 'submenu-arrow';
    arrow.textContent = '▸';
    templatesBtn.appendChild(arrow);
    menu.appendChild(templatesBtn);
    menu.appendChild(searchBtn);
    
    const renameBtn = document.createElement('div');
    renameBtn.className = 'context-menu-item';
    renameBtn.textContent = 'Rename';
    renameBtn.onclick = () => {
        menu.remove();
        const nameSpan = document.querySelector(`.group-wrapper[data-group-id="${groupId}"] .group-name`);
        if (nameSpan) startGroupRename(groupId, nameSpan);
    };
    menu.appendChild(renameBtn);
    
    appendPageTitleAction(menu, sidebarGroup.querySelector('.group-name'));

    const wakeAllBtn = document.createElement('div');
    wakeAllBtn.className = 'context-menu-item';
    wakeAllBtn.textContent = 'Wake All Chats';
    wakeAllBtn.onclick = () => {
        menu.remove();
        emitWithCsrf('acp_wake_group', { group_id: groupId });
    };
    menu.appendChild(wakeAllBtn);
    
    const sleepAllBtn = document.createElement('div');
    sleepAllBtn.className = 'context-menu-item';
    sleepAllBtn.textContent = 'Sleep All Chats';
    sleepAllBtn.onclick = () => {
        menu.remove();
        emitWithCsrf('acp_sleep_group', { group_id: groupId });
    };
    menu.appendChild(sleepAllBtn);

    const autoArchiveLabel = document.createElement('label');
    autoArchiveLabel.className = 'context-menu-item auto-archive-option';
    autoArchiveLabel.onclick = event => event.stopPropagation();
    const autoArchiveCheckbox = document.createElement('input');
    autoArchiveCheckbox.type = 'checkbox';
    autoArchiveCheckbox.checked = _cachedGroups.find(group => group.id === groupId)?.auto_archive_sleeping_chats === true;
    autoArchiveLabel.append(autoArchiveCheckbox, document.createTextNode(' Auto-Archive Chats'));
    autoArchiveCheckbox.onchange = async () => {
        const enabled = autoArchiveCheckbox.checked;
        autoArchiveCheckbox.disabled = true;
        try {
            const result = await contextAction('group_set_auto_archive', {group_id: groupId, enabled});
            const group = _cachedGroups.find(item => item.id === groupId);
            if (group) Object.assign(group, result.group);
            autoArchiveCheckbox.checked = result.group.auto_archive_sleeping_chats === true;
        } catch (error) {
            autoArchiveCheckbox.checked = !enabled;
            showAlert(error.message);
        } finally {
            autoArchiveCheckbox.disabled = false;
        }
    };
    menu.appendChild(autoArchiveLabel);
    
    const archiveBtn = document.createElement('div');
    archiveBtn.className = 'context-menu-item danger';
    archiveBtn.textContent = 'Archive';
    archiveBtn.onclick = () => {
        menu.remove();
        let saving;
        try { saving = paneController.flushGroup(groupId); }
        catch (error) { showAlert(error.message); return; }
        if (saving) saving.then(() => emitWithCsrf('group_archive', { group_id: groupId })).catch(error => showAlert(error.message));
        else emitWithCsrf('group_archive', { group_id: groupId });
    };
    menu.appendChild(archiveBtn);

    const deleteBtn = document.createElement('div');
    deleteBtn.className = 'context-menu-item danger';
    deleteBtn.textContent = sessionCount > 0 ? 'Delete (move sessions out)' : 'Delete';
    deleteBtn.onclick = () => {
        menu.remove();
        emitWithCsrf('group_delete', { group_id: groupId });
    };
    menu.appendChild(deleteBtn);
    
    document.body.appendChild(menu);
    menu.style.left = x + 'px';
    menu.style.top = y + 'px';
    
    // Keep menu in viewport
    const menuRect = menu.getBoundingClientRect();
    if (menuRect.right > window.innerWidth) menu.style.left = (window.innerWidth - menuRect.width - 10) + 'px';
    if (menuRect.bottom > window.innerHeight) menu.style.top = (window.innerHeight - menuRect.height - 10) + 'px';
    
    trackContextMenu(menu, templatesBtn, groupId);
}

function setupDropZone(element, groupId) {
    let dragCounter = 0; // Track enter/leave for child elements
    
    // Get the group color for this drop zone
    function getGroupColor() {
        if (groupId === '__ungrouped__' || !groupId) return '#3465a3'; // default blue
        const group = _cachedGroups.find(g => g.id === groupId);
        return group && group.color ? group.color : '#3465a3';
    }
    
    element.addEventListener('dragenter', (e) => {
        if (e.dataTransfer.types.includes('application/x-session-key')) {
            e.preventDefault();
            dragCounter++;
            element.classList.add('drop-target');
            // Apply group-colored styling
            const color = getGroupColor();
            element.style.outline = `2px dashed ${color}`;
            element.style.background = `${color}20`;
        }
    });
    element.addEventListener('dragover', (e) => {
        if (e.dataTransfer.types.includes('application/x-session-key')) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
        }
    });
    element.addEventListener('dragleave', (e) => {
        dragCounter--;
        if (dragCounter === 0) {
            element.classList.remove('drop-target');
            element.style.removeProperty('outline');
            element.style.removeProperty('background');
        }
    });
    element.addEventListener('drop', (e) => {
        dragCounter = 0;
        element.classList.remove('drop-target');
        element.style.removeProperty('outline');
        element.style.removeProperty('background');
        const sessionKey = e.dataTransfer.getData('application/x-session-key');
        if (sessionKey) {
            e.preventDefault();
            e.stopPropagation();
            const targetGroupId = groupId === '__ungrouped__' ? null : groupId;
            emitWithCsrf('group_move_session', { session_key: sessionKey, group_id: targetGroupId });
        }
    });
}

function setupGroupDropZone(wrapper, groupId) {
    wrapper.addEventListener('dragover', (e) => {
        if (e.dataTransfer.types.includes('application/x-group-id')) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
            const rect = wrapper.getBoundingClientRect();
            const midY = rect.top + rect.height / 2;
            wrapper.classList.remove('drop-above', 'drop-below');
            wrapper.classList.add(e.clientY < midY ? 'drop-above' : 'drop-below');
        }
    });
    wrapper.addEventListener('dragleave', () => wrapper.classList.remove('drop-above', 'drop-below'));
    wrapper.addEventListener('drop', (e) => {
        const draggedGroupId = e.dataTransfer.getData('application/x-group-id');
        wrapper.classList.remove('drop-above', 'drop-below');
        if (draggedGroupId && draggedGroupId !== groupId) {
            e.preventDefault();
            const rect = wrapper.getBoundingClientRect();
            const midY = rect.top + rect.height / 2;
            const insertBefore = e.clientY < midY;
            reorderGroup(draggedGroupId, groupId, insertBefore);
        }
    });
}

function reorderGroup(draggedId, targetId, insertBefore) {
    const groups = _cachedGroups.map(g => g.id);
    const currentOrder = getGroupOrder();
    // Merge: currentOrder first, then any groups not in currentOrder
    const orderedIds = [...currentOrder.filter(id => groups.includes(id)), ...groups.filter(id => !currentOrder.includes(id))];
    
    const dragIdx = orderedIds.indexOf(draggedId);
    if (dragIdx === -1) return;
    orderedIds.splice(dragIdx, 1);
    
    let targetIdx = orderedIds.indexOf(targetId);
    if (!insertBefore) targetIdx++;
    orderedIds.splice(targetIdx, 0, draggedId);
    
    setGroupOrder(orderedIds);
    emitWithCsrf('get_sessions'); // Refresh to apply new order
}

function makeSessionDraggable(item, sessionKey) {
    item.draggable = true;
    item.addEventListener('dragstart', (e) => {
        e.dataTransfer.setData('application/x-session-key', sessionKey);
        e.dataTransfer.effectAllowed = 'move';
        item.classList.add('dragging');
        if (typeof desktopLayout !== 'undefined') desktopLayout.startDrag(sessionKey);
    });
    item.addEventListener('dragend', () => item.classList.remove('dragging'));
}

function updateSessionList(sessions, chatSessions, data) {
    // Cache for live status updates
    _cachedSessions = sessions;
    _cachedChatSessions = chatSessions;
    _cachedData = data;
    _cachedGroups = data.groups || [];
    _cachedSessionGroups = data.session_groups || {};
    
    const sessionList = document.getElementById('sessionList');

    paneController.restore(sessions);

    if (showArchived) {
        sessionListInitialized = false;
        updatePaneBorders();
        return;
    }

    const inventory = paneController.inventory({ ...data, sessions, chat_sessions: chatSessions });
    const groupsKey = JSON.stringify(_cachedGroups) + '|' + JSON.stringify(_cachedSessionGroups);
    const collapsedKey = JSON.stringify([...getCollapsedParents()].sort());
    const searchingConversations = !!document.getElementById('archiveSearch').value.trim();
    const newKey = JSON.stringify(inventory.map(({ adapter, ...session }) => JSON.stringify(adapter.sidebarKey ? adapter.sidebarKey(session) : session)).sort()) + '|' + groupsKey + '|' + collapsedKey + '|' + searchingConversations;
    if (sessionListInitialized && lastSessionsKey === newKey) return;
    if (document.querySelector('#sessionList .session-rename-input')) return;
    sessionListInitialized = true;
    lastSessionsKey = newKey;

    // Build everything in a fragment to avoid flicker
    const fragment = document.createDocumentFragment();
    
    const allItems = Object.create(null);
    for (const session of inventory) {
        if (session.hidden && !searchingConversations) continue;
        const element = paneController.sidebarItem(session);
        if (session.pinned) fragment.appendChild(element);
        else allItems[session.key] = { element, groupId: _cachedSessionGroups[session.groupKey || session.key] || null };
    }

    if (!new URLSearchParams(window.location.search).has('collapsed')) {
        const groupSizes = new Map();
        for (const item of Object.values(allItems)) {
            const groupId = item.groupId || '__ungrouped__';
            groupSizes.set(groupId, (groupSizes.get(groupId) || 0) + 1);
        }
        setCollapsedGroups(new Set([...groupSizes].filter(([, count]) => count >= 7).map(([id]) => id)));
    }

    // Get local group order, merge with server groups
    const localOrder = getGroupOrder();
    const serverGroupIds = _cachedGroups.map(g => g.id);
    const orderedGroupIds = [
        ...localOrder.filter(id => serverGroupIds.includes(id)),
        ...serverGroupIds.filter(id => !localOrder.includes(id))
    ];
    
    let isFirstGroup = true;
    orderedGroupIds.forEach(groupId => {
        const group = _cachedGroups.find(g => g.id === groupId);
        if (!group) return;
        const sessionItems = Object.entries(allItems)
            .filter(([k, v]) => v.groupId === groupId)
            .map(([k, v]) => v.element);
        const groupEl = createGroupElement(group, sessionItems, isGroupExpanded(groupId), isFirstGroup);
        fragment.appendChild(groupEl);
        isFirstGroup = false;
    });

    // Render ungrouped sessions as a collapsible "Other" group
    const ungroupedItems = Object.entries(allItems)
        .filter(([k, v]) => !v.groupId)
        .map(([k, v]) => v.element);
    
    if (ungroupedItems.length > 0) {
        const ungroupedGroup = { id: '__ungrouped__', name: 'Other', color: null };
        // If no real groups exist, Other is the first group
        const ungroupedEl = createGroupElement(ungroupedGroup, ungroupedItems, isGroupExpanded('__ungrouped__'), isFirstGroup);
        fragment.appendChild(ungroupedEl);
    }

    // New Group button at bottom
    const newGroupBtn = document.createElement('div');
    newGroupBtn.className = 'new-group-btn';
    newGroupBtn.innerHTML = '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="5" y1="1" x2="5" y2="9"/><line x1="1" y1="5" x2="9" y2="5"/></svg> New Group';
    newGroupBtn.onclick = () => emitWithCsrf('group_create', { name: 'New Group' });
    fragment.appendChild(newGroupBtn);

    // Replace all children at once to avoid flicker
    sessionList.replaceChildren(fragment);

    // Re-highlight both panes
    refreshSidebarHighlights();
    
    // Update pane borders with group colors
    updatePaneBorders();
    
    if (showArchived) {
        document.querySelectorAll('#sessionList > .session-item:not(.archived-item)').forEach(el => el.style.display = 'none');
        document.querySelectorAll('#sessionList > .group-wrapper').forEach(el => el.style.display = 'none');
        document.querySelectorAll('#sessionList > .new-group-btn').forEach(el => el.style.display = 'none');
        emitWithCsrf('acp_list_archived');
    } else {
        filterArchivedEntries(document.getElementById('archiveSearch').value.trim());
    }
}

// Listen for group updates
socket.on('group_created', () => emitWithCsrf('get_sessions'));
socket.on('group_updated', () => emitWithCsrf('get_sessions'));
socket.on('group_deleted', () => emitWithCsrf('get_sessions'));
socket.on('group_archived', data => {
    const members = new Set(data.members);
    for (const pane of paneController.panes.keys()) {
        if (members.has(paneController.get(pane).contentKey)) {
            paneController.showTerminal(pane, { clearContent: true, emptyBrowser: true, fit: true });
        }
    }
    updateKbdBtn();
    emitWithCsrf('get_sessions');
});
socket.on('group_restored', data => {
    for (const pane of paneController.panes.keys()) {
        if (_cachedSessionGroups[paneController.get(pane).contentKey] === data.group_id) {
            paneController.showTerminal(pane, { clearContent: true, emptyBrowser: true, fit: true });
        }
    }
    updateKbdBtn();
    emitWithCsrf('get_sessions');
});
socket.on('session_group_changed', () => emitWithCsrf('get_sessions'));
socket.on('group_move_failed', data => {
    document.getElementById('groupMoveWarningMessage').textContent = data.message || 'The session could not be moved.';
    document.getElementById('groupMoveWarningModal').classList.add('open');
    document.getElementById('groupMoveWarningClose').focus();
});

socket.on('sessions_list', data => { 
    applyProviderSettings(data.provider_settings);
    updateSessionList(data.sessions, data.chat_sessions || [], data); 
    // Push group colors to any loaded chat iframes
    broadcastGroupColors();
});

function broadcastGroupColors() {
    paneController.broadcastState();
}

setInterval(() => { emitWithCsrf('get_sessions'); }, 2000);

socket.on('session_created', data => {
    emitWithCsrf('get_sessions');
    if (data.switch && data.name) attachSession(data.name);
});
socket.on('session_renamed', data => {
    for (const state of paneController.panes.values()) {
        if (state.terminalSession === data.old_name) state.terminalSession = data.new_name;
    }
    emitWithCsrf('get_sessions');
    syncUrlParams();
});
socket.on('session_closed', (data) => {
    if (data && data.session) destroyTerm(data.session);
    emitWithCsrf('get_sessions');
});

// --- Attach / Detach ---
function attachSession(sessionName) {
    return paneController.open(sessionName);
}

function mountTerminal({ key: sessionName }) {
    paneController.get(activeTerminal).terminalSession = sessionName;
    sessionStorage.setItem('fernando_session' + activeTerminal, sessionName);
    _paneSession[activeTerminal] = sessionName;
    // If this session was in the other pane, detach the stale viewer to prevent
    // duplicate output (the PTY broadcasts to all viewers on a session).
    for (const otherPane of paneController.panes.keys()) {
        if (otherPane === activeTerminal || _paneSession[otherPane] !== sessionName) continue;
        emitWithCsrf('detach_viewer', { terminal: otherPane });
        _paneSession[otherPane] = null;
        paneController.get(otherPane).terminalSession = null;
        sessionStorage.removeItem('fernando_session' + otherPane);
    }
    const entry = showTermInPane(sessionName, activeTerminal);
    // If this session already has a rendered terminal, skip scrollback replay —
    // the content is already in the DOM. We still attach to get live output.
    const skipReplay = entry.ready && !entry.firstAttach;
    entry.firstAttach = false;
    emitWithCsrf('attach_session', { terminal: activeTerminal, session: sessionName, skip_replay: skipReplay });
    return { entry };
}

function getBrowserPaneSession(pane) {
    return paneController.browserKey(pane);
}

function syncUrlParams() {
    paneController.updateTitle();
    if (!window._urlParamsProcessed) return;
    const params = new URLSearchParams(window.location.search);
    // Clear session-related params, preserve others (like collapsed)
    params.delete('session');
    params.delete('session2');
    params.delete('split');
    params.delete('active');
    if (typeof desktopLayout !== 'undefined' && desktopLayout.enabled) {
        params.set('layout', desktopLayout.serialize());
    } else {
        params.delete('layout');
    }
    const desktop = typeof desktopLayout !== 'undefined' && desktopLayout.enabled;
    const visible = desktop ? desktopLayout.ids() : [1, 2];
    const s1 = paneController.locationKey(visible[0]);
    const s2 = visible.length > 1 ? paneController.locationKey(visible[1]) : null;
    if (s1) params.set('session', s1);
    if (isSplit && s2) { params.set('session2', s2); params.set('split', '1'); params.set('active', String(desktop ? (activeTerminal === visible[1] ? 2 : 1) : activeTerminal)); }
    const newUrl = window.location.pathname + (params.toString() ? '?' + params.toString() : '');
    try { history.replaceState(null, '', newUrl); } catch(e) {}
    persistIosLayout();
    // Notify backend which chat sessions are in active panes (for idle protection)
    syncActiveChatPanes();
}

// Notify chat iframes which pane is active (for mark-read logic)
function broadcastPaneActive() {
    paneController.broadcastState();
}

// Click handlers
function syncPaneSidebar(paneNum) {
    const s = paneController.sessionKey(paneNum);
    if (s) {
        highlightSidebarItem(s);
        // Retry in case sidebar is rebuilding
        setTimeout(() => highlightSidebarItem(s), 200);
    } else {
        document.querySelectorAll('.session-item').forEach(el => el.classList.remove('active'));
    }
}
function activatePane1() {
    setActiveTerminal(1, true);
    if (window.innerWidth <= 500) document.getElementById('sidebar').classList.remove('open');
}
function activatePane2() {
    if (isSplit) {
        setActiveTerminal(2, true);
    }
    if (window.innerWidth <= 500) document.getElementById('sidebar').classList.remove('open');
}
document.getElementById('terminal1-container').addEventListener('mousedown', activatePane1);
document.getElementById('terminal1-container').addEventListener('touchstart', activatePane1, { passive: true });
document.getElementById('terminal2-container').addEventListener('mousedown', activatePane2);
document.getElementById('terminal2-container').addEventListener('touchstart', activatePane2, { passive: true });

// iframe focus detection handled by container touchstart/mousedown handlers

function navigateJupyter(pane, location) {
    const state = paneController.get(pane);
    const oldPath = state.jupyterPath;
    if (location.path) {
        state.jupyterPath = '/jupyter' + location.path.replace(/^\/jupyter/, '');
        _jupyterNamePaths[location.name] = state.jupyterPath;
    }
    const oldName = state.contentKey.slice(8);
    if (oldName === location.name) {
        if (state.jupyterPath !== oldPath) syncUrlParams();
        return;
    }
    state.contentKey = 'jupyter:' + location.name;
    const item = [...document.querySelectorAll('.session-item')].find(item => item.dataset.session === 'jupyter:' + oldName);
    if (item) {
        item.dataset.session = state.contentKey;
        const label = item.querySelector('.session-name');
        if (label) {
            label.innerHTML = paneController.sessionTypes.get('jupyter').sidebar().icon;
            label.appendChild(document.createTextNode(location.name));
        }
    }
    const groupId = _cachedSessionGroups['jupyter:' + oldName];
    emitWithCsrf('close_jupyter', { name: oldName, preserve_group: true });
    emitWithCsrf('open_jupyter', { name: location.name, group_id: groupId });
    refreshSidebarHighlights();
    syncUrlParams();
}

// --- New Session Modal ---
let newSessionTargetGroupId = null;

function openNewSessionModal(targetGroupId = null, keepSidebarOpen = false) {
    newSessionTargetGroupId = targetGroupId || getActivePaneGroupId() || '__ungrouped__';
    const target = document.getElementById('newSessionTarget');
    target.replaceChildren(new Option('Other', '__ungrouped__'));
    for (const group of _cachedGroups) {
        target.add(new Option(group.name, group.id));
    }
    target.value = newSessionTargetGroupId;
    updateNewSessionTarget();
    document.getElementById('newSessionModal').classList.add('open');
    if (!keepSidebarOpen && window.innerWidth <= 500) document.getElementById('sidebar').classList.remove('open');
}
function updateNewSessionTarget() {
    const target = document.getElementById('newSessionTarget');
    newSessionTargetGroupId = target.value;
    target.title = target.selectedOptions[0].textContent;
    const group = _cachedGroups.find(group => group.id === target.value);
    target.style.setProperty('--target-group-color', group ? group.color : '#7ea8e3');
}

function closeNewSessionModal() { 
    document.getElementById('newSessionModal').classList.remove('open');
    newSessionTargetGroupId = null;
}
function getNewSessionGroupId() {
    if (newSessionTargetGroupId === '__ungrouped__') return null;
    return newSessionTargetGroupId || (typeof getActivePaneGroupId === 'function' ? getActivePaneGroupId() : null);
}
function createSessionType(type) { 
    const groupId = getNewSessionGroupId();
    emitWithCsrf('create_session', { type: type, group_id: groupId }); 
    closeNewSessionModal(); 
}
function closeSession(event, sessionName) {
    event.stopPropagation();
    paneController.close(sessionName);
}
function toggleSidebar() {
    const sidebar = document.getElementById('sidebar');
    if (window.innerWidth <= 500) {
        sidebar.classList.toggle('open');
    } else {
        sidebar.classList.toggle('collapsed');
        localStorage.setItem('fernando_sidebar_collapsed', sidebar.classList.contains('collapsed') ? '1' : '');
    }
}

// Restore sidebar state on desktop
if (window.innerWidth > 500 && localStorage.getItem('fernando_sidebar_collapsed') === '1') {
    document.getElementById('sidebar').classList.add('collapsed');
}

bindBackdropDismissal(document, target => {
    const sidebar = document.getElementById('sidebar');
    const sidebarToggle = document.querySelector('.sidebar-toggle');
    return target !== null && window.innerWidth <= 500 && sidebar.classList.contains('open')
        && !target.closest('.group-context-menu, .group-color-picker, .group-custom-panel')
        && !sidebar.contains(target) && !sidebarToggle.contains(target);
}, () => document.getElementById('sidebar').classList.remove('open'));

// --- Initial load ---
emitWithCsrf('get_sessions');
