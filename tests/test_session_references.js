const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");
const source = (name) =>
  fs.readFileSync("src/static/js/" + name + ".js", "utf8");

function workspace(t) {
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"), {
    url: "https://fernando.test/",
    runScripts: "outside-only",
    pretendToBeVisual: true,
  });
  t.after(() => dom.window.close());
  const win = dom.window;
  const context = dom.getInternalVMContext();
  const emitted = [];
  const handlers = new Map();
  win.socket = {
    on(name, callback) {
      if (!handlers.has(name)) handlers.set(name, []);
      handlers.get(name).push(callback);
    },
    connected: true,
  };
  win.emitWithCsrf = (name, data) => emitted.push({ name, data });
  win.doFit = win.scrollBy = win.applyProviderSettings = () => {};
  win.FERNANDO_API_KEY = "fixture";
  win._paneSession = { 1: null, 2: null };
  win.term1 = win.term2 = { focus() {} };
  win.getTermForPane = () => null;
  win.ResizeObserver = class {
    observe() {}
  };
  win.showTermInPane = () => ({
    ready: true,
    firstAttach: false,
    wterm: { focus() {} },
  });
  win.HTMLElement.prototype.scrollIntoView = function () {};
  const host = win.document.querySelector(".terminals-wrapper");
  Object.defineProperty(host, "clientWidth", { value: 1200 });
  Object.defineProperty(host, "clientHeight", { value: 800 });
  for (const name of [
    "modal",
    "color-picker",
    "sidebar-controls",
    "panes",
    "session-adapters",
    "file-session",
    "pane-layout",
    "sessions",
    "chat",
    "mobile",
    "chat-reference-sidebar",
    "session-reference-target",
    "session-reference-host",
  ])
    vm.runInContext(source(name), context);
  const controller = vm.runInContext("paneController", context);
  const references = vm.runInContext("sessionReferenceHost", context);
  win._urlParamsProcessed = true;
  win.updateSessionList(["Shell-2"], [{ id: "1234abcd", name: "Chat" }], {
    sessions: ["Shell-2"],
    chat_sessions: [{ id: "1234abcd", name: "Chat" }],
    running_notebooks: [],
    groups: [{ id: "group1", color: "#123456", name: "Group" }],
    session_groups: { "Shell-2": "group1" },
  });
  return { win, context, controller, references, emitted, handlers };
}

