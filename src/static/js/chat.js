function createChatSession(profile_id, model) {
  const groupId =
    typeof getNewSessionGroupId === "function"
      ? getNewSessionGroupId()
      : getActivePaneGroupId();
  closeNewSessionModal();
  emitWithCsrf("acp_create", { group_id: groupId, profile_id, model });
}

socket.on("acp_created", (data) => {
  openChatPane(data.session_id);
});

function openChatPane(chatId) {
  return paneController.open("chat:" + chatId);
}

function openConversationSearchResult(chatId) {
  openChatPane(chatId);
  if (window.innerWidth <= 500)
    document.getElementById("sidebar").classList.remove("open");
}

function mountChat({ key, browser }) {
  const chatId = key.slice(5);
  const hit = conversationSearchMatches.get(key);
  const destination = new URL("/chat/" + chatId, window.location.origin);
  destination.searchParams.set("api_key", window.FERNANDO_API_KEY);
  if (document.getElementById("archiveSearch").value.trim() && hit) {
    const location = new URLSearchParams();
    if (Number.isSafeInteger(hit.event_index)) {
      location.set("search-event", hit.event_index);
      location.set("search-source", hit.source || "");
      location.set("search-text", hit.match_text || "");
    } else if (
      Number.isSafeInteger(hit.turn_index) &&
      ["user", "assistant"].includes(hit.role)
    ) {
      location.set("search-turn", hit.turn_index);
      location.set("search-role", hit.role);
    }
    if (location.size) {
      location.set(
        "search-query",
        document.getElementById("archiveSearch").value.trim(),
      );
      location.set("search-scope", showArchived ? "archived" : "active");
      location.set("search-request", ++conversationSearchNavigation);
      destination.hash = location.toString();
    }
  }
  const existing = browser.querySelector("iframe");
  if (!existing || !existing.src.includes("/chat/" + chatId)) {
    browser.innerHTML = "";
    const iframe = document.createElement("iframe");
    iframe.src = destination.href;
    iframe.style.cssText = "width:100%;height:100%;border:none";
    browser.appendChild(iframe);
  } else if (destination.hash) {
    existing.src = destination.href;
  }
}

function closeChatSession(chatId) {
  return paneController.close("chat:" + chatId);
}

