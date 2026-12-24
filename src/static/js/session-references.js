class SessionReferences {
  constructor(bridge, root = document) {
    this.bridge = bridge;
    this.root = root;
    this.names = new Map();
    this.pending = new Set();
    this.scheduled = false;
    this.directions = [];
    this.schemes = new Set();
    this.awaitingTypes = new Set();
    this.unsubscribers = [
      bridge.on("state", (state) => {
        this.directions = state.chatDirections || [];
        this.schemes = new Set(state.referenceTypes);
        this.schemes.add("session");
        if (this.awaitingTypes.size) {
          this.replaceReferences(this.awaitingTypes);
          this.awaitingTypes.clear();
        }
      }),
      bridge.on("chat-references", (entries) =>
        this.updateLabels(entries, (entry) => "chat:" + entry.id),
      ),
      bridge.on("session-references", (entries) =>
        this.updateLabels(entries, (entry) => entry.reference),
      ),
    ];
    this.events = new AbortController();
    SessionReferences.bind(root, bridge, this.names, {
      signal: this.events.signal,
    });
  }

  static bind(root, bridge, names, options) {
    root.addEventListener(
      "click",
      (event) => {
        const link = event.target.closest(".session-reference");
        if (!link) return;
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)
          return;
        event.preventDefault();
        bridge.revealReference(link.dataset.reference);
      },
      options,
    );
    root.addEventListener(
      "dragstart",
      (event) => {
        const link = event.target.closest(".session-reference");
        if (!link) return;
        event.dataTransfer.setData(
          "application/x-session-reference",
          link.dataset.reference,
        );
        const entry = names?.get(link.dataset.reference);
        const key = link.dataset.chatId
          ? "chat:" + link.dataset.chatId
          : entry?.resource
            ? null
            : entry?.key;
        if (key) event.dataTransfer.setData("application/x-session-key", key);
        event.dataTransfer.effectAllowed = "move";
        bridge.dragReference(link.dataset.reference);
      },
      options,
    );
    root.addEventListener(
      "dragend",
      (event) => {
        if (event.target.closest(".session-reference"))
          bridge.endReferenceDrag();
      },
      options,
    );
  }

  destroy() {
    this.events.abort();
    for (const unsubscribe of this.unsubscribers) unsubscribe();
  }

  updateLabels(entries, key) {
    const changed = new Set();
    for (const entry of entries) {
      const reference = key(entry);
      const previous = this.names.get(reference);
      this.names.set(reference, entry);
      if (
        !previous ||
        ["name", "color", "icon", "type", "resource"].some(
          (field) => previous[field] !== entry[field],
        )
      )
        changed.add(reference);
    }
    if (!changed.size) return;
    for (const link of this.root.querySelectorAll(".session-reference")) {
      const reference = link.dataset.reference;
      if (!changed.has(reference)) continue;
      SessionReferences.renderLabel(
        link,
        SessionReferenceTarget.parse(reference),
        this.names.get(reference),
      );
    }
  }

  static renderLabel(link, target, entry) {
    const id = target.value;
    const name = entry?.name;
    const identity = document.createElement("span");
    identity.className = "chat-reference-id";
    identity.title = entry?.type || target.type;
    identity.setAttribute("aria-hidden", "true");
    if (entry?.icon) {
      const icon = new DOMParser().parseFromString(entry.icon, "text/html").body
        .firstElementChild;
      if (
        icon?.namespaceURI === "http://www.w3.org/2000/svg" &&
        icon.localName === "svg" &&
        !icon.querySelector("script, foreignObject, image, use, a") &&
        ![icon, ...icon.querySelectorAll("*")].some((node) =>
          [...node.attributes].some(
            (attribute) =>
              /^on/i.test(attribute.name) || /href/i.test(attribute.name),
          ),
        )
      )
        identity.replaceChildren(document.importNode(icon, true));
    }
    const label = document.createElement("span");
    label.className = "chat-reference-name";
    label.textContent = name || (target.type === "chat" ? "Unknown chat" : id);
    link.replaceChildren(identity, label);
    const color = entry?.color;
    const grouped = typeof color === "string" && /^#[0-9a-f]{6}$/i.test(color);
    for (const property of ["background", "border", "foreground", "hover"])
      link.style.removeProperty("--chat-reference-" + property);
    if (grouped) {
      link.style.setProperty("--chat-reference-background", color + "22");
      link.style.setProperty("--chat-reference-border", color + "66");
      link.style.setProperty("--chat-reference-hover", color + "33");
      const channels = color
        .slice(1)
        .match(/../g)
        .map((channel) => Math.round(parseInt(channel, 16) * 0.6 + 255 * 0.4));
      link.style.setProperty(
        "--chat-reference-foreground",
        "rgb(" + channels.join(",") + ")",
      );
    }
    link.title = entry?.resource
      ? "Open " + (name || id)
      : "Reveal " + (name || target.reference) + " in the sidebar";
  }

  static chip(target, entry) {
    const link = document.createElement("a");
    link.className = "chat-reference session-reference";
    link.draggable = true;
    link.dataset.reference = target.reference;
    if (target.type === "chat") link.dataset.chatId = target.value;
    link.href = "/?reference=" + encodeURIComponent(target.reference);
    SessionReferences.renderLabel(link, target, entry);
    return link;
  }

  enhance(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (
        /\b[a-z][a-z0-9-]*:[^\s]+/.test(node.data) &&
        !node.parentElement?.closest(
          "a, pre, script, style, textarea, .tool-call",
        )
      )
        nodes.push(node);
    }
    if (!this.schemes.size) {
      for (const node of nodes) this.awaitingTypes.add(node);
      return;
    }
    this.replaceReferences(nodes);
  }

  replaceReferences(nodes) {
    for (const node of nodes) {
      if (!node.parentNode) continue;
      const fragment = document.createDocumentFragment();
      let offset = 0;
      for (const match of node.data.matchAll(
        /\b([a-z][a-z0-9-]*):[^\s<>"'`\[\]{}]+/g,
      )) {
        if (!this.schemes.has(match[1])) continue;
        const reference = match[0].replace(/[.,;!?)]+$/, "");
        const target = SessionReferenceTarget.parse(reference);
        if (!target) continue;
        fragment.append(node.data.slice(offset, match.index));
        fragment.append(
          SessionReferences.chip(target, this.names.get(reference)),
        );
        if (!this.names.has(reference)) this.pending.add(reference);
        offset = match.index + reference.length;
      }
      if (!offset) continue;
      fragment.append(node.data.slice(offset));
      node.replaceWith(fragment);
    }
    if (this.pending.size && !this.scheduled) {
      this.scheduled = true;
      queueMicrotask(() => {
        this.scheduled = false;
        const ids = [...this.pending];
        this.pending.clear();
        const chats = ids
          .filter((id) => id.startsWith("chat:"))
          .map((id) => id.slice(5));
        const references = ids.filter((id) => !id.startsWith("chat:"));
        for (let offset = 0; offset < chats.length; offset += 256)
          this.bridge.resolveChats(chats.slice(offset, offset + 256));
        for (let offset = 0; offset < references.length; offset += 256)
          this.bridge.resolveReferences(references.slice(offset, offset + 256));
      });
    }
  }
}
