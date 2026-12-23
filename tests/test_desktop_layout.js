const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

function workspace({ phone = false, search = "" } = {}) {
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"), {
    url: "https://fernando.test/" + search,
    runScripts: "outside-only",
    pretendToBeVisual: true,
  });
  const win = dom.window;
  win.providerProfiles = { launcher() {} };
  const context = dom.getInternalVMContext();
  const emitted = [];
  const events = new Map();
  if (phone) {
    Object.defineProperty(win.navigator, "userAgent", { value: "iPhone" });
    win.innerWidth = 390;
  }
  win.socket = {
    on: (name, handler) => events.set(name, handler),
    connected: true,
  };
  win.emitWithCsrf = (name, data) => emitted.push({ name, data });
  win.doFit = win.scrollBy = win.applyProviderSettings = () => {};
  win.showConfirm = () => Promise.resolve(true);
  win.showAlert = (message) => {
    win.fixtureAlert = message;
  };
  win.FERNANDO_API_KEY = "fixture";
  win._paneSession = { 1: null, 2: null };
  win.term1 = win.term2 = { focus() {} };
  win.getTermForPane = () => null;
  win.showTermInPane = () => ({
    ready: true,
    firstAttach: false,
    wterm: { focus() {} },
  });
  win.ResizeObserver = class {
    observe() {}
  };
  const host = win.document.querySelector(".terminals-wrapper");
  Object.defineProperty(host, "clientWidth", { value: 1200 });
  Object.defineProperty(host, "clientHeight", { value: 800 });
  host.getBoundingClientRect = () => ({
    left: 0,
    top: 0,
    width: 1200,
    height: 800,
  });
  for (const name of [
    "modal",
    "sidebar-controls",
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
  const layout = vm.runInContext("paneLayout", context);
  controller.installBridge();
  return { dom, win, context, controller, layout, host, emitted, events };
}

for (const direction of ["left", "right", "up", "down"]) {
  test(
    "chat context action creates a missing pane " +
      direction +
      " and reuses it next time",
    (t) => {
      const w = workspace();
      t.after(() => w.win.close());
      w.win.chatReferenceSidebar = { clear() {} };
      w.controller.open("chat:11111111");
      const original = w.controller.elements(1).browser.querySelector("iframe");
      assert.ok(w.controller.chatDirections(1).includes(direction));
      const send = () =>
        w.controller.receive({
          source: original.contentWindow,
          origin: w.win.location.origin,
          data: {
            type: "fernando-pane",
            version: 1,
            event: "chat-open-direction",
            payload: { id: "22222222", direction },
          },
        });
      send();
      const ids = w.layout.ids();
      assert.equal(ids.length, 2);
      const target = ids.find((id) => id !== 1);
      assert.equal(w.controller.get(target).contentKey, "chat:22222222");
      assert.equal(
        w.controller.elements(1).browser.querySelector("iframe"),
        original,
      );
      assert.equal(
        w.layout.tree.axis,
        ["left", "right"].includes(direction) ? "x" : "y",
      );
      assert.equal(
        w.layout.tree.first,
        ["left", "up"].includes(direction) ? target : 1,
      );
      for (const id of ids)
        w.controller.elements(id).container.getBoundingClientRect = () => {
          const rect = w.layout.rectangles.get(id);
          return {
            ...rect,
            right: rect.left + rect.width,
            bottom: rect.top + rect.height,
          };
        };
      send();
      assert.deepEqual(w.layout.ids(), ids);
      assert.equal(w.controller.get(target).contentKey, "chat:22222222");
    },
  );
}

test("directional row creation preserves an existing split row and respects grid and mobile limits", (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  w.layout.split(1, "right", "chat:11111111");
  const row = w.layout.tree;
  assert.equal(w.layout.createAdjacent(1, "up", "chat:22222222"), true);
  assert.equal(w.layout.tree.second, row);
  assert.equal(w.layout.ids().length, 3);
  assert.equal(w.layout.canCreateAdjacent(1, "down"), false);
  assert.equal(w.layout.canCreateAdjacent(1, "right"), false);
  const phone = workspace({ phone: true });
  t.after(() => phone.win.close());
  assert.equal(phone.layout.canCreateAdjacent(1, "left"), false);
  assert.equal(phone.layout.createAdjacent(1, "down", "chat:33333333"), true);
  assert.equal(phone.layout.tree.axis, "y");
});

test("junction drags resize aligned grids together and offset grids independently", (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  w.layout.toggle();
  w.layout.split(1, "right", "chat:third");
  const drag = (index, dx, dy, end = "pointerup") => {
    const handle = w.host.querySelectorAll(".pane-junction")[index];
    handle.dispatchEvent(
      new w.win.MouseEvent("pointerdown", {
        button: 0,
        clientX: 600,
        clientY: 400,
      }),
    );
    w.win.dispatchEvent(
      new w.win.MouseEvent("pointermove", {
        clientX: 600 + dx,
        clientY: 400 + dy,
      }),
    );
    w.win.dispatchEvent(new w.win.Event(end));
    assert.equal(w.win.document.querySelector(".pane-resize-shield"), null);
  };
  assert.equal(w.host.querySelectorAll(".pane-junction").length, 1);
  drag(0, 60, 40);
  assert.equal(w.layout.rectangles.get(1).width, 659.5);
  assert.equal(w.layout.rectangles.get(1).height, 439.5);
  w.layout.split(2, "right", "chat:fourth");
  assert.equal(w.host.querySelectorAll(".pane-junction").length, 2);
  const bottomWidth = w.layout.rectangles.get(2).width;
  drag(0, -60, -40, "pointercancel");
  assert.equal(w.layout.rectangles.get(2).width, bottomWidth);
  assert.equal(w.host.querySelectorAll(".pane-junction").length, 1);
  drag(0, 100, 50, "blur");
  assert.equal(w.layout.rectangles.get(1).width, 699.5);
  assert.equal(w.layout.rectangles.get(2).width, 699.5);
  assert.ok(Math.abs(w.layout.rectangles.get(1).height - 449.5) < 0.001);
  drag(0, 10000, -10000);
  assert.equal(w.layout.rectangles.get(3).width, w.layout.minWidth);
  assert.equal(w.layout.rectangles.get(4).width, w.layout.minWidth);
  assert.equal(w.layout.rectangles.get(1).height, w.layout.minHeight);
  const saved = w.layout.serialize();
  const restored = workspace({
    search: "?layout=" + encodeURIComponent(saved),
  });
  t.after(() => restored.win.close());
  restored.controller.restore();
  assert.equal(restored.layout.serialize(), saved);
});

test("vertical splits snap within three pixels and separate when a row divider is dragged", (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  w.layout.toggle();
  w.layout.split(1, "right", "chat:third");
  w.layout.split(2, "right", "chat:fourth");
  const pointer = (target, type, x, y = 400) =>
    target.dispatchEvent(
      new w.win.MouseEvent(type, { button: 0, clientX: x, clientY: y }),
    );
  pointer(w.host.querySelector(".pane-divider-x"), "pointerdown", 600);
  pointer(w.win, "pointermove", 601);
  assert.equal(w.host.querySelectorAll(".pane-junction").length, 2);
  pointer(w.win, "pointermove", 620);
  pointer(w.win, "pointermove", 603);
  assert.equal(w.host.querySelectorAll(".pane-junction").length, 1);
  pointer(w.win, "pointerup", 603);
  pointer(w.host.querySelector(".pane-junction"), "pointerdown", 600);
  pointer(w.win, "pointermove", 650, 450);
  pointer(w.win, "pointerup", 650, 450);
  assert.equal(
    w.layout.rectangles.get(1).width,
    w.layout.rectangles.get(2).width,
  );
  pointer(w.host.querySelectorAll(".pane-divider-x")[1], "pointerdown", 650);
  pointer(w.win, "pointermove", 670);
  pointer(w.win, "pointerup", 670);
  const topWidth = w.layout.rectangles.get(1).width;
  pointer(w.host.querySelectorAll(".pane-junction")[1], "pointerdown", 670);
  pointer(w.win, "pointermove", 652);
  assert.equal(w.host.querySelectorAll(".pane-junction").length, 1);
  assert.equal(w.layout.rectangles.get(1).width, topWidth);
  pointer(w.win, "pointermove", 680, 460);
  assert.equal(
    w.layout.rectangles.get(1).width,
    w.layout.rectangles.get(2).width,
  );
  pointer(w.win, "pointerup", 680, 460);
  assert.equal(w.host.querySelectorAll(".pane-divider-y").length, 1);
});

test("desktop makes a four-pane grid without replacing existing documents and restores every location", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  await w.controller.open("chat:first");
  const frame = w.controller.elements(1).browser.firstChild;
  w.layout.toggle();
  await w.controller.open("chat:second");
  assert.equal(w.layout.split(1, "right", "chat:third"), true);
  assert.equal(w.layout.split(2, "right", "chat:fourth"), true);
  assert.deepEqual(Array.from(w.layout.ids()), [1, 3, 2, 4]);
  assert.equal(w.controller.elements(1).browser.firstChild, frame);
  assert.equal(w.layout.rectangles.get(3).top, 0);
  assert.equal(
    w.layout.rectangles.get(4).left,
    w.layout.rectangles.get(3).left,
  );
  assert.equal(w.layout.rectangles.get(4).top, w.layout.rectangles.get(2).top);
  const value = w.layout.serialize();
  const restored = workspace({
    search: "?layout=" + encodeURIComponent(value),
  });
  t.after(() => restored.win.close());
  restored.controller.restore();
  assert.equal(restored.layout.serialize(), value);
  assert.equal(restored.controller.fullContext(4).pane4.type, "chat");
  const active = restored.emitted
    .filter((event) => event.name === "acp_set_active_panes")
    .at(-1);
  assert.deepEqual(Array.from(active.data.session_ids).sort(), [
    "first",
    "fourth",
    "second",
    "third",
  ]);
});

