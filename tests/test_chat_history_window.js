const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const { JSDOM } = require("jsdom");

function fixture() {
  const { window } = new JSDOM(
    "<main><section><div class='msg-label'></div></section></main>",
    { runScripts: "outside-only" },
  );
  const frames = [];
  const timers = new Map();
  let timerId = 0;
  window.setTimeout = (callback) => {
    timers.set(++timerId, callback);
    return timerId;
  };
  window.clearTimeout = (id) => timers.delete(id);
  window.requestAnimationFrame = (callback) => frames.push(callback);
  window.ResizeObserver = class {
    observe() {}
  };
  window.eval(fs.readFileSync("src/static/js/chat-history-window.js", "utf8"));
  const root = window.document.querySelector("main");
  const message = root.firstElementChild;
  Object.defineProperties(root, {
    clientHeight: { value: 100 },
    scrollHeight: { get: () => message.childElementCount * 100 },
  });
  const history = new window.ChatHistoryWindow(root, (block, fragment) => {
    const image = window.document.createElement("img");
    image.alt = String(block.events[0].id);
    image.getBoundingClientRect = () => ({
      top: [...message.children].indexOf(image) * 100 - root.scrollTop,
    });
    fragment.append(image);
    return image;
  });
  return {
    root,
    message,
    history,
    window,
    settle() {
      for (const callback of timers.values()) callback();
      timers.clear();
    },
    flush() {
      while (frames.length) frames.shift()();
    },
  };
}

test("wheel momentum, held scrollbar, and touch cannot overwrite a prepend", () => {
  const { root, message, history, flush, window, settle } = fixture();
  for (let id = 0; id < 200; id++) history.queue(message, { events: [{ id }] });
  history.start();
  flush();
  const anchor = message.lastElementChild;
  const input = (name, detail) =>
    root.dispatchEvent(new window.CustomEvent(name, { detail }));
  for (const gesture of ["wheel", "scroll-pill-drag", "touchstart"]) {
    root.scrollTop = 300;
    history.schedule();
    input(gesture, { active: true });
    const length = history.pending.length;
    for (let i = 0; i < 5; i++) {
      root.scrollTop -= 8;
      input("scroll");
      if (gesture !== "wheel") settle();
      flush();
      assert.equal(history.pending.length, length);
    }
    if (gesture === "scroll-pill-drag") input(gesture, { active: false });
    if (gesture === "touchstart")
      root.dispatchEvent(new window.TouchEvent("touchend"));
    const top = anchor.getBoundingClientRect().top;
    settle();
    flush();
    assert.equal(anchor.getBoundingClientRect().top, top);
    assert.ok(history.pending.length < length);
  }
});

test("prepend fills thirty screens, preserves the viewport, and reveals indexed targets in order", () => {
  const { root, message, history, flush } = fixture();
  const blocks = Array.from({ length: 100 }, (_, id) => ({ events: [{ id }] }));
  for (const block of blocks) history.queue(message, block);
  history.start();
  flush();
  assert.ok(root.scrollTop >= 3000 && root.scrollTop < 4000);
  assert.equal(root.firstElementChild.textContent, "Loading...");
  assert.equal(root.firstElementChild.className, "msg system");
  const count = history.pending.length;
  root.scrollTop = 301;
  history.schedule();
  flush();
  assert.equal(history.pending.length, count);
  root.scrollTop = 40;
  const before = root.scrollHeight - root.scrollTop;
  history.schedule();
  flush();
  assert.equal(root.scrollHeight - root.scrollTop, before);
  let revealed;
  history.reveal(blocks[10], () => (revealed = blocks[10].element));
  flush();
  assert.equal(revealed.alt, "10");
  assert.deepEqual(
    [...message.querySelectorAll("img")].map((image) => +image.alt),
    Array.from(
      { length: 100 - history.pending.length },
      (_, i) => i + history.pending.length,
    ),
  );
  assert.ok(history.pending.length <= 10);
});

test("reaching Loading... fills another page before touch release and removes it at the start of history", () => {
  const { root, message, history, flush, window } = fixture();
  for (let id = 0; id < 86; id++) history.queue(message, { events: [{ id }] });
  history.start();
  flush();
  root.dispatchEvent(new window.TouchEvent("touchstart"));
  for (let page = 0; page < 2; page++) {
    assert.equal(root.firstElementChild.textContent, "Loading...");
    root.scrollTop = 0;
    const anchor = message.children[1];
    const top = anchor.getBoundingClientRect().top;
    root.dispatchEvent(new window.Event("scroll"));
    flush();
    assert.equal(anchor.getBoundingClientRect().top, top);
    if (!page) assert.ok(root.scrollTop >= 3000);
  }
  assert.equal(history.pending.length, 0);
  assert.equal(root.firstElementChild, message);
});

test("unfinished prior turns stay deferred while current tools remain live", () => {
  const { history } = fixture();
  const tool = (toolCallId, status) => ({
    params: {
      update: {
        sessionUpdate: status === "pending" ? "tool_call" : "tool_call_update",
        toolCallId,
        status,
      },
    },
  });
  const prior = tool("prior", "pending");
  const first = tool("first", "pending");
  const second = tool("second", "pending");
  const done = tool("first", "completed");
  const groups = history.index([
    prior,
    { type: "user_prompt" },
    first,
    second,
    done,
  ]);
  assert.ok(groups.has(prior));
  assert.equal(groups.get(first), groups.get(done));
  assert.equal(groups.end, second);
  assert.equal(groups.has(second), false);
});
