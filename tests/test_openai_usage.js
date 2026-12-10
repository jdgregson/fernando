const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {test} = require('node:test');
const {JSDOM} = require('jsdom');

function workspace(enabled) {
    const dom = new JSDOM('<div id="workspaceOpenAIUsage" hidden></div>', {url: 'https://fernando.test', runScripts: 'outside-only'});
    const win = dom.window;
    const requests = [];
    win.agentProviders = [{enabled, capabilities: {quota: true}}];
    win.FERNANDO_API_KEY = 'fixture';
    win.bindModalBackdrop = () => {};
    win.fetch = (url, options) => new Promise(resolve => requests.push({url, options, resolve}));
    vm.runInContext(fs.readFileSync('src/static/js/openai-usage.js', 'utf8'), dom.getInternalVMContext());
    return {win, requests, usage: vm.runInContext('openAIUsage', dom.getInternalVMContext())};
}

test('usage is global, authenticated, cached and disabled independently of displayed chats', async t => {
    const w = workspace(false);
    t.after(() => w.win.close());
    assert.equal(w.requests.length, 0);
    assert.equal(w.win.document.getElementById('workspaceOpenAIUsage').hidden, true);
    w.usage.configure([{enabled: true, capabilities: {quota: true}}]);
    w.usage.configure([{enabled: true, capabilities: {quota: true}}]);
    assert.equal(w.requests.length, 1);
    assert.equal(w.requests[0].options.headers['X-API-Key'], 'fixture');
    w.requests[0].resolve({ok: true, json: async () => ({plan_type: 'pro', windows: [{label: '5h', remaining_percent: 61}]})});
    await new Promise(resolve => setImmediate(resolve));
    assert.match(w.win.document.getElementById('workspaceOpenAIUsage').textContent, /61%/);
    w.usage.refresh();
    assert.equal(w.requests.length, 1);
    w.win.document.querySelector('.quota-pill').click();
    assert.match(w.win.document.querySelector('[role="dialog"]').textContent, /61% left/);
    w.usage.configure([{enabled: false, capabilities: {quota: true}}]);
    assert.equal(w.win.document.getElementById('workspaceOpenAIUsage').hidden, true);
    assert.equal(w.win.document.getElementById('quotaModalOverlay').classList.contains('open'), false);
});

test('provider disable fences an in-flight quota response', async t => {
    const w = workspace(true);
    t.after(() => w.win.close());
    w.usage.configure([]);
    w.requests[0].resolve({ok: true, json: async () => ({windows: [{label: '5h', remaining_percent: 90}]})});
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(w.win.document.getElementById('workspaceOpenAIUsage').hidden, true);
    assert.equal(w.win.document.querySelector('.quota-pill'), null);
});

test('quota errors produce visible status and throttle repeated requests', async t => {
    const w = workspace(true);
    t.after(() => w.win.close());
    w.requests[0].resolve({ok: false, status: 503});
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(w.win.document.getElementById('workspaceOpenAIUsage').textContent, 'OpenAI usage unavailable');
    w.usage.refresh();
    assert.equal(w.requests.length, 1);
});
