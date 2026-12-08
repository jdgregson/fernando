const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('src/templates/chat.html', 'utf8');
const start = source.indexOf('    let sessionMcpRevision = 0;');
const end = source.indexOf('    function renderSessionMetaContent()', start);
assert(start >= 0 && end > start);

class Element {
    constructor() {
        this.children = [];
        this.attributes = {};
    }
    appendChild(child) { this.children.push(child); }
    append(...children) { this.children.push(...children); }
    replaceChildren() { this.children = []; }
    setAttribute(name, value) { this.attributes[name] = value; }
}

const section = new Element();
let opened = true;
let response;
let fetches = 0;
const sandbox = {
    sessionId: 'fixture', apiKey: 'fixture-key',
    document: {
        createElement: () => new Element(),
        getElementById: name => name === 'sessionMcpServers' ? section : {classList: {contains: () => opened}},
    },
    fetch: async (url, options) => {
        assert.equal(url, '/api/chats/fixture/context');
        assert.equal(options.headers['X-API-Key'], 'fixture-key');
        assert.equal(options.cache, 'no-store');
        fetches++;
        return {ok: true, json: async () => response};
    },
};
vm.createContext(sandbox);
vm.runInContext(source.slice(start, end) + '\nglobalThis.refresh = refreshSessionMcp;', sandbox);

async function main() {
    for (const state of [
        {selected: false, loaded: false, status: 'not loaded', pending: false, reloading: false},
        {selected: true, loaded: false, status: 'not loaded', pending: true, reloading: false},
        {selected: true, loaded: false, status: 'pending', pending: false, reloading: true},
        {selected: true, loaded: true, status: 'connected', pending: false, reloading: false},
        {selected: true, loaded: false, status: 'failed', pending: false, reloading: false},
    ]) {
        response = {mcp_servers: [{name: 'optional', description: 'Optional capability', error: state.status === 'failed' ? 'Connection failed' : '', ...state}], mcp_reload_pending: state.pending, reloading: state.reloading};
        await sandbox.refresh();
        const row = section.children[2];
        const checkbox = row.children[1];
        assert.equal(checkbox.checked, state.loaded);
        assert.equal(checkbox.indeterminate, (state.pending || state.reloading) && state.selected !== state.loaded);
        assert.equal(checkbox.disabled, state.reloading);
        assert(row.children[0].title.includes('Optional capability'));
        if (state.status === 'failed') assert(row.children[0].title.includes('Connection failed'));
    }
    opened = false;
    await sandbox.refresh();
    assert.equal(fetches, 5);
    opened = true;
    await sandbox.refresh();
    assert.equal(fetches, 6);
    for (const event of ['mcp_status', 'mcp_selection', 'session_ready', 'session_loading']) {
        const handler = source.slice(source.indexOf(`if (evt.type === '${event}')`));
        assert(handler.slice(0, 180).includes('refreshSessionMcp();'), event);
    }
    console.log('MCP modal: pending/loaded/failed, reopen refresh and event synchronization passed');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
