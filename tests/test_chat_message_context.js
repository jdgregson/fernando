const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("src/templates/chat.html", "utf8");
function extract(name) {
  const start = source.indexOf("    function " + name + "(");
  const end = source.indexOf("\n    }", start) + 6;
  assert.ok(start >= 0 && end > start);
  return source.slice(start, end);
}
function element() {
  return {
    dataset: {},
    style: {},
    setAttribute(name, value) {
      this[name] = value;
    },
    querySelectorAll() {
      return [];
    },
    children: [],
    appendChild(child) {
      this.children.push(child);
    },
    remove() {},
    getBoundingClientRect() {
      return { right: 0, bottom: 0 };
    },
  };
}
const body = element();
const messages = element();
const sandbox = vm.createContext({
  _indexingHistory: false,
  AbortController,
  currentTurnIndex: 0,
  document: {
    createElement: element,
    body,
    getElementById() {
      return messages;
    },
    addEventListener() {},
  },
  window: { innerWidth: 1000, innerHeight: 1000 },
  addMsgContextMenu() {},
  _addTimestampSpan() {},
  scrollToBottom() {},
  chatReferences: { enhance() {} },
  parseAttachedFiles() {},
  _renderUserBody(el, text) {
    el.renderedBody = text;
  },
  dismissMsgContextMenu() {},
  setTimeout() {},
  bindModalBackdrop() {},
  ChatPins: { pinIcon: "<svg></svg>" },
  messagePins: { pins: new Set(), register() {}, toggle() {} },
});
vm.runInContext(
  fs.readFileSync("src/static/js/context-menu.js", "utf8"),
  sandbox,
);
vm.runInContext(
  [
    "addUserMessage",
    "renderUserBody",
    "showMsgContextMenu",
    "formatMessageContext",
    "showContinuationModal",
    "addMetaRow",
  ]
    .map(extract)
    .join("\n"),
  sandbox,
);
const prefix =
  '[Pane context: group_name: "<img src=x onerror=alert(1)>", group_members: notebook:project]';
for (const collapsed of [false, true]) {
  const message = sandbox.addUserMessage(
    prefix + "\nRead the notebook.",
    collapsed,
  );
  assert.equal(message.dataset.promptContext, prefix);
  if (collapsed)
    assert.equal(message.children[2].textContent, "Read the notebook.");
  else assert.equal(message.renderedBody, "Read the notebook.");
  sandbox.showMsgContextMenu(10, 10, 1, "user", {
    dataset: {},
    closest(selector) {
      return selector === ".msg" ? message : null;
    },
  });
  body.children.at(-1).children[0].onclick();
  const modal = body.children.at(-1).children[0];
  assert.equal(modal.children[0].children[0].textContent, "Message Context");
  assert.equal(modal.children[1].children[0].textContent, prefix);
  assert.equal(modal.children[1].innerHTML, undefined);
}
const plain = sandbox.addUserMessage("No prefix", false);
assert.equal(plain.dataset.promptContext, "");
assert.equal(plain.renderedBody, "No prefix");
sandbox.showMsgContextMenu(10, 10, 1, "user", {
  dataset: {},
  closest(selector) {
    return selector === ".msg" ? plain : null;
  },
});
body.children.at(-1).children[0].onclick();
const emptyContext = body.children.at(-1).children[0].children[1].children[0];
assert.equal(
  emptyContext.children[0].textContent,
  "No context was attached to this message.",
);
console.log(
  "Per-message context hiding, menu, and safe modal rendering passed",
);
const context =
  '[Pane context: chat_id: 439deaad, pane1: chat:439deaad, pane4: chat:6b18013a, group_name: "[dev]"]';
assert.equal(
  sandbox.addUserMessage(context + "\nHello", false).dataset.promptContext,
  context,
);
let toggled = null;
sandbox.messagePins.toggle = (message) => {
  toggled = message;
};
plain.dataset.pinKey = "user:1:0";
for (const role of ["user", "assistant"]) {
  sandbox.showMsgContextMenu(10, 10, 1, role, {
    closest(selector) {
      return selector === ".msg" ? plain : null;
    },
  });
  const menu = body.children.at(-1);
  assert.equal(menu.children.length, 4);
  const edit = menu.children[role === "user" ? 2 : 0];
  assert.equal(
    edit.children[0].textContent,
    role === "user" ? "Edit prompt" : "Edit response",
  );
  assert.equal(edit.disabled, true);
  const pin = menu.children.at(-1);
  assert.equal(pin.children[0].textContent, "Pin message");
  pin.onclick();
  assert.equal(toggled, plain);
}
sandbox.messagePins.pins.add(plain.dataset.pinKey);
sandbox.showMsgContextMenu(10, 10, 1, "assistant", {
  closest(selector) {
    return selector === ".msg" ? plain : null;
  },
});
assert.equal(
  body.children.at(-1).children.at(-1).children[0].textContent,
  "Unpin message",
);