test("workspace actions follow pane state and reject stale, foreign and disabled requests", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  await w.controller.open("chat:first");
  const actions = (id) =>
    Array.from(w.controller.layoutControls(id), (item) => item.action);
  assert.deepEqual(actions(1), ["split-rows"]);
  const frame = w.controller.elements(1).browser.firstChild;
  const request = {
    type: "fernando-pane",
    version: 1,
    event: "layout-action",
    payload: { action: "split-rows" },
  };
  w.controller.receive({
    source: w.win,
    origin: "https://fernando.test",
    data: request,
  });
  w.controller.receive({
    source: frame.contentWindow,
    origin: "https://attacker.test",
    data: request,
  });
  assert.equal(w.layout.ids().length, 1);
  w.controller.receive({
    source: frame.contentWindow,
    origin: "https://fernando.test",
    data: request,
  });
  assert.equal(w.layout.ids().length, 2);
  assert.deepEqual(actions(1), ["unsplit", "split-columns"]);
  await w.controller.layoutAction(1, "split-columns");
  assert.deepEqual(actions(1), ["unsplit", "close"]);
  assert.deepEqual(actions(3), ["unsplit", "close"]);
  await w.controller.layoutAction(1, "split-columns");
  assert.equal(w.layout.ids().length, 3);
  await w.controller.layoutAction(3, "close");
  assert.deepEqual(actions(1), ["unsplit", "split-columns"]);
  await w.controller.layoutAction(1, "unsplit");
  assert.deepEqual(Array.from(w.layout.ids()), [1]);
  assert.equal(w.controller.elements(1).browser.firstChild, frame);
  assert.deepEqual(actions(2), []);
  await w.controller.layoutAction(2, "split-rows");
  assert.equal(w.layout.ids().length, 1);
});

