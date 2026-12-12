const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const {JSDOM} = require('jsdom');
const source = name => fs.readFileSync('src/static/js/' + name + '.js', 'utf8');

test('references preserve text, exclude blocks and links, safely resolve names and reveal on click', async t => {
    const dom = new JSDOM('<main>See chat:1234abcd and <code>chat:abcdef12</code>. <pre>chat:11111111</pre><a href="/">chat:22222222</a> chat:123456789 chat:abcdef12z</main>', {runScripts: 'outside-only'});
    t.after(() => dom.window.close());
    const win = dom.window;
    const resolved = [];
    const revealed = [];
    const dragged = [];
    let receive;
    win.bridge = {on: (event, callback) => { receive = callback; }, resolveChats: ids => resolved.push(...ids), revealChat: id => revealed.push(id), dragChat: id => dragged.push(id), endChatDrag: () => dragged.push('end')};
    vm.runInContext(source('chat-references') + '\nwindow.references = new ChatReferences(bridge);', dom.getInternalVMContext());
    const main = win.document.querySelector('main');
    win.references.enhance(main);
    await Promise.resolve();
    assert.deepEqual(resolved, ['1234abcd', 'abcdef12']);
    assert.equal(main.querySelectorAll('.chat-reference').length, 2);
    receive([{id: '1234abcd', name: '<img src=x onerror=alert(1)>'}]);
    const link = main.querySelector('.chat-reference');
    assert.equal(link.textContent, 'chat:1234abcd · <img src=x onerror=alert(1)>');
    assert.equal(link.children.length, 0);
    link.click();
    assert.deepEqual(revealed, ['1234abcd']);
    const transfer = new Map();
    const drag = new win.Event('dragstart', {bubbles: true});
    drag.dataTransfer = {setData: (type, value) => transfer.set(type, value)};
    link.dispatchEvent(drag);
    assert.equal(link.draggable, true);
    assert.equal(transfer.get('application/x-session-key'), 'chat:1234abcd');
    assert.equal(drag.dataTransfer.effectAllowed, 'move');
    link.dispatchEvent(new win.Event('dragend', {bubbles: true}));
    assert.deepEqual(dragged, ['1234abcd', 'end']);
    receive([{id: '1234abcd', name: 'Renamed chat'}]);
    assert.equal(link.textContent, 'chat:1234abcd · Renamed chat');
    win.references.enhance(main);
    assert.equal(main.querySelectorAll('.chat-reference').length, 2);
});

function sidebar(t) {
    const dom = new JSDOM(fs.readFileSync('src/templates/index.html', 'utf8'), {url: 'https://fernando.test/?collapsed=group1', runScripts: 'outside-only'});
    t.after(() => dom.window.close());
    const win = dom.window;
    const context = dom.getInternalVMContext();
    const handlers = new Map();
    const emitted = [];
    const alerts = [];
    const posted = [];
    const frames = [];
    win.socket = {on(name, callback) { if (!handlers.has(name)) handlers.set(name, []); handlers.get(name).push(callback); }};
    win.emitWithCsrf = (name, data) => emitted.push({name, data});
    win.showAlert = message => alerts.push(message);
    win.requestAnimationFrame = callback => frames.push(callback);
    win.HTMLElement.prototype.scrollIntoView = function() { this.dataset.scrolled = 'true'; };
    win.persistIosLayout = () => {};
    win.connectSessionTree = () => {};
    win.applyProviderSettings = () => {};
    win.broadcastGroupColors = () => {};
    win._cachedGroups = [];
    win._cachedSessionGroups = {};
    win.paneController = {
        panes: new Map(), register() {}, restore() {},
        open() { throw new Error('Reveal must not open a pane'); },
        elements: () => ({browser: win.document.getElementById('browser1')}),
        post: (pane, event, entries) => posted.push({pane, event, entries}),
        inventory: data => win.sortChatSessions(data.chat_sessions.map(chat => ({...chat, key: 'chat:' + chat.id, adapter: {}}))),
        sidebarItem(chat) {
            const item = win.document.createElement('div');
            item.className = 'session-item';
            item.dataset.session = chat.key;
            const name = win.document.createElement('span');
            name.className = 'session-name';
            name.textContent = chat.name;
            item.append(name);
            return item;
        },
    };
    const browser = win.document.getElementById('browser1');
    browser.append(win.document.createElement('iframe'));
    vm.runInContext(source('modal'), context);
    vm.runInContext(source('session-adapters'), context);
    vm.runInContext(source('sessions'), context);
    vm.runInContext(source('chat'), context);
    vm.runInContext(source('chat-reference-sidebar') + '\nwindow.references = chatReferenceSidebar;', context);
    win.updatePaneBorders = () => {};
    win.refreshSidebarHighlights = () => {};
    win.chatSidebarDescriptor = chat => ({title: chat.name, icon: '', label: () => ({element: win.document.createTextNode(chat.name)})});
    const active = [{id: '11111111', name: 'Parent'}, {id: '22222222', name: 'Child', parent_id: '11111111'}];
    win.setCollapsedParents(new Set(['11111111']));
    win.updateSessionList([], active, {groups: [{id: 'group1', name: 'Group', color: '#b8860b'}], session_groups: {'chat:11111111': 'group1', 'chat:22222222': 'group1'}});
    emitted.length = 0;
    return {win, context, emitted, alerts, posted, flush: () => frames.splice(0).forEach(callback => callback()), receive: (name, data) => handlers.get(name).forEach(callback => callback(data))};
}

