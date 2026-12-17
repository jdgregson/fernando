const sessionReferenceHost = (() => {
  const requests = new Map();
  const operations = new Map();
  const sourceGroup = (pane) => {
    const key = paneController.sessionKey(pane);
    const session = paneController
      .inventory({
        ..._cachedData,
        sessions: _cachedSessions,
        chat_sessions: _cachedChatSessions,
      })
      .find((session) => session.key === key);
    return _cachedSessionGroups[session?.groupKey || key] || null;
  };
  const describe = (reference) => {
    const target = SessionReferenceTarget.parse(reference);
    if (!target) return null;
    const inventory = paneController.inventory({
      ..._cachedData,
      sessions: _cachedSessions,
      chat_sessions: _cachedChatSessions,
    });
    const key =
      target.type === "session"
        ? target.value
        : target.type === "terminal" || target.type === "desktop"
          ? target.value
          : target.type + ":" + target.value;
    const session = inventory.find((session) => session.key === key);
    const adapter =
      target.type === "session"
        ? paneController.adapter(key)
        : paneController.sessionTypes.get(target.type);
    if (!adapter) return null;
    const value =
      target.type === "session"
        ? key.slice(key.indexOf(":") + 1)
        : target.value;
    const resolved =
      target.type === "session" && session
        ? { key, name: session.name }
        : adapter.reference
          ? adapter.reference(value, session)
          : session && { key, name: session.name };
    if (!resolved) return null;
    const groupId = _cachedSessionGroups[session?.groupKey || resolved.key];
    const group = _cachedGroups.find((group) => group.id === groupId);
    return {
      reference,
      type: adapter.type,
      ...resolved,
      icon:
        adapter.referenceIcon ||
        adapter.sidebar(
          session || {
            key: resolved.key,
            name: resolved.name,
            path: resolved.path,
          },
        ).icon ||
        "",
      color: group?.color || null,
    };
  };
  const publish = () => {
    for (const [pane, request] of requests) {
      if (
        !paneController.panes.has(pane) ||
        paneController.elements(pane).browser?.querySelector("iframe")
          ?.contentWindow !== request.source
      ) {
        requests.delete(pane);
        continue;
      }
      paneController.post(
        pane,
        "session-references",
        [...request.references].map((reference) => {
          const target = SessionReferenceTarget.parse(reference);
          const adapter =
            target.type === "session"
              ? paneController.adapter(target.value)
              : paneController.sessionTypes.get(target.type);
          return (
            describe(reference) || {
              reference,
              name: "Unavailable reference",
              type: adapter?.type || target.type,
              icon: adapter?.referenceIcon || "",
            }
          );
        }),
      );
    }
  };
  const open = async (
    reference,
    pane,
    direction = null,
    sourceGroupId = undefined,
  ) => {
    const target = describe(reference);
    if (!target) throw new Error("This reference is unavailable: " + reference);
    if (!paneController.visibleIds().includes(pane)) return false;
    if (
      direction &&
      !paneController.adjacentPanes(pane)[direction] &&
      !paneLayout.canCreateAdjacent(pane, direction)
    )
      return false;
    const operation = Symbol();
    operations.set(pane, operation);
    const state = paneController.get(pane);
    const openRequest = state.openRequest;
    const adapter = paneController.sessionTypes.get(target.type);
    const groupId =
      sourceGroupId === undefined ? sourceGroup(pane) : sourceGroupId;
    const key = adapter.resolveReference
      ? await adapter.resolveReference(target, { pane, groupId })
      : target.key;
    if (
      operations.get(pane) !== operation ||
      !paneController.visibleIds().includes(pane) ||
      state.openRequest !== openRequest
    )
      return false;
    chatReferenceSidebar.clear();
    if (direction) {
      const adjacent = paneController.adjacentPanes(pane)[direction];
      if (!adjacent)
        return paneLayout.createAdjacent(pane, direction, key, () =>
          paneController.open(key, { groupId }),
        );
      pane = adjacent;
    }
    setActiveTerminal(pane, true);
    if (paneController.locationKey(pane) === key) return true;
    if (target.type === "desktop" && paneController.isEmbedded(pane, "desktop"))
      return true;
    return paneController.open(key, { groupId });
  };
  socket.on("sessions_list", () => queueMicrotask(publish));
  return {
    describe,
    open,
    resolve(pane, references) {
      if (
        !Array.isArray(references) ||
        references.length > 256 ||
        !references.every((reference) =>
          SessionReferenceTarget.parse(reference),
        )
      )
        return;
      const source = paneController
        .elements(pane)
        .browser.querySelector("iframe").contentWindow;
      if (requests.get(pane)?.source !== source)
        requests.set(pane, { source, references: new Set() });
      const request = requests.get(pane);
      for (const reference of references) {
        if (request.references.size >= 4096) break;
        request.references.add(reference);
      }
      publish();
    },
    reveal(reference, pane) {
      const parsed = SessionReferenceTarget.parse(reference);
      if (parsed?.type === "chat")
        return chatReferenceSidebar.reveal(parsed.value);
      const target = describe(reference);
      if (!target)
        throw new Error("This reference is unavailable: " + reference);
      if (target.key?.startsWith("chat:"))
        return chatReferenceSidebar.reveal(target.key.slice(5));
      if (target.resource) return open(reference, pane);
      chatReferenceSidebar.revealSession(target.key);
    },
    drag(reference, sourcePane) {
      if (!describe(reference)) {
        showAlert(
          "This reference is unavailable: " +
            reference +
            ". The session may have been closed or renamed.",
        );
        return;
      }
      chatReferenceSidebar.clear();
      paneLayout.endDrag();
      const groupId = sourceGroup(sourcePane);
      paneLayout.startDrag(
        reference,
        (pane) =>
          open(reference, pane, null, groupId).catch((error) =>
            showAlert(error.message),
          ),
        "application/x-session-reference",
      );
    },
    restore() {
      const reference = new URLSearchParams(window.location.search).get(
        "reference",
      );
      if (!reference) return false;
      open(reference, activeTerminal).catch((error) =>
        showAlert(error.message),
      );
      return true;
    },
  };
})();
