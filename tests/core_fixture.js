const fs = require("node:fs");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");

module.exports = function loadCore(t) {
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"), {
    runScripts: "outside-only",
    url: "https://fernando.test/",
  });
  t.after(() => dom.window.close());
  const handlers = new Map();
  const win = dom.window;
  win.io = () => ({
    on: (name, fn) => handlers.set(name, fn),
    io: { on() {} },
  });
  win.CopyControls = { observe() {} };
  win.ResizeObserver = class {
    observe() {}
  };
  win.fetch = async () => ({
    ok: true,
    json: async () => ({ working_count: 0 }),
  });
  win.setInterval = win.setTimeout = () => 0;
  const context = dom.getInternalVMContext();
  vm.runInContext(fs.readFileSync("src/static/js/core.js", "utf8"), context, {
    filename: "core.js",
  });
  return { win, context, handlers };
};
