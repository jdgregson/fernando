const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

function workspace(search = "") {
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"), {
    url: "https://fernando.test/" + search,
    runScripts: "outside-only",
    pretendToBeVisual: true,
  });
  const win = dom.window;
  const context = dom.getInternalVMContext();
  const events = new Map();
  const emitted = [];
  win.socket = {
    on: (name, callback) => events.set(name, callback),
    connected: true,
  };
  win.emitWithCsrf = (name, data) => emitted.push({ name, data });
  win.doFit = win.scrollBy = win.applyProviderSettings = () => {};
  win.showConfirm = () => Promise.resolve(true);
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
  for (const name of [
    "modal",
    "sidebar-controls",
    "color-picker",
    "panes",
    "session-adapters",
    "file-session",
    "pane-layout",
    "sessions",
    "chat",
    "mobile",
  ]) {
    vm.runInContext(
      fs.readFileSync("src/static/js/" + name + ".js", "utf8"),
      context,
    );
  }
  const controller = vm.runInContext("paneController", context);
  controller.installBridge();
  return {
    dom,
    win,
    context,
    controller,
    events,
    emitted,
    close: () => win.close(),
  };
}

test("sidebar keyboard actions select chats, toggle groups and children, and open colors independently", (t) => {
  const w = workspace("?collapsed=");
  t.after(() => w.close());
  const { win, controller } = w;
  const doc = win.document;
  const opened = [];
  controller.open = (key) => opened.push(key);
  win.updateSessionList(
    [],
    [
      { id: "aaaaaaaa", name: "Parent" },
      { id: "bbbbbbbb", name: "Child", parent_id: "aaaaaaaa" },
    ],
    {
      groups: [{ id: "dev", name: "Development", color: "#8b4dab" }],
      session_groups: { "chat:aaaaaaaa": "dev", "chat:bbbbbbbb": "dev" },
    },
  );
  const press = (selector, key) => {
    const target = doc.querySelector(`[data-group-id="dev"] ${selector}`);
    assert.equal(target.tabIndex, 0);
    assert.equal(target.getAttribute("role"), "button");
    target.focus();
    const event = new win.KeyboardEvent("keydown", {
      key,
      bubbles: true,
      cancelable: true,
    });
    target.dispatchEvent(event);
    assert.ok(event.defaultPrevented);
  };
  press(".group-chevron", " ");
  assert.equal(doc.activeElement.getAttribute("aria-expanded"), "false");
  press(".group-chevron", "Enter");
  assert.equal(doc.activeElement.getAttribute("aria-expanded"), "true");
  press(".group-color-dot", "Enter");
  assert.ok(doc.querySelector(".group-color-picker"));
  doc.dispatchEvent(new win.KeyboardEvent("keydown", { key: "Escape" }));
  assert.equal(doc.activeElement.className, "group-color-dot");
  press(".parent-chevron", " ");
  assert.equal(doc.activeElement.getAttribute("aria-expanded"), "false");
  press(".parent-chevron", "Enter");
  assert.equal(doc.activeElement.getAttribute("aria-expanded"), "true");
  assert.deepEqual(opened, []);
  press(".session-name.child-session", "Enter");
  assert.deepEqual(opened, ["chat:bbbbbbbb"]);
});

test("archived ancestors promote intact nested fork and subagent trees and restoration reconnects them", (t) => {
  const w = workspace();
  t.after(() => w.close());
  const chats = [
    { id: "d", parent_id: "c", name: "fourth", session_kind: "fork" },
    { id: "b", parent_id: "a", name: "second", session_kind: "fork" },
    { id: "e", parent_id: "a", name: "helper", session_kind: "subagent" },
    { id: "c", parent_id: "b", name: "third", session_kind: "fork" },
  ];
  const result = w.win.sortChatSessions(chats);
  assert.deepEqual(
    Array.from(result, (chat) => chat.id),
    ["b", "c", "d", "e"],
  );
  assert.equal(result[0]._hasChildren, true);
  assert.equal(result[0]._isChild, false);
  assert.equal(result[1]._isChild, true);
  assert.equal(result[0].parent_id, "a");
  assert.equal(w.win.chatSidebarLabel(result[0]).prefix, "FORK@?:");
  assert.equal(w.win.chatSidebarLabel(result[3]).prefix, "SUBAGENT:");
  w.win.toggleParentExpanded("b");
  const collapsed = w.win.sortChatSessions(chats);
  assert.equal(collapsed[1].hidden, true);
  assert.equal(collapsed[2].hidden, true);
  const restored = w.win.sortChatSessions([
    ...chats,
    { id: "a", name: "first" },
  ]);
  assert.deepEqual(
    Array.from(restored, (chat) => chat.id),
    ["a", "b", "c", "d", "e"],
  );
});

