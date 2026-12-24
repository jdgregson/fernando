const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");

const source = fs.readFileSync("src/templates/chat.html", "utf8");
for (const match of source.matchAll(
  /<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g,
)) {
  new vm.Script(match[1]);
}
function extract(name) {
  const start = source.indexOf("    function " + name + "(");
  const end = source.indexOf("\n    }", start) + 6;
  assert.ok(start >= 0 && end > start);
  return source.slice(start, end);
}
const { document } = new JSDOM('<div id="message"></div>').window;
let now = 100000;
const context = vm.createContext({
  window: document.defaultView,
  _replayingHistory: false,
  _suppressScroll: false,
  ToolPresentation: require("../src/static/js/tool_presentation.js"),
  document,
  Date: { now: () => now },
  toolCalls: {},
  currentAssistantMsg: document.getElementById("message"),
  _chunkRenderPending: false,
  ensureAssistantMsg() {},
  scrollToBottom() {},
  toolPreview: (title) => title,
  renderToolImages() {},
  createCopyBtn: () => document.createElement("button"),
  requestAnimationFrame: (callback) => callback(),
});
vm.runInContext(
  ["startToolProgress", "finishToolProgress", "addToolCall", "updateToolCall"]
    .map(extract)
    .join("\n"),
  context,
);

context.addToolCall("open", "system_run_command", "pending", {}, 99);
const open = context.toolCalls.open;
assert.equal(open.div.querySelector(".tc-bar"), null);
context.updateToolCall(
  "open",
  "in_progress",
  [],
  null,
  { command: "sleep 20", timeout: 30 },
  null,
  100,
);
const bar = open._bar;
assert.ok(bar.classList.contains("tc-bar-running"));
assert.equal(bar.style.getPropertyValue("--tc-timeout"), "30s");
assert.equal(open._barStart, 100000);
now += 10000;
context.updateToolCall(
  "open",
  "in_progress",
  [],
  null,
  { timeout: 30 },
  null,
  110,
);
assert.equal(open._bar, bar);
assert.equal(open._barStart, 100000);
assert.equal(open.div.querySelectorAll(".tc-bar").length, 1);
now += 10000;
context.updateToolCall("open", "completed", [], null, null, null, 120);
assert.equal(open._bar, null);
assert.equal(bar.classList.contains("tc-bar-running"), false);
assert.equal(open.div.querySelector(".tool-duration").textContent, "20.0s");
context.updateToolCall("open", undefined, [], null, { timeout: 30 });
assert.equal(open._bar, null, "late input must not restart a completed bar");

context.addToolCall(
  "kiro",
  "Running: @system/run_command",
  undefined,
  { timeout: 30 },
  115,
);
assert.equal(context.toolCalls.kiro._bar.style.animationDelay, "-5s");
context.updateToolCall("kiro", "failed", [], null, null, null, 120);
assert.equal(context.toolCalls.kiro._bar, null);
context.addToolCall(
  "done",
  "system_run_command",
  "completed",
  { timeout: 30 },
  100,
);
assert.equal(context.toolCalls.done.div.querySelector(".tc-bar"), null);
for (const timeout of [0, -1, "invalid", Infinity]) {
  context.addToolCall("invalid", "system_run_command", "in_progress", {
    timeout,
  });
  assert.equal(context.toolCalls.invalid.div.querySelector(".tc-bar"), null);
}
console.log(
  "Chat script syntax and OpenCode/Kiro tool progress lifecycle passed",
);

for (const title of [
  "fernando-tools_call_tool",
  "Running: @fernando-tools/call_tool",
  "mcp__fernando-tools__call_tool",
]) {
  context.addToolCall(title, title, "pending", {}, 120);
  context.updateToolCall(
    title,
    "in_progress",
    [],
    null,
    {
      name: "system.run_command",
      arguments: { command: "sleep 1", timeout: 10 },
    },
    null,
    120,
  );
  const card = context.toolCalls[title];
  assert.equal(card.title, "run_command");
  assert.equal(card.rawInput.command, "sleep 1");
  assert.equal(card._bar.style.getPropertyValue("--tc-timeout"), "10s");
  context.updateToolCall(title, "completed", [], null, null, null, 121);
  assert.equal(card.title, "run_command");
  assert.equal(card._bar, null);
}

context._replayingHistory = true;
context.requestAnimationFrame = () => assert.fail("unexpected progress frame");
context.window.chatToolFinish = () => assert.fail("unexpected finish effect");
for (const status of ["completed", "failed"]) {
  context.addToolCall(
    status,
    "run_command",
    "in_progress",
    { timeout: 30 },
    120,
  );
  const card = context.toolCalls[status];
  const progress = card._bar;
  assert.equal(progress.className, "tc-bar");
  assert.equal(progress.style.width, "calc(100% - 10px)");
  assert.equal(progress.style.animationDelay, "");
  context.updateToolCall(status, status, [], null, null, null, 121);
  assert.equal(progress.style.transition, "");
  assert.equal(card.div.querySelector(".tool-duration").textContent, "1.0s");
}

context.sessionId = "sample";
context.DOMPurify = { sanitize: (text) => text };
vm.runInContext(
  source.slice(
    source.indexOf("    const _pipelines ="),
    source.indexOf("    function handleStepProgress("),
  ) + extract("handleStepProgress"),
  context,
);
const pipeline = {
  session_id: context.sessionId,
  pipeline_id: "history",
  steps: ["first", "second", "third"],
  running_index: 0,
  results: [],
};
for (const index of [0, 1]) {
  pipeline.running_index = index;
  context.handleStepProgress(pipeline);
  assert.equal(document.querySelector(".pw-bar-running, .pw-spinner"), null);
  assert.equal(document.querySelector(".running .pw-bar").style.width, "100%");
  pipeline.results.push({
    status: index ? "failed" : "succeeded",
    duration: 1,
  });
}
pipeline.running_index = -1;
pipeline.results.push({ status: "skipped" });
context.handleStepProgress(pipeline);
assert.equal(
  document.querySelectorAll(".pw-skip-hidden, .pw-spinner, .pw-bar-running")
    .length,
  0,
);
assert.deepEqual(
  Array.from(document.querySelectorAll(".pw-bar"), (bar) => bar.style.width),
  ["100%", "100%", "0%"],
);
context._replayingHistory = false;
context.handleStepProgress({
  ...pipeline,
  pipeline_id: "live",
  running_index: 0,
  results: [],
});
assert.ok(document.querySelector(".running .pw-bar-running"));
assert.ok(document.querySelector(".running .pw-spinner"));