test('active reveal clears filtering, expands parent and group, scrolls and highlights without opening', t => {
    const f = sidebar(t);
    const {win} = f;
    assert.equal(win.document.querySelector('[data-session="chat:22222222"]'), null);
    win.document.getElementById('archiveSearch').value = 'no match';
    win.filterArchived();
    win.references.reveal('22222222');
    f.flush();
    const row = win.document.querySelector('[data-session="chat:22222222"]');
    assert.ok(row.classList.contains('chat-reference-target'));
    assert.equal(row.dataset.scrolled, 'true');
    assert.equal(win.document.activeElement, row);
    assert.ok(row.closest('.group-body').classList.contains('expanded'));
    assert.equal(win.getCollapsedParents().has('11111111'), false);
    assert.equal(win.getCollapsedGroups().has('group1'), false);
    assert.equal(win.document.getElementById('archiveSearch').value, '');
    assert.deepEqual(f.alerts, []);
    assert.ok(f.emitted.every(event => event.name === 'acp_cancel_conversation_search'));
});

test('archived reveal waits for inventory, switches tabs, includes hidden subagents and expands group', t => {
    const f = sidebar(t);
    const {win} = f;
    win.document.getElementById('includeArchivedSubagents').checked = false;
    win.references.reveal('abcdef12');
    assert.equal(f.emitted.at(-1).name, 'acp_list_archived');
    f.receive('acp_archived_list', {sessions: [{id: 'abcdef12', name: 'Archived child', is_subagent: true}], groups: [{id: 'archive1', name: 'Archived group', color: '#ffffff', archived_members: ['chat:abcdef12']}], session_groups: {'chat:abcdef12': 'archive1'}});
    f.flush();
    const row = win.document.querySelector('[data-session="chat:abcdef12"]');
    assert.ok(win.document.getElementById('switchLabelArchived').classList.contains('active'));
    assert.ok(row.classList.contains('chat-reference-target'));
    assert.ok(row.closest('.group-body').classList.contains('expanded'));
    assert.equal(row.style.display, '');
    assert.equal(row.dataset.scrolled, 'true');
    assert.deepEqual(f.alerts, []);
    assert.ok(f.emitted.every(event => ['acp_list_archived', 'acp_cancel_conversation_search'].includes(event.name)));
    win.references.reveal('22222222');
    f.flush();
    assert.ok(win.document.getElementById('switchLabelActive').classList.contains('active'));
    assert.ok(win.document.querySelector('[data-session="chat:22222222"]').classList.contains('chat-reference-target'));
});