test("archive view builds only archived relationships and rebuilds after parent archival or restore", (t) => {
  const w = workspace();
  t.after(() => w.close());
  vm.runInContext("showArchived = true", w.context);
  assert.equal(
    w.win.document.getElementById("includeArchivedSubagents").checked,
    true,
  );
  const render = (sessions) => w.events.get("acp_archived_list")({ sessions });
  const depth = (id) =>
    w.win.document
      .querySelector('.archived-item[data-tree-id="' + id + '"]')
      .style.getPropertyValue("--tree-depth");
  const b = { id: "b", name: "fork", parent_id: "a", session_kind: "fork" };
  const c = {
    id: "c",
    name: "helper",
    parent_id: "b",
    session_kind: "subagent",
    is_subagent: true,
  };
  const d = {
    id: "d",
    name: "nested fork",
    parent_id: "c",
    session_kind: "fork",
  };
  render([d, c, b]);
  const style = w.win.document.createElement("style");
  style.textContent = fs.readFileSync("src/static/css/ui.css", "utf8");
  w.win.document.head.appendChild(style);
  const archivedChild = w.win.document.querySelector(
    '.archived-item[data-tree-id="c"]',
  );
  assert.equal(
    w.win.getComputedStyle(archivedChild).getPropertyValue("--tree-step"),
    "14px",
  );
  assert.ok(
    archivedChild.querySelector(".session-name.child-session .chat-icon"),
  );
  assert.equal(
    archivedChild.querySelector(".session-origin-prefix").textContent,
    "SUBAGENT: ",
  );
  const view = w.win.chatSidebarDescriptor({
    ...c,
    key: "chat:c",
    loaded: false,
    _isChild: true,
  });
  const expected = w.win.document.createElement("span");
  expected.innerHTML = view.icon;
  expected.appendChild(view.label().element);
  assert.equal(
    archivedChild.querySelector(".session-name").innerHTML,
    expected.innerHTML,
  );
  assert.equal(
    w.win.document.querySelector('[data-tree-id="b"] .session-origin-prefix')
      .textContent,
    "FORK@?: ",
  );
  assert.equal(depth("b"), "0");
  assert.equal(depth("c"), "1");
  assert.equal(depth("d"), "2");
  render([d, c, b, { id: "a", name: "root" }]);
  assert.equal(depth("a"), "0");
  assert.equal(depth("b"), "1");
  assert.equal(depth("d"), "3");
  render([d, c, b]);
  assert.equal(depth("b"), "0");
  assert.equal(depth("d"), "2");
  w.win.document.getElementById("includeArchivedSubagents").checked = false;
  w.win.filterArchivedEntries("");
  assert.equal(depth("d"), "0");
  assert.equal(
    w.win.document.querySelector('[data-tree-id="d"] .session-tree .branch'),
    null,
  );
});

test("active updates and identical archive responses preserve archive nodes and scroll", (t) => {
  const w = workspace();
  t.after(() => w.close());
  vm.runInContext(
    "window._urlParamsProcessed = true; showArchived = true",
    w.context,
  );
  const data = { sessions: [{ id: "a", name: "archived" }] };
  w.win.renderArchivedChats(data);
  const list = w.win.document.getElementById("sessionList");
  const row = list.querySelector(".archived-item");
  list.scrollTop = 280;
  w.win.updateSessionList(
    [],
    [{ id: "live", name: "working", loaded: true, status: "working" }],
    {},
  );
  assert.equal(list.querySelector(".archived-item"), row);
  assert.equal(list.scrollTop, 280);
  assert.equal(
    w.emitted.some((event) => event.name === "acp_list_archived"),
    false,
  );
  w.win.renderArchivedChats(JSON.parse(JSON.stringify(data)));
  assert.equal(list.querySelector(".archived-item"), row);
  assert.equal(list.scrollTop, 280);
  w.win.renderArchivedChats({
    sessions: [{ id: "b", name: "new" }, ...data.sessions],
  });
  assert.equal(list.querySelectorAll(".archived-item").length, 2);
  assert.equal(list.scrollTop, 280);
  w.win.switchToActive();
  assert.ok(list.querySelector('[data-session="chat:live"]'));
  assert.equal(list.querySelector(".archived-item"), null);
});