test("resource chips preserve encoded paths, retain chat payloads, and dispose their event subscriptions", async (t) => {
  const dom = new JSDOM(
    `<main>files:/home/me/My%20Files notebook:default#Some%20Page terminal:Shell-2 session:desktop chat:1234abcd https://example.com <pre>files:/excluded</pre>
      <div class="tool-call">
        <div class="tool-call-header"><span class="tool-name">grep: themeChatPane|terminal:Shell-2</span></div>
        <div class="tool-call-body">chat:abcdef12 files:/output</div>
      </div>
      unknown:value job:unregistered
    </main>`,
    { runScripts: "outside-only" },
  );
  t.after(() => dom.window.close());
  const win = dom.window;
  const handlers = new Map();
  const calls = [];
  win.bridge = {
    on: (name, callback) => {
      handlers.set(name, callback);
      return () => handlers.delete(name);
    },
    resolveChats: (ids) => calls.push(["chats", ...ids]),
    resolveReferences: (refs) => calls.push(["refs", ...refs]),
    revealReference: (ref) => calls.push(["reveal", ref]),
    dragReference: (ref) => calls.push(["drag", ref]),
    endReferenceDrag() {},
  };
  vm.runInContext(
    source("session-reference-target") +
      "\n" +
      source("session-references") +
      "\nwindow.references = new SessionReferences(bridge);",
    dom.getInternalVMContext(),
  );
  const main = win.document.querySelector("main");
  const walked = [];
  const createWalker = win.document.createTreeWalker.bind(win.document);
  win.document.createTreeWalker = (root, ...args) => {
    if (args[0] === win.NodeFilter.SHOW_TEXT) walked.push(root);
    return createWalker(root, ...args);
  };
  win.references.enhance(main);
  assert.equal(main.querySelector(".session-reference"), null);
  handlers.get("state")({
    referenceTypes: ["files", "notebook", "terminal", "desktop", "chat"],
  });
  await Promise.resolve();
  assert.equal(main.querySelector(".tool-call .session-reference"), null);
  assert.deepEqual(calls, [
    ["chats", "1234abcd"],
    [
      "refs",
      "files:/home/me/My%20Files",
      "notebook:default#Some%20Page",
      "terminal:Shell-2",
      "session:desktop",
    ],
  ]);
  const chips = win.document.querySelectorAll(".session-reference");
  assert.equal(chips.length, 5);
  assert.equal(chips[0].textContent, "/home/me/My Files");
  assert.equal(chips[1].dataset.reference, "notebook:default#Some%20Page");
  handlers.get("session-references")([
    {
      reference: "files:/home/me/My%20Files",
      name: "<img onerror=evil()>",
      type: "files",
      resource: true,
    },
  ]);
  assert.equal(chips[0].querySelector("img"), null);
  const label = chips[0].lastChild;
  const turn = win.document.createElement("template");
  turn.innerHTML = "<p>See chat:1234abcd</p>";
  win.references.enhance(turn.content);
  assert.ok(turn.content.querySelector(".session-reference"));
  main.append(turn.content);
  for (let i = 0; i < 10; i++) {
    handlers.get("state")({ referenceTypes: ["files", "chat"] });
    handlers.get("session-references")([
      {
        reference: "files:/home/me/My%20Files",
        name: "<img onerror=evil()>",
        type: "files",
        resource: true,
      },
    ]);
  }
  assert.deepEqual(walked, [main, turn.content]);
  assert.equal(chips[0].lastChild, label);
  chips[0].click();
  assert.deepEqual(calls.at(-1), ["reveal", "files:/home/me/My%20Files"]);
  const data = new Map();
  const drag = new win.Event("dragstart", { bubbles: true });
  drag.dataTransfer = { setData: (type, value) => data.set(type, value) };
  chips[4].dispatchEvent(drag);
  assert.equal(data.get("application/x-session-key"), "chat:1234abcd");
  assert.equal(data.get("application/x-session-reference"), "chat:1234abcd");
  win.references.destroy();
  assert.equal(handlers.size, 0);
});

test("registered session types inherit reference lookup and sidebar reveal without custom reference code", async (t) => {
  const w = workspace(t);
  w.controller.register("example", {
    matches: (key) => key.startsWith("example:"),
    sessions: () => [{ key: "example:item", name: "Example item" }],
    sidebar: () => ({}),
    context: () => ({ type: "example" }),
    mount: ({ browser }) => {
      browser.textContent = "Example document";
    },
  });
  assert.equal(w.references.describe("example:item").name, "Example item");
  assert.equal(
    w.references.describe("session:example%3Aitem").key,
    "example:item",
  );
  assert.equal(w.references.describe("terminal:missing"), null);
  assert.equal(w.references.describe("https://attacker.test"), null);
  w.references.reveal("terminal:Shell-2", 1);
  assert.equal(w.controller.sessionKey(1), null);
  assert.ok(
    w.win.document
      .querySelector('[data-session="Shell-2"]')
      .classList.contains("chat-reference-target"),
  );
  await w.references.open("example:item", 1);
  assert.equal(w.controller.sessionKey(1), "example:item");
  assert.equal(
    w.win.document.getElementById("browser1").textContent,
    "Example document",
  );
});

test("notebook resource starts its service and mounts the requested page after real readiness hook", async (t) => {
  const w = workspace(t);
  await w.references.open("notebook:default#Some%20Page", 1);
  assert.equal(
    w.emitted.find((event) => event.name === "start_notebook").data.name,
    "default",
  );
  assert.equal(w.controller.sessionKey(1), "notebook:default");
  assert.equal(w.controller.locationKey(1), "notebook:default?page=Some+Page");
  w.controller.ready("notebook:default");
  assert.match(
    w.win.document.querySelector("#browser1 iframe").src,
    /\/notes\/default\/Some%20Page\?api_key=fixture$/,
  );
  assert.equal(w.references.describe("notebook:default#../secret"), null);
});

