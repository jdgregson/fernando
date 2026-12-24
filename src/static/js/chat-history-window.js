class ChatHistoryWindow {
  constructor(root, render) {
    this.root = root;
    this.render = render;
    this.pending = [];
    this.frame = null;
    this.active = false;
    this.requests = [];
    this.settle = null;
    this.dragging = false;
    this.touchTargets = new Set();
    this.adjustedTop = null;
    this.loading = document.createElement("div");
    this.loading.className = "msg system";
    this.loading.style.flexShrink = "0";
    this.loading.textContent = "Loading...";
    this.filling = false;
    this.atEdge = false;
    this.rounding = 0;
    const defer = () => {
      if (!this.pending.length) return;
      clearTimeout(this.settle);
      this.settle = setTimeout(() => {
        this.settle = null;
        this.schedule();
      }, 120);
    };
    root.addEventListener(
      "scroll",
      () => {
        if (root.scrollTop !== this.adjustedTop) {
          this.rounding = 0;
          defer();
        }
        this.adjustedTop = null;
        if (
          this.loading.isConnected &&
          root.scrollTop <= this.loading.offsetHeight
        )
          this.schedule();
      },
      { passive: true },
    );
    root.addEventListener("wheel", defer, { passive: true });
    const endTouch = (event) => {
      if (event.touches.length) return;
      for (const target of this.touchTargets) {
        target.removeEventListener("touchend", endTouch);
        target.removeEventListener("touchcancel", endTouch);
      }
      this.touchTargets.clear();
      defer();
    };
    root.addEventListener(
      "touchstart",
      ({ target }) => {
        this.touchTargets.add(target);
        target.addEventListener("touchend", endTouch, { passive: true });
        target.addEventListener("touchcancel", endTouch, { passive: true });
      },
      { passive: true },
    );
    root.addEventListener("scroll-pill-drag", (event) => {
      this.dragging = event.detail.active;
      defer();
    });
    this.resize = new ResizeObserver(() => this.schedule());
    this.resize.observe(root);
  }

  index(events) {
    const tools = new Map();
    const pipelines = new Map();
    const groups = new WeakMap();
    const blocks = [];
    let turnStart = 0;
    for (const event of events) {
      const update = event.params?.update;
      const kind = update?.sessionUpdate;
      if (
        [
          "user_prompt",
          "continuation",
          "agent_message",
          "session_ready",
          "fork_boundary",
        ].includes(event.type) ||
        kind === "user_message_chunk"
      ) {
        turnStart = blocks.length;
        tools.clear();
      }
      let block;
      if (kind === "tool_call") {
        block = { events: [], kind };
        tools.set(update.toolCallId, block);
      } else if (kind === "tool_call_update") {
        block = tools.get(update.toolCallId);
      } else if (
        kind === "agent_message_chunk" ||
        kind === "agent_thought_chunk"
      ) {
        block = { events: [], kind, complete: true };
      } else if (event.type === "step_progress") {
        const progress = event.data || event;
        block = pipelines.get(progress.pipeline_id);
        if (!block) {
          block = { events: [], kind: "step_progress" };
          pipelines.set(progress.pipeline_id, block);
        }
        block.complete = progress.running_index < 0;
      }
      if (!block) continue;
      if (!block.events.length) {
        blocks.push(block);
      }
      block.events.push(event);
      if (["completed", "failed"].includes(update?.status))
        block.complete = true;
      groups.set(event, block);
    }
    if (!blocks.length) return null;
    const boundary = blocks.findIndex(
      (block, index) =>
        index >= turnStart && (!block.complete || index === blocks.length - 1),
    );
    if (boundary === 0) return null;
    if (boundary === -1) return groups;
    for (const block of blocks.slice(boundary)) {
      for (const event of block.events) groups.delete(event);
    }
    groups.end = blocks[boundary].events[0];
    return groups;
  }

  queue(message, block) {
    if (block) {
      block.message = message;
      message.historyStart ??= block;
    }
    message.style.display = "none";
    message.historyHidden = true;
    this.pending.push(block || { message });
  }

  start() {
    this.active = true;
    this.schedule();
  }

  reveal(block, done) {
    if (!block.events && !block.historyHidden) return done();
    this.requests.push({ block, done });
    this.schedule();
  }

  schedule() {
    if (!this.active || this.frame !== null || !this.pending.length) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      const root = this.root;
      if (!root.clientHeight) return;
      if (
        this.loading.isConnected &&
        root.scrollTop <= this.loading.offsetHeight
      )
        this.atEdge = true;
      if (
        !this.atEdge &&
        (this.dragging || this.touchTargets.size || this.settle !== null)
      )
        return;
      if (root.scrollTop < 3 * root.clientHeight) this.filling = true;
      if (!this.requests.length && !this.filling) return;
      const next = this.pending.at(-1).message;
      const anchor = next.historyHidden
        ? next.nextElementSibling
        : next.querySelector(".msg-label").nextElementSibling;
      const position = () =>
        anchor
          ? anchor.getBoundingClientRect().top
          : root.scrollHeight - root.scrollTop;
      const before = position();
      const previousTop = root.scrollTop;
      const deadline = performance.now() + 5;
      let count = 0;
      let images = 0;
      do {
        const block = this.pending.pop();
        const message = block.message;
        message.style.display = "";
        if (message.renderHistoryBody) {
          message.renderHistoryBody();
          delete message.renderHistoryBody;
        }
        if (block.events) {
          const fragment = document.createDocumentFragment();
          block.element = this.render(block, fragment);
          images += fragment.querySelectorAll("img").length;
          message.querySelector(".msg-label").after(fragment);
          block.events = null;
          if (message.historyStart === block) delete message.historyStart;
        }
        delete message.historyHidden;
        count++;
      } while (
        this.pending.length &&
        images < 10 &&
        count < 60 &&
        performance.now() < deadline
      );
      if (!this.pending.length) this.loading.remove();
      else if (!this.loading.isConnected) root.prepend(this.loading);
      const shift = position() - before + this.rounding;
      const target = root.scrollTop + shift;
      if (shift) root.scrollTop = target;
      this.adjustedTop = root.scrollTop;
      this.rounding =
        Math.abs(target - root.scrollTop) < 1 ? target - root.scrollTop : 0;
      if (root.scrollTop >= 30 * root.clientHeight || !this.pending.length) {
        this.filling = false;
        this.atEdge = false;
      }
      root.dispatchEvent(
        new CustomEvent("history-prepended", {
          detail: { delta: root.scrollTop - previousTop },
        }),
      );
      const ready = this.requests.filter(
        ({ block }) => !block.events && !block.historyHidden,
      );
      this.requests = this.requests.filter(
        ({ block }) => block.events || block.historyHidden,
      );
      for (const { done } of ready) done();
      this.schedule();
    });
  }
}

window.ChatHistoryWindow = ChatHistoryWindow;