test("top bar targets the selected non-chat pane and keeps it on top when splitting again", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  const bar = w.win.document.getElementById("workspaceLayoutActions");
  const actions = () =>
    Array.from(
      bar.querySelectorAll("button:not([hidden])"),
      (button) => button.dataset.layoutAction,
    );
  const click = (action) =>
    bar.querySelector(`[data-layout-action="${action}"]`).click();
  assert.deepEqual(actions(), ["split-rows"]);
  click("split-rows");
  assert.deepEqual(actions(), ["unsplit", "split-columns"]);
  await w.controller.open("files:");
  click("split-columns");
  assert.deepEqual(Array.from(w.layout.ids(w.layout.tree.second)), [2, 3]);
  w.win.setActiveTerminal(1, true);
  assert.deepEqual(actions(), ["unsplit", "split-columns"]);
  w.win.setActiveTerminal(2, true);
  assert.deepEqual(actions(), ["unsplit", "close"]);
  click("unsplit");
  assert.deepEqual(Array.from(w.layout.ids()), [2]);
  assert.deepEqual(actions(), ["split-rows"]);
  click("split-rows");
  assert.equal(w.layout.tree.first, 2);
  assert.equal(w.layout.tree.second, 1);
  assert.equal(
    w.win.document.querySelectorAll(".terminal-container .pane-layout-controls")
      .length,
    0,
  );
});