test("Files resources validate paths, deduplicate creation, preserve group and file location, and reject missing paths", async (t) => {
  const w = workspace(t);
  let creations = 0;
  w.win.fetch = async (url, options) => {
    assert.equal(options.headers["X-API-Key"], "fixture");
    if (url === "/api/file-browser/sessions") {
      creations++;
      assert.equal(JSON.parse(options.body).group_id, "group1");
      return { ok: true, json: async () => ({ id: "files1" }) };
    }
    return {
      ok: true,
      json: async () => ({
        entries: [
          { path: "/home/me/report.md", name: "report.md", directory: false },
        ],
      }),
    };
  };
  await w.controller.open("Shell-2");
  await Promise.all([
    w.references.open("files:/home/me/report.md", 1),
    w.references.open("files:/home/me/report.md", 1),
  ]);
  assert.equal(creations, 1);
  assert.equal(w.controller.sessionKey(1), "files:files1");
  const url = new URL(w.win.document.querySelector("#browser1 iframe").src);
  assert.equal(url.searchParams.get("path"), "/home/me");
  assert.equal(url.searchParams.get("file"), "/home/me/report.md");
  assert.match(w.controller.locationKey(1), /file=%2Fhome%2Fme%2Freport.md/);
  await assert.rejects(
    w.references.open("files:/home/me/missing", 1),
    /not found/,
  );
  assert.equal(creations, 1);
});

test("reference bridge rejects foreign and stale senders before resolving or starting a drag", async (t) => {
  const w = workspace(t);
  await w.controller.open("chat:1234abcd");
  const frame = w.win.document.querySelector("#browser1 iframe");
  const message = {
    source: frame.contentWindow,
    origin: "https://fernando.test",
    data: {
      type: "fernando-pane",
      version: 1,
      event: "session-reference-drag-start",
      payload: { reference: "files:/home/me" },
    },
  };
  const layout = vm.runInContext("paneLayout", w.context);
  w.controller.receive({ ...message, origin: "https://attacker.test" });
  w.controller.receive({ ...message, source: w.win });
  assert.equal(layout.dragKey, null);
  w.controller.receive(message);
  assert.equal(layout.dragKey, "files:/home/me");
  layout.endDrag();
  await w.controller.open("Shell-2");
  w.controller.receive(message);
  assert.equal(layout.dragKey, null);
});

test("reference URLs wait for session inventory and become ordinary persisted pane locations", async (t) => {
  const w = workspace(t);
  w.win.history.replaceState(null, "", "/?reference=terminal%3AShell-2");
  w.win._urlParamsProcessed = false;
  assert.equal(w.controller.restore(), false);
  assert.equal(w.win._urlParamsProcessed, false);
  assert.equal(w.controller.restore(["Shell-2"]), true);
  await Promise.resolve();
  assert.equal(w.controller.sessionKey(1), "Shell-2");
  assert.equal(
    new URL(w.win.location.href).searchParams.has("reference"),
    false,
  );
});

test("terminal references use the same complete inventory as the sidebar", async (t) => {
  const w = workspace(t);
  const alerts = [];
  w.win.showAlert = (message) => alerts.push(message);
  w.win.updateSessionList(["Shell-2"], [], {});
  const terminal = w.references.describe("terminal:Shell-2");
  assert.equal(terminal.key, "Shell-2");
  assert.match(terminal.icon, /<svg/);
  w.references.drag("terminal:Shell-2", 1);
  const layout = vm.runInContext("paneLayout", w.context);
  await layout.dragOpen(1);
  assert.equal(w.controller.sessionKey(1), "Shell-2");
  layout.endDrag();
  w.win.updateSessionList([], [], {});
  w.references.drag("terminal:Shell-2", 1);
  assert.match(alerts[0], /closed or renamed/);
  assert.equal(layout.dragKey, null);
});

