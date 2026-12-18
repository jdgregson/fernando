let microsoftTimer,
  msExpiry,
  msConnector = "default",
  msRequest = 0;
const msField = (id) => document.getElementById("ms" + id);
const msRedirectUri = location.origin + "/static/microsoft-callback.html";
let msChannel;
msField("Redirect").textContent = msRedirectUri;
function msRenderMethod() {
  const browser = msField("Method").value === "browser";
  msField("Browser").hidden = !browser;
  msField("Start").textContent = browser ? "Start browser sign-in" : "Continue";
}
msField("Method").onchange = msRenderMethod;
function msAccess(name = "", apiKey = false, entry = null, edit = false) {
  const editing = edit && !entry.locked;
  msField("Access").dataset.target = entry?.id || "";
  msField("Access").dataset.action = editing
    ? "edit"
    : name
      ? "unlock"
      : "create";
  msField("Access").dataset.editAfterUnlock = String(edit && entry.locked);
  msField("Access").dataset.kind = apiKey ? "apiKey" : "microsoft";
  const title = apiKey ? "API Key" : "Microsoft 365";
  msField("Access").querySelector("h3").textContent = edit
    ? "Edit API Key"
    : name
      ? `Unlock ${title}`
      : title;
  msField("Key").disabled = msField("KeyRow").hidden =
    !apiKey || (!!name && !editing);
  msField("Key").required = !editing;
  msField("KeyRow").querySelector("label").textContent = editing
    ? "New API key (leave blank to keep current key)"
    : "API key";
  msField("Id").value = name;
  clearAccessError();
  msField("Id").readOnly = !!name && !editing;
  msField("Policy").style.display = name ? "none" : "";
  msField("Encrypted").checked = !editing;
  msField("Encrypted").onchange();
  msField("Proceed").textContent = editing
    ? "Save changes"
    : edit
      ? "Unlock to edit"
      : name
        ? "Unlock for 1 hour"
        : apiKey
          ? "Save"
          : "Continue";
  showConnector("msAccess");
}
msField("Encrypted").onchange = () => {
  msField("Password").disabled = msField("Secret").hidden =
    !msField("Encrypted").checked;
  msField("Confirm").disabled = msField("ConfirmRow").hidden =
    msField("Password").disabled || msField("Id").readOnly;
  msField("Confirm").value = "";
  msField("Password").value = "";
};
function keyAction(action, connector, fields = {}) {
  return contextAction("api_key_connector", {
    action,
    connector,
    ...fields,
  }).then(
    () => microsoftAction("list"),
    (error) => showAlert(error.message),
  );
}
function nameError() {
  const name = msField("Id").value.trim();
  if (!name) return "Enter a connector name.";
  if ([...name].length > 40)
    return "Keep the connector name to 40 characters or fewer.";
  const invalid = name.match(/[^\p{L}\p{N} _-]/u);
  if (invalid)
    return `Connector names can’t contain “${invalid[0]}”. Use letters, numbers, spaces, hyphens or underscores.`;
  return "";
}
function clearAccessError() {
  const field = msField("Access").querySelector('[aria-invalid="true"]');
  field?.removeAttribute("aria-invalid");
  field?.removeAttribute("aria-describedby");
  msField("AccessError").textContent = "";
}
function accessError(id, message) {
  const field = msField(id);
  const error = msField("AccessError");
  field.after(error);
  field.setAttribute("aria-invalid", "true");
  field.setAttribute("aria-describedby", error.id);
  error.textContent = message;
  field.focus();
  error.scrollIntoView({ block: "nearest" });
}
msField("Access").oninput = (event) => {
  if (
    event.target.hasAttribute("aria-invalid") ||
    event.target === msField("Encrypted")
  )
    clearAccessError();
};
msField("Access").onsubmit = (event) => {
  event.preventDefault();
  if (!socket.connected) return showAlert("Reconnect before submitting.");
  const fields = {
    password: msField("Password").value,
    confirmation: msField("Confirm").value,
    encrypted: msField("Encrypted").checked,
  };
  clearAccessError();
  const error = nameError();
  if (error) return accessError("Id", error);
  if (
    !msField("Key").disabled &&
    msField("Key").required &&
    !msField("Key").value.trim()
  )
    return accessError("Key", "Enter an API key.");
  if (fields.encrypted && [...fields.password].length < 12)
    return accessError(
      "Password",
      "Enter a passphrase of at least 12 characters.",
    );
  if (!msField("Confirm").disabled && fields.password !== fields.confirmation)
    return accessError("Confirm", "Passphrases do not match.");
  msField("Id").value = msField("Id").value.trim();
  const { action, target, editAfterUnlock } = msField("Access").dataset;
  if (msField("Access").dataset.kind === "apiKey") {
    const connector = target || msField("Id").value;
    if (editAfterUnlock === "true") {
      contextAction("api_key_connector", {
        action,
        connector,
        password: fields.password,
      }).then(
        ({ rows }) => {
          const entry = rows.find((row) => row.id === connector);
          msAccess(entry.name, true, entry, true);
        },
        (error) => accessError("Password", error.message),
      );
    } else if (action === "edit") {
      keyAction(action, connector, {
        name: msField("Id").value,
        key: msField("Key").value,
      });
    } else {
      keyAction(action, connector, { ...fields, key: msField("Key").value });
    }
  } else {
    msConnector = msField("Id").value;
    microsoftAction(action, fields);
  }
  for (const id of ["Password", "Confirm", "Key"]) msField(id).value = "";
};
function msList(rows) {
  const list = msField("Rows");
  list.replaceChildren();
  document.getElementById("connectorRows").hidden = !rows.length;
  const empty = document.getElementById("connectorEmpty");
  empty.hidden = !!rows.length;
  empty.textContent = "No connectors configured.";
  clearTimeout(msExpiry);
  for (const entry of rows) {
    const row = msField("Row").content.firstElementChild.cloneNode(true);
    const apiKey = entry.kind === "apiKey";
    const label = apiKey ? "API Key" : "Microsoft 365";
    const name = apiKey ? entry.name : entry.id;
    if (!apiKey) row.dataset.connector = entry.id;
    row.querySelector(".context-item-name").textContent = `${label} · ${name}`;
    row.querySelector(".context-item-desc").textContent = entry.account || "";
    const status = row.querySelector(".provider-profile-status");
    status.classList.toggle(
      "connected",
      !entry.locked && entry.connected !== false,
    );
    status.textContent = entry.locked
      ? "Locked"
      : entry.connected === false
        ? "Setup"
        : "Connected";
    const [edit, remove] = row.querySelectorAll("button");
    if (!apiKey && entry.is_default) {
      row.querySelector(".context-item-name").append(" · Default");
    }
    const act = (action) => {
      if (apiKey) return keyAction(action, entry.id);
      msConnector = entry.id;
      microsoftAction(action);
    };
    edit.hidden = !apiKey && entry.locked;
    edit.setAttribute("aria-label", `Edit ${label} ${name}`);
    remove.setAttribute("aria-label", `Remove ${label} ${name}`);
    edit.onclick = () =>
      apiKey ? msAccess(name, true, entry, true) : act("edit");
    remove.onclick = () => {
      if (
        confirm(
          `Remove ${label} connector ${name} for all agents and automation?`,
        )
      )
        act("disconnect");
    };
    if (entry.encrypted) {
      const lock = document.createElement("button");
      lock.className = "icon-btn repository-lock";
      lock.title = entry.locked ? "Unlock" : "Lock";
      lock.setAttribute("aria-label", `${lock.title} ${name}`);
      lock.innerHTML =
        '<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="7" width="10" height="7" rx="1.5"/>' +
        (entry.locked
          ? '<path d="M5 7V4a3 3 0 0 1 6 0v3"/>'
          : '<path d="M5 7V4a3 3 0 0 1 6 0"/>') +
        "</svg>";
      lock.onclick = () =>
        entry.locked ? msAccess(name, apiKey, entry) : act("lock");
      edit.before(lock);
      if (!entry.locked)
        status.textContent = `Unlocked · ${Math.ceil(entry.seconds / 60)}m`;
    }
    list.append(row);
  }
  if (rows.some((r) => r.encrypted && !r.locked))
    msExpiry = setTimeout(() => {
      if (!document.getElementById("connectorList").hidden)
        microsoftAction("list");
    }, 60000);
}
function showConnector(view) {
  if (view !== "msEditor") msChannel?.close();
  for (const id of ["Password", "Confirm", "Key"]) msField(id).value = "";
  for (const id of ["connectorList", "connectorPicker", "msEditor", "msAccess"])
    document.getElementById(id).hidden = id !== view;
  document.getElementById("connectorType").value = "";
}
function microsoftAction(action, response = {}) {
  clearTimeout(microsoftTimer);
  emitWithCsrf("microsoft365", {
    action,
    connector: msConnector,
    sequence: ++msRequest,
    ...response,
    redirect_uri: msRedirectUri,
    tenant_id: document.getElementById("msTenant").value,
    client_id: document.getElementById("msClient").value,
  });
}
document.getElementById("msConnect").onsubmit = (event) => {
  event.preventDefault();
  document.getElementById("msStart").disabled = true;
  microsoftAction(msField("Method").value === "device" ? "start" : "browser");
};
socket.on("microsoft365_state", (state) => {
  if (state.sequence !== msRequest) return;
  if (state.rows) msList(state.rows);
  if (
    state.action === "list" ||
    (!state.error && ["lock", "disconnect", "cancel"].includes(state.action))
  ) {
    showConnector("connectorList");
    return;
  }
  if (state.error && state.connected === undefined) {
    msField("Start").disabled = false;
    return showAlert(state.error);
  }
  const el = (id) => document.getElementById("ms" + id);
  const entry = state.rows?.find(
    (row) => row.kind !== "apiKey" && row.id === msConnector,
  );
  el("DefaultRow").hidden = !entry?.connected || !!state.code || !!state.url;
  if (entry?.connected) {
    el("Default").textContent = entry.is_default
      ? "Clear default"
      : "Set as default";
    el("DefaultInfo").textContent =
      (entry.is_default
        ? "Default for Microsoft 365 tools and inbound mail automation."
        : "Use this account for Microsoft 365 tools and inbound mail automation.") +
      (entry.encrypted ? " Automation pauses while locked." : "");
    el("Default").onclick = () => {
      const prompt = entry.is_default
        ? "Clear the Microsoft 365 default and pause inbound mail automation?"
        : `Use ${entry.id} for Microsoft 365 tools and inbound mail automation? Processed messages, including dropped mail, will be marked read.`;
      if (confirm(prompt))
        microsoftAction(entry.is_default ? "clear_default" : "set_default");
    };
  }
  if (["set_default", "clear_default"].includes(state.action)) return;
  clearTimeout(microsoftTimer);
  el("Start").disabled = false;
  const pending = !el("Device").hidden;
  if (state.connected !== undefined) {
    msChannel?.close();
    el("Login").hidden = !state.url;
    if (!["browser", "complete"].includes(state.action))
      el("Method").value = state.method;
    msRenderMethod();
    if (state.url) {
      el("Login").href = state.url;
      msChannel = new BroadcastChannel("ms365-" + state.state);
      msChannel.onmessage = ({ data }) => {
        msChannel.close();
        microsoftAction("complete", { state: state.state, code: data.code });
      };
    }
    el("Editor").querySelector("h3").textContent =
      `Microsoft 365 · ${msConnector}`;
    showConnector(
      !state.error &&
        !state.code &&
        (state.action === "complete" || (pending && state.action === "status"))
        ? "connectorList"
        : "msEditor",
    );
  }
  if (state.error && el("Editor").hidden) showAlert(state.error);
  el("Device").hidden = !state.code;
  el("Connect").hidden = !!state.code;
  el("Code").textContent = state.code || "";
  el("Status").textContent =
    state.error ||
    (state.code
      ? `Waiting for Microsoft (${state.remaining}s remaining)`
      : state.connected
        ? `Connected: ${state.legacy ? "Legacy sign-in" : state.account}`
        : "Disconnected");
  if (state.url)
    el("Status").textContent =
      "Open Microsoft sign-in below. Keep this tab open.";
  if (state.error) return;
  el("Disconnect").hidden = !state.connected;
  renderMicrosoftPermissions(el("Permissions"), state.scopes);
  if (state.code)
    microsoftTimer = setTimeout(() => microsoftAction("status"), 2500);
  else if (!state.url) {
    el("Tenant").value = state.tenant_id;
    el("Client").value = state.client_id;
  }
});
function renderMicrosoftPermissions(panel, scopes) {
  panel.hidden = !scopes.length;
  panel.open = false;
  panel.querySelector("summary").textContent =
    `Granted permissions (${scopes.length})`;
  const list = panel.querySelector("dl");
  list.replaceChildren();
  const groups = new Map();
  for (const scope of scopes) {
    const name = scope.replace(/^https:\/\/graph\.microsoft\.com\//i, "");
    const group = [
      "profile",
      "openid",
      "email",
      "offline_access",
      "User.Read",
    ].includes(name)
      ? "Sign-in & profile"
      : name === ".default"
        ? "Microsoft Graph"
        : name.split(".")[0];
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(name);
  }
  for (const [group, names] of groups) {
    const label = document.createElement("dt");
    label.textContent = group;
    const values = document.createElement("dd");
    values.textContent = names.join(", ");
    list.append(label, values);
  }
}
