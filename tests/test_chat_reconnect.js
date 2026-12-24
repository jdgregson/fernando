const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");
const source = fs.readFileSync("src/templates/chat.html", "utf8");

function fixture(t) {
  const dom = new JSDOM(
    '<span id="headerStats"></span><div id="messages"></div><div id="queuedMessages"></div><section id="mcpAlert" hidden></section>',
    { runScripts: "outside-only" },
  );
  t.after(() => dom.window.close());
  const context = dom.getInternalVMContext();
  const frames = [];
  const callbacks = {};
  Object.assign(dom.window, {
    requestAnimationFrame: (callback) => frames.push(callback),
    socket: {
      on: (name, callback) => {
        callbacks[name] = callback;
      },
      emit() {},
    },
    chatImages: { pause() {}, resume() {} },
    historyWindow: { index: () => null, start() {} },
    openAIUsage: { configure() {} },
    searchNavigation: { reset() {}, loaded() {} },
    resetStallTimer() {},
    resetTaskBar() {},
    scrollToBottom() {},
    _activateCanvases() {},
    collapseCodeBlocks() {},
    highlightDiffs() {},
  });
  vm.runInContext(
    fs.readFileSync("src/static/js/mcp-alert.js", "utf8"),
    context,
  );
  vm.runInContext(
    `
        const renderMcpAlert = createMcpAlert(document.getElementById('mcpAlert'));
        let sessionId = 'aaaaaaaa', csrfToken = 'test', _historyReplayPending = false, _historyReplayEvents = [];
        let currentUserMsg = null, currentAssistantMsg = null, currentTurnTs = null, currentTurnModel = null, currentTurnIndex = 0;
        let toolCalls = {}, _sessionMetadata = {}, sessionTotalCost = 0, _replayingHistory = false, _suppressScroll = false;
        let expectedSeq = -1, historyOffset = 0, sessionEventCount = 0, seqBuffer = {};
        let _chunkRenderPending = false, _canvasTimer = null, currentContentDiv = null, currentText = '', isWorking = false;
        let finished = 0, status = '';
        function closeThought() {}
        function finishTurn() { finished++; toolCalls = {}; currentAssistantMsg = null; isWorking = false; }
        function setStatus(value) { status = value; }
        function processEvent(data) {
            if (data.event.type === 'test_running') {
                currentAssistantMsg = document.createElement('div');
                document.getElementById('messages').append(currentAssistantMsg);
                toolCalls.command = {status: 'in_progress'};
                isWorking = true;
            } else if (data.event.type === 'test_completed') {
                toolCalls.command.status = 'completed';
            } else {
                renderEvent(data);
            }
        }
    `,
    context,
  );
  const headerStart = source.indexOf("    function updateHeaderStats(");
  vm.runInContext(
    source.slice(headerStart, source.indexOf("\n    }", headerStart) + 6),
    context,
  );
  const renderStart = source.indexOf("    function renderEvent(");
  const renderEnd = source.indexOf("\n    }", renderStart) + 6;
  vm.runInContext(source.slice(renderStart, renderEnd), context);
  const start = source.indexOf("    socket.on('acp_history_batch'");
  const end =
    source.indexOf("    socket.on('acp_event', handleAcpEvent);") +
    "    socket.on('acp_event', handleAcpEvent);".length;
  vm.runInContext(source.slice(start, end), context);
  return {
    callbacks,
    context,
    frames,
    evaluate: (expression) => vm.runInContext(expression, context),
  };
}

test("history yields between events and retains live events until replay completes", (t) => {
  const f = fixture(t);
  let time = 0;
  f.context.performance.now = () => (time += 7);
  const session_id = "aaaaaaaa";
  f.callbacks.acp_history_batch({
    session_id,
    events: [{ type: "test_running" }, { type: "test_running" }],
    sync_seq: 5,
  });
  f.frames.shift()();
  assert.equal(f.evaluate("_replayingHistory"), true);
  f.callbacks.acp_event({
    session_id,
    seq: 5,
    event: { type: "test_completed" },
  });
  assert.equal(f.evaluate("toolCalls.command.status"), "in_progress");
  f.frames.shift()();
  assert.equal(f.evaluate("_replayingHistory"), false);
  assert.equal(f.evaluate("toolCalls.command.status"), "completed");
  assert.equal(f.evaluate("expectedSeq"), 6);
});