let showArchived = false;
const expandedArchivedGroups = new Set();
let conversationSearchRequest = 0;
let conversationSearchNavigation = 0;
let conversationSearchMatches = new Map();
let conversationSearchProgress = {};
let conversationSearchCount = 0;
function parseConversationQuery(query) {
  const tokens = query.match(/"[^"]*"|“[^”]*”|\S+/gu) || [];
  const groups = tokens
    .filter((token) => token.startsWith("group:"))
    .map((token) => token.slice(6));
  const exclusions = ["-text", "-tools", "-agent", "-user"];
  const times = tokens.filter((token) => /^(before|after):/.test(token));
  return {
    text: tokens
      .filter(
        (token) =>
          !token.startsWith("group:") &&
          !exclusions.includes(token) &&
          !times.includes(token),
      )
      .join(" "),
    group: groups[0] || null,
    excluded: exclusions.filter((token) => tokens.includes(token)),
    times,
  };
}
function searchConversationGroup(groupId) {
  const input = document.getElementById("archiveSearch");
  const parsed = parseConversationQuery(input.value);
  input.value = [
    "group:" + groupId,
    parsed.text,
    ...parsed.excluded,
    ...parsed.times,
  ]
    .filter(Boolean)
    .join(" ");
  filterArchived();
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}
function updateConversationSearchStatus() {
  const query = document.getElementById("archiveSearch").value.trim();
  const parsed = parseConversationQuery(query);
  const exact = /^"[^"]+"$|^“[^”]+”$/u.test(parsed.text);
  let text =
    conversationSearchCount +
    (exact ? " exact matches in " : " matches in ") +
    (showArchived ? "archived" : "active");
  if (parsed.group) text += " · group:" + parsed.group;
  if (parsed.excluded.length) text += " · " + parsed.excluded.join(" ");
  if (parsed.times.length) text += " · " + parsed.times.join(" ");
  const progress = conversationSearchProgress;
  if (
    progress.state === "searching" ||
    progress.state === "semantic" ||
    progress.state === "complete"
  ) {
    text +=
      " · " +
      (progress.completed ?? 0) +
      "/" +
      (progress.total ?? "?") +
      " searched";
    if (progress.state === "semantic") text += " · semantic search running";
  }
  if (progress.error) text += " · " + progress.error;
  if (progress.warning) text += " · " + progress.warning;
  document.getElementById("conversationSearchStatus").textContent =
    text + " · Esc to clear";
}
function clearConversationSearch() {
  document.getElementById("archiveSearch").value = "";
  filterArchived();
  document.getElementById("archiveSearch").focus();
}
function openConversationSearchHelp() {
  const modal = document.getElementById("conversationSearchHelpModal");
  if (!modal.dataset.bound) {
    bindModalBackdrop(modal, closeConversationSearchHelp);
    modal.dataset.bound = "true";
  }
  modal.classList.add("open");
  document.getElementById("conversationSearchHelpClose").focus();
}
function closeConversationSearchHelp() {
  document
    .getElementById("conversationSearchHelpModal")
    .classList.remove("open");
  document.getElementById("conversationSearchHelp").focus();
}
function highlightSearchText(element, text, query) {
  element.replaceChildren();
  const quoted = query.match(/^"([^"]+)"$|^“([^”]+)”$/u);
  const tokens = quoted
    ? [quoted[1] || quoted[2]]
    : query.toLocaleLowerCase().match(/[\p{L}\p{N}_]+/gu) || [];
  const lower = quoted ? text : text.toLocaleLowerCase();
  let start = 0;
  while (start < text.length) {
    const matches = tokens
      .map((token) => ({
        index: lower.indexOf(token, start),
        length: token.length,
      }))
      .filter((match) => match.index >= 0)
      .sort((a, b) => a.index - b.index || b.length - a.length);
    if (!matches.length) {
      element.append(document.createTextNode(text.slice(start)));
      break;
    }
    const match = matches[0];
    element.append(document.createTextNode(text.slice(start, match.index)));
    const mark = document.createElement("mark");
    mark.textContent = text.slice(match.index, match.index + match.length);
    element.append(mark);
    start = match.index + match.length;
  }
}
function switchToActive() {
  if (!showArchived) return;
  showArchived = false;
  document.getElementById("archiveSubagentFilter").hidden = true;
  document.getElementById("switchLabelActive").classList.add("active");
  document.getElementById("switchLabelArchived").classList.remove("active");
  const search = document.getElementById("archiveSearch");
  search.placeholder = "Search active conversations…";
  document
    .querySelectorAll("#sessionList > .session-item:not(.archived-item)")
    .forEach((el) => (el.style.display = ""));
  document
    .querySelectorAll("#sessionList > .group-wrapper:not(.archived-group)")
    .forEach((el) => (el.style.display = ""));
  document
    .querySelectorAll("#sessionList > .new-group-btn")
    .forEach((el) => (el.style.display = ""));
  const archive = document.createDocumentFragment();
  document
    .querySelectorAll(
      "#sessionList > .archived-item, #sessionList > .archived-group",
    )
    .forEach((el) => archive.appendChild(el));
  renderArchivedChats.saved = archive;
  if (_cachedData)
    updateSessionList(_cachedSessions, _cachedChatSessions, _cachedData);
  filterArchived();
}
function switchToArchived() {
  if (showArchived) return;
  showArchived = true;
  document.getElementById("archiveSubagentFilter").hidden = false;
  document.getElementById("switchLabelActive").classList.remove("active");
  document.getElementById("switchLabelArchived").classList.add("active");
  const search = document.getElementById("archiveSearch");
  search.placeholder = "Search archived conversations…";
  document
    .querySelectorAll("#sessionList > .session-item:not(.archived-item)")
    .forEach((el) => (el.style.display = "none"));
  document
    .querySelectorAll("#sessionList > .group-wrapper")
    .forEach((el) => (el.style.display = "none"));
  document
    .querySelectorAll("#sessionList > .new-group-btn")
    .forEach((el) => (el.style.display = "none"));
  if (renderArchivedChats.saved)
    document
      .getElementById("sessionList")
      .appendChild(renderArchivedChats.saved);
  filterArchived();
  emitWithCsrf("acp_list_archived");
}
function filterArchived() {
  const q = document.getElementById("archiveSearch").value.trim();
  clearTimeout(filterArchived._timer);
  const requestId = ++conversationSearchRequest;
  emitWithCsrf("acp_cancel_conversation_search", { request_id: requestId });
  conversationSearchMatches = new Map();
  conversationSearchProgress = q ? { state: "searching" } : {};
  const wasSearching = document
    .getElementById("conversationSearch")
    .classList.contains("searching");
  document
    .getElementById("conversationSearch")
    .classList.toggle("searching", !!q);
  document.getElementById("clearConversationSearch").hidden = !q;
  document.getElementById("conversationSearchStatus").hidden = !q;
  if (
    wasSearching !== !!q &&
    !showArchived &&
    typeof _cachedData !== "undefined" &&
    _cachedData
  )
    updateSessionList(_cachedSessions, _cachedChatSessions, _cachedData);
  filterArchivedEntries(q);
  if (!q) {
    return;
  }
  filterArchived._timer = setTimeout(() => {
    const preferred =
      typeof paneController !== "undefined"
        ? paneController.get(1)?.contentKey?.replace(/^chat:/, "")
        : null;
    emitWithCsrf("acp_search_conversations", {
      query: q,
      scope: showArchived ? "archived" : "active",
      request_id: requestId,
      preferred,
    });
  }, 300);
}

