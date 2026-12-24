const paneLayout = {
  columnsEnabled: false,
  tree: 1,
  nextId: 3,
  minWidth: 240,
  minHeight: 160,
  dividerSize: 1,
  rectangles: new Map(),
  dividers: [],
  splits: new Map(),
  dragKey: null,

  ids(node = this.tree) {
    return Number.isInteger(node)
      ? [node]
      : [...this.ids(node.first), ...this.ids(node.second)];
  },

  minimum(node) {
    if (Number.isInteger(node))
      return { width: this.minWidth, height: this.minHeight };
    const a = this.minimum(node.first);
    const b = this.minimum(node.second);
    return node.axis === "x"
      ? {
          width: a.width + b.width + this.dividerSize,
          height: Math.max(a.height, b.height),
        }
      : {
          width: Math.max(a.width, b.width),
          height: a.height + b.height + this.dividerSize,
        };
  },

  createPane(id) {
    if (paneController.panes.has(id)) return;
    paneController.panes.set(id, {
      id,
      surface: "terminal",
      terminalSession: null,
      contentKey: null,
      jupyterPath: null,
    });
    const container = document.createElement("div");
    container.className = "terminal-container hidden";
    container.id = `terminal${id}-container`;
    const terminal = document.createElement("div");
    terminal.className = "terminal";
    terminal.id = "terminal" + id;
    const browser = document.createElement("div");
    browser.className = "browser-pane hidden";
    browser.id = "browser" + id;
    container.append(terminal, browser);
    container.addEventListener("mousedown", () => setActiveTerminal(id, true));
    container.addEventListener(
      "touchstart",
      () => setActiveTerminal(id, true),
      { passive: true },
    );
    this.host.appendChild(container);
  },

  addControls() {
    const bar = document.getElementById("workspaceLayoutActions");
    const actions = [
      ["Split top/bottom", "M3 10h14", "split-rows"],
      ["Unsplit: keep selected pane", "M6 8l4-4 4 4M6 12l4 4 4-4", "unsplit"],
      ["Split left/right", "M10 3v14", "split-columns"],
      ["Close selected pane", "M6 6l8 8M14 6l-8 8", "close"],
    ];
    for (const [label, path, action] of actions) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "pane-control";
      button.title = label;
      button.setAttribute("aria-label", label);
      button.dataset.layoutAction = action;
      button.innerHTML = `<svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="2" y="2" width="16" height="16" rx="1"/><path d="${path}"/></svg>`;
      button.addEventListener("mousedown", (event) => event.stopPropagation());
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        paneController
          .layoutAction(activeTerminal, action)
          .catch((error) => showAlert(error.message));
      });
      bar.appendChild(button);
    }
  },

  replace(target, replacement, node = this.tree) {
    if (node === target) return replacement;
    if (Number.isInteger(node)) return node;
    node.first = this.replace(target, replacement, node.first);
    node.second = this.replace(target, replacement, node.second);
    return node;
  },

  canSplit(id, side) {
    const rect = this.rectangles.get(id);
    if (!this.columnsEnabled || !rect || !["left", "right"].includes(side))
      return false;
    const unsplitRow =
      this.tree === id ||
      (this.tree.axis === "y" &&
        (this.tree.first === id || this.tree.second === id));
    return unsplitRow && rect.width >= this.minWidth * 2 + this.dividerSize;
  },

  split(id, side, key = null, open = null) {
    if (!this.canSplit(id, side)) return false;
    const next = this.nextId++;
    this.createPane(next);
    const before = side === "left";
    this.tree = this.replace(id, {
      axis: "x",
      ratio: 0.5,
      first: before ? next : id,
      second: before ? id : next,
    });
    this.render();
    setActiveTerminal(next, true);
    if (open) open(next);
    else if (key) paneController.open(key);
    else openNewSessionModal();
    this.changed();
    return true;
  },

  canCreateAdjacent(id, direction) {
    if (!this.ids().includes(id)) return false;
    if (direction === "left" || direction === "right")
      return this.canSplit(id, direction);
    if (!["up", "down"].includes(direction) || this.tree.axis === "y")
      return false;
    return this.host.clientHeight >= this.minHeight * 2 + this.dividerSize;
  },

  createAdjacent(id, direction, key, open = null) {
    if (!this.canCreateAdjacent(id, direction)) return false;
    if (direction === "left" || direction === "right")
      return this.split(id, direction, key, open);
    const next = this.nextId++;
    this.createPane(next);
    const before = direction === "up";
    this.tree = {
      axis: "y",
      ratio: 0.5,
      first: before ? next : this.tree,
      second: before ? this.tree : next,
    };
    this.render();
    setActiveTerminal(next, true);
    if (open) open(next);
    else paneController.open(key);
    this.changed();
    return true;
  },

  remove(id, node = this.tree) {
    if (node === id) return null;
    if (Number.isInteger(node)) return node;
    const first = this.remove(id, node.first);
    const second = this.remove(id, node.second);
    if (first === null) return second;
    if (second === null) return first;
    return { ...node, first, second };
  },

  async close(id) {
    if (this.ids().length === 1) return;
    const state = paneController.get(id);
    const key = state.contentKey;
    const request = state.openRequest;
    const adapter = paneController.adapter(state.contentKey);
    if (adapter?.beforeLeave)
      await adapter.beforeLeave({
        pane: id,
        state,
        frame: paneController.elements(id).browser.querySelector("iframe"),
      });
    const frame = paneController.elements(id).browser.querySelector("iframe");
    const notebook =
      frame && new URL(frame.src).pathname.startsWith("/jupyter/")
        ? frame.contentWindow.Jupyter?.notebook
        : null;
    if (notebook?.dirty) {
      const snapshot = JSON.stringify(notebook.toJSON());
      await notebook.save_notebook();
      if (JSON.stringify(notebook.toJSON()) !== snapshot)
        notebook.set_dirty(true);
      if (notebook.dirty) {
        showAlert(
          "The notebook still has unsaved changes. Please finish editing before closing this pane.",
        );
        return;
      }
    }
    if (
      !this.ids().includes(id) ||
      this.ids().length === 1 ||
      state.contentKey !== key ||
      state.openRequest !== request
    )
      return;
    state.openRequest = (state.openRequest || 0) + 1;
    getTermForPane(id)?.setRenderingPaused(true);
    paneController.release(id);
    paneController.elements(id).browser.replaceChildren();
    state.contentKey = null;
    state.jupyterPath = null;
    state.surface = "terminal";
    paneController.elements(id).browser.classList.add("hidden");
    paneController.elements(id).terminal.classList.remove("hidden");
    sessionStorage.removeItem("fernando_session" + id);
    this.tree = this.remove(id);
    emitWithCsrf("detach_viewer", { terminal: id });
    _paneSession[id] = null;
    state.terminalSession = null;
    this.render();
    if (activeTerminal === id) setActiveTerminal(this.ids()[0], true);
    this.changed();
  },

  toggle() {
    if (this.ids().length === 1) {
      const next = activeTerminal === 1 ? 2 : 1;
      this.tree = {
        axis: "y",
        ratio: 0.5,
        first: activeTerminal,
        second: next,
      };
      this.render();
      setActiveTerminal(next, true);
    } else {
      for (const id of this.ids()) {
        if (id === activeTerminal) continue;
        emitWithCsrf("detach_viewer", { terminal: id });
        _paneSession[id] = null;
      }
      this.tree = activeTerminal;
      this.render();
      setActiveTerminal(activeTerminal, true);
    }
    setTimeout(doFit, 100);
    this.changed();
  },

  activate(id) {
    for (const pane of paneController.panes.keys()) {
      const container = paneController.elements(pane).container;
      container.classList.toggle("active", pane === id);
      container.classList.toggle("split-mode", isSplit);
      if (pane !== id)
        getTermForPane(pane)?.element?.querySelector("textarea")?.blur();
    }
  },

  render() {
    const visible = new Set(this.ids());
    const corner = (node, side) =>
      Number.isInteger(node)
        ? node
        : corner(
            node.axis === "y" || side === "right" ? node.second : node.first,
            side,
          );
    const bottomLeft = corner(this.tree, "left");
    const bottomRight = corner(this.tree, "right");
    isSplit = visible.size > 1;
    for (const id of paneController.panes.keys()) {
      const container = paneController.elements(id).container;
      container.toggleAttribute("data-pane-bottom-left", id === bottomLeft);
      container.toggleAttribute("data-pane-bottom-right", id === bottomRight);
      if (!this.columnsEnabled)
        container.style.order = String(this.ids().indexOf(id));
      const newlyVisible =
        visible.has(id) && container.classList.contains("hidden");
      container.classList.toggle("hidden", !visible.has(id));
      const session = paneController.get(id).terminalSession;
      if (
        this.columnsEnabled &&
        session &&
        typeof termInstances !== "undefined"
      )
        termInstances[session]?.wterm.setRenderingPaused(!visible.has(id));
      if (
        this.columnsEnabled &&
        newlyVisible &&
        session &&
        paneController.get(id).surface === "terminal"
      ) {
        _paneSession[id] = session;
        emitWithCsrf("attach_session", {
          terminal: id,
          session,
          skip_replay: true,
        });
      }
    }
    this.dividers.forEach((divider) => divider.remove());
    this.dividers = [];
    this.splits.clear();
    this.rectangles.clear();
    if (this.columnsEnabled) {
      const minimum = this.minimum(this.tree);
      this.place(
        this.tree,
        0,
        0,
        Math.max(this.host.clientWidth, minimum.width),
        Math.max(this.host.clientHeight, minimum.height),
      );
      this.placeJunctions();
    }
    this.activate(activeTerminal);
    this.refreshControls();
  },

  refreshControls() {
    const actions = paneController.layoutControls(activeTerminal);
    for (const button of document
      .getElementById("workspaceLayoutActions")
      .querySelectorAll("[data-layout-action]")) {
      const control = actions.find(
        (control) => control.action === button.dataset.layoutAction,
      );
      button.hidden = !control;
      button.disabled = !!control?.disabled;
    }
  },

  place(node, left, top, width, height) {
    if (Number.isInteger(node)) {
      this.rectangles.set(node, { left, top, width, height });
      const container = paneController.elements(node).container;
      Object.assign(container.style, {
        left: left + "px",
        top: top + "px",
        width: width + "px",
        height: height + "px",
      });
      return;
    }
    const horizontal = node.axis === "x";
    const span = (horizontal ? width : height) - this.dividerSize;
    const firstMin = this.minimum(node.first)[horizontal ? "width" : "height"];
    const secondMin = this.minimum(node.second)[
      horizontal ? "width" : "height"
    ];
    const size = Math.max(
      firstMin,
      Math.min(span - secondMin, span * node.ratio),
    );
    this.place(
      node.first,
      left,
      top,
      horizontal ? size : width,
      horizontal ? height : size,
    );
    this.place(
      node.second,
      horizontal ? left + size + this.dividerSize : left,
      horizontal ? top : top + size + this.dividerSize,
      horizontal ? span - size : width,
      horizontal ? height : span - size,
    );
    const divider = document.createElement("div");
    divider.className =
      "pane-divider " + (horizontal ? "pane-divider-x" : "pane-divider-y");
    divider.tabIndex = 0;
    divider.setAttribute("role", "separator");
    divider.setAttribute("aria-label", "Resize panes");
    divider.setAttribute(
      "aria-orientation",
      horizontal ? "vertical" : "horizontal",
    );
    divider.setAttribute(
      "aria-valuenow",
      String(Math.round((size / span) * 100)),
    );
    divider.setAttribute(
      "aria-valuemin",
      String(Math.ceil((firstMin / span) * 100)),
    );
    divider.setAttribute(
      "aria-valuemax",
      String(Math.floor(((span - secondMin) / span) * 100)),
    );
    Object.assign(divider.style, {
      left: (horizontal ? left + size : left) + "px",
      top: (horizontal ? top : top + size) + "px",
      width: (horizontal ? this.dividerSize : width) + "px",
      height: (horizontal ? height : this.dividerSize) + "px",
    });
    const setSize = (value) => {
      node.ratio = Math.max(firstMin, Math.min(span - secondMin, value)) / span;
    };
    const split = {
      node,
      size,
      setSize,
      center: (horizontal ? left : top) + size + this.dividerSize / 2,
    };
    this.splits.set(node, split);
    divider.addEventListener("keydown", (event) => {
      const delta = horizontal
        ? { ArrowLeft: -20, ArrowRight: 20 }[event.key]
        : { ArrowUp: -20, ArrowDown: 20 }[event.key];
      if (!delta) return;
      event.preventDefault();
      setSize(size + delta);
      const index = this.dividers.indexOf(divider);
      this.render();
      this.dividers[index]?.focus();
      this.changed();
    });
    divider.addEventListener("pointerdown", (event) => {
      this.startResize(
        event,
        [split],
        horizontal ? "pane-divider-x" : "pane-divider-y",
      );
    });
    this.host.appendChild(divider);
    this.dividers.push(divider);
  },

  startResize(event, splits, cursorClass) {
    if (event.button !== 0) return;
    event.preventDefault();
    splits = [...splits];
    const vertical = splits.find((split) => split.node.axis === "x");
    const other =
      vertical && this.tree.axis === "y"
        ? [this.tree.first, this.tree.second]
            .map((node) => this.splits.get(node))
            .find(
              (split) =>
                split &&
                split.node.axis === "x" &&
                split.node !== vertical.node,
            )
        : null;
    let snapEnabled =
      !!other && Math.abs(vertical.center - other.center) >= 0.01;
    let joined = false;
    let joinOffset = 0;
    const shield = document.createElement("div");
    shield.className = "pane-resize-shield " + cursorClass;
    document.body.appendChild(shield);
    const move = (e) => {
      if (e.pointerId !== event.pointerId) return;
      for (const split of splits) {
        const delta =
          split.node.axis === "x"
            ? e.clientX - event.clientX
            : e.clientY - event.clientY;
        split.setSize(
          split.size +
            delta +
            (joined && split.node.axis === "x" ? joinOffset : 0),
        );
      }
      this.render();
      if (other && !splits.some((split) => split.node === other.node)) {
        const current = this.splits.get(vertical.node);
        const distance = current.center - other.center;
        if (!snapEnabled && Math.abs(distance) > 3) snapEnabled = true;
        if (snapEnabled && Math.abs(distance) <= 3) {
          current.setSize(current.size - distance);
          if (cursorClass === "pane-junction-cursor") {
            const delta = e.clientX - event.clientX;
            joinOffset = other.center - vertical.center - delta;
            splits.push({ ...other, size: other.size - delta - joinOffset });
            joined = true;
          }
          this.render();
        }
      }
    };
    const end = (e) => {
      if (e.type !== "blur" && e.pointerId !== event.pointerId) return;
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      window.removeEventListener("blur", end);
      shield.remove();
      this.changed();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    window.addEventListener("blur", end);
  },

  placeJunctions() {
    if (this.tree.axis !== "y") return;
    const rowSplit = this.splits.get(this.tree);
    const junctions = [];
    for (const row of [this.tree.first, this.tree.second]) {
      if (row.axis !== "x") continue;
      const split = this.splits.get(row);
      const aligned = junctions.find(
        (junction) => Math.abs(junction.x - split.center) < 0.01,
      );
      if (aligned) aligned.splits.push(split);
      else junctions.push({ x: split.center, splits: [rowSplit, split] });
    }
    for (const [index, junction] of junctions.entries()) {
      const handle = document.createElement("div");
      handle.className = "pane-junction";
      handle.tabIndex = 0;
      handle.setAttribute("role", "button");
      handle.setAttribute(
        "aria-label",
        "Resize adjoining panes horizontally and vertically",
      );
      handle.title = "Resize adjoining panes";
      Object.assign(handle.style, {
        left: junction.x + "px",
        top: rowSplit.center + "px",
      });
      handle.addEventListener("pointerdown", (event) =>
        this.startResize(event, junction.splits, "pane-junction-cursor"),
      );
      handle.addEventListener("keydown", (event) => {
        const change = {
          ArrowLeft: ["x", -20],
          ArrowRight: ["x", 20],
          ArrowUp: ["y", -20],
          ArrowDown: ["y", 20],
        }[event.key];
        if (!change) return;
        event.preventDefault();
        for (const split of junction.splits) {
          if (split.node.axis === change[0])
            split.setSize(split.size + change[1]);
        }
        this.render();
        this.host.querySelectorAll(".pane-junction")[index]?.focus();
        this.changed();
      });
      this.host.appendChild(handle);
      this.dividers.push(handle);
    }
  },

  changed() {
    if (this.columnsEnabled) doFit();
    syncUrlParams();
    refreshSidebarHighlights();
    updatePaneBorders();
    broadcastPaneActive();
  },

  serialize() {
    return JSON.stringify({
      version: 1,
      tree: this.tree,
      sessions: Object.fromEntries(
        this.ids().map((id) => [id, paneController.locationKey(id)]),
      ),
      active: activeTerminal,
    });
  },

  restore(params, sessions) {
    const value = JSON.parse(params.get("layout"));
    const ids = new Set();
    const validate = (node, depth = 0) => {
      if (depth > 32 || ids.size > 128)
        throw new Error("Pane layout is too large");
      if (Number.isSafeInteger(node) && node > 0 && node < 1000000) {
        if (ids.has(node)) throw new Error("Duplicate pane identity");
        ids.add(node);
        return;
      }
      if (
        !node ||
        !["x", "y"].includes(node.axis) ||
        !Number.isFinite(node.ratio) ||
        node.ratio <= 0 ||
        node.ratio >= 1
      )
        throw new Error("Invalid pane layout");
      validate(node.first, depth + 1);
      validate(node.second, depth + 1);
    };
    if (
      value.version !== 1 ||
      !value.sessions ||
      typeof value.sessions !== "object"
    )
      throw new Error("Invalid pane layout version");
    validate(value.tree);
    if (!ids.has(value.active)) throw new Error("Invalid active pane");
    const row = (node) =>
      Number.isInteger(node) ||
      (node.axis === "x" &&
        Number.isInteger(node.first) &&
        Number.isInteger(node.second));
    if (
      !(
        row(value.tree) ||
        (value.tree.axis === "y" &&
          row(value.tree.first) &&
          row(value.tree.second))
      )
    ) {
      showAlert(
        "This saved layout exceeds the supported 2×2 grid. Use the Split button to start a new layout. Your sessions have not been closed.",
      );
      window._urlParamsProcessed = true;
      return true;
    }
    if (
      !this.columnsEnabled &&
      !Number.isInteger(value.tree) &&
      !(
        value.tree.axis === "y" &&
        Number.isInteger(value.tree.first) &&
        Number.isInteger(value.tree.second)
      )
    ) {
      showAlert(
        "This saved layout includes left/right splits, which require a desktop. Your sessions have not been closed.",
      );
      window._urlParamsProcessed = true;
      return true;
    }
    for (const id of ids) this.createPane(id);
    this.tree = value.tree;
    this.nextId = Math.max(2, ...ids) + 1;
    this.render();
    for (const id of ids) {
      const key = value.sessions[id];
      const adapter = paneController.adapter(key);
      if (
        adapter &&
        (!sessions || !adapter.requiresAvailable || sessions.includes(key))
      ) {
        setActiveTerminal(id, true);
        paneController.open(key);
      }
    }
    window._urlParamsProcessed = true;
    setActiveTerminal(value.active, true);
    this.changed();
    return true;
  },

  startDrag(key, open = null, dataType = "application/x-session-key") {
    this.endDrag();
    this.dragKey = key;
    this.dragOpen = open;
    this.dragDataType = dataType;
    this.dropLayer = document.createElement("div");
    this.dropLayer.className = "pane-drop-layer";
    const preview = document.createElement("div");
    preview.className = "pane-drop-preview";
    preview.hidden = true;
    this.dropLayer.appendChild(preview);
    const targetAt = (event) => {
      const rect = this.host.getBoundingClientRect();
      const x = event.clientX - rect.left + this.host.scrollLeft;
      const y = event.clientY - rect.top + this.host.scrollTop;
      const rectangles = this.columnsEnabled
        ? this.rectangles
        : this.ids().map((id) => {
            const pane = paneController
              .elements(id)
              .container.getBoundingClientRect();
            return [
              id,
              {
                left: pane.left - rect.left + this.host.scrollLeft,
                top: pane.top - rect.top + this.host.scrollTop,
                width: pane.width,
                height: pane.height,
              },
            ];
          });
      for (const [id, box] of rectangles) {
        if (!box.width || !box.height) continue;
        if (
          x < box.left ||
          x > box.left + box.width ||
          y < box.top ||
          y > box.top + box.height
        )
          continue;
        const nx = (x - box.left) / box.width;
        const ny = (y - box.top) / box.height;
        const edge = Math.min(nx, 1 - nx, ny, 1 - ny);
        let side =
          edge > 0.25
            ? "center"
            : edge === nx
              ? "left"
              : edge === 1 - nx
                ? "right"
                : edge === ny
                  ? "top"
                  : "bottom";
        if (!this.columnsEnabled) {
          side = ny < 0.25 ? "top" : ny > 0.75 ? "bottom" : "center";
          if (
            side !== "center" &&
            !this.canCreateAdjacent(id, side === "top" ? "up" : "down")
          )
            side = "center";
        }
        return { id, side, box };
      }
      return null;
    };
    this.dropLayer.addEventListener("dragover", (event) => {
      const target = targetAt(event);
      preview.hidden = true;
      if (
        !target ||
        (this.columnsEnabled &&
          target.side !== "center" &&
          !this.canSplit(target.id, target.side))
      )
        return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "move";
      const { box, side } = target;
      const horizontal = side === "left" || side === "right";
      Object.assign(preview.style, {
        left: box.left + (side === "right" ? box.width / 2 : 0) + "px",
        top: box.top + (side === "bottom" ? box.height / 2 : 0) + "px",
        width: (horizontal ? box.width / 2 : box.width) + "px",
        height:
          (side === "top" || side === "bottom" ? box.height / 2 : box.height) +
          "px",
      });
      preview.textContent = side === "center" ? "Open here" : "Split " + side;
      preview.hidden = false;
    });
    this.dropLayer.addEventListener("dragleave", (event) => {
      if (!this.dropLayer.contains(event.relatedTarget)) preview.hidden = true;
    });
    this.dropLayer.addEventListener("drop", (event) => {
      event.preventDefault();
      const target = targetAt(event);
      const valid =
        event.dataTransfer.getData(this.dragDataType) === this.dragKey;
      const session = this.dragKey;
      const open = this.dragOpen;
      this.endDrag();
      if (!valid || !target) return;
      if (target.side === "center") {
        if (open) open(target.id);
        else {
          setActiveTerminal(target.id, true);
          paneController.open(session);
        }
      } else if (this.columnsEnabled)
        this.split(target.id, target.side, session, open);
      else
        this.createAdjacent(
          target.id,
          target.side === "top" ? "up" : "down",
          session,
          open,
        );
    });
    this.host.appendChild(this.dropLayer);
  },

  endDrag() {
    this.dropLayer?.remove();
    this.dropLayer = null;
    this.dragKey = null;
    this.dragOpen = null;
    this.dragDataType = null;
  },

  addSidebarResizer() {
    const sidebar = document.getElementById("sidebar");
    const handle = document.createElement("div");
    handle.className = "sidebar-resizer pane-divider pane-divider-x";
    handle.tabIndex = 0;
    handle.setAttribute("role", "separator");
    handle.setAttribute("aria-label", "Resize sidebar");
    handle.setAttribute("aria-orientation", "vertical");
    handle.setAttribute("aria-valuemin", "180");
    sidebar.appendChild(handle);
    let preferred = Number(localStorage.getItem("sidebarWidth") ?? 250);
    let width;
    const apply = () => {
      const max = Math.max(
        180,
        window.innerWidth - this.minimum(this.tree).width,
      );
      width = Math.round(Math.max(180, Math.min(preferred, max)));
      sidebar.style.setProperty("--sidebar-width", width + "px");
      handle.setAttribute("aria-valuemax", max);
      handle.setAttribute("aria-valuenow", width);
    };
    const resize = (value) => {
      preferred = value;
      apply();
      preferred = width;
    };
    const save = () => localStorage.setItem("sidebarWidth", width);
    handle.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
      event.preventDefault();
      resize(width + (event.key === "ArrowLeft" ? -10 : 10));
      save();
    });
    let offset;
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || !event.isPrimary) return;
      event.preventDefault();
      offset = width - event.clientX;
      handle.setPointerCapture(event.pointerId);
    });
    handle.addEventListener("pointermove", (event) => {
      if (handle.hasPointerCapture(event.pointerId))
        resize(event.clientX + offset);
    });
    handle.addEventListener("lostpointercapture", save);
    window.addEventListener("resize", apply);
    apply();
  },

  init() {
    const phone =
      /iPad|iPhone|iPod|Android/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    this.columnsEnabled = !phone && window.innerWidth > 500;
    this.host = document.querySelector(".terminals-wrapper");
    this.host.classList.toggle("desktop-pane-layout", this.columnsEnabled);
    this.addControls();
    if (this.columnsEnabled) this.addSidebarResizer();
    if (this.columnsEnabled)
      new ResizeObserver(() => this.render()).observe(this.host);
    document.addEventListener("dragend", () => this.endDrag());
    window.addEventListener("blur", () => this.endDrag());
    this.render();
  },
};

paneLayout.init();
