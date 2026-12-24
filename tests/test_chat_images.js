const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

function fixture(t) {
  const dom = new JSDOM('<div id="messages"></div>', {
    runScripts: "outside-only",
  });
  t.after(() => dom.window.close());
  const win = dom.window;
  let frames = [];
  win.requestAnimationFrame = (callback) => frames.push(callback);
  win.cancelAnimationFrame = (id) => {
    frames[id - 1] = null;
  };
  let observer;
  let resize;
  win.ResizeObserver = class {
    constructor(callback) {
      resize = callback;
    }
    observe() {}
  };
  win.IntersectionObserver = class {
    constructor(callback, options) {
      this.callback = (entries) => callback(entries, this);
      this.options = options;
      this.observed = new Set();
      observer = this;
    }
    observe(image) {
      this.observed.add(image);
    }
    unobserve(image) {
      this.observed.delete(image);
    }
    disconnect() {
      this.observed.clear();
    }
  };
  vm.runInContext(
    fs.readFileSync("src/static/js/chat-images.js", "utf8"),
    dom.getInternalVMContext(),
  );
  const root = win.document.getElementById("messages");
  Object.defineProperty(root, "clientHeight", { value: 600, writable: true });
  let loads = 0;
  const loader = new win.ChatImages(root, () => loads++);
  function add(id) {
    const image = win.document.createElement("img");
    loader.set(image, "/image/" + id + ".png");
    root.append(image);
    return image;
  }
  function flush() {
    const callbacks = frames;
    frames = [];
    callbacks.forEach((callback) => callback?.());
  }
  return {
    win,
    root,
    loader,
    add,
    flush,
    resize,
    get observer() {
      return observer;
    },
    loads: () => loads,
  };
}

test("history defers every image until within two screens of the chat pane", (t) => {
  const f = fixture(t);
  const images = Array.from({ length: 30 }, (_, i) => f.add(i));
  f.flush();
  assert.equal(images.filter((image) => image.hasAttribute("src")).length, 0);
  f.loader.resume();
  assert.equal(images.filter((image) => image.hasAttribute("src")).length, 0);
  f.flush();
  assert.equal(f.observer.options.root, f.root);
  assert.equal(f.observer.options.rootMargin, "1200px 0px");
  assert.equal(f.observer.observed.size, 30);
  assert.equal(
    images.some((image) => image.hasAttribute("src")),
    false,
  );
  f.observer.callback([
    { target: images[4], isIntersecting: true },
    { target: images[5], isIntersecting: false },
  ]);
  assert.equal(images[4].getAttribute("src"), "/image/4.png");
  assert.equal(images[5].hasAttribute("src"), false);
  images[4].dispatchEvent(new f.win.Event("load"));
  assert.equal(f.loads(), 1);
  assert.equal(images[4].classList.contains("chat-image-pending"), false);
});

test("images above the pane preserve the reading position without double anchoring", (t) => {
  const f = fixture(t);
  const images = [f.add("tall"), f.add("short"), f.add("visible")];
  const loaded = (i) => !images[i].classList.contains("chat-image-pending");
  const nativeAdjustment = () => (loaded(1) ? -80 : 0);
  let writes = 0;
  let top = 900;
  Object.defineProperties(f.root, {
    scrollTop: {
      get: () => top + nativeAdjustment(),
      set: (value) => {
        writes++;
        top = value - nativeAdjustment();
      },
    },
    scrollHeight: {
      get: () =>
        2400 +
        (loaded(0) ? 120 : 0) +
        nativeAdjustment() +
        (loaded(2) ? 75 : 0),
    },
  });
  f.root.getBoundingClientRect = () => ({ top: 50 });
  images.forEach((image, i) => {
    image.getBoundingClientRect = () => ({
      height: 200,
      bottom: i === 2 ? 100 : 40,
    });
  });
  images[0].dispatchEvent(new f.win.Event("load"));
  assert.equal(f.root.scrollTop, 1020);
  images[1].dispatchEvent(new f.win.Event("load"));
  assert.equal(f.root.scrollTop, 940);
  images[2].dispatchEvent(new f.win.Event("load"));
  assert.equal(writes, 1);
});

test("resizing the pane updates the distance and ignores stale intersections", (t) => {
  const f = fixture(t);
  const image = f.add("pending");
  f.loader.resume();
  f.flush();
  const old = f.observer;
  f.root.clientHeight = 320;
  f.resize();
  f.flush();
  assert.equal(old.observed.size, 0);
  assert.equal(f.observer.options.rootMargin, "640px 0px");
  assert.ok(f.observer.observed.has(image));
  old.callback([{ target: image, isIntersecting: true }]);
  assert.equal(image.hasAttribute("src"), false);
});

test("hidden tool output and recording frames remain deferred; removed images are released", (t) => {
  const f = fixture(t);
  const images = Array.from({ length: 6 }, (_, i) => f.add(i));
  const hidden = f.add("hidden");
  const removed = f.add("removed");
  removed.remove();
  f.loader.resume();
  f.flush();
  assert.equal(hidden.hasAttribute("src"), false);
  assert.equal(f.loader.pending.has(removed), false);
  assert.equal(
    images.some((image) => image.hasAttribute("src")),
    false,
  );
  f.observer.callback([{ target: hidden, isIntersecting: true }]);
  assert.equal(hidden.hasAttribute("src"), true);
});

test("reconnect pauses observation and live arrivals do not fetch older images", (t) => {
  const f = fixture(t);
  const images = Array.from({ length: 8 }, (_, i) => f.add(i));
  f.loader.resume();
  f.flush();
  const previous = f.observer;
  f.loader.pause();
  previous.callback([{ target: images[0], isIntersecting: true }]);
  assert.equal(images[0].hasAttribute("src"), false);
  const live = f.add("live");
  f.flush();
  assert.equal(live.hasAttribute("src"), false);
  f.loader.resume();
  f.flush();
  assert.equal(live.hasAttribute("src"), false);
  f.observer.callback([{ target: live, isIntersecting: true }]);
  assert.equal(live.hasAttribute("src"), true);
  assert.equal(images[0].hasAttribute("src"), false);
});

test("native tool image uses the cached image rather than an inaccessible original path", (t) => {
  const f = fixture(t);
  const source = fs.readFileSync("src/templates/chat.html", "utf8");
  const start = source.indexOf("    function renderToolImages(");
  const end = source.indexOf("\n    function _renderOutPretty", start);
  f.win.FernandoRecording = { render: () => false };
  f.win.chatImages = f.loader;
  f.win.fileUrl = (path) => "/api/files/" + path;
  f.win.extractFilePaths = () => ["/blocked/screenshot.png"];
  vm.runInContext(
    "const IMAGE_EXTS = /\\.png$/i;\n" + source.slice(start, end),
    f.win,
  );
  const div = f.win.document.createElement("div");
  f.root.append(div);
  const tc = {
    div,
    status: "completed",
    tcState: {
      rawOutput: {
        items: [
          {
            Image: {
              type: "image",
              mimeType: "image/png",
              path: "cached.png",
              width: 1024,
              height: 768,
            },
          },
        ],
      },
    },
  };
  f.win.renderToolImages(tc);
  const image = div.querySelector("img");
  assert.equal(f.loader.sources.get(image), "/api/files/cached.png");
  assert.equal(image.hasAttribute("src"), false);
  assert.equal(image.style.aspectRatio, "1024 / 768");
  image.getBoundingClientRect = () => assert.fail("forced layout");
  image.dispatchEvent(new f.win.Event("load"));
  assert.equal(image.style.aspectRatio, "1024 / 768");
  assert.equal(f.loads(), 0);
});