function filterArchivedEntries(query) {
  const parsed = parseConversationQuery(query);
  const quoted = parsed.text.match(/^"([^"]+)"$|^“([^”]+)”$/u);
  const q = quoted ? quoted[1] || quoted[2] : parsed.text.toLowerCase();
  let count = 0;
  const ranges = [];
  document
    .querySelectorAll(
      showArchived
        ? ".archived-item"
        : "#sessionList .session-item:not(.archived-item)",
    )
    .forEach((item) => {
      const group = item.closest(".group-wrapper");
      const groupMatch =
        !quoted &&
        group &&
        group
          .querySelector(".group-name")
          .textContent.toLowerCase()
          .includes(q);
      const name = item.querySelector(".session-name");
      if (!name) return;
      const hit = conversationSearchMatches.get(item.dataset.session);
      const groupId = group?.dataset.groupId || "__ungrouped__";
      const inGroup = !parsed.group || parsed.group === groupId;
      const includeSubagent =
        !showArchived ||
        item.dataset.subagent !== "true" ||
        document.getElementById("includeArchivedSubagents").checked ||
        !!query.trim();
      const matched =
        includeSubagent &&
        inGroup &&
        (parsed.times.length || parsed.excluded.length
          ? !!hit
          : !q ||
            groupMatch ||
            (quoted
              ? name.textContent
              : name.textContent.toLowerCase()
            ).includes(q) ||
            hit);
      item.style.display = matched ? "" : "none";
      if (matched && item.dataset.session?.startsWith("chat:")) count++;
      if (q) {
        const walker = document.createTreeWalker(name, NodeFilter.SHOW_TEXT);
        let node;
        while ((node = walker.nextNode())) {
          const tokens = quoted ? [q] : q.match(/[\p{L}\p{N}_]+/gu) || [];
          for (const token of tokens) {
            const searchable = quoted
              ? node.textContent
              : node.textContent.toLowerCase();
            let offset = searchable.indexOf(token);
            while (offset >= 0) {
              const range = document.createRange();
              range.setStart(node, offset);
              range.setEnd(node, offset + token.length);
              ranges.push(range);
              offset = searchable.indexOf(token, offset + token.length);
            }
          }
        }
      }
      const existingPreview = item.querySelector(
        ".conversation-search-preview",
      );
      if (
        existingPreview &&
        (!q || !matched || existingPreview.dataset.snippet !== hit?.snippet)
      )
        existingPreview.remove();
      item.classList.toggle("search-result", !!q && !!matched);
      if (
        q &&
        matched &&
        hit?.snippet &&
        !item.querySelector(".conversation-search-preview")
      ) {
        const preview = document.createElement("div");
        preview.className = "conversation-search-preview";
        preview.title = hit.match + " — open matching entry";
        preview.tabIndex = 0;
        preview.setAttribute("role", "button");
        preview.setAttribute(
          "aria-label",
          "Open matching " + hit.match.toLowerCase(),
        );
        preview.onclick = (event) => {
          event.stopPropagation();
          openConversationSearchResult(item.dataset.session.slice(5));
        };
        preview.onkeydown = (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            event.stopPropagation();
            openConversationSearchResult(item.dataset.session.slice(5));
          }
        };
        preview.dataset.snippet = hit.snippet;
        highlightSearchText(preview, hit.snippet, parsed.text);
        item.append(preview);
      }
    });
  document
    .querySelectorAll(
      showArchived
        ? ".archived-group"
        : "#sessionList .group-wrapper:not(.archived-group)",
    )
    .forEach((group) => {
      const nameMatch =
        !quoted &&
        group
          .querySelector(".group-name")
          .textContent.toLowerCase()
          .includes(q);
      const childMatch = Array.from(
        group.querySelectorAll(".session-item"),
      ).some((item) => item.style.display !== "none");
      const inGroup =
        !parsed.group ||
        parsed.group === (group.dataset.groupId || "__ungrouped__");
      group.style.display =
        inGroup && (!q || nameMatch || childMatch) ? "" : "none";
      if (query && !group.hasAttribute("data-search-expanded"))
        group.dataset.searchExpanded = String(
          group.querySelector(".group-body").classList.contains("expanded"),
        );
      if (query && inGroup && childMatch) {
        group.querySelector(".group-body").classList.add("expanded");
        group.querySelector(".group-chevron").classList.add("expanded");
      }
      if (!query && group.hasAttribute("data-search-expanded")) {
        const expanded = group.dataset.searchExpanded === "true";
        group
          .querySelector(".group-body")
          .classList.toggle("expanded", expanded);
        group
          .querySelector(".group-chevron")
          .classList.toggle("expanded", expanded);
        delete group.dataset.searchExpanded;
      }
    });
  conversationSearchCount = count;
  if (showArchived) {
    const list = document.getElementById("sessionList");
    for (const container of [
      list,
      ...list.querySelectorAll(".archived-group .group-body"),
    ]) {
      const rows = [...container.children].filter((item) =>
        item.classList.contains("archived-item"),
      );
      for (const row of rows) {
        row.querySelectorAll(".session-tree").forEach((tree) => tree.remove());
        row.classList.remove("tree-joined");
        row.style.removeProperty("--tree-depth");
      }
      connectSessionTree(rows.filter((row) => row.style.display !== "none"));
    }
  }
  updateConversationSearchStatus();
  if (window.CSS?.highlights)
    CSS.highlights.set("conversation-search", new Highlight(...ranges));
}

