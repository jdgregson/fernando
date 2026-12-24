window.providerProfiles = (() => {
  const base = "/api/provider-profiles";
  let quotaViews = [];
  let renderGeneration = 0;
  const cache = new Map();
  const pending = new Map();
  let cacheGeneration = 0;
  const key = () => window.FERNANDO_API_KEY || apiKey;
  function cached(path) {
    const entry = cache.get(path);
    return entry && entry.expires > Date.now() ? entry.value : null;
  }
  async function request(path, body) {
    const cacheable =
      body === undefined && (path === base || path.endsWith("/models"));
    if (!cacheable) return fetchData(path, body);
    const saved = cached(path);
    if (saved) return saved;
    if (pending.has(path)) return pending.get(path);
    const generation = cacheGeneration;
    const loading = fetchData(path)
      .then((result) => {
        if (generation === cacheGeneration) {
          cache.set(path, { value: result, expires: Date.now() + 300000 });
          if (path === base) {
            window.launchProfiles = result;
            window.accountLauncherDefault = result.accounts.find(
              (account) => account.id === result.defaults.chat,
            );
          }
        }
        return result;
      })
      .finally(() => {
        if (pending.get(path) === loading) pending.delete(path);
      });
    pending.set(path, loading);
    return loading;
  }
  async function fetchData(path, body) {
    const response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers: { "X-API-Key": key(), "Content-Type": "application/json" },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (
      !response.ok &&
      !response.headers.get("content-type")?.includes("application/json")
    )
      throw new Error(`Account request failed (HTTP ${response.status})`);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Account request failed");
    if (body !== undefined || result.status === "complete") {
      cacheGeneration++;
      cache.clear();
      pending.clear();
    }
    return result;
  }
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    else if (tag === "button") node.className = "ui-action modal-close";
    else if (tag === "input") node.className = "auth-card-input";
    else if (tag === "select") node.className = "settings-select";
    else if (tag === "a") node.className = "repository-link";
    return node;
  }
  function dialog(title) {
    const overlay = element("div", "", "modal repository-dialog open");
    const panel = element("div", "", "modal-content modal-sections");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");
    panel.setAttribute("aria-label", title);
    panel.append(element("div", title, "modal-header"));
    const body = element("div", "", "modal-body repository-form modal-section");
    const status = element("div", "", "repository-description");
    const actions = element("div", "", "template-form-actions modal-actions");
    const close = element("button", "Close", "ui-action modal-close cancel");
    close.onclick = () => overlay.remove();
    actions.append(close);
    body.append(status);
    panel.append(body, actions);
    overlay.append(panel);
    document.body.append(overlay);
    bindModalBackdrop(overlay, () => close.click());
    overlay.addEventListener("keydown", (event) => {
      if (event.key === "Escape") close.click();
    });
    close.focus();
    return {
      overlay,
      panel,
      status,
      actions,
      close,
      field(node) {
        body.insertBefore(node, status);
      },
    };
  }
  function field(label, node, launcher = false) {
    const wrapper = element(
      "label",
      "",
      launcher ? "repository-field" : "modal-field",
    );
    wrapper.append(
      element("span", label, launcher ? "settings-label" : "modal-field-title"),
    );
    wrapper.append(node);
    return wrapper;
  }
  function report(view, error) {
    view.status.textContent = error.message;
    view.status.classList.add("repository-error");
  }
  const backgroundLogins = new Map();
  async function render() {
    const container = document.getElementById("authenticatedProfiles");
    if (!container) return;
    const generation = ++renderGeneration;
    quotaViews.forEach((view) => view.destroy());
    quotaViews = [];
    container.replaceChildren(element("p", "Loading accounts..."));
    const data = await request(base);
    if (generation !== renderGeneration) return;
    container.replaceChildren();
    for (const resume of backgroundLogins.values()) container.append(resume);
    const accounts = data.accounts.filter((account) => account.connected);
    const defaults = document.getElementById("accountLaunchDefaults");
    if (defaults) {
      defaults.replaceChildren();
      for (const [purpose, label] of [
        ["chat", "ACP chats"],
        ["project", "Projects"],
        ["subagent", "Subagents"],
        ["job", "Jobs"],
        ["background", "Background"],
      ]) {
        const select = element("select");
        select.append(
          purpose === "background"
            ? new Option("Off", "off")
            : new Option("Choose an account", ""),
          ...accounts.map(
            (account) =>
              new Option(
                account.name + " · " + runtimeName(account.backend),
                account.id,
              ),
          ),
        );
        const selected =
          data.defaults[purpose] || (purpose === "background" ? "off" : "");
        select.value = selected;
        select.onchange = async () => {
          select.disabled = true;
          await request(base + "/" + select.value + "/default", { purpose })
            .then(render)
            .catch((error) => {
              select.value = selected;
              select.disabled = false;
              showAlert(error.message);
            });
        };
        const row = element("div", "", "modal-field");
        const caption = element("label", label);
        select.id = caption.htmlFor = `default-${purpose}`;
        row.append(caption, select);
        if (purpose === "background") {
          const hint = element(
            "p",
            "Background uses the account’s default model to summarize active and archived project conversations. Selecting an account starts backfill.",
          );
          hint.id = "default-background-help";
          select.setAttribute("aria-describedby", hint.id);
          row.append(hint);
        }
        defaults.append(row);
      }
    }
    if (!accounts.length) {
      container.append(
        element("p", "No connected accounts.", "repository-description"),
      );
      return;
    }
    const header = element(
      "div",
      "",
      "context-list-header provider-profile-row",
    );
    for (const label of ["Account", "Capacity", ""])
      header.append(element("div", label));
    container.append(header);
    for (const profile of accounts) {
      const card = element("div", "", "context-list-row provider-profile-row");
      const heading = element("div", "", "provider-profile-identity");
      heading.append(element("div", profile.name, "mcp-server-name"));
      const metadata = element(
        "div",
        "",
        "provider-profile-meta mcp-server-desc",
      );
      const provider =
        profile.provider === "openai" ? "OpenAI" : profile.provider;
      const status = element(
        "span",
        profile.backend === "bedrock"
          ? "Profile configured"
          : profile.backend === "opencode"
            ? "Credentials saved"
            : "Connected",
        "provider-profile-status",
      );
      status.classList.toggle("connected", status.textContent === "Connected");
      metadata.append(status);
      metadata.append(
        element(
          "span",
          profile.backend === "opencode"
            ? provider + " (OpenCode)"
            : runtimeName(profile.backend),
        ),
      );
      heading.append(metadata);
      card.append(heading);
      const quota = element("div", "", "provider-profile-quota");
      card.append(quota);
      const actions = element("div", "", "repository-actions");
      const details = element("button", "", "icon-btn");
      details.title = "Edit";
      details.setAttribute("aria-label", "Edit account");
      details.innerHTML =
        '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z"/></svg>';
      details.onclick = () => editAccount(profile, details);
      actions.append(details);
      const remove = element("button", "", "icon-btn danger");
      remove.title = "Delete";
      remove.setAttribute("aria-label", "Delete account");
      remove.innerHTML =
        '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg>';
      remove.onclick = () => deleteAccount(profile);
      actions.append(remove);
      card.append(actions);
      container.append(card);
      if (
        profile.backend === "opencode" &&
        profile.provider === "openai" &&
        profile.type === "oauth"
      ) {
        const email = element(
          "div",
          "",
          "mcp-server-desc provider-profile-email",
        );
        heading.insertBefore(email, metadata);
        const usage = createOpenAIUsage(quota, key(), {
          inline: true,
          onData(data) {
            email.textContent = data.email || "";
            profile.usage = data;
            status.textContent = "Connected";
            status.classList.add("connected");
          },
          onError(error) {
            if (
              error.status === 401 &&
              error.message === "OpenAI authentication expired"
            ) {
              status.textContent = "Authentication expired";
              status.classList.remove("connected");
            }
          },
        });
        quotaViews.push(usage);
        usage.configure({
          backend: "opencode",
          model: "openai/",
          profileId: profile.id,
        });
      } else {
        quota.append(
          element(
            "div",
            profile.connected ? "Quota unavailable" : "Not connected",
            "mcp-server-desc",
          ),
        );
      }
    }
  }
  function deleteAccount(account) {
    const view = dialog("Delete account: " + account.name);
    view.field(
      element(
        "p",
        "Remove this saved account? Its default assignments will be cleared. Chats using it will need another account when reconnecting. Stored credentials and chat history will be kept.",
        "repository-description",
      ),
    );
    const remove = element(
      "button",
      "Delete account",
      "ui-action modal-close danger",
    );
    remove.onclick = async () => {
      remove.disabled = true;
      await request(base + "/" + account.id + "/delete", {})
        .then(() => {
          view.overlay.remove();
          return render();
        })
        .catch((error) => {
          report(view, error);
          remove.disabled = false;
        });
    };
    view.actions.prepend(remove);
  }
  function runtimeName(backend) {
    return {
      kiro: "Kiro",
      opencode: "OpenCode",
      "claude-code": "Claude Code",
      bedrock: "Amazon Bedrock",
    }[backend];
  }
  function accountForm(
    title,
    closeLabel = "Cancel",
    opener = document.activeElement,
  ) {
    const editor = element(
      "form",
      "",
      "provider-account-editor modal-sections",
    );
    editor.setAttribute("aria-label", title);
    editor.onsubmit = (event) => event.preventDefault();
    const settings = element("section", "", "modal-section");
    const heading = element("div", "", "modal-heading");
    heading.append(element("h3", title));
    const status = element("div", "", "repository-description");
    status.setAttribute("role", "status");
    const actions = element("div", "", "modal-actions");
    const close = element(
      "button",
      closeLabel,
      closeLabel === "Done" ? "ui-action" : "ui-action cancel",
    );
    close.type = "button";
    close.onclick = () => {
      editor.remove();
      opener?.focus();
    };
    actions.append(close);
    settings.append(heading, status);
    editor.append(settings, actions);
    function show() {
      document.getElementById("authenticatedProfiles").before(editor);
      heading.tabIndex = -1;
      heading.focus();
    }
    show();
    return {
      editor,
      settings,
      status,
      close,
      show,
      field(node) {
        settings.insertBefore(node, status);
      },
      submit(button, handler) {
        actions.querySelector("[type=submit]")?.remove();
        button.type = "submit";
        actions.append(button);
        editor.onsubmit = (event) => {
          event.preventDefault();
          if (button.disabled) return;
          close.disabled = true;
          return handler().finally(() => {
            close.disabled = false;
          });
        };
      },
    };
  }
  function accountNumber(view, title, id, value) {
    const row = element("div", "", "modal-field");
    const label = element("label", title, "modal-field-title");
    const input = element("input", "", "settings-input");
    input.type = "number";
    input.id = label.htmlFor = id;
    input.autocomplete = "off";
    input.value = value ?? "";
    input.min = "1";
    input.step = "1";
    row.append(label, input);
    view.field(row);
    bindNumberStepper(input);
    return input;
  }
  function compactionField(view, account) {
    const input = accountNumber(
      view,
      "Compact at (tokens)",
      "providerCompactAt",
      account.compact_at,
    );
    const hint = element(
      "div",
      "Leave blank for the OpenCode default. Idle agents reload immediately. Busy agents finish their turn first.",
      "modal-input-hint",
    );
    hint.id = "providerCompactAtHint";
    input.setAttribute("aria-describedby", hint.id);
    input.closest(".modal-field").append(hint);
    input.onchange = async () => {
      if (!input.reportValidity()) {
        input.value = account.compact_at ?? "";
        bindNumberStepper(input);
        return;
      }
      const tokens = input.value === "" ? null : input.valueAsNumber;
      if (tokens === (account.compact_at ?? null)) return;
      input.disabled = view.close.disabled = true;
      view.status.classList.remove("repository-error");
      view.status.textContent = "Saving...";
      await request(`${base}/${account.id}/compaction`, { compact_at: tokens })
        .then(() => {
          account.compact_at = tokens;
          view.status.textContent = "Saved";
        })
        .catch((error) => {
          input.value = account.compact_at ?? "";
          report(view, error);
        })
        .finally(() => {
          input.disabled = view.close.disabled = false;
          bindNumberStepper(input);
        });
    };
  }
  function nativeToolFields(view, account) {
    const heading = element("div", "", "modal-heading");
    heading.append(element("h3", "OpenCode native tools"));
    const fields = element("div", "", "modal-fields");
    for (const tool of account.native_tools) {
      const row = element("div", "", "modal-check");
      const label = element("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.className = "ui-checkbox";
      input.name = tool.name;
      input.checked = tool.enabled;
      input.onchange = async () => {
        input.disabled = true;
        view.status.classList.remove("repository-error");
        view.status.textContent = "Saving...";
        await request(`${base}/${account.id}/native-tool`, {
          name: tool.name,
          enabled: input.checked,
        })
          .then(() => {
            tool.enabled = input.checked;
            view.status.textContent = "Saved";
          })
          .catch((error) => {
            input.checked = tool.enabled;
            report(view, error);
          })
          .finally(() => {
            input.disabled = false;
          });
      };
      label.append(input, tool.label);
      row.append(label);
      fields.append(row);
    }
    view.field(heading);
    view.field(fields);
  }
  async function editAccount(account, opener) {
    const view = accountForm("Edit account", "Done", opener);
    const { editor, settings } = view;
    const pair = element("div", "", "modal-pair");
    const summary = element("section", "", "modal-section");
    const connection = element("div", "", "modal-heading");
    connection.append(element("h3", "Connection"));
    settings.replaceWith(pair);
    pair.append(settings, summary);
    const details = element("dl", "", "modal-fields aligned");
    function detail(label, value) {
      const row = element("div", "", "modal-field");
      row.append(element("dt", label), element("dd", value));
      details.append(row);
    }
    const values = [
      ["Account", account.name],
      ["Runtime", runtimeName(account.backend)],
      [
        "Provider",
        account.backend === "opencode"
          ? account.provider
          : runtimeName(account.backend),
      ],
      ["Authentication", account.type],
      ["AWS profile", account.aws_profile],
      ["Region", account.region],
      ["Plan", account.usage?.plan_type],
    ];
    for (const [label, value] of values) {
      if (value) detail(label, value);
    }
    for (const window of account.usage?.windows || []) {
      if (window.reset_at)
        detail(
          window.label + " reset",
          new Date(window.reset_at * 1000).toLocaleString([], {
            hourCycle: "h23",
          }),
        );
    }
    summary.append(connection, details);
    const custom = account.provider === "custom-inference";
    const bedrock = account.backend === "bedrock";
    const reconnect = element(
      "button",
      bedrock
        ? "Edit AWS profile"
        : custom
          ? "Edit endpoint settings"
          : "Sign in again",
    );
    reconnect.type = "button";
    reconnect.onclick = () => {
      editor.remove();
      if (bedrock) bedrockSetup(account);
      else if (custom) inferenceSetup(account, true);
      else connectProfile(account);
    };
    const tools = element("div", "", "repository-actions");
    tools.append(reconnect);
    summary.append(tools);
    const model = element("select");
    model.disabled = true;
    model.append(new Option("Loading models...", ""));
    const modelField = field("Default model", model);
    view.field(modelField);
    if (account.backend === "opencode") {
      compactionField(view, account);
      nativeToolFields(view, account);
    }
    const result = await request(base + "/" + account.id + "/models").catch(
      (error) => report(view, error),
    );
    if (!result || !editor.isConnected) return;
    model.replaceChildren(
      new Option("Choose a model", ""),
      ...modelOptions(result.models),
    );
    model.options[0].disabled = true;
    model.value = account.default_model || "";
    model.disabled = false;
    model.onchange = async () => {
      if (
        model.disabled ||
        !model.value ||
        model.value === account.default_model
      )
        return;
      const selected = model.value;
      model.disabled = true;
      view.status.classList.remove("repository-error");
      view.status.textContent = "Saving...";
      await request(base + "/" + account.id + "/default-model", {
        model: selected,
      })
        .then(() => {
          account.default_model = selected;
          if (window.accountLauncherDefault?.id === account.id)
            window.accountLauncherDefault.default_model = selected;
          view.status.textContent = "Saved";
        })
        .catch((error) => {
          model.value = account.default_model || "";
          report(view, error);
        })
        .finally(() => {
          model.disabled = false;
        });
    };
  }
  function bedrockSetup(account) {
    const view = accountForm("Amazon Bedrock");
    const profile = element("input");
    profile.value = account.aws_profile || "";
    profile.placeholder = "Profile on the Fernando host";
    const region = element("input");
    region.value = account.region || "";
    region.placeholder = "Use profile region";
    const models = element("input");
    models.value = (account.model_ids || []).join(", ");
    models.placeholder = "Discover models in this region";
    view.field(field("AWS profile", profile));
    view.field(field("Region override (optional)", region));
    view.field(field("Model or inference profile IDs (optional)", models));
    view.field(
      element(
        "p",
        "Use a profile configured for the Fernando service user. Enter comma-separated IDs to skip model discovery.",
        "repository-description",
      ),
    );
    const save = element("button", "Save profile");
    view.submit(save, async () => {
      save.disabled = true;
      const saved = await request(
        account.id ? base + "/" + account.id + "/bedrock" : base,
        {
          name: account.name,
          backend: "bedrock",
          provider: "bedrock",
          aws_profile: profile.value.trim(),
          region: region.value.trim(),
          model_ids: models.value
            .split(",")
            .map((id) => id.trim())
            .filter(Boolean),
        },
      ).catch((error) => {
        report(view, error);
        save.disabled = false;
      });
      if (!saved) return;
      view.editor.remove();
      await render();
      const data = await request(base);
      await editAccount(
        data.accounts.find((item) => item.id === (account.id || saved.id)),
      );
    });
    profile.focus();
  }
  function inferenceSetup(account, editing) {
    const view = accountForm("Custom OpenAI-compatible");
    function input(label, type, value = "") {
      const node = element("input");
      node.type = type;
      node.value = value;
      node.autocomplete = type === "password" ? "new-password" : "off";
      view.field(field(label, node));
      return node;
    }
    const url = input("API base URL", "url", account.url);
    url.placeholder = "https://example.com/v1";
    url.readOnly = editing;
    const context = accountNumber(
      view,
      "Context window (tokens)",
      "providerContextWindow",
      account.context,
    );
    const rows = new Map();
    const list = element("div");
    view.field(list);
    function addHeader(savedName = "") {
      const row = element("div", "", "inference-header");
      const name = element("input");
      name.value = savedName;
      name.readOnly = Boolean(savedName);
      name.autocomplete = "off";
      const value = element("input");
      value.type = "password";
      value.autocomplete = "new-password";
      if (savedName) value.placeholder = "Keep saved value";
      const remove = element(
        "button",
        "Remove",
        "ui-action modal-close danger",
      );
      remove.type = "button";
      remove.onclick = () => {
        rows.delete(row);
        row.remove();
      };
      row.append(field("Header name", name), field("Value", value), remove);
      list.append(row);
      rows.set(row, { name, value });
      if (!savedName) name.focus();
    }
    if (editing) account.header_names.forEach(addHeader);
    const add = element("button", "Add header");
    add.type = "button";
    add.onclick = () => addHeader();
    const tools = element("div", "", "repository-actions");
    tools.append(add);
    view.field(tools);
    view.status.textContent = editing
      ? "Leave saved values blank to keep them. Changes apply to new launches."
      : "Headers are optional. Values are stored unencrypted and cannot be viewed in Settings.";
    const save = element("button", "Test and save");
    view.submit(save, async () => {
      if (
        !Number.isSafeInteger(context.valueAsNumber) ||
        context.valueAsNumber < 1
      ) {
        view.status.textContent =
          "Enter a positive integer context window in tokens.";
        return;
      }
      const headers = Object.create(null);
      for (const { name, value } of rows.values()) {
        const key = name.value.trim();
        if (
          !key ||
          Object.hasOwn(headers, key) ||
          (!name.readOnly && !value.value.trim())
        ) {
          view.status.textContent =
            "Enter a unique name and a value for each new header.";
          return;
        }
        headers[key] = value.value.trim() || null;
      }
      save.disabled = true;
      view.status.textContent = "Checking models...";
      const path = editing ? base + "/" + account.id + "/inference" : base;
      const saved = await request(path, {
        ...(!editing && account),
        url: url.value.trim(),
        context: context.valueAsNumber,
        headers,
      }).catch((error) => report(view, error));
      save.disabled = false;
      if (!saved) return;
      view.editor.remove();
      await render();
      const result = await request(base);
      await editAccount(
        result.accounts.find((item) => item.id === (account.id || saved.id)),
      );
    });
    (editing ? context : url).focus();
  }
  async function add() {
    const view = accountForm("Add account");
    const runtimes = window.agentProviders.filter(
      (p) => p.enabled && p.installed,
    );
    if (!runtimes.length) {
      view.status.textContent = "Enable a provider in Settings first.";
      return;
    }
    const provider = element("select");
    provider.append(...runtimes.map((p) => new Option(p.name, p.id)));
    view.field(field("Provider", provider));
    const upstream = element("select");
    const upstreamField = field("OpenCode provider", upstream);
    view.field(upstreamField);
    let integrations;
    let loading;
    const name = element("input");
    name.maxLength = 80;
    name.placeholder = "Optional label";
    view.field(field("Account label", name));
    view.status.textContent = "";
    const save = element("button", "Sign in");
    function selection() {
      if (provider.value === "opencode")
        return integrations?.find((p) => p.id === upstream.value);
      const runtime = runtimes.find((p) => p.id === provider.value);
      return { backend: runtime.id, id: runtime.id, name: runtime.name };
    }
    function updateAction() {
      const selected = selection();
      save.disabled = !selected;
      save.textContent =
        selected?.backend === "bedrock" || selected?.id === "custom-inference"
          ? "Configure"
          : "Sign in";
    }
    upstream.onchange = updateAction;
    provider.onchange = async () => {
      upstreamField.hidden = provider.value !== "opencode";
      view.status.textContent = "";
      view.status.classList.remove("repository-error");
      updateAction();
      if (upstreamField.hidden || integrations || loading) return;
      upstream.disabled = true;
      upstream.replaceChildren(new Option("Loading providers...", ""));
      loading = request(base + "/providers");
      await loading
        .then((catalog) => {
          integrations = catalog.providers.filter(
            (p) => p.backend === "opencode",
          );
          upstream.replaceChildren(
            new Option("Choose an OpenCode provider", ""),
            ...integrations.map(
              (p) => new Option(p.name.replace(/^OpenCode · /, ""), p.id),
            ),
          );
          upstream.disabled = false;
        })
        .catch((error) => {
          upstream.replaceChildren(new Option("Providers unavailable", ""));
          if (!upstreamField.hidden) report(view, error);
        });
      loading = null;
    };
    view.submit(save, async () => {
      save.disabled = true;
      const selected = selection();
      const account = {
        name: name.value.trim() || selected.name,
        backend: selected.backend,
        provider: selected.id,
      };
      if (selected.backend === "bedrock") {
        view.editor.remove();
        return bedrockSetup(account);
      }
      if (selected.id === "custom-inference") {
        view.editor.remove();
        return inferenceSetup(account, false);
      }
      await request(base, account)
        .then(async (profile) => {
          view.editor.remove();
          await render();
          connectProfile({
            ...profile,
            backend: selected.backend,
            provider: selected.id,
          });
        })
        .catch((error) => {
          report(view, error);
          save.disabled = false;
        });
    });
    provider.focus();
    await provider.onchange();
  }
  async function connectProfile(profile) {
    const view = accountForm("Sign in · " + profile.name, "Close");
    view.status.textContent = "Discovering authentication methods...";
    const catalog = await request(base + "/" + profile.id + "/catalog").catch(
      (error) => {
        report(view, error);
      },
    );
    if (!catalog) return;
    const provider = catalog.providers.find((p) => p.id === profile.provider);
    if (!provider) {
      report(view, new Error("Provider is unavailable"));
      return;
    }
    const method = element("select");
    const prompts = element("div", "", "modal-fields");
    view.field(field("Authentication method", method));
    view.field(prompts);
    const connect = element("button", "Authenticate");
    let inputs = {};
    let secret;
    function renderPrompts() {
      prompts.replaceChildren();
      inputs = {};
      secret = null;
      const selected = provider.methods[Number(method.value)];
      for (const prompt of selected.prompts || []) {
        const input = element(prompt.type === "select" ? "select" : "input");
        if (prompt.type === "select")
          input.append(
            ...prompt.options.map((o) => new Option(o.label, o.value)),
          );
        else input.placeholder = prompt.placeholder || "";
        inputs[prompt.key] = input;
        const wrapper = field(prompt.message, input);
        wrapper.dataset.promptKey = prompt.key;
        prompts.append(wrapper);
      }
      const update = () => {
        for (const prompt of selected.prompts || []) {
          const when = prompt.when;
          const visible =
            !when ||
            (when.op === "eq"
              ? inputs[when.key]?.value === when.value
              : inputs[when.key]?.value !== when.value);
          inputs[prompt.key].parentElement.hidden = !visible;
        }
      };
      Object.values(inputs).forEach((input) => {
        input.onchange = update;
      });
      update();
      if (selected.type === "api") {
        secret = element("input");
        secret.type = "password";
        secret.autocomplete = "off";
        prompts.append(field("API key", secret));
      }
      const connected = provider.connected;
      view.status.textContent = connected ? "Connected" : "";
      connect.textContent = connected ? "Sign in again" : "Sign in";
    }
    function renderMethods() {
      const methods = provider.methods;
      method.replaceChildren(
        ...methods.map((m, index) => new Option(m.label, String(index))),
      );
      const headless = methods.findIndex(
        (m) => m.id === "chatgpt-headless" || /headless/i.test(m.label),
      );
      if (headless >= 0) method.value = String(headless);
      renderPrompts();
    }
    method.onchange = renderPrompts;
    renderMethods();
    view.submit(connect, async () => {
      connect.disabled = true;
      view.status.classList.remove("repository-error");
      view.status.textContent = "Starting authentication...";
      const body = {
        provider: provider.id,
        method: Number(method.value),
        inputs: Object.fromEntries(
          Object.entries(inputs)
            .filter(([, input]) => !input.parentElement.hidden)
            .map(([name, input]) => [name, input.value]),
        ),
      };
      if (secret) {
        body.key = secret.value;
        secret.value = "";
      }
      const flow = await request(
        base + "/" + profile.id + "/authenticate",
        body,
      ).catch((error) => {
        report(view, error);
        connect.disabled = false;
      });
      delete body.key;
      if (!flow) return;
      if (flow.status === "complete") {
        view.editor.remove();
        await render();
        return;
      }
      const pending = element("button", profile.name + ": Sign-in pending");
      pending.onclick = () => {
        backgroundLogins.delete(flow.id);
        pending.remove();
        view.show();
      };
      view.close.onclick = () => {
        backgroundLogins.set(flow.id, pending);
        view.editor.remove();
        render().catch((error) => showAlert(error.message));
      };
      method.disabled = true;
      view.status.textContent = flow.instructions;
      const link = element("a", "Open authorization page");
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      view.field(link);
      let callbackShown = false;
      function updateFlow(result) {
        if (result.instructions) view.status.textContent = result.instructions;
        if ("url" in result) link.hidden = !result.url;
        if (result.url) {
          const url = new URL(result.url);
          if (!["https:", "http:"].includes(url.protocol))
            throw new Error("Unsupported authorization URL");
          link.href = url.href;
          const redirect = url.searchParams.get("redirect_uri");
          if (
            !callbackShown &&
            redirect &&
            ["localhost", "127.0.0.1"].includes(new URL(redirect).hostname)
          )
            showCallback();
        }
      }
      function showCallback() {
        callbackShown = true;
        const callback = element("input");
        callback.type = "password";
        callback.autocomplete = "off";
        view.field(
          element(
            "div",
            "If the browser redirects to an unreachable localhost page, paste that complete URL here.",
            "repository-description",
          ),
        );
        view.field(field("Callback URL", callback));
        const submit = element("button", "Submit callback");
        view.submit(submit, async () => {
          submit.disabled = true;
          await request(
            base + "/" + profile.id + "/authentication/" + flow.id,
            { callback_url: callback.value },
          ).catch((error) => {
            report(view, error);
            submit.disabled = false;
          });
          callback.value = "";
        });
      }
      updateFlow(flow);
      if (flow.method === "code") {
        const code = element("input");
        code.type = "password";
        code.autocomplete = "off";
        view.field(field("Authorization code", code));
        const submit = element("button", "Complete sign-in");
        view.submit(submit, async () => {
          submit.disabled = true;
          await request(
            base + "/" + profile.id + "/authentication/" + flow.id,
            { code: code.value },
          ).catch((error) => {
            report(view, error);
            submit.disabled = false;
          });
          code.value = "";
        });
      }
      function failLogin(error) {
        const resume = backgroundLogins.get(flow.id);
        if (resume) resume.textContent = profile.name + ": Sign-in failed";
        view.close.onclick = () => view.editor.remove();
        report(view, error);
      }
      const poll = async () => {
        if (!view.editor.isConnected && !backgroundLogins.has(flow.id)) return;
        const result = await request(
          base + "/" + profile.id + "/authentication/" + flow.id,
        ).catch(failLogin);
        if (!result) return;
        if (result.status === "complete") {
          if (backgroundLogins.delete(flow.id))
            showAlert(profile.name + " signed in.");
          view.editor.remove();
          await render();
          return;
        }
        if (result.status === "failed" || result.status === "cancelled") {
          failLogin(new Error(result.error));
          return;
        }
        updateFlow(result);
        setTimeout(poll, 2000);
      };
      poll();
    });
  }
  async function pick({
    backend = "opencode",
    profileId,
    modelId,
    switching,
    onSelect,
  }) {
    const view = dialog(
      switching
        ? "Current account and model"
        : "New " + runtimeName(backend) + " chat",
    );
    const data = await request(base).catch((error) => {
      report(view, error);
    });
    if (!data) return;
    const profile = element("select");
    const accounts = data.accounts.filter(
      (p) => p.backend === backend && p.connected,
    );
    profile.append(
      ...accounts.map(
        (p) =>
          new Option(
            p.name + (backend === "opencode" ? " · " + p.provider : ""),
            p.id,
          ),
      ),
    );
    profile.value = accounts.some((p) => p.id === profileId)
      ? profileId
      : data.defaults.chat;
    const model = element("select");
    view.field(field("Account", profile));
    view.field(field("Model", model));
    const select = element("button", switching ? "Apply" : "Create chat");
    select.disabled = true;
    view.actions.prepend(select);
    let generation = 0;
    profile.onchange = async () => {
      const current = ++generation;
      select.disabled = true;
      model.replaceChildren();
      if (!profile.value) {
        view.status.textContent =
          "Sign in to an account in Settings > Providers first.";
        return;
      }
      view.status.textContent = "Loading models...";
      const result = await request(
        base + "/" + profile.value + "/models",
      ).catch((error) => {
        report(view, error);
      });
      if (!result || current !== generation) return;
      model.replaceChildren(...modelOptions(result.models));
      const preferred =
        profile.value === profileId && switching
          ? modelId
          : accounts.find((account) => account.id === profile.value)
              .default_model;
      model.prepend(new Option("Choose a model", ""));
      model.value = preferred || "";
      select.disabled = !model.value;
      view.status.textContent = result.models.length
        ? ""
        : "No models are available for this account.";
    };
    model.onchange = () => {
      select.disabled = !model.value;
    };
    select.onclick = async () => {
      select.disabled = true;
      await Promise.resolve(onSelect(profile.value, model.value))
        .then(() => view.overlay.remove())
        .catch((error) => {
          report(view, error);
          select.disabled = false;
        });
    };
    await profile.onchange();
  }
  async function launcher(container, onSelect) {
    const token = {};
    container.launchToken = token;
    let accounts = [];
    let touched = false;
    let launching = false;
    const account = element("select");
    const model = element("select");
    const status = element("div", "", "mcp-server-desc");
    let ready = false;
    container.replaceChildren(
      field("Account", account, true),
      field("Model", model, true),
      status,
    );
    let generation = 0;
    function showModels(result, selected) {
      const choices = result?.models || [];
      model.replaceChildren(
        new Option("Choose a model", ""),
        ...modelOptions(choices),
      );
      if (selected && !result) model.append(new Option(selected, selected));
      model.value = selected || "";
      model.disabled = false;
      ready = Boolean(model.value) && !launching;
      status.textContent = model.value
        ? ""
        : "Choose a model for this chat, or save a default in account details.";
    }
    async function chooseAccount() {
      const current = ++generation;
      ready = false;
      model.disabled = true;
      model.replaceChildren();
      if (!account.value) {
        status.textContent =
          "Select an account. Manage defaults in Settings > Providers.";
        return;
      }
      const path = base + "/" + account.value + "/models";
      showModels(
        cache.get(path)?.value,
        accounts.find((item) => item.id === account.value).default_model,
      );
      const result = await request(path).catch((error) => {
        if (
          current === generation &&
          container.launchToken === token &&
          container.isConnected
        )
          status.textContent = error.message;
      });
      if (
        !result ||
        current !== generation ||
        container.launchToken !== token ||
        !container.isConnected
      )
        return;
      showModels(result, model.value);
    }
    function populate(data) {
      const selected = touched ? account.value : data.defaults.chat;
      accounts = data.accounts.filter(
        (item) =>
          item.connected !== false &&
          window.agentProviders.some(
            (provider) =>
              provider.id === item.backend &&
              provider.enabled &&
              provider.installed,
          ),
      );
      account.replaceChildren(
        ...accounts.map(
          (item) =>
            new Option(item.name + " · " + runtimeName(item.backend), item.id),
        ),
      );
      account.value = selected;
      if (!touched || !account.value) chooseAccount();
    }
    function launch(useDefaults) {
      if (launching || (!useDefaults && !ready)) return;
      launching = true;
      ready = false;
      if (useDefaults) onSelect();
      else onSelect(account.value, model.value);
    }
    account.onchange = () => {
      touched = true;
      return chooseAccount();
    };
    model.onchange = () => {
      touched = true;
      ready = Boolean(model.value) && !launching;
      status.textContent = "";
    };
    const card = container.closest(".account-launch-card");
    if (card) {
      card.onclick = (event) => {
        if (
          !event.target.closest(
            'label, button, select, input, a, [role="combobox"]',
          )
        )
          launch(!touched);
      };
      card.onkeydown = (event) => {
        if (event.target === card && ["Enter", " "].includes(event.key)) {
          event.preventDefault();
          launch(!touched);
        }
      };
    }
    const saved = window.launchProfiles;
    const initial = window.accountLauncherDefault;
    if (saved) populate(saved);
    else if (initial)
      populate({ accounts: [initial], defaults: { chat: initial.id } });
    else status.textContent = "Loading accounts...";
    const data = await request(base).catch((error) => {
      if (container.launchToken === token && container.isConnected)
        status.textContent = error.message;
    });
    if (
      data &&
      data !== saved &&
      container.launchToken === token &&
      container.isConnected
    )
      populate(data);
  }
  function switchChat(id, backend, profileId, modelId) {
    return pick({
      backend,
      profileId,
      modelId,
      switching: true,
      onSelect: (profile_id, model) =>
        request(base + "/chat/" + encodeURIComponent(id), {
          profile_id,
          model,
        }),
    });
  }
  return { render, add, pick, request, launcher, switchChat };
})();
