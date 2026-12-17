const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

test("older pages preserve the reading anchor and prevent overlapping requests", async () => {
  const source = fs.readFileSync("src/static/js/core.js", "utf8");
  const viewport = { scrollTop: 40, scrollHeight: 2000 };
  const element = { parentElement: viewport };
  const status = {};
  const state = { records: ["latest"], before: "cursor", hasMore: true };
  let resolve;
  let requests = 0;
  const context = vm.createContext({
    healthModalOpen: true,
    healthLogGeneration: 1,
    document: {
      getElementById: (id) => (id === "healthLogs" ? element : status),
    },
    healthLogState: () => state,
    healthLogRequest: () => {
      requests++;
      return new Promise((done) => {
        resolve = done;
      });
    },
    renderHealthLogs: () => {
      viewport.scrollHeight += 1000;
    },
    saveHealthLogPosition: () => {},
  });
  vm.runInContext(
    source.slice(
      source.indexOf("async function loadOlderHealthLogs("),
      source.indexOf("function highlightHealthLogText("),
    ),
    context,
  );
  const pending = context.loadOlderHealthLogs(1, undefined);
  await context.loadOlderHealthLogs(1, undefined);
  assert.equal(requests, 1);
  resolve({ records: ["older"], before: "beginning", has_more: false });
  await pending;
  assert.equal(viewport.scrollTop, 1040);
  assert.deepEqual(state.records, ["older", "latest"]);
  assert.equal(state.hasMore, false);
  assert.equal(status.textContent, "Beginning of log");
});
