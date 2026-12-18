const chatReferenceSidebar = (() => {
  const requests = new Map();
  let archived = null;
  let loading = false;
  let pendingReveal = null;
  let highlighted = null;
  let highlightTimeout;
  let timeout;
  const validId = (id) => typeof id === "string" && /^[a-f0-9]{8}$/.test(id);
  const activeChat = (id) => _cachedChatSessions.find((chat) => chat.id === id);
  const archiveChat = (id) => archived?.sessions.find((chat) => chat.id === id);
  const requestArchive = () => {
    if (loading) return;
    loading = true;
    emitWithCsrf("acp_list_archived");
    timeout = setTimeout(() => {
      loading = false;
      if (pendingReveal) {
        pendingReveal = null;
        showAlert(
          "Could not load archived chats. Click the reference to try again.",
        );
      }
    }, 15000);
  };
  const describe = (id) => {
    const active = activeChat(id);
    const chat = active || archiveChat(id);
    const key = chat?.job_id ? "job:" + chat.job_id : "chat:" + id;
    const groupId = active
      ? _cachedData.session_groups?.[key]
      : archived?.session_groups?.[key];
    const group =
      (_cachedData.groups || []).find((group) => group.id === groupId) ||
      archived?.groups?.find((group) => group.id === groupId);
    return {
      id,
      name: chat?.name || null,
      color: group?.color || null,
      icon: chatSidebarDescriptor({ ...chat, key: "chat:" + id }).icon,
    };
  };
  const publish = () => {
    const badge = document.querySelector(
      "#repositoryDialog [data-request-chat]",
    );
    if (badge) renderRequester(badge);
    for (const [pane, request] of requests) {
      if (
        paneController.elements(pane).browser?.querySelector("iframe")
          ?.contentWindow !== request.source
      ) {
        requests.delete(pane);
        continue;
      }
      paneController.post(
        pane,
        "chat-references",
        [...request.ids].map(describe),
      );
    }
  };
  function renderRequester(badge) {
    const id = badge.dataset.requestChat;
    const target = SessionReferenceTarget.parse("chat:" + id);
    const entry = describe(id);
    SessionReferences.renderLabel(badge, target, entry);
    badge.title = target.reference;
  }
  const mark = () => {
    document
      .querySelectorAll("#sessionList .chat-reference-target")
      .forEach((row) => {
        if (row.dataset.session !== highlighted)
          row.classList.remove("chat-reference-target");
      });
    if (!highlighted) return null;
    const row = [
      ...document.querySelectorAll("#sessionList [data-session]"),
    ].find((row) => row.dataset.session === highlighted);
    row?.classList.add("chat-reference-target");
    return row;
  };
  const clear = () => {
    clearTimeout(highlightTimeout);
    highlighted = null;
    mark();
  };
  const show = (chat, isArchived) => {
    pendingReveal = null;
    document.getElementById("archiveSearch").value = "";
    filterArchived();
    if (isArchived) {
      document.getElementById("includeArchivedSubagents").checked = true;
      switchToArchived();
      renderArchivedChats(archived);
    } else {
      const collapsed = getCollapsedParents();
      const seen = new Set();
      for (
        let current = chat;
        current && !seen.has(current.id);
        current = activeChat(current.parent_id)
      ) {
        seen.add(current.id);
        collapsed.delete(current.id);
        if (current.parent_id) collapsed.delete(current.parent_id);
        if (current.job_id) collapsed.delete("job:" + current.job_id);
      }
      setCollapsedParents(collapsed);
      switchToActive();
      updateSessionList(_cachedSessions, _cachedChatSessions, _cachedData);
    }
    revealRow("chat:" + chat.id, isArchived);
  };
  const revealRow = (key, isArchived = false) => {
    filterArchivedEntries("");
    highlighted = key;
    clearTimeout(highlightTimeout);
    highlightTimeout = setTimeout(clear, 5000);
    const row = mark();
    if (!row) {
      showAlert("The session could not be located in the sidebar.");
      return;
    }
    for (
      let group = row.closest(".group-wrapper");
      group;
      group = group.parentElement.closest(".group-wrapper")
    ) {
      group.querySelector(".group-body").classList.add("expanded");
      group.querySelector(".group-chevron").classList.add("expanded");
      if (isArchived) expandedArchivedGroups.add(group.dataset.groupId);
      else {
        const collapsed = getCollapsedGroups();
        collapsed.delete(group.dataset.groupId);
        setCollapsedGroups(collapsed);
      }
    }
    document.getElementById("sidebar").classList.add("open");
    requestAnimationFrame(() => {
      const target = mark();
      if (!target) return;
      target.scrollIntoView({ block: "center", behavior: "instant" });
      target.tabIndex = -1;
      target.focus({ preventScroll: true });
    });
  };
  const receiveArchive = (data) => {
    clearTimeout(timeout);
    loading = false;
    archived = { ...data, sessions: data.sessions || [] };
    publish();
    if (!pendingReveal) return;
    const id = pendingReveal;
    pendingReveal = null;
    const active = activeChat(id);
    const chat = active || archiveChat(id);
    if (chat) show(chat, !active);
    else showAlert("Chat " + id + " was not found. It may have been deleted.");
  };
  socket.on("acp_archived_list", receiveArchive);
  socket.on("sessions_list", (data) => {
    if (data.archived_sessions)
      receiveArchive({
        sessions: data.archived_sessions,
        groups: data.archived_groups,
        session_groups: data.session_groups,
      });
    else publish();
  });
  socket.on("connected", () => {
    if (requests.size) requestArchive();
  });
  new MutationObserver(mark).observe(document.getElementById("sessionList"), {
    childList: true,
    subtree: true,
  });
  document.addEventListener("pointerdown", clear, true);
  document.addEventListener("keydown", clear, true);
  document.addEventListener("pane-interaction", clear);
  return {
    clear,
    requester(id) {
      if (!validId(id)) return "Unknown chat";
      const badge = document.createElement("span");
      badge.className = "chat-reference";
      badge.dataset.requestChat = id;
      renderRequester(badge);
      if (!activeChat(id) && !archived) requestArchive();
      return badge;
    },
    revealSession(key) {
      document.getElementById("archiveSearch").value = "";
      filterArchived();
      switchToActive();
      updateSessionList(_cachedSessions, _cachedChatSessions, _cachedData);
      revealRow(key);
    },
    resolve(pane, ids) {
      if (!Array.isArray(ids) || ids.length > 256 || !ids.every(validId))
        return;
      const source = paneController
        .elements(pane)
        .browser.querySelector("iframe").contentWindow;
      if (requests.get(pane)?.source !== source)
        requests.set(pane, { source, ids: new Set() });
      for (const id of ids) requests.get(pane).ids.add(id);
      publish();
      if (!archived) requestArchive();
    },
    reveal(id) {
      if (!validId(id)) return;
      const active = activeChat(id);
      if (active) show(active, false);
      else {
        pendingReveal = id;
        requestArchive();
      }
    },
  };
})();
