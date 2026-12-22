class SessionReferences {
  constructor(bridge, root = document) {
    this.bridge = bridge;
    this.root = root;
    this.names = new Map();
    this.pending = new Set();
    this.scheduled = false;
    this.directions = [];
    this.schemes = new Set([
      "session",
      "chat",
      "files",
      "notebook",
      "jupyter",
      "terminal",
      "desktop",
      "job",
    ]);
    this.unsubscribers = [
      bridge.on("state", (state) => {
        this.directions = state.chatDirections || [];
        for (const type of state.referenceTypes || []) this.schemes.add(type);
        this.enhance(root);
      }),
      bridge.on("chat-references", (entries) => {
        for (const entry of entries) this.names.set("chat:" + entry.id, entry);
        root
          .querySelectorAll(".session-reference")
          .forEach((link) => this.label(link));
      }),
      bridge.on("session-references", (entries) => {
        for (const entry of entries) this.names.set(entry.reference, entry);
        root
          .querySelectorAll(".session-reference")
          .forEach((link) => this.label(link));
      }),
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

  label(link) {
    const target = SessionReferenceTarget.parse(link.dataset.reference);
    const entry = this.names.get(target.reference);
    SessionReferences.renderLabel(link, target, entry);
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
        !node.parentElement?.closest("a, pre, script, style, textarea") &&
        /\b[a-z][a-z0-9-]*:[^\s]+/.test(node.data)
      )
        nodes.push(node);
    }
    for (const node of nodes) {
      const fragment = document.createDocumentFragment();
      let offset = 0;
      for (const match of node.data.matchAll(
        /\b([a-z][a-z0-9-]*):[^\s<>"'`\[\]{}]+/g,
      )) {
        const reference = match[0].replace(/[.,;!?)]+$/, "");
        const target = SessionReferenceTarget.parse(reference);
        if (!target || !this.schemes.has(target.type)) continue;
        fragment.append(node.data.slice(offset, match.index));
        fragment.append(
          SessionReferences.chip(target, this.names.get(reference)),
        );
        if (!this.names.has(reference)) this.pending.add(reference);
        offset = match.index + reference.length;
      }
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
