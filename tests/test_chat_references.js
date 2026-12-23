const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");
const source = (name) =>
  fs.readFileSync("src/static/js/" + name + ".js", "utf8");

test("references preserve text, exclude blocks and links, safely resolve names and reveal on click", async (t) => {
  const dom = new JSDOM(
    '<main>See chat:1234abcd and <code>chat:abcdef12</code>. <pre>chat:11111111</pre><a href="/">chat:22222222</a> chat:123456789 chat:abcdef12z</main>',
    { runScripts: "outside-only" },
  );
  t.after(() => dom.window.close());
  const win = dom.window;
  const resolved = [];
  const revealed = [];
  const dragged = [];
  let receive;
  win.bridge = {
    on: (event, callback) => {
      if (event === "state") callback({ referenceTypes: ["chat"] });
      if (event === "chat-references") receive = callback;
      return () => {};
    },
    resolveChats: (ids) => resolved.push(...ids),
    revealReference: (reference) => revealed.push(reference),
    dragReference: (reference) => dragged.push(reference),
    endReferenceDrag: () => dragged.push("end"),
  };
  vm.runInContext(
    source("session-reference-target") +
      "\n" +
      source("session-references") +
      "\nwindow.references = new SessionReferences(bridge);",
    dom.getInternalVMContext(),
  );
  const main = win.document.querySelector("main");
  win.references.enhance(main);
  await Promise.resolve();
  assert.deepEqual(resolved, ["1234abcd", "abcdef12"]);
  assert.equal(main.querySelectorAll(".chat-reference").length, 2);
  receive([
    {
      id: "1234abcd",
      name: "<img src=x onerror=alert(1)>",
      icon: '<svg width="12" height="12" viewBox="0 0 16 16"><path d="M2 3h12v8H6l-4 3V3z"/></svg>',
    },
  ]);
  const link = main.querySelector(".chat-reference");
  assert.equal(link.querySelector(".chat-reference-id").textContent, "");
  assert.equal(
    link.querySelector(".chat-reference-id svg").namespaceURI,
    "http://www.w3.org/2000/svg",
  );
  assert.equal(
    link.querySelector(".chat-reference-name").textContent,
    "<img src=x onerror=alert(1)>",
  );
  assert.equal(link.querySelector("img"), null);
  assert.equal(link.getAttribute("href"), "/?reference=chat%3A1234abcd");
  link.click();
  assert.deepEqual(revealed, ["chat:1234abcd"]);
  const transfer = new Map();
  const drag = new win.Event("dragstart", { bubbles: true });
  drag.dataTransfer = { setData: (type, value) => transfer.set(type, value) };
  link.dispatchEvent(drag);
  assert.equal(link.draggable, true);
  assert.equal(
    transfer.get("application/x-session-reference"),
    "chat:1234abcd",
  );
  assert.equal(drag.dataTransfer.effectAllowed, "move");
  link.dispatchEvent(new win.Event("dragend", { bubbles: true }));
  assert.deepEqual(dragged, ["chat:1234abcd", "end"]);
  receive([{ id: "1234abcd", name: "Renamed chat" }]);
  assert.equal(
    link.querySelector(".chat-reference-name").textContent,
    "Renamed chat",
  );
  receive([{ id: "1234abcd", name: "Renamed chat", color: "#b8860b" }]);
  assert.equal(
    link.style.getPropertyValue("--chat-reference-background"),
    "#b8860b22",
  );
  assert.equal(
    link.style.getPropertyValue("--chat-reference-border"),
    "#b8860b66",
  );
  receive([{ id: "1234abcd", name: "Renamed chat", color: null }]);
  assert.equal(link.style.getPropertyValue("--chat-reference-background"), "");
  win.references.enhance(main);
  assert.equal(main.querySelectorAll(".chat-reference").length, 2);
});