test("Bedrock replaces event count with the first reported context count and preserves it on replay", (t) => {
  const f = fixture(t);
  const header = f.context.document.getElementById("headerStats");
  const event = {
    method: "session/update",
    params: {
      update: {
        sessionUpdate: "usage_update",
        used: 8245,
        usage: {
          inputTokens: 8240,
          outputTokens: 5,
          cacheReadInputTokens: 0,
          cacheCreationInputTokens: 0,
        },
      },
    },
  };
  const history = {
    session_id: "aaaaaaaa",
    backend: "bedrock",
    provider: { name: "AWS · Amazon Bedrock" },
    history_length: 10,
    events: [],
    sync_seq: 10,
  };
  f.callbacks.acp_history_batch(history);
  f.frames.shift()();
  assert.match(header.textContent, /10e$/);
  f.callbacks.acp_event({ session_id: history.session_id, seq: 10, event });
  const tokens = (8245).toLocaleString() + "t";
  assert.ok(header.textContent.endsWith(tokens));
  f.callbacks.acp_history_batch({
    ...history,
    events: [event],
    history_length: 11,
    sync_seq: 11,
  });
  f.frames.shift()();
  assert.ok(header.textContent.endsWith(tokens));
});

test("cancelled usage preserves measured context through replay and live compaction", (t) => {
  const f = fixture(t);
  const usage = (used) => ({
    method: "session/update",
    params: { update: { sessionUpdate: "usage_update", used, size: 1050000 } },
  });
  f.callbacks.acp_history_batch({
    session_id: "aaaaaaaa",
    events: [usage(165437), usage(0)],
    sync_seq: 10,
  });
  f.frames.shift()();
  assert.equal(f.evaluate("_sessionMetadata.contextTokens"), 165437);
  f.callbacks.acp_event({ session_id: "aaaaaaaa", seq: 10, event: usage(0) });
  assert.equal(f.evaluate("_sessionMetadata.contextTokens"), 165437);
  f.callbacks.acp_event({
    session_id: "aaaaaaaa",
    seq: 11,
    event: usage(42000),
  });
  assert.equal(f.evaluate("_sessionMetadata.contextTokens"), 42000);
});

test("replay displays MCP failures until a live recovery arrives", (t) => {
  const f = fixture(t);
  const mcp_status = {
    epoch: "runtime",
    revision: 1,
    failures: [{ name: "desktop", error: "Unavailable" }],
  };
  f.callbacks.acp_history_batch({
    session_id: "aaaaaaaa",
    events: [],
    mcp_status,
    sync_seq: 5,
  });
  f.frames.shift()();
  const alert = f.context.document.getElementById("mcpAlert");
  assert.equal(alert.hidden, false);
  assert.match(alert.textContent, /desktop: Unavailable/);
  f.callbacks.acp_event({
    session_id: "aaaaaaaa",
    seq: 5,
    event: { type: "mcp_status", epoch: "runtime", revision: 2, failures: [] },
  });
  assert.equal(alert.hidden, true);
});

test("working status arriving before the replay frame cannot finish the active tool", (t) => {
  const f = fixture(t);
  f.callbacks.acp_history_batch({
    session_id: "aaaaaaaa",
    events: [{ type: "test_running" }],
    sync_seq: 10,
  });
  f.callbacks.acp_event({
    session_id: "aaaaaaaa",
    event: { type: "session_working" },
  });
  assert.equal(f.evaluate("_historyReplayEvents.length"), 1);
  f.frames.shift()();
  assert.equal(f.evaluate("finished"), 0);
  assert.equal(f.evaluate("isWorking"), true);
  assert.equal(f.evaluate("status"), "working");
  assert.equal(f.evaluate("toolCalls.command.status"), "in_progress");
  f.callbacks.acp_event({
    session_id: "aaaaaaaa",
    seq: 10,
    event: { type: "test_completed" },
  });
  assert.equal(f.evaluate("toolCalls.command.status"), "completed");
});

test("live tool completion arriving during replay is applied after reconstruction", (t) => {
  const f = fixture(t);
  f.callbacks.acp_history_batch({
    session_id: "aaaaaaaa",
    events: [{ type: "test_running" }],
    sync_seq: 20,
  });
  f.callbacks.acp_event({
    session_id: "aaaaaaaa",
    seq: 20,
    event: { type: "test_completed" },
  });
  f.frames.shift()();
  assert.equal(f.evaluate("toolCalls.command.status"), "completed");
  assert.equal(f.evaluate("expectedSeq"), 21);
  assert.equal(f.evaluate("finished"), 0);
});

test("actual ready event completes the replayed turn only after replay", (t) => {
  const f = fixture(t);
  f.callbacks.acp_history_batch({
    session_id: "aaaaaaaa",
    events: [{ type: "test_running" }],
    sync_seq: 30,
  });
  f.callbacks.acp_event({
    session_id: "aaaaaaaa",
    event: { type: "session_ready" },
  });
  assert.equal(f.evaluate("finished"), 0);
  f.frames.shift()();
  assert.equal(f.evaluate("finished"), 1);
  assert.equal(f.evaluate("isWorking"), false);
  assert.equal(f.evaluate("status"), "ready");
});