test("phone uses the shared controller with original flex rendering and legacy restoration", (t) => {
  const w = workspace({
    phone: true,
    search: "?session=chat:first&session2=chat:second&split=1&active=1",
  });
  t.after(() => w.win.close());
  assert.equal(w.layout.columnsEnabled, false);
  assert.equal(w.host.className, "terminals-wrapper");
  assert.equal(w.host.children.length, 2);
  assert.equal(
    w.win.document.querySelectorAll(".top-bar .pane-layout-controls").length,
    1,
  );
  w.controller.restore();
  assert.equal(w.controller.sessionKey(1), "chat:first");
  assert.equal(w.controller.sessionKey(2), "chat:second");
  assert.equal(vm.runInContext("activeTerminal", w.context), 1);
  w.controller.toggleSplit();
  assert.equal(
    w.controller.elements(2).container.classList.contains("hidden"),
    true,
  );
  w.controller.toggleSplit();
  assert.equal(
    w.controller.elements(2).container.classList.contains("hidden"),
    false,
  );
  for (const id of [1, 2])
    assert.equal(w.controller.elements(id).container.style.width, "");
  assert.equal(new URL(w.win.location.href).searchParams.has("layout"), true);
});

test("phone restores shared row identities in visual order and retains activation scroll timing", async (t) => {
  const value = {
    version: 1,
    tree: { axis: "y", ratio: 0.5, first: 3, second: 1 },
    sessions: { 3: "chat:upper", 1: "chat:lower" },
    active: 3,
  };
  const w = workspace({
    phone: true,
    search: "?layout=" + encodeURIComponent(JSON.stringify(value)),
  });
  t.after(() => w.win.close());
  const calls = [];
  w.win.scrollBy = (options) => calls.push(options);
  w.controller.restore();
  assert.deepEqual(Array.from(w.controller.visibleIds()), [3, 1]);
  assert.equal(w.layout.columnsEnabled, false);
  assert.equal(w.controller.elements(3).container.style.width, "");
  assert.equal(calls.length, 0);
  await new Promise((resolve) => setTimeout(resolve, 320));
  assert.ok(calls.length > 0);
  assert.ok(
    calls.every((call) => call.top === -2 && call.behavior === "smooth"),
  );
});

test("dragging a real sidebar item previews, splits on drop, and cancels without changing layout", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  await w.controller.open("chat:first");
  const adapter = w.controller.sessionTypes.get("chat");
  const item = w.controller.sidebarItem({
    key: "chat:second",
    id: "second",
    name: "Second",
    adapter,
  });
  w.win.document.getElementById("sessionList").appendChild(item);
  const data = new Map();
  const transfer = {
    setData: (key, value) => data.set(key, value),
    getData: (key) => data.get(key),
    types: ["application/x-session-key"],
  };
  const dispatch = (element, name, x = 1100, y = 400) => {
    const event = new w.win.Event(name, { bubbles: true, cancelable: true });
    Object.assign(event, { dataTransfer: transfer, clientX: x, clientY: y });
    element.dispatchEvent(event);
  };
  dispatch(item, "dragstart");
  assert.ok(w.layout.dropLayer);
  dispatch(w.layout.dropLayer, "dragover");
  assert.equal(w.layout.dropLayer.firstChild.textContent, "Split right");
  assert.equal(w.layout.dropLayer.firstChild.hidden, false);
  assert.equal(w.layout.ids().length, 1);
  dispatch(w.layout.dropLayer, "drop");
  assert.equal(w.layout.ids().length, 2);
  assert.equal(w.controller.sessionKey(3), "chat:second");
  assert.equal(w.layout.dropLayer, null);
  dispatch(item, "dragstart");
  dispatch(item, "dragend");
  assert.equal(w.layout.dropLayer, null);
  assert.equal(w.layout.ids().length, 2);
});