for (const type of ["jupyter", "notebook", "example"]) {
  for (const membership of ["new", "grouped", "ungrouped"]) {
    test(`${type} reference drag inherits source group only for new sessions: ${membership}`, async (t) => {
      const w = workspace(t);
      const key = type + ":Sample";
      const reference =
        type === "jupyter"
          ? "jupyter:/jupyter/notebooks/Sample.ipynb"
          : type === "notebook"
            ? "notebook:sample#Page"
            : "example:Sample";
      const identity = type === "notebook" ? "notebook:sample" : key;
      let group;
      w.controller.register("example", {
        matches: (key) => key.startsWith("example:"),
        sessions: () =>
          type === "example" && membership !== "new"
            ? [{ key, name: "Sample" }]
            : [],
        sidebar: () => ({}),
        context: () => ({ type: "example" }),
        reference: (value) => ({
          key: "example:" + value,
          name: value,
          resource: true,
        }),
        mount: ({ browser }) => {
          browser.textContent = "Sample";
        },
        afterOpen: (context) => {
          group = context.groupId;
        },
      });
      w.win.updateSessionList(["Shell-2"], [], {
        running_jupyter:
          type === "jupyter" && membership !== "new" ? ["Sample"] : [],
        running_notebooks:
          type === "notebook" && membership !== "new" ? ["sample"] : [],
        groups: [
          { id: "group1", name: "Source", color: "#123456" },
          { id: "group2", name: "Destination", color: "#654321" },
        ],
        session_groups: {
          "Shell-2": "group1",
          "chat:1234abcd": "group2",
          ...(membership === "grouped" ? { [identity]: "group2" } : {}),
        },
      });
      await w.controller.open("Shell-2");
      const layout = vm.runInContext("paneLayout", w.context);
      layout.createAdjacent(1, "down", "chat:1234abcd");
      const destination = layout.ids().find((id) => id !== 1);
      w.references.drag(reference, 1);
      await layout.dragOpen(destination);
      layout.endDrag();
      if (type !== "example")
        group = w.emitted
          .filter(
            (event) =>
              event.name ===
              (type === "jupyter" ? "open_jupyter" : "start_notebook"),
          )
          .at(-1).data.group_id;
      assert.equal(group, membership === "new" ? "group1" : null);
      assert.equal(w.controller.sessionKey(destination), identity);
    });
  }
}

test("directional resource creation inherits source group and existing ungrouped notebooks stay ungrouped on ordinary open", async (t) => {
  const w = workspace(t);
  await w.controller.open("Shell-2");
  await w.references.open("notebook:newbook", 1, "down");
  assert.equal(
    w.emitted.filter((event) => event.name === "start_notebook").at(-1).data
      .group_id,
    "group1",
  );
  w.win.updateSessionList(["Shell-2"], [], {
    running_notebooks: ["existing"],
    session_groups: { "Shell-2": "group1" },
  });
  w.win.setActiveTerminal(1, true);
  await w.controller.open("notebook:existing");
  assert.equal(
    w.emitted.filter((event) => event.name === "start_notebook").at(-1).data
      .group_id,
    null,
  );
});

for (const membership of ["grouped", "ungrouped"]) {
  test(`Files references reuse an existing ${membership} session across groups`, async (t) => {
    const w = workspace(t);
    w.win.updateSessionList(["Shell-2"], [], {
      file_sessions: [{ id: "existing", name: "Files", home: "/home/me" }],
      session_groups: {
        "Shell-2": "group1",
        ...(membership === "grouped" ? { "files:existing": "group2" } : {}),
      },
    });
    await w.controller.open(
      "files:existing?path=%2Fhome%2Fme&file=%2Fhome%2Fme%2Freport.md",
    );
    const layout = vm.runInContext("paneLayout", w.context);
    layout.createAdjacent(1, "down", "Shell-2");
    const destination = layout.ids().find((id) => id !== 1);
    w.win.fetch = async (url) => {
      assert.notEqual(url, "/api/file-browser/sessions");
      return {
        ok: true,
        json: async () => ({
          entries: [{ path: "/home/me/report.md", directory: false }],
        }),
      };
    };
    await w.references.open("files:/home/me/report.md", destination);
    assert.equal(w.controller.sessionKey(destination), "files:existing");
    assert.equal(
      w.emitted.some((event) => event.name === "group_move_session"),
      false,
    );
  });
}

test("Jupyter navigation never transfers its old group to an existing target", async (t) => {
  const w = workspace(t);
  w.win.updateSessionList([], [], {
    running_jupyter: ["Old", "Existing"],
    session_groups: { "jupyter:Old": "group1" },
  });
  await w.controller.open("jupyter:Old");
  w.win.navigateJupyter(1, {
    name: "Existing",
    path: "/notebooks/Existing.ipynb",
  });
  assert.equal(
    w.emitted.filter((event) => event.name === "open_jupyter").at(-1).data
      .group_id,
    null,
  );
});
