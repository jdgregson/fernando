paneController.register("group", {
  matches: (key) => /^group:[a-f0-9]{8}$/.test(key),
  sessions: () => [],
  sidebar: () => ({}),
  context: (key) => ({
    type: "group",
    group_id: key.slice(6),
    group_name: _cachedGroups.find((g) => g.id === key.slice(6))?.name,
  }),
  mount({ browser, key, pane }) {
    const root = document.createElement("section");
    root.className = "group-dashboard";
    browser.replaceChildren(root);
    root.addEventListener("pointerdown", () => setActiveTerminal(pane, true));
    root.addEventListener("focusin", () => {
      if (activeTerminal !== pane) setActiveTerminal(pane, true);
    });
    root.innerHTML = `<header><h2></h2>
    <button class="icon-btn" data-edit aria-label="Edit group" title="Edit group" aria-expanded="false"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><path d="M4 16 16 4l4 4L8 20l-5 1zM13 7l4 4"/></svg></button>
    <button class="icon-btn" data-reset hidden disabled aria-label="Reset context" title="Reset context"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="M3 4v6h6M3 10a9 9 0 1 1 2 8"/></svg></button></header>
    <p data-description></p>
    <form data-settings hidden><div><label>Name<input name="title" required class="modal-input"></label><label>Color<button type="button" class="color-swatch" name="color" aria-label="Group color"></button></label></div>
    <label>Description<textarea name="description" rows="2" class="modal-input"></textarea></label><footer><button type="button" data-cancel class="ui-action cancel">Cancel</button><button class="ui-action">Save</button></footer></form>
    <section data-setup hidden><h3>Project features</h3><p>Use a SilverBullet notebook to track tasks and ask questions about this group.</p><button data-enable class="ui-action">Enable Project Features</button></section>
    <output role="status"></output>
    <section data-project hidden>
    <div class="sa-panel-tabs" role="group" aria-label="Project view">
      <button class="sa-tab active" aria-pressed="true" data-view="manager">Project Manager</button>
      <button class="sa-tab" aria-pressed="false" data-view="todo">Action Items</button>
      <button class="sa-tab" aria-pressed="false" data-view="conversations">Conversations</button>
    </div>
    <section data-panel="conversations" hidden>
      <div class="chat-header collapsed" data-index-header>
        <span class="status-text">Enable Background in Settings &gt; Providers for automatic summaries.</span>
        <button type="button" data-dismiss-index aria-label="Dismiss summary reminder" title="Dismiss" class="icon-btn"><svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M3 3l10 10M13 3L3 13"/></svg></button>
      </div>
      <div data-filters><input type="search" placeholder="Search chats, topics, and summaries" aria-label="Search conversations" class="modal-input">
        <select class="settings-select" aria-label="Conversation status"><option value="all">All chats</option><option value="active">Active</option><option value="archived">Archived</option></select></div>
      <div data-count role="status"></div>
      <div class="settings-table" data-index-table>
        <div class="context-list-header"><span class="context-col-name">Conversation</span><span class="context-col-meta conversation-id">ID</span><span class="context-col-meta">Status</span><span class="context-col-meta">Last activity</span></div>
        <div data-conversations></div>
      </div>
    </section>
    <section data-panel="todo" hidden>
    <div class="chat-header"><span class="status-text">Notebook: <a data-book></a></span></div>
    <div data-items><div data-active></div>
    <form data-add><input required aria-label="New action item" placeholder="New action item" class="modal-input"><button class="ui-action">Add</button></form>
    <details><summary class="ui-summary"></summary><div data-done></div></details></div>
    </section><section data-panel="manager"></section></section>`;

    const tabs = root.querySelectorAll("[data-view]");
    for (const tab of tabs)
      tab.onclick = () => {
        for (const button of tabs) {
          button.classList.toggle("active", button === tab);
          button.setAttribute("aria-pressed", String(button === tab));
        }
        for (const panel of root.querySelectorAll("[data-panel]"))
          panel.hidden = panel.dataset.panel !== tab.dataset.view;
        clearTimeout(refreshIndex);
        if (tab.dataset.view === "conversations") loadIndex();
      };

    const $ = (s) => root.querySelector(s),
      id = key.slice(6),
      settings = $("[data-settings]");
    const reset = $("[data-reset]");
    const search = $("[data-filters] input"),
      filter = $("[data-filters] select");
    const results = $("[data-conversations]"),
      count = $("[data-count]");
    const indexHeader = $("[data-index-header]");
    const dismissed = "conversationSummaryReminderDismissed";
    $("[data-dismiss-index]").onclick = () => {
      localStorage.setItem(dismissed, "true");
      indexHeader.classList.add("collapsed");
    };
    let index,
      refreshIndex,
      indexRequest = 0;
    SessionReferences.bind(results, {
      revealReference: (reference) =>
        sessionReferenceHost.reveal(reference, pane),
      dragReference: (reference) => sessionReferenceHost.drag(reference, pane),
      endReferenceDrag: () => paneLayout.endDrag(),
    });
    function renderIndex() {
      if (!index) return;
      const terms = search.value.toLowerCase().split(/\s+/);
      const rows = index.conversations.filter((row) => {
        if (
          filter.value !== "all" &&
          row.archived !== (filter.value === "archived")
        )
          return false;
        const text = ["chat:" + row.id, row.name, row.summary, ...row.topics]
          .join(" ")
          .toLowerCase();
        return terms.every((term) => text.includes(term));
      });
      const total = index.conversations.length;
      $('[data-view="conversations"]').textContent =
        `Conversations (${rows.length === total ? total : `${rows.length} of ${total}`})`;
      count.textContent = "";
      indexHeader.classList.toggle(
        "collapsed",
        index.enabled || localStorage.getItem(dismissed) === "true",
      );
      const fragment = document.createDocumentFragment();
      for (const row of rows) {
        const item = document.createElement("div");
        item.className = "context-list-row";
        const details = document.createElement("div");
        details.className = "context-col-name";
        const target = SessionReferenceTarget.parse("chat:" + row.id);
        const title = SessionReferences.chip(target, {
          name: row.name,
          color: group.color,
          icon: chatSidebarDescriptor({ ...row, key: target.reference }).icon,
        });
        const chatId = document.createElement("span");
        chatId.className = "context-col-meta conversation-id";
        chatId.textContent = row.id;
        const status = document.createElement("span");
        const activity = document.createElement("span");
        status.className = activity.className = "context-col-meta";
        status.textContent = row.archived ? "Archived" : "Active";
        if (row.activity)
          activity.textContent = new Date(row.activity * 1000).toLocaleString(
            undefined,
            {
              dateStyle: "medium",
              timeStyle: "short",
              hour12: false,
            },
          );
        item.append(details, chatId, status, activity);
        details.append(title);
        for (const text of [
          row.summary,
          row.topics.join(" · "),
          index.enabled &&
            row.pending &&
            (row.error ? `Retry pending: ${row.error}` : "Summary pending"),
        ]) {
          if (!text) continue;
          const description = document.createElement("div");
          description.className = "context-item-desc";
          description.textContent = text;
          details.append(description);
        }
        fragment.append(item);
      }
      results.replaceChildren(fragment);
    }
    function loadIndex() {
      if (!root.isConnected) return;
      const request = ++indexRequest;
      if (!index) count.textContent = "Loading conversations…";
      emitWithCsrf(
        "group_dashboard",
        { group_id: id, action: "conversations" },
        (data) => {
          if (request !== indexRequest || !root.isConnected) return;
          if (!data.conversations) {
            count.textContent = data.error || "Project unavailable";
            results.replaceChildren();
            index = null;
            return;
          }
          if (JSON.stringify(data) !== JSON.stringify(index)) {
            index = data;
            renderIndex();
          }
          if (!$('[data-panel="conversations"]').hidden)
            refreshIndex = setTimeout(loadIndex, 30000);
        },
      );
    }
    search.oninput = filter.onchange = renderIndex;
    let revision,
      managerId,
      group,
      serial = 0,
      starting = false;
    function openManager(action) {
      starting = true;
      reset.disabled = true;
      $("output").textContent = "Starting project manager…";
      emitWithCsrf(
        "group_dashboard",
        { group_id: id, action, manager_id: managerId },
        (data) => {
          if (!root.isConnected) return;
          starting = false;
          $("output").textContent = data.error || "";
          if (!data.error) showManager(data.group.manager_id);
          reset.disabled = false;
          reset.title = managerId ? "Reset context" : "Retry";
          reset.setAttribute("aria-label", reset.title);
        },
      );
    }
    function showManager(sid) {
      managerId = sid;
      mountChat({ key: "chat:" + sid, browser: $('[data-panel="manager"]') });
    }
    reset.onclick = async () => {
      if (!managerId) return openManager("manager");
      const current = managerId;
      if (
        !(await showConfirm(
          "Reset context? This will archive the current Project Manager chat and start a new one with the original instructions.",
        ))
      )
        return;
      if (root.isConnected && current === managerId && !starting)
        openManager("reset");
    };
    function chooseAction(task, itemRevision) {
      const controls = document.getElementById("alertButtons");
      document.getElementById("alertMessage").textContent =
        `What would you like to do with “${task.text}”?`;
      controls.replaceChildren();
      const choices = [
        ["Complete", "toggle"],
        ["Launch Agent", "delegate"],
        ["Ask Manager", "ask"],
        ["Cancel", false],
      ];
      for (const [title, action] of choices) {
        const button = document.createElement("button");
        button.textContent = title;
        button.className = action
          ? "ui-action item-action"
          : "ui-action cancel";
        button.onclick = () => closeAlert(action);
        controls.append(button);
      }
      const manager = managerId;
      window.alertResolve = (action) => {
        if (!action || !root.isConnected) return;
        const fields = { line: task.line, revision: itemRevision };
        if (action === "toggle") return send(action, fields);
        emitWithCsrf(
          "group_dashboard",
          { group_id: id, action, manager_id: manager, ...fields },
          (result) => {
            if (result.error) return showAlert(result.error);
            if (action === "delegate") showToast("Agent launched");
            else if (root.isConnected) $('[data-view="manager"]').click();
          },
        );
      };
      document.getElementById("alertModal").classList.add("open");
    }
    function send(action, fields = {}, success) {
      const order = ++serial;
      emitWithCsrf(
        "group_dashboard",
        { group_id: id, action, ...fields },
        async (data) => {
          if (!root.isConnected) return;
          if (data.candidate) {
            const reuse = await showConfirm(
              `Use “${data.candidate}” for this group? Existing pages will be preserved and checkboxes in Tasks will appear as action items.`,
              "Use existing",
              "Create new",
            );
            if (root.isConnected && typeof reuse === "boolean")
              send("enable", { reuse: reuse ? data.candidate : false });
            return;
          }
          if (data.error) {
            $("output").textContent = data.error;
            return;
          }
          if (action !== "read") $("output").textContent = "";
          success?.();
          if (order < serial) return;
          group = data.group;
          $("h2").textContent = group.name;
          root.style.setProperty("--accent", group.color);
          for (const header of root.querySelectorAll(".chat-header"))
            themeChatHeader(header, group.color);
          $("[data-description]").textContent = group.description || "";
          $("[data-setup]").hidden = !!group.notebook;
          $("[data-project]").hidden = !group.notebook;
          reset.hidden = !group.notebook;
          if (!group.notebook) return;
          if (!indexRequest) loadIndex();
          $("[data-book]").textContent = group.notebook;
          $("[data-book]").href =
            "/notes/" + encodeURIComponent(group.notebook) + "/";
          if (revision !== data.revision) {
            revision = data.revision;
            $("[data-done]").replaceChildren();
            $("[data-active]").replaceChildren();
            const completed = data.items.filter((task) => task.done).length;
            $('[data-view="todo"]').textContent =
              `Action Items (${data.items.length - completed})`;
            $("summary").textContent = `Completed (${completed})`;
            const itemRevision = revision;
            for (const task of data.items) {
              const box = document.createElement("input");
              box.type = "checkbox";
              box.className = "ui-checkbox";
              box.checked = task.done;
              box.onchange = () => {
                box.checked = task.done;
                send("toggle", { line: task.line, revision: itemRevision });
              };
              if (!task.done) {
                const row = document.createElement("div"),
                  text = document.createElement("button");
                text.className = "task-title";
                box.setAttribute("aria-label", `Complete ${task.text}`);
                text.textContent = task.text;
                row.onclick = (e) => {
                  if (e.target !== box) chooseAction(task, itemRevision);
                };
                row.append(box, text);
                $("[data-active]").append(row);
                continue;
              }
              const label = document.createElement("label");
              label.append(box, task.text);
              const row = document.createElement("div"),
                remove = document.createElement("button");
              remove.className = "icon-btn danger";
              remove.title = "Delete completed action item";
              remove.setAttribute(
                "aria-label",
                `Delete completed action item: ${task.text}`,
              );
              remove.innerHTML =
                '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg>';
              remove.onclick = async () => {
                if (
                  (await showConfirm(
                    `Delete “${task.text}” from the project notebook?`,
                  )) &&
                  root.isConnected
                )
                  send("delete_completed", {
                    line: task.line,
                    revision: itemRevision,
                  });
              };
              row.append(label, remove);
              $("[data-done]").append(row);
            }
          }
          if (!starting && !managerId && reset.disabled) openManager("manager");
          else if (
            !starting &&
            managerId &&
            group.manager_id &&
            managerId !== group.manager_id
          )
            showManager(group.manager_id);
        },
      );
    }
    const swatch = settings.elements.color;
    function setColor(color) {
      swatch.value = color;
      swatch.style.setProperty("--swatch-color", color);
    }
    swatch.onclick = () =>
      showGroupColorPicker(id, swatch, {
        color: swatch.value,
        onSelect: setColor,
      });
    $("[data-cancel]").onclick = () => $("[data-edit]").click();
    $("[data-edit]").onclick = () => {
      if (!group) return;
      settings.hidden = !settings.hidden;
      $("[data-edit]").setAttribute("aria-expanded", String(!settings.hidden));
      if (settings.hidden) return;
      settings.elements.title.value = group.name;
      setColor(group.color);
      settings.elements.description.value = group.description || "";
    };
    settings.onsubmit = (e) => {
      e.preventDefault();
      send(
        "save",
        {
          name: settings.elements.title.value,
          color: settings.elements.color.value,
          description: settings.elements.description.value,
        },
        () => {
          settings.hidden = true;
          $("[data-edit]").setAttribute("aria-expanded", "false");
        },
      );
    };
    $("[data-enable]").onclick = () => send("enable");
    $("[data-book]").onclick = (e) => {
      e.preventDefault();
      setActiveTerminal(pane, true);
      paneController.open("notebook:" + group.notebook);
    };
    for (const action of ["add"]) {
      const form = $(`[data-${action}]`),
        field = form.elements[0];
      form.onsubmit = (e) => {
        e.preventDefault();
        const text = field.value;
        send(action, { text, revision }, () => {
          if (field.value === text) field.value = "";
        });
      };
    }
    const refresh = () => {
      if (socket.connected && !document.hidden) send("read");
    };
    const timer = setInterval(refresh, 6000);
    root.dispose = () => clearInterval(timer);
    send("read");
  },
  unmount({ elements }) {
    elements.browser.querySelector(".group-dashboard")?.dispose();
  },
});