test("archive mutation broadcasts render archived groups rather than active groups", (t) => {
  const w = workspace();
  t.after(() => w.close());
  vm.runInContext("showArchived = true", w.context);
  w.events.get("sessions_list")({
    groups: [{ id: "active", name: "Active group", color: "#123456" }],
    archived_groups: [
      {
        id: "archived",
        name: "Archived group",
        color: "#654321",
        archived_members: ["chat:a"],
      },
    ],
    archived_sessions: [{ id: "a", name: "retained" }],
    session_groups: { "chat:a": "archived" },
  });
  assert.equal(
    w.win.document.querySelector('.archived-group[data-group-id="active"]'),
    null,
  );
  assert.ok(
    w.win.document.querySelector(
      '.archived-group[data-group-id="archived"] [data-session="chat:a"]',
    ),
  );
});

test("parent close offers explicit parent and recursive archive choices without archiving on cancel", async (t) => {
  const w = workspace();
  t.after(() => w.close());
  vm.runInContext("window._urlParamsProcessed = true", w.context);
  w.win.updateSessionList(
    [],
    [
      { id: "a", name: "parent" },
      { id: "b", name: "child", parent_id: "a" },
    ],
    {},
  );
  w.win.closeAlert = (result) => {
    w.win.document.getElementById("alertModal").classList.remove("open");
    w.win.alertResolve(result);
  };
  for (const label of ["Cancel", "Archive", "Archive all"]) {
    const before = w.emitted.length;
    const pending = w.controller.close("chat:a");
    assert.equal(w.emitted.length, before);
    const buttons = [
      ...w.win.document.querySelectorAll("#alertButtons button"),
    ];
    assert.deepEqual(
      buttons.map((button) => button.textContent),
      ["Cancel", "Archive", "Archive all"],
    );
    buttons.find((button) => button.textContent === label).click();
    await pending;
    const archive = w.emitted
      .slice(before)
      .find((event) => event.name === "acp_close");
    if (label === "Cancel") assert.equal(archive, undefined);
    else {
      assert.equal(archive.data.session_id, "a");
      assert.equal(archive.data.archive_all === true, label === "Archive all");
    }
  }
});

test("sleeping chats show a scheduled-resume clock and clear it after completion", (t) => {
  const w = workspace();
  t.after(() => w.close());
  vm.runInContext("window._urlParamsProcessed = true", w.context);
  const chat = {
    id: "aaaaaaaa",
    name: "resume-fixture",
    loaded: false,
    status: "idle",
    scheduled_resume: {
      id: "timer",
      resume_at: 1800000000,
      status: "scheduled",
    },
  };
  w.win.updateSessionList([], [chat], {});
  let item = w.win.document.querySelector('[data-session="chat:aaaaaaaa"]');
  assert.ok(item.querySelector('[title^="Scheduled resume:"] svg'));
  w.win.updateSessionList([], [{ ...chat, scheduled_resume: null }], {});
  item = w.win.document.querySelector('[data-session="chat:aaaaaaaa"]');
  assert.equal(item.querySelector('[title^="Scheduled resume:"]'), null);
});