test('metadata resolves active and archived names and missing references report failure', t => {
    const f = sidebar(t);
    f.win.references.resolve(1, ['11111111', 'abcdef12']);
    assert.equal(f.posted.at(-1).entries[0].name, 'Parent');
    f.receive('acp_archived_list', {sessions: [{id: 'abcdef12', name: 'Archived name'}]});
    assert.equal(f.posted.at(-1).entries[1].name, 'Archived name');
    f.win.references.reveal('ffffffff');
    f.receive('acp_archived_list', {sessions: []});
    assert.match(f.alerts[0], /not found/);
    const count = f.emitted.length;
    f.win.references.reveal('invalid');
    f.win.references.resolve(1, ['<script>']);
    assert.equal(f.emitted.length, count);
});

test('reference bridge accepts only the registered chat iframe and matching origin', t => {
    const dom = new JSDOM('<div id="browser1"><iframe src="https://fernando.test/chat/11111111"></iframe></div>', {url: 'https://fernando.test/', runScripts: 'outside-only'});
    t.after(() => dom.window.close());
    const win = dom.window;
    const calls = [];
    win.chatReferenceSidebar = {resolve: (...args) => calls.push(args), reveal: id => calls.push(id), clear: () => calls.push('clear')};
    const drags = [];
    win.paneLayout = {startDrag: key => drags.push(key), endDrag: () => drags.push('end')};
    const context = dom.getInternalVMContext();
    vm.runInContext(source('panes') + '\nwindow.controller = paneController;', context);
    const controller = win.controller;
    const frame = win.document.querySelector('iframe');
    controller.iframePane = source => source === frame.contentWindow ? 1 : null;
    controller.sessionKey = () => 'chat:11111111';
    controller.adapter = () => ({type: 'chat'});
    const message = {source: frame.contentWindow, origin: 'https://fernando.test', data: {type: 'fernando-pane', version: 1, event: 'chat-reveal', payload: {id: '22222222'}}};
    controller.receive({...message, source: win});
    controller.receive({...message, origin: 'https://attacker.test'});
    assert.equal(calls.length, 0);
    controller.receive(message);
    assert.deepEqual(calls, ['22222222']);
    const drag = {...message, data: {...message.data, event: 'chat-drag-start'}};
    controller.receive({...drag, source: win});
    controller.receive({...drag, data: {...drag.data, payload: {id: 'invalid'}}});
    assert.deepEqual(drags, []);
    controller.receive(drag);
    assert.deepEqual(drags, ['end', 'chat:22222222']);
    assert.equal(calls.at(-1), 'clear');
    controller.receive({...message, data: {...message.data, event: 'chat-drag-end'}});
    assert.equal(drags.at(-1), 'end');
    controller.adapter = () => ({type: 'file'});
    controller.receive(message);
    assert.equal(calls.length, 2);
});

test('chat template inline JavaScript compiles with reference integration', () => {
    const template = fs.readFileSync('src/templates/chat.html', 'utf8');
    for (const match of template.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)) new vm.Script(match[1]);
});

test('sidebar reference highlight clears after five seconds and upon interaction', t => {
    const f = sidebar(t);
    const {win} = f;
    const timers = [];
    win.setTimeout = (callback, delay) => { timers.push({callback, delay}); return timers.length; };
    win.references.reveal('22222222');
    f.flush();
    const row = win.document.querySelector('[data-session="chat:22222222"]');
    assert.ok(row.classList.contains('chat-reference-target'));
    assert.equal(timers.at(-1).delay, 5000);
    timers.at(-1).callback();
    assert.equal(row.classList.contains('chat-reference-target'), false);
    for (const event of ['pointerdown', 'keydown', 'pane-interaction']) {
        win.references.reveal('22222222');
        f.flush();
        assert.ok(row.classList.contains('chat-reference-target'));
        win.document.dispatchEvent(new win.Event(event));
        assert.equal(row.classList.contains('chat-reference-target'), false);
    }
});
