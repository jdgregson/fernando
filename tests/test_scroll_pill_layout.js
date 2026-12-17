const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const mutations = [];
const resizes = [];
const listeners = {};
const classes = new Set();
let hidePill;
const parent = {
  style: {},
  appendChild(node) {
    this.pill = node;
  },
};
const element = {
  offsetParent: parent,
  parentElement: parent,
  scrollHeight: 400,
  clientHeight: 100,
  scrollTop: 300,
  offsetTop: 20,
  getClientRects() {
    return this.hidden ? [] : [{}];
  },
  addEventListener(name, callback) {
    listeners[name] = callback;
  },
};
const context = {
  document: {
    body: {},
    documentElement: {},
    querySelectorAll() {
      return [];
    },
    createElement() {
      return {
        style: {},
        classList: {
          add(name) {
            classes.add(name);
          },
          remove(name) {
            classes.delete(name);
          },
        },
        addEventListener() {},
      };
    },
  },
  window: {},
  getComputedStyle() {
    return { position: "relative" };
  },
  setTimeout(callback) {
    hidePill = callback;
    return 1;
  },
  clearTimeout() {},
  MutationObserver: class {
    constructor(callback) {
      this.callback = callback;
    }
    observe(target) {
      mutations.push({ target, callback: this.callback });
    }
  },
  ResizeObserver: class {
    constructor(callback) {
      this.callback = callback;
    }
    observe(target) {
      resizes.push({ target, callback: this.callback });
    }
  },
};
vm.runInNewContext(
  fs.readFileSync("src/static/js/scroll-pill.js", "utf8"),
  context,
);
context.window._attachScrollPill(element);
assert.equal(parent.pill.style.display, "");
assert.equal(parent.pill.style.top, "95px");
assert.equal(classes.has("visible"), false);
listeners.scroll();
assert.equal(classes.has("visible"), true);
hidePill();
assert.equal(classes.has("visible"), false);
for (const scrollTop of [0, 150, 300]) {
  element.scrollTop = scrollTop;
  for (let tick = 0; tick < 5; tick++) {
    mutations.find((observer) => observer.target === element).callback();
    resizes.find((observer) => observer.target === element).callback();
    assert.equal(classes.has("visible"), false);
  }
}
element.scrollHeight = 500;
mutations.find((observer) => observer.target === element).callback();
assert.equal(classes.has("visible"), false);
listeners.scroll();
assert.equal(classes.has("visible"), true);
element.hidden = true;
element.clientHeight = 0;
element.scrollHeight = 0;
mutations.find((observer) => observer.target === element).callback();
assert.equal(parent.pill.style.display, "none");
assert.equal(classes.has("visible"), false);
element.hidden = false;
element.clientHeight = 100;
element.scrollHeight = 400;
element.scrollTop = 0;
resizes.find((observer) => observer.target === element).callback();
assert.equal(parent.pill.style.display, "");
assert.equal(parent.pill.style.top, "20px");
element.scrollHeight = 100;
mutations.find((observer) => observer.target === element).callback();
assert.equal(parent.pill.style.display, "none");
console.log("Scroll pill collapse, restore and non-overflow checks passed");
