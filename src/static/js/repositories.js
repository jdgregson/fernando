(() => {
  let state = null;
  let signature = "";
  let polling = false;
  let active = null;
  let editingRepository = null;
  const offered = new Set();
  let providerRequests = [];
  const area = () => document.getElementById("repositoryList");
  const node = (tag, text, className) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  };
  const overlay = node("div", undefined, "modal repository-dialog");
  overlay.id = "repositoryDialog";
  const panel = node("div", undefined, "modal-content");
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-modal", "true");
  panel.setAttribute("aria-labelledby", "repositoryDialogTitle");
  overlay.append(panel);
  document.body.append(overlay);
  bindModalBackdrop(overlay, () => cancelDialog());
  document.addEventListener(
    "keydown",
    (event) => {
      if (active && event.key === "Escape") {
        event.preventDefault();
        event.stopImmediatePropagation();
        cancelDialog();
      }
    },
    true,
  );

  function message(text, owner = active) {
    const target = owner?.error || document.getElementById("repositoryMessage");
    target.textContent = text;
    target.hidden = !text;
  }
  async function api(action, data) {
    const response = await fetch(
      "/api/repositories" + (action ? "/" + action : ""),
      {
        method: action ? "POST" : "GET",
        headers: {
          "X-API-Key": window.FERNANDO_API_KEY,
          "Content-Type": "application/json",
        },
        ...(action ? { body: JSON.stringify(data) } : {}),
      },
    );
    const result = await response.json();
    if (!response.ok)
      throw new Error(result.error || "Repository request failed");
    return result;
  }
  function button(text, handler, className = "") {
    const element = node(
      "button",
      text,
      className === "icon-btn"
        ? "icon-btn"
        : "ui-action modal-close " + className,
    );
    element.type = "button";
    element.addEventListener("click", async () => {
      const owner = active;
      try {
        await handler();
      } catch (error) {
        message(error.message, owner);
      }
    });
    return element;
  }
  function closeDialog() {
    panel.querySelectorAll("input[type=password]").forEach((input) => {
      input.value = "";
    });
    const focus = active?.focus;
    active = null;
    overlay.classList.remove("open");
    panel.replaceChildren();
    if (focus?.isConnected) focus.focus({ preventScroll: true });
  }
  async function cancelDialog() {
    if (!active || active.busy) return;
    const owner = active;
    try {
      if (owner.provider) {
        await contextAction("provider_access", {
          action: "dismiss",
          request_id: owner.request.id,
        });
      } else if (owner.request)
        await api("dismiss", { request_id: owner.request.id });
      closeDialog();
      await refresh();
      offerRequest();
    } catch (error) {
      message(error.message, owner);
    }
  }
  function editor(title, options = {}) {
    const focus = active?.focus || document.activeElement;
    panel.replaceChildren();
    const heading = node("div", title, "modal-header");
    heading.id = "repositoryDialogTitle";
    const body = node("div", undefined, "modal-body modal-sections");
    const error = node("p", undefined, "repository-error");
    error.setAttribute("role", "alert");
    error.hidden = true;
    const fields = node("form", undefined, "repository-form modal-section");
    body.append(error, fields);
    panel.append(heading, body);
    active = { heading, fields, error, focus, busy: false, ...options };
    overlay.classList.add("open");
    requestAnimationFrame(() =>
      fields
        .querySelector(
          "input:not([type=hidden]):not([readonly]):not([disabled]), button",
        )
        ?.focus({ preventScroll: true }),
    );
    return fields;
  }
  function field(container, title, type = "text", autocomplete) {
    const label = node(
      type === "number" ? "div" : "label",
      undefined,
      "modal-field",
    );
    const caption = node(
      type === "number" ? "label" : "span",
      title,
      "modal-field-title",
    );
    label.append(caption);
    const input = node(
      "input",
      undefined,
      type === "number" ? "settings-input" : "auth-card-input",
    );
    input.type = type;
    input.name = title.toLowerCase().replace(/[^a-z0-9]+/g, "-");
    if (type === "number") input.id = caption.htmlFor = "repositoryDuration";
    if (autocomplete) input.autocomplete = autocomplete;
    label.append(input);
    container.append(label);
    return input;
  }
  function requirePassphrase(input) {
    const owner = active;
    const error = owner.error;
    error.id = "unlockPassphraseError";
    input.parentElement.after(error);
    input.required = true;
    input.setAttribute("aria-describedby", error.id);
    input.addEventListener("invalid", (event) => {
      event.preventDefault();
      message("Enter your passphrase.", owner);
      input.focus();
    });
    input.addEventListener("input", () => {
      if (!owner.busy) message("", owner);
    });
  }
  function repositoryField(fields, repository) {
    const identity = node("div", undefined, "modal-field");
    identity.append(
      node("span", "Repository", "modal-field-title"),
      node("span", repository.name, "repository-name"),
    );
    const input = node("input");
    input.type = "hidden";
    input.name = "username";
    input.autocomplete = "username";
    input.value = repository.remote;
    fields.append(identity, input);
  }
  function durationField(fields, seconds = 3600) {
    const input = field(fields, "Unlock for (minutes)", "number");
    input.min = "1";
    input.max = "1440";
    input.step = "1";
    input.required = true;
    input.value = String(Math.max(1, Math.ceil(seconds / 60)));
    bindNumberStepper(input);
    return input;
  }
  function submit(fields, title, handler, className = "") {
    const owner = active;
    const controls = node("div", undefined, "modal-actions");
    const save = node(
      "button",
      title,
      "ui-action modal-close repository-primary " + className,
    );
    save.type = "submit";
    controls.append(
      button(owner.request ? "Dismiss" : "Cancel", cancelDialog, "cancel"),
      save,
    );
    fields.append(controls);
    fields.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (owner.busy) return;
      owner.busy = true;
      fields.querySelectorAll("button").forEach((item) => {
        item.disabled = true;
      });
      message("", owner);
      let next;
      let success = false;
      try {
        next = await handler();
        success = true;
      } catch (error) {
        message(error.message, owner);
      } finally {
        fields.querySelectorAll("input[type=password]").forEach((input) => {
          input.value = "";
          input.dispatchEvent(new Event("input"));
        });
        owner.busy = false;
        fields.querySelectorAll("button").forEach((item) => {
          item.disabled = false;
        });
      }
      if (!success) return;
      if (active === owner) closeDialog();
      await refresh().catch((error) => message(error.message, null));
      if (next) next();
      else offerRequest();
    });
  }
  function requester(request) {
    const line = node("p", "Requested by ", "repository-description");
    line.append(
      chatReferenceSidebar.requester(request.chat_id),
      " for all chats",
    );
    return line;
  }
  function providerForm(request) {
    const kind =
      request.kind === "sshKey"
        ? "SSH key"
        : request.kind === "apiKey"
          ? "API key"
          : "Microsoft 365";
    const fields = editor(`Unlock ${kind}: ${request.name}`, {
      request,
      provider: true,
    });
    fields.append(
      requester(request),
      node("p", request.reason, "repository-description"),
    );
    let password;
    if (request.kind !== "sshKey" || request.encrypted !== false) {
      password = field(fields, "Connector passphrase", "password", "off");
      requirePassphrase(password);
    }
    submit(fields, "Unlock for 1 hour", async () => {
      await contextAction("provider_access", {
        action: "unlock",
        request_id: request.id,
        password: password?.value ?? "",
      });
      if (
        document.getElementById("settingsModal").classList.contains("open") &&
        !document.getElementById("connectorList").hidden
      )
        microsoftAction("list");
    });
  }
  function keyForm(repository, request) {
    const generating = !repository.public_key;
    const fields = editor(
      (generating ? "Create key: " : "Unlock: ") + repository.name,
      { request },
    );
    repositoryField(fields, repository);
    if (request) fields.append(requester(request));
    if (request?.reason)
      fields.append(node("p", request.reason, "repository-description"));
    let passphrase;
    let confirmation;
    if (generating || repository.encrypted) {
      passphrase = field(
        fields,
        generating ? "Key passphrase (optional)" : "Key passphrase",
        "password",
        generating ? "new-password" : "current-password",
      );
      if (!generating) requirePassphrase(passphrase);
    }
    if (generating) {
      confirmation = field(
        fields,
        "Confirm passphrase",
        "password",
        "new-password",
      );
      const sync = () => {
        const visible = !!passphrase.value;
        confirmation.parentElement.hidden = !visible;
        confirmation.disabled = !visible;
        confirmation.required = visible;
        if (!visible) confirmation.value = "";
        confirmation.setCustomValidity(
          visible &&
            confirmation.value &&
            confirmation.value !== passphrase.value
            ? "Passphrases do not match"
            : "",
        );
      };
      passphrase.addEventListener("input", sync);
      passphrase.addEventListener("change", sync);
      confirmation.addEventListener("input", sync);
      sync();
    }
    const duration = generating
      ? null
      : durationField(fields, request?.duration);
    submit(fields, generating ? "Create key" : "Unlock", async () => {
      if (generating && passphrase.value !== confirmation.value)
        throw new Error("Passphrases do not match");
      const result = await api(generating ? "generate" : "unlock", {
        repository_id: repository.id,
        passphrase: passphrase?.value || "",
        no_passphrase: generating && !passphrase.value,
        ...(!generating
          ? {
              duration_seconds: Number(duration.value) * 60,
              request_id: request?.id,
            }
          : {}),
      });
      if (generating) return () => exchangeForm(result);
    });
  }
  function keyControls(repository) {
    const controls = node("div", undefined, "repository-actions");
    const copyRow = node("div", undefined, "repository-copy-row");
    const copied = node("span", "", "repository-copy-status");
    copied.setAttribute("role", "status");
    copyRow.append(
      button("Copy public key", async () => {
        copied.textContent = "";
        await navigator.clipboard.writeText(repository.public_key);
        copied.textContent = "Public key copied.";
      }),
      copied,
    );
    controls.append(copyRow);
    const link = node("a", "GitHub deploy keys", "repository-link");
    link.href = repository.deploy_keys_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    copyRow.append(link);
    return controls;
  }
  function exchangeForm(repository) {
    const fields = editor("Add the key to GitHub");
    fields.append(node("p", repository.name, "repository-description"));
    fields.append(
      node(
        "p",
        "Add this public key in the repository’s deploy key settings. Enable Allow write access if you want to push changes.",
        "repository-description",
      ),
    );
    fields.append(node("pre", repository.public_key, "repository-key"));
    detail(
      fields,
      "Fingerprint",
      repository.fingerprint,
      "repository-fingerprint",
    );
    const keyActions = keyControls(repository);
    if (repository.unlocked) {
      const verified = node("span", "", "repository-copy-status");
      keyActions.append(
        button("Verify access", async () => {
          await api("verify", { repository_id: repository.id });
          verified.textContent = "Read access verified.";
        }),
        verified,
      );
    }
    fields.append(keyActions);
    const actions = node("div", undefined, "modal-actions");
    actions.append(
      button("Done", cancelDialog),
      button(
        "Clone repository",
        () => cloneForm(repository),
        "repository-primary",
      ),
    );
    fields.append(actions);
  }
  function cloneForm(repository) {
    const fields = editor("Clone: " + repository.name);
    repositoryField(fields, repository);
    fields.append(
      node(
        "p",
        "Add the deploy key in GitHub before continuing.",
        "repository-description",
      ),
    );
    const folder = field(fields, "Folder name");
    folder.value = repository.remote
      .split("/")
      .pop()
      .replace(/\.git$/, "");
    folder.required = true;
    const destination = node("p", undefined, "repository-destination");
    const update = () => {
      destination.textContent = state.clone_root + "/" + folder.value;
    };
    folder.addEventListener("input", update);
    update();
    fields.append(destination);
    let passphrase;
    let duration;
    if (!repository.unlocked) {
      if (repository.encrypted) {
        passphrase = field(
          fields,
          "Key passphrase",
          "password",
          "current-password",
        );
        requirePassphrase(passphrase);
      }
      duration = durationField(fields);
    }
    submit(
      fields,
      repository.unlocked ? "Clone repository" : "Unlock and clone",
      async () => {
        if (duration)
          await api("unlock", {
            repository_id: repository.id,
            passphrase: passphrase?.value || "",
            duration_seconds: Number(duration.value) * 60,
          });
        const job = await api("clone", {
          repository_id: repository.id,
          folder: folder.value,
        });
        return () => cloneProgress(repository, job);
      },
    );
  }
  function deleteForm(repository) {
    const fields = editor("Delete: " + repository.name);
    fields.append(
      node(
        "p",
        "Delete this registration and its local SSH key? The code checkout will be kept.",
        "repository-description",
      ),
    );
    if (repository.public_key) {
      fields.append(
        node(
          "p",
          "Remove the public deploy-key entry in GitHub separately.",
          "repository-description",
        ),
      );
      const link = node("a", "GitHub deploy keys", "repository-link");
      link.href = repository.deploy_keys_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      fields.append(link);
    }
    submit(
      fields,
      "Delete repository",
      async () => {
        await api("delete", { repository_id: repository.id });
      },
      "danger",
    );
  }
  function cloneProgress(repository, job) {
    const fields = editor("Cloning: " + repository.name, {
      cloneId: job.id,
      repository,
    });
    fields.append(node("p", job.destination, "repository-destination"));
    const status = node("p", "Cloning…", "repository-description");
    status.setAttribute("role", "status");
    active.cloneStatus = status;
    fields.append(status);
    const controls = node("div", undefined, "modal-actions");
    const close = button("Run in background", cancelDialog);
    active.cloneClose = close;
    controls.append(close);
    fields.append(controls);
    updateProgress();
  }
  function updateProgress() {
    if (!active?.cloneId) return;
    const job = state.clones.find((item) => item.id === active.cloneId);
    if (!job) return;
    active.cloneStatus.textContent =
      job.status === "completed"
        ? "Repository cloned."
        : job.status === "running"
          ? "Cloning…"
          : job.error || "Cloning failed.";
    if (job.status !== "running") {
      active.heading.textContent =
        (job.status === "completed" ? "Cloned: " : "Clone failed: ") +
        active.repository.name;
      active.cloneClose.textContent = "Close";
    }
  }
  function detail(card, label, text, className = "") {
    const row = node("div", undefined, "modal-field");
    row.append(
      node("span", label, "modal-field-title"),
      node("span", text, "repository-value " + className),
    );
    card.append(row);
  }
  function statusText(repository) {
    if (!repository.unlocked) return "";
    return (
      Math.max(
        0,
        Math.ceil((repository.expires_at * 1000 - Date.now()) / 60000),
      ) + " min remaining"
    );
  }
  function iconButton(title, handler, remove = false) {
    const element = button("", handler, "icon-btn");
    element.classList.toggle("danger", remove);
    element.title = title;
    element.setAttribute("aria-label", title);
    element.innerHTML = remove
      ? '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg>'
      : '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z"/></svg>';
    return element;
  }
  function updateRepositoryTools(section, repository) {
    const clone = state.clones.find(
      (item) => item.repository_id === repository.id,
    );
    const container = section.querySelector(".repository-clone-details");
    container.replaceChildren();
    if (clone) {
      detail(container, "Local folder", clone.destination);
      detail(container, "Clone status", clone.status);
      if (clone.error)
        container.append(node("p", clone.error, "repository-error"));
    }
    section.querySelector("[data-repository-key]").textContent =
      repository.public_key ? "Deploy key" : "Create key";
    section.querySelector("[data-repository-clone]").disabled =
      !repository.public_key || clone?.status === "running";
  }
  function repositoryTools(section, repository, name, remote) {
    section.append(
      node(
        "p",
        "Changing the remote locks the key. Add its public key to the destination repository in GitHub; existing checkouts are not rewritten.",
        "repository-description",
      ),
    );
    const cloneDetails = node(
      "div",
      undefined,
      "repository-clone-details modal-fields aligned",
    );
    section.append(cloneDetails);
    const current = () =>
      state.repositories.find((item) => item.id === repository.id);
    const requireSaved = () => {
      const saved = current();
      if (
        name.value.trim() !== saved.name ||
        remote.value.trim() !== saved.remote
      )
        throw new Error("Save your changes first.");
      return saved;
    };
    const actions = node(
      "div",
      undefined,
      "repository-actions repository-edit-tools",
    );
    const key = button("", () => {
      const saved = requireSaved();
      if (saved.public_key) exchangeForm(saved);
      else keyForm(saved);
    });
    key.dataset.repositoryKey = repository.id;
    const cloneButton = button("Clone", () => cloneForm(requireSaved()));
    cloneButton.dataset.repositoryClone = repository.id;
    actions.append(key, cloneButton);
    section.append(actions);
    updateRepositoryTools(section, repository);
  }
  function renderRepositoryEditor(repository) {
    const existing = area().querySelector(".repository-edit");
    if (existing) {
      if (repository) updateRepositoryTools(existing, repository);
      return;
    }
    area().replaceChildren();
    message("", null);
    const fields = node(
      "form",
      undefined,
      "modal-sections repository-form repository-edit",
    );
    const section = node("div", undefined, "modal-section");
    const heading = node("div", undefined, "modal-heading");
    heading.append(
      node("h3", repository ? "Edit repository" : "Add repository"),
    );
    section.append(heading);
    fields.append(section);
    const name = field(
      section,
      repository ? "Repository name" : "Repository name (optional)",
    );
    name.value = repository?.name ?? "";
    name.required = !!repository;
    const remote = field(section, "SSH remote URL");
    remote.value = repository?.remote ?? "";
    remote.placeholder = "git@github.com:owner/repository.git";
    remote.required = true;
    if (repository) repositoryTools(section, repository, name, remote);
    const controls = node("div", undefined, "modal-actions");
    const cancel = button("Cancel", () => {
      editingRepository = null;
      message("", null);
      fields.remove();
      render();
    });
    cancel.className = "ui-action cancel template-btn";
    const save = node(
      "button",
      repository ? "Save" : "Continue",
      "ui-action auth-add-btn",
    );
    save.type = "submit";
    controls.append(cancel, save);
    fields.append(controls);
    fields.addEventListener("submit", async (event) => {
      event.preventDefault();
      save.disabled = cancel.disabled = true;
      message("", null);
      try {
        const saved = await api(repository ? "update" : "create", {
          ...(repository && { repository_id: repository.id }),
          name: name.value.trim(),
          remote: remote.value.trim(),
        });
        if (!repository) offered.add("setup:" + saved.id);
        editingRepository = null;
        fields.remove();
        render();
        if (!repository) keyForm(saved);
        await refresh();
      } catch (error) {
        message(error.message, null);
      } finally {
        save.disabled = cancel.disabled = false;
      }
    });
    area().append(fields);
    requestAnimationFrame(() => name.focus());
  }
  function render() {
    if (editingRepository === null && area().querySelector(".repository-edit"))
      return;
    if (editingRepository) {
      const repository = state.repositories.find(
        (item) => item.id === editingRepository,
      );
      if (repository) return renderRepositoryEditor(repository);
      editingRepository = null;
    }
    area().replaceChildren();
    if (state.repositories.length) {
      const header = node(
        "div",
        undefined,
        "context-list-header repository-header",
      );
      header.append(
        node("span", "Repository", "context-col-name"),
        node("span", "", "context-col-meta"),
        node("span", "", "context-col-actions repository-controls"),
      );
      area().append(header);
    }
    for (const repository of state.repositories) {
      const row = node("div", undefined, "context-list-row repository-row");
      const name = node("div", undefined, "context-col-name");
      name.append(
        node("div", repository.name, "context-item-name"),
        node("div", repository.remote, "context-item-desc repository-remote"),
      );
      const clone = state.clones.find(
        (item) => item.repository_id === repository.id,
      );
      if (clone?.status === "running")
        name.append(node("div", "Cloning…", "context-item-desc"));
      const access = node(
        "span",
        statusText(repository),
        "context-col-meta repository-remaining",
      );
      access.dataset.repositoryStatus = repository.id;
      const toggle = button(
        !repository.public_key
          ? "Set up key"
          : repository.unlocked
            ? "Lock"
            : "Unlock",
        async () => {
          if (!repository.public_key || !repository.unlocked)
            return keyForm(repository);
          await api("lock", { repository_id: repository.id });
          await refresh();
        },
      );
      toggle.className = "icon-btn repository-lock";
      toggle.title = repository.unlocked
        ? "Lock · " + statusText(repository)
        : toggle.textContent;
      toggle.setAttribute("aria-label", toggle.textContent);
      toggle.innerHTML =
        '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="7" width="10" height="7" rx="1.5"/>' +
        (repository.unlocked
          ? '<path d="M5 7V4a3 3 0 0 1 6 0"/>'
          : '<path d="M5 7V4a3 3 0 0 1 6 0v3"/>') +
        "</svg>";
      const controls = node(
        "span",
        undefined,
        "context-col-actions repository-controls",
      );
      controls.append(toggle);
      controls.append(
        iconButton("Edit", () => {
          editingRepository = repository.id;
          render();
        }),
      );
      const remove = iconButton("Delete", () => deleteForm(repository), true);
      remove.disabled = clone?.status === "running";
      if (remove.disabled) remove.title = "Wait for cloning to finish";
      controls.append(remove);
      for (const request of state.requests.filter(
        (item) => item.repository_id === repository.id,
      )) {
        name.append(
          button(
            "Unlock requested",
            () => keyForm(repository, request),
            "repository-review",
          ),
        );
      }
      row.append(name, access, controls);
      area().append(row);
    }
    if (!state.repositories.length)
      area().append(
        node("p", "No repositories added.", "repository-description"),
      );
    const addRow = node("div", undefined, "settings-add-row");
    const add = button("+ Add Repository", () => renderRepositoryEditor(null));
    add.className = "ui-action auth-add-btn";
    addRow.append(add);
    area().append(addRow);
  }
  async function refresh() {
    const next = await api();
    state = next;
    const nextSignature = JSON.stringify(next);
    if (signature !== nextSignature) {
      render();
      signature = nextSignature;
    } else {
      for (const repository of state.repositories) {
        const badge = area().querySelector(
          '[data-repository-status="' + repository.id + '"]',
        );
        if (badge) {
          badge.textContent = statusText(repository);
          const toggle = badge.parentElement.querySelector(".repository-lock");
          if (toggle && repository.unlocked)
            toggle.title = "Lock · " + statusText(repository);
        }
      }
    }
    if (
      active?.request &&
      !active.provider &&
      !active.busy &&
      !state.requests.some((item) => item.id === active.request.id)
    )
      closeDialog();
    updateProgress();
    return state;
  }
  function offerRequest() {
    if (!state || active || document.hidden) return;
    const provider = providerRequests.find((item) => !offered.has(item.id));
    if (provider) {
      offered.add(provider.id);
      providerForm(provider);
      return;
    }
    const request = state.requests.find((item) => !offered.has(item.id));
    if (request) {
      const repository = state.repositories.find(
        (item) => item.id === request.repository_id,
      );
      if (repository) {
        offered.add(request.id);
        keyForm(repository, request);
        return;
      }
    }
    const setup = state.repositories.find(
      (item) => !item.public_key && !offered.has("setup:" + item.id),
    );
    if (setup) {
      offered.add("setup:" + setup.id);
      keyForm(setup);
    }
  }
  window.loadRepositories = refresh;
  window.openRepositories = () => {
    openSettings();
    switchSettingsTab(
      "repositories",
      document.getElementById("repositoriesTabButton"),
    );
    document
      .getElementById("repositoriesTabButton")
      .scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  async function poll() {
    if (polling || document.hidden) return;
    polling = true;
    try {
      await refresh();
      if (socket.connected && csrfToken) {
        providerRequests = (
          await contextAction("provider_access", { action: "list" })
        ).requests;
        if (
          active?.provider &&
          !active.busy &&
          !providerRequests.some((item) => item.id === active.request.id)
        )
          closeDialog();
      }
      offerRequest();
    } catch (error) {
      if (document.getElementById("settingsModal").classList.contains("open"))
        message(error.message, null);
    } finally {
      polling = false;
    }
  }
  if (new URL(location.href).searchParams.get("settings") === "repositories")
    setTimeout(window.openRepositories, 0);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) poll();
  });
  setInterval(poll, 2000);
  poll();
})();