function sidebar(t) {
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"), {
    url: "https://fernando.test/?collapsed=group1",
    runScripts: "outside-only",
  });
  t.after(() => dom.window.close());
  const win = dom.window;
  const context = dom.getInternalVMContext();
  const handlers = new Map();
  const emitted = [];
  const alerts = [];
  const posted = [];
  const frames = [];
  win.socket = {
    on(name, callback) {
      if (!handlers.has(name)) handlers.set(name, []);
      handlers.get(name).push(callback);
    },
  };
  win.emitWithCsrf = (name, data) => emitted.push({ name, data });
  win.showAlert = (message) => alerts.push(message);
  win.requestAnimationFrame = (callback) => frames.push(callback);
  win.HTMLElement.prototype.scrollIntoView = function () {
    this.dataset.scrolled = "true";
  };
  win.persistIosLayout = () => {};
  win.connectSessionTree = () => {};
  win.applyProviderSettings = () => {};
  win.broadcastGroupColors = () => {};
  win._cachedGroups = [];
  win._cachedSessionGroups = {};
  win.paneController = {
    bindContextMenu() {},
    panes: new Map(),
    register() {},
    restore() {},
    open() {
      throw new Error("Reveal must not open a pane");
    },
    elements: () => ({ browser: win.document.getElementById("browser1") }),
    post: (pane, event, entries) => posted.push({ pane, event, entries }),
    inventory: (data) =>
      win.sortChatSessions(
        data.chat_sessions.map((chat) => ({
          ...chat,
          key: "chat:" + chat.id,
          adapter: {},
        })),
      ),
    sidebarItem(chat) {
      const item = win.document.createElement("div");
      item.className = "session-item";
      item.dataset.session = chat.key;
      const name = win.document.createElement("span");
      name.className = "session-name";
      name.textContent = chat.name;
      item.append(name);
      return item;
    },
  };
  const browser = win.document.getElementById("browser1");
  browser.append(win.document.createElement("iframe"));
  vm.runInContext(source("modal"), context);
  vm.runInContext(source("color-picker"), context);
  vm.runInContext(source("sidebar-controls"), context);
  vm.runInContext(source("session-adapters"), context);
  vm.runInContext(source("sessions"), context);
  vm.runInContext(source("chat"), context);
  vm.runInContext(
    source("chat-reference-sidebar") +
      "\nwindow.references = chatReferenceSidebar;",
    context,
  );
  win.updatePaneBorders = () => {};
  win.refreshSidebarHighlights = () => {};
  win.chatSidebarDescriptor = (chat) => ({
    title: chat.name,
    icon: "",
    label: () => ({ element: win.document.createTextNode(chat.name) }),
  });
  const active = [
    { id: "11111111", name: "Parent" },
    { id: "22222222", name: "Child", parent_id: "11111111" },
  ];
  win.setCollapsedParents(new Set(["11111111"]));
  win.updateSessionList([], active, {
    groups: [{ id: "group1", name: "Group", color: "#b8860b" }],
    session_groups: { "chat:11111111": "group1", "chat:22222222": "group1" },
  });
  emitted.length = 0;
  return {
    win,
    context,
    emitted,
    alerts,
    posted,
    flush: () => frames.splice(0).forEach((callback) => callback()),
    receive: (name, data) =>
      handlers.get(name).forEach((callback) => callback(data)),
  };
}

test("active reveal clears filtering, expands parent and group, scrolls and highlights without opening", (t) => {
  const f = sidebar(t);
  const { win } = f;
  assert.equal(
    win.document.querySelector('[data-session="chat:22222222"]'),
    null,
  );
  win.document.getElementById("archiveSearch").value = "no match";
  win.filterArchived();
  win.references.reveal("22222222");
  f.flush();
  const row = win.document.querySelector('[data-session="chat:22222222"]');
  assert.ok(row.classList.contains("chat-reference-target"));
  assert.equal(row.dataset.scrolled, "true");
  assert.equal(win.document.activeElement, row);
  assert.ok(row.closest(".group-body").classList.contains("expanded"));
  assert.equal(win.getCollapsedParents().has("11111111"), false);
  assert.equal(win.getCollapsedGroups().has("group1"), false);
  assert.equal(win.document.getElementById("archiveSearch").value, "");
  assert.deepEqual(f.alerts, []);
  assert.ok(
    f.emitted.every((event) => event.name === "acp_cancel_conversation_search"),
  );
});