for (const side of ["top", "bottom"]) {
  test(
    "phone sidebar drop creates a " +
      side +
      " row and targets existing panes using live geometry",
    async (t) => {
      const w = workspace({ phone: true });
      t.after(() => w.win.close());
      await w.controller.open("chat:first");
      const original = w.controller.elements(1).browser.firstChild;
      let top = 80;
      w.host.getBoundingClientRect = () => ({
        left: 10,
        top,
        width: 390,
        height: 800,
      });
      const measure = () =>
        w.layout.ids().forEach((id, index, ids) => {
          w.controller.elements(id).container.getBoundingClientRect = () => ({
            left: 10,
            top: top + (index * 800) / ids.length,
            width: 390,
            height: 800 / ids.length,
          });
        });
      measure();
      const item = w.controller.sidebarItem({
        key: "chat:second",
        id: "second",
        name: "Second",
        adapter: w.controller.sessionTypes.get("chat"),
      });
      w.win.document.getElementById("sessionList").appendChild(item);
      const data = new Map();
      const transfer = {
        setData: (key, value) => data.set(key, value),
        getData: (key) => data.get(key),
        types: ["application/x-session-key"],
      };
      const dispatch = (element, name, y) => {
        const event = new w.win.Event(name, {
          bubbles: true,
          cancelable: true,
        });
        Object.assign(event, {
          dataTransfer: transfer,
          clientX: 15,
          clientY: y,
        });
        element.dispatchEvent(event);
        return event;
      };
      dispatch(item, "dragstart");
      const y = top + (side === "top" ? 20 : 780);
      assert.equal(
        dispatch(w.layout.dropLayer, "dragover", y).defaultPrevented,
        true,
      );
      assert.equal(w.layout.dropLayer.firstChild.textContent, "Split " + side);
      assert.equal(vm.runInContext("activeTerminal", w.context), 1);
      assert.equal(w.layout.ids().length, 1);
      dispatch(w.layout.dropLayer, "drop", y);
      assert.equal(w.layout.tree.axis, "y");
      assert.equal(w.layout.tree[side === "top" ? "first" : "second"], 3);
      assert.equal(w.controller.sessionKey(3), "chat:second");
      assert.equal(w.controller.elements(1).browser.firstChild, original);
      assert.equal(w.layout.dropLayer, null);
      assert.equal(w.layout.rectangles.size, 0);
      measure();
      top = -120;
      dispatch(item, "dragstart");
      const lowerEdge = top + 795;
      dispatch(w.layout.dropLayer, "dragover", lowerEdge);
      assert.equal(w.layout.dropLayer.firstChild.textContent, "Open here");
      dispatch(w.layout.dropLayer, "drop", lowerEdge);
      assert.equal(
        w.controller.sessionKey(w.layout.tree.second),
        "chat:second",
      );
      assert.equal(w.layout.ids().length, 2);
      dispatch(item, "dragstart");
      dispatch(item, "dragend");
      assert.equal(w.layout.dropLayer, null);
      assert.equal(w.host.className, "terminals-wrapper");
    },
  );
}

test("phone resource drops preserve the resolver and reject mismatched payloads", (t) => {
  const w = workspace({ phone: true });
  t.after(() => w.win.close());
  w.controller.elements(1).container.getBoundingClientRect = () => ({
    left: 0,
    top: 0,
    width: 390,
    height: 800,
  });
  const opened = [];
  const drop = (value) => {
    const event = new w.win.Event("drop", { bubbles: true, cancelable: true });
    Object.assign(event, {
      clientX: 195,
      clientY: 780,
      dataTransfer: { getData: () => value },
    });
    w.layout.dropLayer.dispatchEvent(event);
  };
  w.layout.startDrag(
    "files:/home/me",
    (pane) => opened.push(pane),
    "application/x-session-reference",
  );
  drop("files:/wrong");
  assert.equal(w.layout.ids().length, 1);
  assert.deepEqual(opened, []);
  w.layout.startDrag(
    "files:/home/me",
    (pane) => opened.push(pane),
    "application/x-session-reference",
  );
  drop("files:/home/me");
  assert.deepEqual(opened, [3]);
  assert.equal(w.layout.tree.second, 3);
  assert.equal(w.layout.dropLayer, null);
});

test("resize respects minimum size and closing a pane preserves sessions and rejects stale frame activation", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  await w.controller.open("chat:first");
  w.layout.split(1, "right", "chat:second");
  const oldFrame = w.controller.elements(3).browser.firstChild;
  const oldWindow = oldFrame.contentWindow;
  const before = w.layout.rectangles.get(1).width;
  w.layout.dividers[0].dispatchEvent(
    new w.win.KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
  );
  assert.ok(Math.abs(w.layout.rectangles.get(1).width - (before + 20)) < 1e-9);
  assert.equal(w.controller.elements(3).browser.firstChild, oldFrame);
  for (let count = 0; count < 60; count++)
    w.layout.dividers[0].dispatchEvent(
      new w.win.KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }),
    );
  assert.equal(w.layout.rectangles.get(3).width, 240);
  assert.equal(w.layout.split(3, "right", "chat:third"), false);
  await w.layout.close(3);
  assert.deepEqual(Array.from(w.layout.ids()), [1]);
  assert.equal(w.controller.iframePane(oldWindow), null);
  assert.equal(
    w.emitted.some((event) => event.name === "acp_close"),
    false,
  );
  assert.equal(vm.runInContext("activeTerminal", w.context), 1);
});

