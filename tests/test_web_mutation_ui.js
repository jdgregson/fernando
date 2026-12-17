const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");

test("web mutate animates without disconnect and reloads only when ready", () => {
  const source = fs.readFileSync("src/static/js/core.js", "utf8");
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"));
  let handler;
  let reloads = 0;
  let animations = 0;
  const context = vm.createContext({
    document: dom.window.document,
    window: {
      location: { pathname: "/", reload: () => reloads++ },
      addEventListener() {},
    },
    io: () => ({
      io: { on() {} },
      on: (name, callback) => {
        if (name === "web_mutating") handler = callback;
      },
    }),
    AbortSignal,
    fetch: async () => ({ ok: true, json: async () => ({ working_count: 0 }) }),
    CopyControls: { observe() {} },
    ResizeObserver: class {
      observe() {}
    },
    setTimeout() {},
    setInterval() {},
  });
  vm.runInContext(source, context, { filename: "core.js" });
  context.startMutateHelix = () => animations++;
  context.stopMutateHelix = () => animations--;
  handler({ phase: "starting" });
  assert.equal(animations, 1);
  assert.equal(reloads, 0);
  assert.equal(
    dom.window.document
      .getElementById("mutateOverlay")
      .classList.contains("open"),
    true,
  );
  handler({ phase: "ready" });
  assert.equal(reloads, 1);
  handler({ phase: "failed" });
  assert.equal(reloads, 1);
  assert.equal(vm.runInContext("isMutating", context), false);
  dom.window.close();
});