test("archived reveal waits for inventory, switches tabs, includes hidden subagents and expands group", (t) => {
  const f = sidebar(t);
  const { win } = f;
  win.document.getElementById("includeArchivedSubagents").checked = false;
  win.references.reveal("abcdef12");
  assert.equal(f.emitted.at(-1).name, "acp_list_archived");
  f.receive("acp_archived_list", {
    sessions: [{ id: "abcdef12", name: "Archived child", is_subagent: true }],
    groups: [
      {
        id: "archive1",
        name: "Archived group",
        color: "#ffffff",
        archived_members: ["chat:abcdef12"],
      },
    ],
    session_groups: { "chat:abcdef12": "archive1" },
  });
  f.flush();
  const row = win.document.querySelector('[data-session="chat:abcdef12"]');
  assert.ok(
    win.document
      .getElementById("switchLabelArchived")
      .classList.contains("active"),
  );
  assert.ok(row.classList.contains("chat-reference-target"));
  assert.ok(row.closest(".group-body").classList.contains("expanded"));
  assert.equal(row.style.display, "");
  assert.equal(row.dataset.scrolled, "true");
  assert.deepEqual(f.alerts, []);
  assert.ok(
    f.emitted.every((event) =>
      ["acp_list_archived", "acp_cancel_conversation_search"].includes(
        event.name,
      ),
    ),
  );
  win.references.reveal("22222222");
  f.flush();
  assert.ok(
    win.document
      .getElementById("switchLabelActive")
      .classList.contains("active"),
  );
  assert.ok(
    win.document
      .querySelector('[data-session="chat:22222222"]')
      .classList.contains("chat-reference-target"),
  );
});

test("metadata resolves active and archived names and missing references report failure", (t) => {
  const f = sidebar(t);
  f.win.references.resolve(1, ["11111111", "abcdef12"]);
  assert.equal(f.posted.at(-1).entries[0].name, "Parent");
  assert.equal(f.posted.at(-1).entries[0].color, "#b8860b");
  f.receive("acp_archived_list", {
    sessions: [{ id: "abcdef12", name: "Archived name" }],
  });
  assert.equal(f.posted.at(-1).entries[1].name, "Archived name");
  f.win.references.reveal("ffffffff");
  f.receive("acp_archived_list", { sessions: [] });
  assert.match(f.alerts[0], /not found/);
  const count = f.emitted.length;
  f.win.references.reveal("invalid");
  f.win.references.resolve(1, ["<script>"]);
  assert.equal(f.emitted.length, count);
});

test("reference bridge accepts only the registered chat iframe and matching origin", (t) => {
  const dom = new JSDOM(
    '<div id="browser1"><iframe src="https://fernando.test/chat/11111111"></iframe></div>',
    { url: "https://fernando.test/", runScripts: "outside-only" },
  );
  t.after(() => dom.window.close());
  const win = dom.window;
  const calls = [];
  win.chatReferenceSidebar = {
    resolve: (...args) => calls.push(args),
    reveal: (id) => calls.push(id),
    clear: () => calls.push("clear"),
  };
  const drags = [];
  win.paneLayout = {
    startDrag: (key) => drags.push(key),
    endDrag: () => drags.push("end"),
  };
  const context = dom.getInternalVMContext();
  vm.runInContext(
    source("panes") + "\nwindow.controller = paneController;",
    context,
  );
  const controller = win.controller;
  const frame = win.document.querySelector("iframe");
  controller.iframePane = (source) =>
    source === frame.contentWindow ? 1 : null;
  controller.sessionKey = () => "chat:11111111";
  controller.adapter = () => ({ type: "chat" });
  const message = {
    source: frame.contentWindow,
    origin: "https://fernando.test",
    data: {
      type: "fernando-pane",
      version: 1,
      event: "chat-reveal",
      payload: { id: "22222222" },
    },
  };
  controller.receive({ ...message, source: win });
  controller.receive({ ...message, origin: "https://attacker.test" });
  assert.equal(calls.length, 0);
  controller.receive(message);
  assert.deepEqual(calls, ["22222222"]);
  const drag = {
    ...message,
    data: { ...message.data, event: "chat-drag-start" },
  };
  controller.receive({ ...drag, source: win });
  controller.receive({
    ...drag,
    data: { ...drag.data, payload: { id: "invalid" } },
  });
  assert.deepEqual(drags, []);
  controller.receive(drag);
  assert.deepEqual(drags, ["end", "chat:22222222"]);
  assert.equal(calls.at(-1), "clear");
  controller.receive({
    ...message,
    data: { ...message.data, event: "chat-drag-end" },
  });
  assert.equal(drags.at(-1), "end");
  controller.adapter = () => ({ type: "file" });
  controller.receive(message);
  assert.equal(calls.length, 2);
});