test("malformed persisted trees are rejected before creating panes", (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  const params = new URLSearchParams({
    layout: JSON.stringify({
      version: 1,
      tree: { axis: "x", ratio: 0.5, first: 1, second: 1 },
      sessions: {},
      active: 1,
    }),
  });
  assert.throws(() => w.layout.restore(params), /Duplicate pane/);
  assert.equal(w.controller.panes.size, 2);
});

test("each top/bottom row splits left/right only once, including after closure", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  w.layout.toggle();
  assert.equal(w.layout.split(1, "bottom", "chat:bad"), false);
  assert.equal(w.layout.split(2, "top", "chat:bad"), false);
  assert.equal(w.layout.split(1, "left", "chat:left"), true);
  assert.equal(w.layout.split(1, "right", "chat:bad"), false);
  assert.equal(w.layout.split(3, "right", "chat:bad"), false);
  assert.equal(w.layout.split(2, "right", "chat:right"), true);
  for (const id of w.layout.ids()) {
    for (const side of ["left", "right", "top", "bottom"])
      assert.equal(w.layout.split(id, side, "chat:bad"), false);
  }
  assert.equal(w.layout.ids().length, 4);
  assert.equal(
    w.win.document.querySelector(
      '[aria-label="Split top/bottom"]:not([hidden])',
    ),
    null,
  );
  await w.layout.close(3);
  assert.equal(w.layout.canSplit(1, "right"), true);
  assert.equal(w.layout.canSplit(4, "right"), false);
  assert.equal(w.layout.split(1, "right", "chat:replacement"), true);
  assert.equal(w.layout.ids().length, 4);
});

test("unsupported saved recursive layouts display an error without discarding sessions or overwriting the URL", (t) => {
  const tree = {
    axis: "x",
    ratio: 0.5,
    first: 1,
    second: { axis: "y", ratio: 0.5, first: 2, second: 3 },
  };
  const search =
    "?layout=" +
    encodeURIComponent(
      JSON.stringify({
        version: 1,
        tree,
        sessions: { 1: "chat:first", 2: "chat:second", 3: "chat:third" },
        active: 1,
      }),
    );
  const w = workspace({ search });
  t.after(() => w.win.close());
  w.controller.restore();
  assert.match(w.win.fixtureAlert, /supported 2×2/);
  assert.equal(w.controller.panes.size, 2);
  assert.equal(w.win.location.search, search);
  assert.equal(
    w.emitted.some((event) => event.name === "acp_close"),
    false,
  );
});

test("pane closure waits for document saving and keeps a changed document open", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  w.layout.split(1, "right", "jupyter:fixture");
  const frame = w.controller.elements(3).browser.firstChild;
  let finish;
  let version = 1;
  const notebook = {
    dirty: true,
    toJSON: () => ({ version }),
    set_dirty(value) {
      this.dirty = value;
    },
    save_notebook: () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  };
  frame.contentWindow.Jupyter = { notebook };
  const closing = w.layout.close(3);
  assert.equal(w.layout.ids().length, 2);
  version = 2;
  notebook.dirty = false;
  finish();
  await closing;
  assert.equal(w.layout.ids().length, 2);
  assert.equal(w.controller.elements(3).browser.firstChild, frame);
  assert.equal(notebook.dirty, true);
  assert.match(w.win.fixtureAlert, /unsaved changes/);
});

test("moving terminals among extra panes detaches stale viewers and reconnect restores the visible viewer", async (t) => {
  const w = workspace();
  t.after(() => w.win.close());
  w.layout.toggle();
  w.layout.split(1, "right", "Shell-fixture");
  w.layout.split(2, "right", "Shell-fixture");
  assert.equal(w.controller.get(3).terminalSession, null);
  assert.equal(w.controller.get(4).terminalSession, "Shell-fixture");
  assert.equal(w.win._paneSession[3], null);
  assert.equal(w.win._paneSession[4], "Shell-fixture");
  assert.ok(
    w.emitted.some(
      (event) => event.name === "detach_viewer" && event.data.terminal === 3,
    ),
  );
  w.emitted.length = 0;
  w.win._doForeground();
  await new Promise((resolve) => setTimeout(resolve, 250));
  assert.ok(
    w.emitted.some(
      (event) =>
        event.name === "attach_session" &&
        event.data.terminal === 4 &&
        event.data.session === "Shell-fixture",
    ),
  );
});
