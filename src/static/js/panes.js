let isSplit = false;
let activeTerminal = 1;
let _lastDirectPaneTouch = 0;
let _lastDirectPaneTarget = 0;

const paneController = {
  panes: new Map(
    [1, 2].map((id) => [
      id,
      {
        id,
        surface: "terminal",
        terminalSession: null,
        contentKey: null,
        jupyterPath: null,
      },
    ]),
  ),
  sessionTypes: new Map(),
  focusDocuments: new WeakSet(),

  get(id) {
    return this.panes.get(id);
  },

  visibleIds() {
    return [...this.panes.keys()]
      .filter((id) => !this.elements(id).container.classList.contains("hidden"))
      .sort(
        (a, b) =>
          Number(this.elements(a).container.style.order) -
          Number(this.elements(b).container.style.order),
      );
  },

  contextIds() {
    return this.visibleIds();
  },

  register(type, adapter) {
    if (this.sessionTypes.has(type))
      throw new Error("Duplicate pane session type: " + type);
    for (const method of [
      "matches",
      "mount",
      "context",
      "sessions",
      "sidebar",
    ]) {
      if (typeof adapter[method] !== "function")
        throw new Error(type + " requires " + method);
    }
    this.sessionTypes.set(type, {
      type,
      surface: "browser",
      mobileClass: "chat-active",
      ownsKey: adapter.matches,
      dismiss: { emptyBrowser: true, fit: true },
      syncOnClose: true,
      ...adapter,
    });
  },

  adapter(key) {
    if (typeof key !== "string" || !key) return null;
    return (
      [...this.sessionTypes.values()]
        .sort((a, b) => (b.priority || 0) - (a.priority || 0))
        .find((adapter) => adapter.matches(key)) || null
    );
  },

  async open(key, options = {}) {
    const adapter = this.adapter(key);
    if (!adapter) return false;
    const pane = activeTerminal;
    const state = this.get(pane);
    const request = (state.openRequest || 0) + 1;
    state.openRequest = request;
    const iframe = this.elements(pane).browser.querySelector("iframe");
    const previousAdapter = this.adapter(state.contentKey);
    if (previousAdapter?.beforeLeave && state.contentKey !== key) {
      try {
        await previousAdapter.beforeLeave({ pane, state, frame: iframe });
      } catch (error) {
        showAlert(error.message);
        return false;
      }
    }
    if (
      iframe &&
      new URL(iframe.src, window.location.href).pathname.startsWith("/jupyter/")
    ) {
      const notebook = iframe.contentWindow.Jupyter?.notebook;
      if (notebook?.dirty) {
        const snapshot = JSON.stringify(notebook.toJSON());
        try {
          if (!state.notebookSave)
            state.notebookSave = notebook.save_notebook();
          await state.notebookSave;
        } catch (error) {
          showAlert(
            "Notebook could not be saved. It has been kept open. " +
              error.message,
          );
          return false;
        } finally {
          state.notebookSave = null;
        }
        if (JSON.stringify(notebook.toJSON()) !== snapshot)
          notebook.set_dirty(true);
        if (notebook.dirty) {
          showAlert(
            "The notebook still has unsaved changes. Please finish editing and switch again.",
          );
          return false;
        }
      }
    }
    if (state.openRequest !== request || activeTerminal !== pane) return false;
    const prepared = adapter.prepare ? adapter.prepare(key, options) : { key };
    if (prepared === false) return true;
    const existingKeys = new Set(
      this.inventory({
        ..._cachedData,
        sessions: _cachedSessions,
        chat_sessions: _cachedChatSessions,
      }).map((session) => session.key),
    );
    for (const id of this.panes.keys()) {
      const existingKey = this.sessionKey(id);
      if (existingKey) existingKeys.add(existingKey);
    }
    for (const existingKey of Object.keys(_cachedSessionGroups))
      existingKeys.add(existingKey);
    const context = {
      ...prepared,
      pane,
      state: this.get(pane),
      elements: this.elements(pane),
      options,
    };
    if (Object.hasOwn(options, "groupId")) context.groupId = options.groupId;
    if (existingKeys.has(context.key)) context.groupId = null;
    if (adapter.toggle && this.isEmbedded(pane, adapter.type)) {
      this.showTerminal(pane, adapter.toggle);
    } else {
      if (adapter.surface === "browser")
        context.browser = this.showBrowser(pane, context.key);
      else if (context.state.surface === "browser")
        this.showTerminal(pane, { clearLocation: true });
      if (adapter.beforeMount) adapter.beforeMount(context);
      const mounted = adapter.mount(context);
      if (mounted) Object.assign(context, mounted);
    }
    this.finishOpen(adapter.type, context);
    if (existingKeys.has(this.sessionKey(pane))) context.groupId = null;
    if (adapter.afterOpen) adapter.afterOpen(context);
    return true;
  },

  dismiss(key, options = {}) {
    for (const pane of this.panes.keys()) {
      const state = this.get(pane);
      const matches = options.matches
        ? options.matches(pane)
        : state.contentKey === key;
      if (matches) this.showTerminal(pane, options);
    }
  },

  close(key, options = {}) {
    const adapter = this.adapter(key);
    if (!adapter?.close) return;
    if (adapter.requestClose && !options.confirmed)
      return adapter.requestClose(key);
    if (adapter.closeBeforeDismiss) adapter.close(key);
    if (adapter.dismiss)
      this.dismiss(
        key,
        typeof adapter.dismiss === "function"
          ? adapter.dismiss(key)
          : adapter.dismiss,
      );
    if (!adapter.closeBeforeDismiss) adapter.close(key);
    if (adapter.syncOnClose) syncUrlParams();
    if (adapter.dismiss) updateKbdBtn();
  },

  flushGroup(groupId) {
    const saves = [];
    for (const pane of this.panes.keys()) {
      const state = this.get(pane);
      if (_cachedSessionGroups[state.contentKey] !== groupId) continue;
      const adapter = this.adapter(state.contentKey);
      if (adapter?.beforeLeave)
        saves.push(
          adapter.beforeLeave({
            pane,
            state,
            frame: this.elements(pane).browser.querySelector("iframe"),
          }),
        );
    }
    return saves.length ? Promise.all(saves) : null;
  },

  inventory(data) {
    const sessions = [...this.sessionTypes.values()]
      .sort((a, b) => (a.sidebarOrder || 0) - (b.sidebarOrder || 0))
      .flatMap((adapter) =>
        adapter.sessions(data).map((session) => ({ ...session, adapter })),
      );
    const children = new Map();
    for (const session of sessions) {
      if (!session.parentKey) continue;
      if (!children.has(session.parentKey)) children.set(session.parentKey, []);
      children.get(session.parentKey).push(session);
    }
    return sessions
      .filter((session) => !session.parentKey)
      .flatMap((session) => [session, ...(children.get(session.key) || [])]);
  },

  sidebarItem(session) {
    const { adapter, key } = session;
    const view = adapter.sidebar(session);
    const item = document.createElement("div");
    item.className =
      "session-item" + (view.className ? " " + view.className : "");
    if (view.title) item.title = view.title;
    item.dataset.session = key;
    Object.assign(item.dataset, view.dataset || {});
    const label = document.createElement("span");
    bindSidebarButton(label);
    label.className =
      "session-name" + (view.labelClass ? " " + view.labelClass : "");
    if (view.icon) label.innerHTML = view.icon;
    let title;
    if (view.label) {
      const result = view.label();
      label.appendChild(result.element);
      title = result.title;
    } else {
      title = document.createTextNode(session.name);
      label.appendChild(title);
    }
    item.appendChild(label);
    const bindAction = (element, run) => {
      element.addEventListener("click", (event) => {
        event.stopPropagation();
        run();
      });
      element.addEventListener("touchstart", (event) =>
        event.stopPropagation(),
      );
      element.addEventListener("touchend", (event) => {
        event.stopPropagation();
        event.preventDefault();
        run();
      });
    };
    if (view.collapse) {
      const chevron = document.createElement("span");
      chevron.className =
        "parent-chevron" + (view.collapse.isCollapsed ? "" : " expanded");
      bindSidebarButton(chevron, `Toggle children of ${label.textContent}`);
      chevron.setAttribute("aria-expanded", String(!view.collapse.isCollapsed));
      chevron.innerHTML =
        '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><polyline points="3 2 7 5 3 8"/></svg>';
      bindAction(chevron, view.collapse.toggle);
      item.appendChild(chevron);
    }
    const close = adapter.close ? () => this.close(key) : null;
    if (close || view.button) {
      const button = document.createElement("button");
      button.className = "close-btn";
      button.innerHTML =
        view.button?.icon ||
        '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg>';
      if (view.closeLabel) {
        button.title = view.closeLabel;
        button.setAttribute("aria-label", view.closeLabel);
      }
      bindAction(button, view.button ? view.button.run : close);
      item.appendChild(button);
    }
    const rename = view.rename
      ? () => {
          const oldName = title.textContent;
          const input = document.createElement("input");
          input.className = "session-rename-input steering-inline-input";
          input.value = oldName;
          label.replaceWith(input);
          input.focus();
          input.select();
          let settled = false;
          const commit = () => {
            if (settled || !input.parentNode) return;
            settled = true;
            const name = input.value.trim();
            input.replaceWith(label);
            if (name && name !== oldName) {
              if (view.optimisticRename) title.textContent = name;
              view.rename(name);
            }
            updateSessionList(
              _cachedSessions,
              _cachedChatSessions,
              _cachedData,
            );
          };
          input.addEventListener("keydown", (event) => {
            event.stopPropagation();
            if (event.key === "Enter") {
              event.preventDefault();
              commit();
            }
            if (event.key === "Escape") {
              settled = true;
              input.replaceWith(label);
              updateSessionList(
                _cachedSessions,
                _cachedChatSessions,
                _cachedData,
              );
            }
          });
          input.addEventListener("blur", commit);
          input.addEventListener("click", (event) => event.stopPropagation());
        }
      : null;
    item.addEventListener("click", (event) =>
      this.select(key, event, item, rename),
    );
    this.bindContextMenu(item, (event, x, y) =>
      showSessionContextMenu(
        key,
        x,
        y,
        rename,
        close,
        view.sleep,
        view.clone,
        view.collapse,
      ),
    );
    if (view.draggable !== false) {
      makeSessionDraggable(item, key);
    }
    return item;
  },

  select(key, event, item, rename) {
    const adapter = this.adapter(key);
    if (
      adapter.selectInactiveOnly &&
      item.classList.contains("active") &&
      !item.classList.contains("search-result")
    ) {
      if (event.detail === 2 && rename) rename();
      return;
    }
    if (!adapter.skipSelectionHighlight) highlightSidebarItem(key);
    const existing =
      adapter.activateExisting &&
      this.contextIds().find((pane) => this.get(pane).contentKey === key);
    if (existing) setActiveTerminal(existing, true);
    else this.open(adapter.selectionKey ? adapter.selectionKey(key) : key);
    if (window.innerWidth <= 500)
      document.getElementById("sidebar").classList.remove("open");
  },

  restore(sessions = null) {
    if (
      window._urlParamsProcessed ||
      this.get(1).terminalSession ||
      this.get(1).surface === "browser"
    )
      return false;
    const params = new URLSearchParams(window.location.search);
    if (params.has("reference")) {
      if (sessions === null) return false;
      window._urlParamsProcessed = true;
      return sessionReferenceHost.restore();
    }
    if (params.has("layout")) return paneLayout.restore(params, sessions);
    const first = params.get("session");
    const second = params.get("session2");
    const available = (key) => {
      const adapter = this.adapter(key);
      return (
        adapter &&
        (!sessions || !adapter.requiresAvailable || sessions.includes(key))
      );
    };
    if (available(first)) this.open(first);
    else if (sessions?.length) {
      const saved = sessionStorage.getItem("fernando_session1");
      this.open(saved && sessions.includes(saved) ? saved : sessions[0]);
    } else if (!sessions && !first) openNewSessionModal();
    if (params.get("split") === "1") {
      if (!isSplit) toggleSplit();
      if (available(second)) this.open(second);
      const active = parseInt(params.get("active"));
      if (active === 1 || active === 2) setActiveTerminal(active, true);
      if (sessions) {
        const key = active === 1 ? first : second;
        if (key) highlightSidebarItem(key);
      } else refreshSidebarHighlights();
    }
    window._urlParamsProcessed = true;
    return true;
  },

  elements(id) {
    return {
      terminal: document.getElementById(`terminal${id}`),
      browser: document.getElementById(`browser${id}`),
      container: document.getElementById(`terminal${id}-container`),
    };
  },

  showBrowser(id, contentKey) {
    const state = this.get(id);
    const elements = this.elements(id);
    if (state.surface === "terminal" && state.terminalSession) {
      emitWithCsrf("detach_viewer", { terminal: id });
      _paneSession[id] = null;
    }
    if (state.contentKey !== contentKey) this.release(id);
    state.surface = "browser";
    state.contentKey = contentKey;
    elements.terminal.classList.add("hidden");
    elements.browser.classList.remove("hidden");
    state.terminalSession = null;
    return elements.browser;
  },

  release(id) {
    const key = this.get(id).contentKey;
    const adapter = this.adapter(key);
    if (adapter?.unmount)
      adapter.unmount({ pane: id, key, elements: this.elements(id) });
  },

  ready(key) {
    const adapter = this.adapter(key);
    if (!adapter?.ready)
      throw new Error("Session has no ready lifecycle: " + key);
    for (const pane of this.panes.keys()) {
      if (
        this.get(pane).surface !== "browser" ||
        this.get(pane).contentKey !== key
      )
        continue;
      if (
        adapter.firstReadyOnly &&
        this.elements(pane).browser.querySelector("iframe")
      )
        continue;
      adapter.ready({ pane, key, browser: this.elements(pane).browser });
    }
    refreshSidebarHighlights();
    syncUrlParams();
  },

  showTerminal(
    id,
    {
      clearContent = true,
      clearLocation = false,
      emptyBrowser = false,
      fit = false,
    } = {},
  ) {
    const state = this.get(id);
    const elements = this.elements(id);
    if (emptyBrowser) this.release(id);
    state.surface = "terminal";
    if (clearContent) state.contentKey = null;
    if (clearLocation) state.jupyterPath = null;
    elements.terminal.classList.remove("hidden");
    elements.browser.classList.add("hidden");
    if (emptyBrowser) elements.browser.innerHTML = "";
    if (fit) setTimeout(doFit, 100);
    this.updateTitle();
  },

  finishOpen(type, context) {
    const adapter = this.sessionTypes.get(type);
    if (adapter.surface === "terminal") {
      highlightSidebarItem(context.key);
      updatePaneBorders();
      if (context.entry.ready) context.entry.wterm.focus();
      setTimeout(doFit, 100);
      syncUrlParams();
      return;
    }
    refreshSidebarHighlights();
    updatePaneBorders();
    if (this.sessionTypes.get(type).controlsBeforeUrl) {
      updateKbdBtn();
      syncUrlParams();
    } else {
      syncUrlParams();
      updateKbdBtn();
    }
  },

  browserKey(id) {
    const key = this.get(id).contentKey;
    if (key) {
      for (const adapter of this.sessionTypes.values()) {
        if (adapter.ownsKey?.(key)) return key;
      }
      return "notebook:" + key;
    }
    const iframe = this.elements(id).browser.querySelector("iframe");
    if (iframe && iframe.src) {
      for (const adapter of this.sessionTypes.values()) {
        const detected = adapter.keyFromUrl?.(iframe.src);
        if (detected) return detected;
      }
    }
    return "desktop";
  },

  sessionKey(id) {
    const state = this.get(id);
    return state.surface === "browser"
      ? this.browserKey(id)
      : state.terminalSession;
  },

  locationKey(id) {
    const key = this.sessionKey(id);
    const adapter = this.adapter(key);
    return adapter?.serialize ? adapter.serialize(key, this.get(id)) : key;
  },

  updateTitle() {
    const override = sessionStorage.getItem("fernando_page_title");
    if (override !== null) {
      document.title = override;
      return;
    }
    const pane = paneLayout.ids()[0];
    const key = this.sessionKey(pane);
    const groupId = key && _cachedSessionGroups[key];
    const group =
      groupId && _cachedGroups.find((group) => group.id === groupId);
    const adapter = this.adapter(key);
    const session = adapter
      ?.sessions(
        {
          ..._cachedData,
          sessions: _cachedSessions,
          chat_sessions: _cachedChatSessions,
        },
        pane,
      )
      .find((session) => session.key === key);
    document.title = group?.name || session?.name || "Fernando";
  },

  setPageTitle(title) {
    sessionStorage.setItem("fernando_page_title", title);
    this.updateTitle();
  },

  isEmbedded(id, type) {
    if (this.get(id).surface !== "browser") return false;
    const iframe = this.elements(id).browser.querySelector("iframe");
    const adapter = this.sessionTypes.get(type);
    return adapter.urlFragment
      ? !!(iframe && iframe.src.includes(adapter.urlFragment))
      : adapter.matches(this.get(id).contentKey || "");
  },

  activeAdapter() {
    const state = this.get(activeTerminal);
    if (state.surface === "terminal") return this.sessionTypes.get("terminal");
    return [...this.sessionTypes.values()].find(
      (adapter) =>
        adapter.surface === "browser" &&
        this.isEmbedded(activeTerminal, adapter.type),
    );
  },

  context(id) {
    const state = this.get(id);
    if (state.surface === "terminal")
      return this.sessionTypes.get("terminal").context(state.terminalSession);
    if (state.contentKey) {
      for (const adapter of this.sessionTypes.values()) {
        if (adapter.ownsKey?.(state.contentKey))
          return adapter.context(state.contentKey, state);
      }
      return { type: "notebook", notebook: state.contentKey };
    }
    for (const adapter of this.sessionTypes.values()) {
      if (adapter.contextWithoutKey && this.isEmbedded(id, adapter.type))
        return adapter.context(null);
    }
    return { type: "browser" };
  },

  activate(termNum, direct) {
    if (direct) {
      _lastDirectPaneTouch = Date.now();
      _lastDirectPaneTarget = termNum;
    } else {
      if (
        Date.now() - _lastDirectPaneTouch < 2000 &&
        _lastDirectPaneTarget !== termNum
      )
        return;
    }
    activeTerminal = termNum;
    paneLayout.activate(termNum);
    if (direct && isSplit && !paneLayout.columnsEnabled) {
      setTimeout(() => {
        const container = document.getElementById(
          "terminal" + termNum + "-container",
        );
        const rect = container.getBoundingClientRect();
        window.scrollBy({ top: rect.top - 2, behavior: "smooth" });
      }, 300);
    }
    updateKbdBtn();
    updateMobileControls();
    syncUrlParams();
    broadcastPaneActive();
  },

  toggleSplit() {
    paneLayout.toggle();
  },

  iframePane(source) {
    for (const id of this.contextIds()) {
      const iframe = this.elements(id).browser.querySelector("iframe");
      if (iframe && iframe.contentWindow === source) return id;
    }
    return null;
  },

  post(pane, event, payload) {
    const frame = this.elements(pane).browser.querySelector("iframe");
    if (!frame?.contentWindow) return;
    frame.contentWindow.postMessage(
      { type: "fernando-pane", version: 1, event, payload },
      new URL(frame.src).origin,
    );
  },

  fullContext(requestingPane) {
    const context = { split: isSplit };
    const ids = this.visibleIds();
    for (const pane of ids) context["pane" + pane] = this.context(pane);
    const key = this.get(requestingPane).contentKey;
    const groupId = key && _cachedSessionGroups[key];
    const group =
      groupId && _cachedGroups.find((group) => group.id === groupId);
    if (group) {
      const sessions = this.inventory({
        ..._cachedData,
        sessions: _cachedSessions,
        chat_sessions: _cachedChatSessions,
      });
      context.group = {
        id: group.id,
        name: group.name,
        color: group.color,
        sessions: [],
      };
      const byKey = new Map(sessions.map((session) => [session.key, session]));
      for (const [key, id] of Object.entries(_cachedSessionGroups)) {
        const session = byKey.get(key);
        if (id === groupId && session)
          context.group.sessions.push(
            session.adapter.describeSession
              ? session.adapter.describeSession(session)
              : key,
          );
      }
    }
    return context;
  },

  layoutControls(pane) {
    if (!this.visibleIds().includes(pane)) return [];
    if (!isSplit) return [{ action: "split-rows", label: "Split top/bottom" }];
    const tree = paneLayout.tree;
    const row =
      tree.axis === "y"
        ? paneLayout.ids(tree.first).includes(pane)
          ? tree.first
          : tree.second
        : tree;
    return [
      { action: "unsplit", label: "Unsplit: keep selected pane" },
      ...(!Number.isInteger(row)
        ? [{ action: "close", label: "Close selected pane" }]
        : paneLayout.columnsEnabled
          ? [
              {
                action: "split-columns",
                label: "Split left/right",
                disabled: !paneLayout.canSplit(pane, "right"),
              },
            ]
          : []),
    ];
  },

  async layoutAction(pane, action) {
    const control = this.layoutControls(pane).find(
      (item) => item.action === action && !item.disabled,
    );
    if (!control) return;
    setActiveTerminal(pane, true);
    if (action === "split-columns") paneLayout.split(pane, "right");
    else if (action === "close") await paneLayout.close(pane);
    else this.toggleSplit();
  },

  adjacentPanes(pane) {
    const visible = this.visibleIds();
    if (!visible.includes(pane)) return {};
    const source = this.elements(pane).container.getBoundingClientRect();
    const candidates = visible
      .filter((id) => id !== pane)
      .map((id) => ({
        id,
        rect: this.elements(id).container.getBoundingClientRect(),
      }));
    const result = {};
    for (const direction of ["left", "right", "up", "down"]) {
      const horizontal = direction === "left" || direction === "right";
      const matches = candidates
        .map(({ id, rect }) => {
          const overlap = horizontal
            ? Math.min(source.bottom, rect.bottom) -
              Math.max(source.top, rect.top)
            : Math.min(source.right, rect.right) -
              Math.max(source.left, rect.left);
          const distance = {
            left: source.left - rect.right,
            right: rect.left - source.right,
            up: source.top - rect.bottom,
            down: rect.top - source.bottom,
          }[direction];
          return { id, overlap, distance };
        })
        .filter(
          (candidate) => candidate.overlap > 0 && candidate.distance >= -1,
        )
        .sort(
          (a, b) =>
            a.distance - b.distance || b.overlap - a.overlap || a.id - b.id,
        );
      if (matches.length) result[direction] = matches[0].id;
    }
    return result;
  },

  chatDirections(pane) {
    const adjacent = this.adjacentPanes(pane);
    return ["left", "right", "up", "down"].filter(
      (direction) =>
        adjacent[direction] || paneLayout.canCreateAdjacent(pane, direction),
    );
  },

  broadcastState() {
    this.updateTitle();
    if (typeof paneLayout !== "undefined") paneLayout.refreshControls();
    for (const pane of this.panes.keys()) {
      const key = this.get(pane).contentKey;
      const groupId = key && _cachedSessionGroups[key];
      const group =
        groupId && _cachedGroups.find((group) => group.id === groupId);
      this.post(pane, "state", {
        active: pane === activeTerminal,
        split: isSplit,
        group: group || null,
        chatDirections: this.chatDirections(pane),
        referenceTypes: [...this.sessionTypes.keys()],
      });
    }
  },

  receive(event) {
    const pane = this.iframePane(event.source);
    if (!pane) return;
    const frame = this.elements(pane).browser.querySelector("iframe");
    if (
      event.source !== frame.contentWindow ||
      event.origin !== new URL(frame.src).origin
    )
      return;
    const message = event.data;
    if (
      !message ||
      message.type !== "fernando-pane" ||
      message.version !== 1 ||
      typeof message.event !== "string"
    )
      return;
    if (
      message.event.startsWith("session-reference") &&
      this.get(pane).surface !== "browser"
    )
      return;
    const surface = this.adapter(this.sessionKey(pane));
    const adapter =
      surface?.type === "group" && frame.closest(".group-dashboard")
        ? this.sessionTypes.get("chat")
        : surface;
    if (message.event === "session-references") {
      sessionReferenceHost.resolve(pane, message.payload?.references);
    } else if (message.event === "session-reference-reveal") {
      Promise.resolve()
        .then(() =>
          sessionReferenceHost.reveal(message.payload?.reference, pane),
        )
        .catch((error) => showAlert(error.message));
    } else if (message.event === "session-reference-open") {
      const { reference, direction } = message.payload || {};
      if (!["left", "right", "up", "down"].includes(direction)) return;
      sessionReferenceHost
        .open(reference, pane, direction)
        .catch((error) => showAlert(error.message));
    } else if (message.event === "session-reference-drag-start") {
      sessionReferenceHost.drag(message.payload?.reference, pane);
    } else if (message.event === "session-reference-drag-end") {
      paneLayout.endDrag();
    } else if (message.event === "chat-references") {
      chatReferenceSidebar.resolve(pane, message.payload?.ids);
    } else if (message.event === "chat-reveal" && adapter?.type === "chat") {
      chatReferenceSidebar.reveal(message.payload?.id);
    } else if (
      message.event === "chat-open-direction" &&
      adapter?.type === "chat"
    ) {
      const { id, direction } = message.payload || {};
      if (
        typeof id !== "string" ||
        !/^[a-f0-9]{8}$/.test(id) ||
        !["left", "right", "up", "down"].includes(direction)
      )
        return;
      const target = this.adjacentPanes(pane)[direction];
      chatReferenceSidebar.clear();
      if (!target) {
        paneLayout.createAdjacent(pane, direction, "chat:" + id);
        return;
      }
      setActiveTerminal(target, true);
      this.open("chat:" + id);
    } else if (
      message.event === "chat-drag-start" &&
      adapter?.type === "chat"
    ) {
      const id = message.payload?.id;
      if (typeof id !== "string" || !/^[a-f0-9]{8}$/.test(id)) return;
      chatReferenceSidebar.clear();
      paneLayout.endDrag();
      paneLayout.startDrag("chat:" + id);
    } else if (message.event === "chat-drag-end" && adapter?.type === "chat") {
      paneLayout.endDrag();
    } else if (message.event === "layout-action") {
      if (adapter?.type !== "chat") return;
      this.layoutAction(pane, message.payload?.action).catch((error) =>
        showAlert(error.message),
      );
    } else if (message.event === "repositories") {
      openRepositories();
    } else if (
      message.event === "ready" ||
      message.event === "context-request"
    ) {
      this.post(pane, "context", this.fullContext(pane));
      this.broadcastState();
    } else if (message.event === "activate") {
      document.dispatchEvent(new Event("pane-interaction"));
      if (this.get(pane).surface !== "browser") return;
      setActiveTerminal(pane, true);
      if (adapter?.dismissSidebarOnActivate && window.innerWidth <= 500)
        document.getElementById("sidebar").classList.remove("open");
    } else if (message.event === "navigate" && adapter?.navigate) {
      const location = message.payload;
      if (
        !location ||
        typeof location.name !== "string" ||
        !location.name ||
        typeof location.path !== "string"
      )
        return;
      const update = adapter.navigate(pane, location);
      if (update && typeof update.location === "string") {
        this.get(pane).location = update.location;
        syncUrlParams();
      }
    }
  },

  installBridge() {
    window.addEventListener("message", this.receive.bind(this));
  },

  isIOS() {
    return (
      /iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
    );
  },

  viewForElement(element) {
    let node = element;
    while (node && node.isConnected) {
      const root = node.getRootNode();
      if (root === document) {
        for (const pane of this.panes.keys()) {
          const elements = this.elements(pane);
          for (const surface of ["terminal", "browser"]) {
            if (elements[surface].contains(node)) return { pane, surface };
          }
        }
        return null;
      }
      if (root.host) {
        node = root.host;
      } else {
        const frame = root.defaultView?.frameElement;
        if (!frame || frame.contentDocument !== root) return null;
        node = frame;
      }
    }
    return null;
  },

  activeInput(doc) {
    let element = doc.activeElement;
    while (element?.shadowRoot?.activeElement)
      element = element.shadowRoot.activeElement;
    if (!element || element.disabled || element.readOnly) return null;
    if (element.tagName === "TEXTAREA" || element.isContentEditable)
      return element;
    if (
      element.tagName === "INPUT" &&
      ["text", "search", "url", "tel", "email", "password", "number"].includes(
        element.type,
      )
    )
      return element;
    return null;
  },

  preserveInputFocus(input) {
    if (!this.isIOS() || !isSplit) return;
    const view = this.viewForElement(input);
    if (
      !view ||
      view.pane !== this.visibleIds()[0] ||
      this.get(view.pane).surface !== view.surface
    )
      return;
    if (this.activeInput(input.ownerDocument) !== input) return;
    input.focus({ preventScroll: true });
  },

  bindFocusFrame(frame) {
    if (!this.viewForElement(frame)) return;
    const doc = frame.contentDocument;
    if (doc) this.bindFocusDocument(doc);
  },

  bindFocusDocument(doc) {
    if (this.focusDocuments.has(doc)) return;
    this.focusDocuments.add(doc);
    let tap = null;
    doc.addEventListener(
      "touchstart",
      (event) => {
        tap = null;
        if (event.touches.length !== 1) return;
        const view = this.viewForElement(event.composedPath()[0]);
        if (!view || this.get(view.pane).surface !== view.surface) return;
        const adapter = this.adapter(this.sessionKey(view.pane));
        if (!adapter?.focusOnTap) return;
        const touch = event.touches[0];
        tap = {
          view,
          adapter,
          key: this.sessionKey(view.pane),
          x: touch.clientX,
          y: touch.clientY,
          at: event.timeStamp,
        };
      },
      { capture: true, passive: true },
    );
    doc.addEventListener(
      "touchmove",
      (event) => {
        if (!tap) return;
        const touch = event.touches[0];
        if (
          event.touches.length !== 1 ||
          Math.hypot(touch.clientX - tap.x, touch.clientY - tap.y) > 8
        )
          tap = null;
      },
      { capture: true, passive: true },
    );
    doc.addEventListener(
      "touchcancel",
      () => {
        tap = null;
      },
      { capture: true, passive: true },
    );
    doc.addEventListener(
      "touchend",
      (event) => {
        const completed = tap;
        tap = null;
        if (
          !completed ||
          event.touches.length ||
          event.timeStamp - completed.at >= 500
        )
          return;
        const view = this.viewForElement(event.composedPath()[0]);
        if (
          !view ||
          view.pane !== completed.view.pane ||
          view.surface !== completed.view.surface
        )
          return;
        if (
          this.get(view.pane).surface !== view.surface ||
          this.sessionKey(view.pane) !== completed.key
        )
          return;
        if (doc.getSelection()?.isCollapsed === false) return;
        completed.adapter.focusOnTap(view.pane);
      },
      { capture: true, passive: true },
    );
    let gesture = false;
    let focusedDuringGesture = null;
    doc.addEventListener(
      "pointerdown",
      () => {
        gesture = true;
        focusedDuringGesture = null;
      },
      { capture: true, passive: true },
    );
    doc.addEventListener(
      "pointercancel",
      () => {
        gesture = false;
        focusedDuringGesture = null;
      },
      { capture: true, passive: true },
    );
    doc.addEventListener(
      "focusin",
      () => {
        if (gesture) focusedDuringGesture = this.activeInput(doc);
      },
      true,
    );
    doc.addEventListener("click", (event) => {
      const input = this.activeInput(doc);
      const target = event.composedPath()[0];
      const newlyFocused = gesture && focusedDuringGesture === input;
      gesture = false;
      focusedDuringGesture = null;
      if (input && (input.contains(target) || newlyFocused))
        this.preserveInputFocus(input);
    });
    doc.addEventListener(
      "load",
      (event) => {
        if (event.target.tagName === "IFRAME")
          this.bindFocusFrame(event.target);
      },
      true,
    );
    for (const frame of doc.querySelectorAll("iframe"))
      this.bindFocusFrame(frame);
  },

  installFocusPolicy() {
    if (this.isIOS()) this.bindFocusDocument(document);
  },

  bindContextMenu(item, showMenu) {
    let touching = false;
    item.addEventListener("contextmenu", function (e) {
      e.preventDefault();
      if (!touching && e.pointerType !== "touch")
        showMenu(e, e.clientX, e.clientY);
    });
    item.addEventListener(
      "touchstart",
      (event) => {
        if (
          touching ||
          event.touches.length !== 1 ||
          event.target.closest(
            ".group-color-dot,button,input,textarea,.parent-chevron",
          )
        )
          return;
        touching = true;
        const draggable = item.draggable;
        item.draggable = false;
        const start = event.touches[0];
        const controller = new AbortController();
        const options = {
          signal: controller.signal,
          passive: false,
          capture: true,
        };
        let held = false,
          drag;
        const timer = setTimeout(() => {
          if (!item.isConnected) return;
          held = true;
          if (draggable) item.classList.add("sidebar-lift");
          showMenu(event, start.clientX, start.clientY);
        }, 500);
        function finish(e) {
          clearTimeout(timer);
          controller.abort();
          touching = false;
          item.draggable = draggable;
          item.classList.remove("sidebar-lift");
          if (held && e.cancelable) e.preventDefault();
          if (held && e.type !== "touchend") dismissContextMenus();
          if (drag) drag.finish(e.type === "touchend");
        }
        window.addEventListener(
          "touchmove",
          (e) => {
            const point = e.touches[0];
            if (held && e.cancelable) e.preventDefault();
            if (
              !drag &&
              Math.hypot(
                point.clientX - start.clientX,
                point.clientY - start.clientY,
              ) < 12
            )
              return;
            if (!held) return finish(e);
            if (!draggable) return;
            if (!drag) {
              dismissContextMenus();
              drag = startSidebarTouchDrag(item, start);
            }
            drag.move(point);
          },
          options,
        );
        for (const type of ["touchend", "touchcancel", "touchstart", "blur"])
          window.addEventListener(type, finish, {
            ...options,
            capture: type !== "blur",
          });
      },
      { passive: true },
    );
  },
};

function setActiveTerminal(termNum, direct) {
  paneController.activate(termNum, direct);
  updatePaneBorders();
  refreshSidebarHighlights();
}

function toggleSplit() {
  paneController.toggleSplit();
}