test("chat template inline JavaScript compiles with reference integration", () => {
  const template = fs.readFileSync("src/templates/chat.html", "utf8");
  for (const match of template.matchAll(
    /<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g,
  ))
    new vm.Script(match[1]);
});

test("sidebar reference highlight clears after five seconds and upon interaction", (t) => {
  const f = sidebar(t);
  const { win } = f;
  const timers = [];
  win.setTimeout = (callback, delay) => {
    timers.push({ callback, delay });
    return timers.length;
  };
  win.references.reveal("22222222");
  f.flush();
  const row = win.document.querySelector('[data-session="chat:22222222"]');
  assert.ok(row.classList.contains("chat-reference-target"));
  assert.equal(timers.at(-1).delay, 5000);
  timers.at(-1).callback();
  assert.equal(row.classList.contains("chat-reference-target"), false);
  for (const event of ["pointerdown", "keydown", "pane-interaction"]) {
    win.references.reveal("22222222");
    f.flush();
    assert.ok(row.classList.contains("chat-reference-target"));
    win.document.dispatchEvent(new win.Event(event));
    assert.equal(row.classList.contains("chat-reference-target"), false);
  }
});

test("directional opening selects an adjoining pane and rejects unavailable or foreign requests", (t) => {
  const dom = new JSDOM(
    '<div id="terminal1-container"></div><div id="terminal2-container"></div><div id="terminal3-container"></div><div id="browser1"><iframe src="https://fernando.test/chat/11111111"></iframe></div>',
    { url: "https://fernando.test/", runScripts: "outside-only" },
  );
  t.after(() => dom.window.close());
  const win = dom.window;
  const opened = [];
  win.chatReferenceSidebar = { clear() {} };
  win.paneLayout = {
    createAdjacent() {
      return false;
    },
  };
  vm.runInContext(
    source("panes") + "\nwindow.controller = paneController;",
    dom.getInternalVMContext(),
  );
  win.setActiveTerminal = (id) => {
    win.activeTerminal = id;
  };
  const controller = win.controller;
  controller.visibleIds = () => [1, 2, 3];
  const rectangles = [
    { left: 0, top: 0, right: 400, bottom: 300 },
    { left: 404, top: 0, right: 800, bottom: 300 },
    { left: 0, top: 304, right: 800, bottom: 600 },
  ];
  rectangles.forEach((rect, index) => {
    win.document.getElementById(
      "terminal" + (index + 1) + "-container",
    ).getBoundingClientRect = () => rect;
  });
  assert.deepEqual({ ...controller.adjacentPanes(1) }, { right: 2, down: 3 });
  assert.deepEqual({ ...controller.adjacentPanes(2) }, { left: 1, down: 3 });
  const frame = win.document.querySelector("iframe");
  controller.iframePane = (source) =>
    source === frame.contentWindow ? 1 : null;
  controller.sessionKey = () => "chat:11111111";
  controller.adapter = () => ({ type: "chat" });
  controller.open = (key) => opened.push([win.activeTerminal, key]);
  const message = (direction) => ({
    source: frame.contentWindow,
    origin: "https://fernando.test",
    data: {
      type: "fernando-pane",
      version: 1,
      event: "chat-open-direction",
      payload: { id: "22222222", direction },
    },
  });
  controller.receive(message("right"));
  controller.receive(message("down"));
  controller.receive(message("left"));
  controller.receive({ ...message("right"), source: win });
  assert.deepEqual(opened, [
    [2, "chat:22222222"],
    [3, "chat:22222222"],
  ]);
});