test("one new adapter inherits sidebar, lifecycle, URL restoration, context, mobile controls, and validated activation", () => {
  const w = workspace();
  const { win, controller } = w;
  let closed = 0;
  let released = 0;
  controller.register("fixture", {
    matches: (key) => key.startsWith("fixture:"),
    context: (key) => ({ type: "fixture", description: key }),
    sessions: (data) =>
      (data.fixture_sessions || []).map((name) => ({
        key: "fixture:" + name,
        name,
      })),
    sidebar: () => ({}),
    mount({ browser, key }) {
      browser.replaceChildren();
      const frame = win.document.createElement("iframe");
      frame.src = "/fixture/" + encodeURIComponent(key.slice(8));
      browser.appendChild(frame);
    },
    unmount: () => released++,
    close: () => closed++,
  });
  vm.runInContext("window._urlParamsProcessed = true", w.context);
  win.updateSessionList([], [], { fixture_sessions: ["<literal>"] });
  const item = win.document.querySelector('[data-session="fixture:<literal>"]');
  assert.equal(item.querySelector(".session-name").textContent, "<literal>");
  assert.equal(item.querySelector(".session-name").children.length, 0);
  item.click();
  assert.equal(controller.sessionKey(1), "fixture:<literal>");
  assert.equal(
    new URL(win.location).searchParams.get("session"),
    "fixture:<literal>",
  );
  assert.equal(controller.context(1).description, "fixture:<literal>");
  assert.equal(
    win.document
      .getElementById("mobileControls")
      .classList.contains("chat-active"),
    true,
  );
  const oldFrame = controller.elements(1).browser.querySelector("iframe");
  const oldSource = oldFrame.contentWindow;
  vm.runInContext("isSplit = true; activeTerminal = 2", w.context);
  const message = (source, origin, version = 1) =>
    win.dispatchEvent(
      new win.MessageEvent("message", {
        source,
        origin,
        data: {
          type: "fernando-pane",
          version,
          event: "activate",
          payload: {},
        },
      }),
    );
  message(win, win.location.origin);
  message(oldSource, "https://wrong.test");
  message(oldSource, win.location.origin, 2);
  assert.equal(vm.runInContext("activeTerminal", w.context), 2);
  message(oldSource, win.location.origin);
  assert.equal(vm.runInContext("activeTerminal", w.context), 1);
  item.querySelector(".close-btn").click();
  assert.equal(closed, 1);
  assert.equal(released, 1);
  assert.equal(controller.sessionKey(1), null);
  vm.runInContext("activeTerminal = 2", w.context);
  message(oldSource, win.location.origin);
  assert.equal(vm.runInContext("activeTerminal", w.context), 2);
  win.history.replaceState(null, "", "/?session=fixture:restored");
  vm.runInContext(
    "activeTerminal = 1; window._urlParamsProcessed = false",
    w.context,
  );
  controller.restore([]);
  assert.equal(controller.sessionKey(1), "fixture:restored");
  w.close();
});

test("empty focused pane clears selection and accepts the hidden chat after unsplit", (t) => {
  const w = workspace();
  t.after(() => w.close());
  w.win._urlParamsProcessed = true;
  w.win.updateSessionList(
    [],
    [{ id: "aaaaaaaa", name: "Chat A", loaded: false }],
    {},
  );
  const item = w.win.document.querySelector('[data-session="chat:aaaaaaaa"]');
  item.click();
  assert.equal(w.controller.sessionKey(1), "chat:aaaaaaaa");
  w.controller.toggleSplit();
  assert.ok(item.matches(".secondary:not(.active)"));
  w.controller.toggleSplit();
  assert.ok(!item.matches(".secondary, .active"));
  item.click();
  assert.equal(w.controller.sessionKey(2), "chat:aaaaaaaa");
  assert.ok(item.matches(".active:not(.secondary)"));
});

test("existing adapters preserve reuse, terminal movement, sidebar actions, and notebook readiness", () => {
  const w = workspace();
  const { win, controller } = w;
  vm.runInContext("window._urlParamsProcessed = true", w.context);
  win.updateSessionList(
    ["Shell"],
    [{ id: "a", name: "Chat A", loaded: false }],
    {
      running_notebooks: ["fernando"],
      running_jupyter: ["Jupyter"],
    },
  );
  assert.deepEqual(
    [...win.document.querySelectorAll("#sessionList .session-item")].map(
      (item) => item.dataset.session,
    ),
    ["desktop", "jupyter:Jupyter", "notebook:fernando", "Shell", "chat:a"],
  );
  win.openChatPane("a");
  const frame = controller.elements(1).browser.querySelector("iframe");
  win.openChatPane("a");
  assert.equal(controller.elements(1).browser.querySelector("iframe"), frame);
  controller.toggleSplit();
  win.openChatPane("a");
  assert.notEqual(
    controller.elements(2).browser.querySelector("iframe"),
    frame,
  );
  win.attachSession("Shell");
  vm.runInContext("activeTerminal = 1", w.context);
  win.attachSession("Shell");
  assert.equal(controller.get(2).terminalSession, null);
  assert.equal(controller.get(1).terminalSession, "Shell");
  assert.ok(
    w.emitted.some(
      (event) => event.name === "detach_viewer" && event.data.terminal === 2,
    ),
  );
  win.openNotebook("fernando");
  w.events.get("notebook_started")({ name: "fernando" });
  assert.ok(
    controller
      .elements(1)
      .browser.querySelector("iframe")
      .src.includes("/notes/fernando/"),
  );
  win.openChatPane("a");
  win.closeChatSession("a");
  assert.equal(controller.get(1).surface, "terminal");
  assert.ok(
    w.emitted.some(
      (event) => event.name === "acp_close" && event.data.session_id === "a",
    ),
  );
  w.close();
});