socket.on("acp_conversation_search_results", (data) => {
  if (
    data.scope !== (showArchived ? "archived" : "active") ||
    data.request_id !== conversationSearchRequest
  )
    return;
  const q = document.getElementById("archiveSearch").value.trim();
  if (!q || data.query !== q) return;
  const sessions = data.sessions || [];
  sessions.forEach((s) => conversationSearchMatches.set("chat:" + s.id, s));
  conversationSearchProgress = { ...conversationSearchProgress, ...data };
  if (sessions.length) filterArchivedEntries(q);
  else updateConversationSearchStatus();
});

socket.on("connected", () => {
  if (document.getElementById("archiveSearch").value.trim()) filterArchived();
});

function renderArchivedChats(data) {
  if (!showArchived) return;
  const key = JSON.stringify(data);
  if (renderArchivedChats.key === key) return;
  const target = document.getElementById("sessionList");
  const scrollTop = target.scrollTop;
  const top = target.getBoundingClientRect().top;
  const anchors = [...target.querySelectorAll(".archived-item")]
    .filter(
      (item) =>
        item.getClientRects().length &&
        item.getBoundingClientRect().bottom > top,
    )
    .map((item) => ({
      key: item.dataset.session,
      offset: item.getBoundingClientRect().top - top,
    }));
  const list = document.createDocumentFragment();
  const groupBodies = new Map();
  const groupedMembers = new Set();
  (data.groups || []).forEach((group) => {
    const wrapper = document.createElement("div");
    wrapper.className = "group-wrapper archived-group";
    wrapper.dataset.groupId = group.id;
    wrapper.style.setProperty("--group-color", group.color);
    wrapper.style.background = group.color + "33";
    const header = document.createElement("div");
    header.className = "group-header";
    const chevron = document.createElement("span");
    chevron.className =
      "group-chevron" +
      (expandedArchivedGroups.has(group.id) ? " expanded" : "");
    chevron.innerHTML =
      '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><polyline points="3 2 7 5 3 8"/></svg>';
    const name = document.createElement("span");
    name.className = "group-name";
    name.textContent = group.name;
    const restore = document.createElement("button");
    restore.className = "close-btn restore-btn";
    restore.title = "Restore group";
    restore.setAttribute("aria-label", "Restore group");
    restore.innerHTML =
      '<svg width="10" height="10" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="1 7 5 3 9 7"/><path d="M5 3v6a4 4 0 0 0 4 4h2"/></svg>';
    restore.onclick = (e) => {
      e.stopPropagation();
      emitWithCsrf("group_restore", { group_id: group.id });
    };
    const body = document.createElement("div");
    body.className =
      "group-body" + (expandedArchivedGroups.has(group.id) ? " expanded" : "");
    header.onclick = () => {
      const expanded = body.classList.toggle("expanded");
      chevron.classList.toggle("expanded", expanded);
      if (expanded) expandedArchivedGroups.add(group.id);
      else expandedArchivedGroups.delete(group.id);
    };
    header.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      showGroupContextMenu(group.id, event.clientX, event.clientY, 0, true);
    });
    let searchHoldTimer;
    header.addEventListener(
      "touchstart",
      (event) => {
        const { clientX, clientY } = event.touches[0];
        searchHoldTimer = setTimeout(
          () => showGroupContextMenu(group.id, clientX, clientY, 0, true),
          500,
        );
      },
      { passive: true },
    );
    for (const event of ["touchend", "touchmove", "touchcancel"])
      header.addEventListener(event, () => clearTimeout(searchHoldTimer));
    header.append(chevron, name, restore);
    wrapper.append(header, body);
    list.appendChild(wrapper);
    groupBodies.set(group.id, body);
    (group.archived_members || []).forEach((key) => {
      if ((data.session_groups || {})[key] !== group.id) return;
      groupedMembers.add(key);
      if (key.startsWith("chat:")) return;
      const item = document.createElement("div");
      item.className = "session-item archived-item";
      item.dataset.session = key;
      const label = document.createElement("span");
      label.className = "session-name";
      label.textContent = key;
      item.appendChild(label);
      body.appendChild(item);
    });
  });
  sortChatSessions(
    (data.sessions || []).map((session) => ({ ...session })),
  ).forEach((s) => {
    const item = document.createElement("div");
    item.className = "session-item chat-session-item archived-item";
    item.dataset.session = "chat:" + s.id;
    makeSessionDraggable(item, item.dataset.session);
    item.dataset.treeId = s.id;
    if (s.parent_id) item.dataset.treeParent = s.parent_id;
    item.dataset.subagent = String(!!s.is_subagent);
    if (s.job_id) item.classList.add("job-agent-row");
    const view = chatSidebarDescriptor({
      ...s,
      key: "chat:" + s.id,
      loaded: false,
    });
    item.title = view.title;
    const name = document.createElement("span");
    name.className =
      "session-name" + (view.labelClass ? " " + view.labelClass : "");
    name.innerHTML = view.icon;
    name.appendChild(view.label().element);
    const btns = document.createElement("span");
    btns.style.cssText = "display:flex;gap:4px;flex-shrink:0";
    const restoreBtn = document.createElement("button");
    restoreBtn.className = "close-btn restore-btn";
    restoreBtn.title = "Restore";
    restoreBtn.setAttribute("aria-label", "Restore");
    restoreBtn.innerHTML =
      '<svg width="10" height="10" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="1 7 5 3 9 7"/><path d="M5 3v6a4 4 0 0 0 4 4h2"/></svg>';
    restoreBtn.onclick = (e) => {
      e.stopPropagation();
      emitWithCsrf("acp_restore", { session_id: s.id }, (result) => {
        if (result?.ok) openChatPane(s.id);
        else showAlert(result?.error || "Could not restore chat.");
      });
    };
    if (s.job_id) {
      restoreBtn.title = "Open owning Job";
      restoreBtn.setAttribute("aria-label", "Open owning Job");
      restoreBtn.onclick = (event) => {
        event.stopPropagation();
        paneController.open("job:" + s.job_id);
      };
    }
    const delBtn = document.createElement("button");
    delBtn.className = "close-btn";
    delBtn.innerHTML =
      '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg>';
    delBtn.title = "Delete";
    delBtn.onclick = (e) => {
      e.stopPropagation();
      showConfirm('Delete "' + s.name + '" permanently?').then((ok) => {
        if (ok) emitWithCsrf("acp_delete_archived", { session_id: s.id });
      });
    };
    btns.appendChild(restoreBtn);
    btns.appendChild(delBtn);
    item.appendChild(name);
    item.appendChild(btns);
    item.addEventListener("click", () => {
      openChatPane(s.id);
      if (window.innerWidth <= 500)
        document.getElementById("sidebar").classList.remove("open");
    });
    const groupBody =
      groupedMembers.has(item.dataset.session) &&
      groupBodies.get((data.session_groups || {})[item.dataset.session]);
    (groupBody || list).appendChild(item);
  });
  target
    .querySelectorAll(".archived-item, .archived-group")
    .forEach((item) => item.remove());
  target.appendChild(list);
  filterArchivedEntries(document.getElementById("archiveSearch").value.trim());
  target.scrollTop = scrollTop;
  const rows = new Map(
    [...target.querySelectorAll(".archived-item")].map((item) => [
      item.dataset.session,
      item,
    ]),
  );
  const anchor = anchors.find(
    (candidate) => rows.get(candidate.key)?.getClientRects().length,
  );
  if (anchor)
    target.scrollTop +=
      rows.get(anchor.key).getBoundingClientRect().top - top - anchor.offset;
  renderArchivedChats.key = key;
}

socket.on("acp_archived_list", renderArchivedChats);
socket.on("sessions_list", (data) => {
  if (data.archived_sessions)
    renderArchivedChats({
      sessions: data.archived_sessions,
      groups: data.archived_groups,
      session_groups: data.session_groups,
    });
});