test("ACP sidebar menu uses the selected chat for copy, download, and provider switching", async (t) => {
  const dom = new JSDOM(
    '<div class="session-item" data-session="chat:1234abcd"><span class="session-name">Chat</span></div>',
    { runScripts: "outside-only", url: "https://fernando.test/" },
  );
  const win = dom.window;
  t.after(() => win.close());
  win._cachedChatSessions = [{ id: "1234abcd", backend: "acp" }];
  let copied, switched;
  win.navigator.clipboard = { writeText: async (key) => (copied = key) };
  win.providerProfiles = { switchChat: (id) => (switched = id) };
  const sessions = source("sessions");
  vm.runInContext(
    source("context-menu") +
      sessions.slice(
        sessions.indexOf("function appendPageTitleAction("),
        sessions.indexOf("function showGroupContextMenu("),
      ),
    dom.getInternalVMContext(),
  );
  win.showSessionContextMenu(
    "chat:1234abcd",
    10,
    10,
    () => {},
    null,
    null,
    () => {},
  );
  const menu = win.document.querySelector(".group-context-menu");
  for (const action of menu.querySelectorAll(
    "button.context-menu-item, a.context-menu-item",
  ))
    assert.ok(action.querySelector(':scope > svg[aria-hidden="true"]'));
  menu.querySelector(".context-menu-copy-btn").click();
  await Promise.resolve();
  assert.equal(copied, "chat:1234abcd");
  assert.equal(
    menu.querySelector("a").pathname,
    "/api/chats/1234abcd/download",
  );
  [...menu.children]
    .find((item) => item.textContent === "Switch providers")
    .querySelector("svg path")
    .dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
  assert.equal(switched, "1234abcd");
});

test("existing message menu retains link and message actions with clean URLs and directional options", async (t) => {
  const dom = new JSDOM(
    '<div id="messages"><div class="msg"><div class="msg-label">Fernando</div><a class="chat-reference session-reference" data-reference="chat:1234abcd" href="/?reference=chat%3A1234abcd"><span>name</span></a></div></div>',
    {
      url: "https://fernando.test/chat/11111111?api_key=secret",
      runScripts: "outside-only",
    },
  );
  t.after(() => dom.window.close());
  const win = dom.window;
  win.ChatPins = { pinIcon: "" };
  win.messagePins = { pins: new Set() };
  win.chatReferences = { directions: ["right", "down"] };
  const opened = [];
  win.FernandoPane = { openReferenceDirection: (...args) => opened.push(args) };
  win.open = (...args) => opened.push(args);
  let copied;
  Object.defineProperty(win.navigator, "clipboard", {
    value: {
      writeText: async (value) => {
        copied = value;
      },
    },
  });
  const template = fs.readFileSync("src/templates/chat.html", "utf8");
  vm.runInContext(source("context-menu"), dom.getInternalVMContext());
  const extract = (name) => {
    const start = template.indexOf("    function " + name + "(");
    return template.slice(start, template.indexOf("\n    }", start) + 6);
  };
  vm.runInContext(
    ["showMsgContextMenu", "dismissMsgContextMenu"].map(extract).join("\n"),
    dom.getInternalVMContext(),
  );
  const label = win.document.querySelector(".msg-label");
  const target = win.document.querySelector("a span");
  const menu = () => {
    win.showMsgContextMenu(10, 10, 1, "assistant", label, false, target);
    return [...win.document.querySelectorAll(".msg-context-item")];
  };
  const openIn = () => {
    const root = menu();
    assert.ok(!root.some((button) => button.textContent.startsWith("Pane ")));
    const trigger = root.find((button) =>
      button.classList.contains("has-submenu"),
    );
    const arrow = trigger.querySelector(
      'svg.submenu-arrow[aria-hidden="true"]',
    );
    assert.equal(arrow.getAttribute("stroke"), "currentColor");
    arrow.dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
    return [...win.document.querySelectorAll(".msg-context-item")];
  };
  menu();
  const row = win.document.querySelector(".context-menu-id-row");
  assert.equal(row.textContent, "1234abcd");
  row.querySelector("button").click();
  await Promise.resolve();
  assert.equal(copied, "chat:1234abcd");
  const buttons = openIn();
  assert.equal(
    buttons.find((button) => button.textContent === "Pane to the left")
      .disabled,
    true,
  );
  assert.equal(
    buttons.find((button) => button.textContent === "Pane above").disabled,
    true,
  );
  buttons.find((button) => button.textContent === "Pane to the right").click();
  assert.deepEqual(opened[0], ["chat:1234abcd", "right"]);
  openIn()
    .find((button) => button.textContent === "New tab")
    .click();
  assert.deepEqual(opened[1], [
    "https://fernando.test/?reference=chat%3A1234abcd",
    "_blank",
    "noopener,noreferrer",
  ]);
  menu()
    .find((button) => button.textContent === "Copy URL")
    .click();
  await Promise.resolve();
  assert.equal(copied, "https://fernando.test/?reference=chat%3A1234abcd");
  assert.ok(menu().some((button) => button.textContent === "Pin message"));
});