test("file browser views retain independent locations in both panes and across restoration", () => {
  const w = workspace();
  const { win, controller } = w;
  vm.runInContext("window._urlParamsProcessed = true", w.context);
  controller.open("files:fixture?path=%2Fhome%2Ffernando");
  controller.toggleSplit();
  controller.open("files:fixture?path=%2Ftmp");
  const frame = controller.elements(2).browser.querySelector("iframe");
  win.dispatchEvent(
    new win.MessageEvent("message", {
      source: frame.contentWindow,
      origin: win.location.origin,
      data: {
        type: "fernando-pane",
        version: 1,
        event: "navigate",
        payload: { name: "var", path: "/var" },
      },
    }),
  );
  assert.equal(controller.get(1).location, "/home/fernando");
  assert.equal(controller.get(2).location, "/var");
  assert.equal(controller.sessionKey(1), controller.sessionKey(2));
  assert.equal(controller.context(2).description, "File browser at /var");
  const restored = workspace(win.location.search);
  restored.controller.restore([]);
  assert.equal(restored.controller.get(1).location, "/home/fernando");
  assert.equal(restored.controller.get(2).location, "/var");
  restored.controller.get(2).location = "/etc";
  assert.equal(controller.get(2).location, "/var");
  restored.close();
  w.close();
});

test("file sidebar labels use active view paths, home shorthand, trailing 50 characters and full path tooltips", () => {
  const w = workspace();
  const metadata = { id: "fixture", name: "Files-1", home: "/home/fernando" };
  assert.equal(w.win.fileSessionPresentation(metadata).name, "~");
  w.controller.open("files:fixture?path=%2Fhome%2Ffernando%2Fprojects");
  assert.equal(w.win.fileSessionPresentation(metadata).name, "~/projects");
  const path = "/etc/" + "very-long-path/".repeat(5) + "config";
  w.controller.get(1).location = path;
  const session = w.win.fileSessionPresentation(metadata);
  assert.equal(session.name, "…" + path.slice(-50));
  const item = w.controller.sidebarItem({
    ...session,
    adapter: w.controller.adapter(session.key),
  });
  assert.equal(item.title, path);
  assert.equal(item.querySelector(".session-name").textContent, session.name);
  w.controller.get(1).location = "/home/fernando-other";
  assert.equal(
    w.win.fileSessionPresentation(metadata).name,
    "/home/fernando-other",
  );
  w.close();
});

test("bridge owns destination, protocol version, activation wiring, and parent validation", () => {
  const dom = new JSDOM(
    '<script src="https://fernando.test/static/js/pane-bridge.js" data-activate-on="pointerdown" data-activate-capture="true"></script><canvas></canvas>',
    {
      url: "https://app.test/",
      runScripts: "outside-only",
    },
  );
  const win = dom.window;
  const messages = [];
  const parent = {
    postMessage: (message, origin) => messages.push({ message, origin }),
  };
  Object.defineProperty(win, "parent", { value: parent });
  Object.defineProperty(win.document, "currentScript", {
    value: win.document.querySelector("script"),
  });
  win.eval(fs.readFileSync("src/static/js/pane-bridge.js", "utf8"));
  const canvas = win.document.querySelector("canvas");
  canvas.addEventListener("pointerdown", (event) => {
    event.stopPropagation();
    event.preventDefault();
  });
  canvas.dispatchEvent(
    new win.MouseEvent("pointerdown", { bubbles: true, cancelable: true }),
  );
  win.FernandoPane.navigate({ name: "Page", path: "/page" });
  assert.deepEqual(
    messages.map((entry) => entry.message.event),
    ["ready", "activate", "navigate"],
  );
  assert.ok(
    messages.every(
      (entry) =>
        entry.origin === "https://fernando.test" && entry.message.version === 1,
    ),
  );
  let received = 0;
  win.FernandoPane.on("state", () => received++);
  for (const [source, origin] of [
    [win, "https://fernando.test"],
    [parent, "https://wrong.test"],
    [parent, "https://fernando.test"],
  ]) {
    win.dispatchEvent(
      new win.MessageEvent("message", {
        source,
        origin,
        data: {
          type: "fernando-pane",
          version: 1,
          event: "state",
          payload: { active: true },
        },
      }),
    );
  }
  assert.equal(received, 1);
  win.close();
});
