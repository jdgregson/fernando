const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

function chat(enabled) {
  const dom = new JSDOM('<span id="chatOpenAIUsage" hidden></span>', {
    url: "https://fernando.test",
    runScripts: "outside-only",
  });
  const win = dom.window;
  const requests = [];
  win.apiKey = "fixture";
  win.bindModalBackdrop = () => {};
  win.fetch = (url, options) =>
    new Promise((resolve) => requests.push({ url, options, resolve }));
  vm.runInContext(
    fs.readFileSync("src/static/js/openai-usage.js", "utf8"),
    dom.getInternalVMContext(),
  );
  const usage = win.createOpenAIUsage(
    win.document.getElementById("chatOpenAIUsage"),
    "fixture",
  );
  if (enabled)
    usage.configure({
      backend: "opencode",
      model: "openai/test",
      profileId: "existing",
    });
  return { win, requests, usage };
}

test("usage belongs to the chat profile, is authenticated and cached", async (t) => {
  const w = chat(false);
  t.after(() => w.win.close());
  assert.equal(w.requests.length, 0);
  assert.equal(w.win.document.getElementById("chatOpenAIUsage").hidden, true);
  w.usage.configure({
    backend: "opencode",
    model: "openai/test",
    profileId: "existing",
  });
  w.usage.configure({
    backend: "opencode",
    model: "openai/test",
    profileId: "existing",
  });
  assert.equal(w.requests.length, 1);
  assert.equal(w.requests[0].url, "/api/openai_quota?profile_id=existing");
  assert.equal(w.requests[0].options.headers["X-API-Key"], "fixture");
  w.requests[0].resolve({
    ok: true,
    json: async () => ({
      plan_type: "pro",
      windows: [{ label: "5h", remaining_percent: 61 }],
    }),
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(
    w.win.document.getElementById("chatOpenAIUsage").textContent,
    /61%/,
  );
  w.usage.refresh();
  assert.equal(w.requests.length, 1);
  w.win.document.querySelector(".quota-pill").click();
  assert.match(
    w.win.document.querySelector('[role="dialog"]').textContent,
    /61% left/,
  );
  w.usage.configure({
    backend: "opencode",
    model: "amazon-bedrock/test",
    profileId: "existing",
  });
  assert.equal(w.win.document.getElementById("chatOpenAIUsage").hidden, true);
  assert.equal(w.win.document.getElementById("quotaModalOverlay"), null);
});

test("provider disable fences an in-flight quota response", async (t) => {
  const w = chat(true);
  t.after(() => w.win.close());
  w.usage.configure({ backend: "kiro", model: "test" });
  w.requests[0].resolve({
    ok: true,
    json: async () => ({ windows: [{ label: "5h", remaining_percent: 90 }] }),
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(w.win.document.getElementById("chatOpenAIUsage").hidden, true);
  assert.equal(w.win.document.querySelector(".quota-pill"), null);
});

test("quota errors produce visible status and throttle repeated requests", async (t) => {
  const w = chat(true);
  t.after(() => w.win.close());
  w.requests[0].resolve({
    ok: false,
    status: 503,
    json: async () => ({ error: "Service unavailable" }),
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(
    w.win.document.getElementById("chatOpenAIUsage").textContent,
    "OpenAI usage unavailable",
  );
  w.usage.refresh();
  assert.equal(w.requests.length, 1);
});

test("switching accounts fences stale requests and immediately loads the selected profile", async (t) => {
  const w = chat(true);
  t.after(() => w.win.close());
  w.usage.configure({
    backend: "opencode",
    model: "openai/test",
    profileId: "second",
  });
  assert.equal(w.requests.length, 2);
  assert.equal(w.requests[1].url, "/api/openai_quota?profile_id=second");
  w.requests[0].resolve({
    ok: true,
    json: async () => ({ windows: [{ label: "5h", remaining_percent: 90 }] }),
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(w.win.document.querySelector(".quota-pill"), null);
  assert.equal(w.usage.pending, true);
  w.requests[1].resolve({
    ok: true,
    json: async () => ({ windows: [{ label: "5h", remaining_percent: 20 }] }),
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(
    w.win.document.getElementById("chatOpenAIUsage").textContent,
    /20%/,
  );
});

test("separate chats render separate account budgets", async (t) => {
  const first = chat(true);
  const second = chat(false);
  t.after(() => {
    first.win.close();
    second.win.close();
  });
  second.usage.configure({
    backend: "opencode",
    model: "openai/test",
    profileId: "second",
  });
  first.requests[0].resolve({
    ok: true,
    json: async () => ({ windows: [{ label: "5h", remaining_percent: 80 }] }),
  });
  second.requests[0].resolve({
    ok: true,
    json: async () => ({ windows: [{ label: "5h", remaining_percent: 10 }] }),
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(
    first.win.document.getElementById("chatOpenAIUsage").textContent,
    /80%/,
  );
  assert.match(
    second.win.document.getElementById("chatOpenAIUsage").textContent,
    /10%/,
  );
});
