function openAutomationPanel() {
  document.getElementById("automationPanel").classList.add("open");
  if (window.innerWidth <= 500)
    document.getElementById("sidebar").classList.remove("open");
  loadAutomationRules();
  loadSubagents();
  updateTriggerFields();
}

function closeAutomationPanel() {
  document.getElementById("automationPanel").classList.remove("open");
}

bindModalBackdrop(
  document.getElementById("automationPanel"),
  closeAutomationPanel,
);

function switchAutoTab(tab, btn) {
  document
    .querySelectorAll(".auto-tab")
    .forEach((t) => t.classList.remove("active"));
  document
    .querySelectorAll(".auto-tab-content")
    .forEach((t) => t.classList.remove("active"));
  btn.classList.add("active");
  document
    .getElementById("autoTab" + tab.charAt(0).toUpperCase() + tab.slice(1))
    .classList.add("active");
  if (tab === "subagents") loadSubagents();
  if (tab === "history") emitWithCsrf("automation_get_history");
  if (tab === "policy") loadMetaPolicy();
}

function loadAutomationRules() {
  emitWithCsrf("automation_list_rules");
}

function automationDetails(entries) {
  const rows = entries.filter(
    ([, value]) => value !== undefined && value !== null && value !== "",
  );
  if (!rows.length) return "";
  return `<dl class="modal-fields aligned">${rows
    .map(
      ([label, value]) =>
        `<div class="modal-field"><dt>${label}</dt><dd>${escapeHtml(String(value))}</dd></div>`,
    )
    .join("")}</dl>`;
}

socket.on("automation_rules", (data) => {
  const list = document.getElementById("automationRulesList");
  const rules = data.rules;
  if (!rules.length) {
    list.innerHTML =
      '<div class="sa-empty">No rules. Default: drop all inbound.</div>';
    return;
  }
  list.innerHTML = rules
    .map((r) => {
      const trigger = r.trigger || {};
      const badges = [];
      badges.push(
        `<span class="sa-badge ${r.enabled ? (trigger.type === "inbound" ? "running" : "scheduled") : ""}">${escapeHtml(trigger.type || "?")}</span>`,
      );
      if (r.created_by === "agent")
        badges.push('<span class="sa-badge agent">agent</span>');
      if (r.fire_once)
        badges.push('<span class="sa-badge scheduled">once</span>');
      const details = automationDetails([
        ["From", trigger.from],
        [
          "Account",
          trigger.type === "inbound" && r.action !== "drop"
            ? r.profile_id || "Subagents default"
            : null,
        ],
        ["Subject contains", trigger.subject_contains],
        ["Body contains", trigger.body_contains],
        ["Cron", trigger.cron],
        ["Start time", trigger.at],
        ["Purpose", r.purpose],
        ["Task", r.task?.substring(0, 200)],
        [
          "Expires",
          r.expires_at ? new Date(r.expires_at).toLocaleString() : null,
        ],
      ]);
      return `
        <div class="modal-section">
            <div class="modal-heading"><div class="modal-check">
                <h3>${escapeHtml(r.name || r.id)}</h3>
                <div class="sa-badges">${badges.join(" ")}</div>
            </div></div>
            ${details || "<p>Any</p>"}
            ${trigger.type === "inbound" && r.created_by === "owner" ? `<div class="modal-field"><label><input type="checkbox" ${r.allow_chat_targeting ? "checked" : ""} onchange="setRuleChatTargeting('${escapeHtml(r.id)}', this.checked)">Allow subject chat targeting</label><p>Matching senders can route [chat:1234abcd] to any existing chat whose ID they know. Busy chats queue messages.</p></div>` : ""}
            <div class="modal-actions">
                <button class="sa-btn sa-btn-danger danger" onclick="deleteAutomationRule('${escapeHtml(r.id)}')">Delete</button>
                <button class="sa-btn" onclick="toggleAutomationRule('${escapeHtml(r.id)}', ${!r.enabled})">${r.enabled ? "Disable" : "Enable"}</button>
            </div>
        </div>`;
    })
    .join("");
});

function toggleAutomationRule(id, enabled) {
  emitWithCsrf("automation_toggle_rule", { rule_id: id, enabled });
}

function setRuleChatTargeting(id, enabled) {
  emitWithCsrf("automation_update_rule", {
    rule_id: id,
    updates: { allow_chat_targeting: enabled },
  });
}
socket.on("automation_rule_updated", () => {
  loadAutomationRules();
});

async function deleteAutomationRule(id) {
  if (await showConfirm("Delete this automation rule?")) {
    emitWithCsrf("automation_delete_rule", { rule_id: id });
  }
}
socket.on("automation_rule_deleted", () => {
  loadAutomationRules();
});
socket.on("automation_error", (data) => {
  showAlert("Error: " + data.error);
});

function updateTriggerFields() {
  const type = document.getElementById("autoTriggerType").value;
  const trigger = document.getElementById("autoTriggerFields");
  const action = document.getElementById("autoRuleAction");
  trigger.replaceChildren();
  if (type === "inbound") {
    trigger.innerHTML = `
            <div class="modal-field">
                <label for="autoSource">Source</label>
                <select id="autoSource" class="sa-input"><option value="microsoft365">Microsoft 365 Inbox</option></select>
            </div>
            <div class="modal-field">
                <label for="autoFrom">From (email or domain)</label>
                <input type="text" id="autoFrom" class="sa-input">
            </div>
            <div class="modal-field">
                <label for="autoSubject">Subject contains <span>(optional)</span></label>
                <input type="text" id="autoSubject" class="sa-input">
            </div>
            <div class="modal-field">
                <label for="autoBody">Body contains <span>(optional)</span></label>
                <input type="text" id="autoBody" class="sa-input">
            </div>`;
    action.innerHTML = `
            <div class="modal-heading"><h3>Message handling</h3></div>
            <div class="modal-field">
                <label for="autoPurpose">Purpose</label>
                <input type="text" id="autoPurpose" class="sa-input" placeholder="e.g. Summarize GitHub PR notifications">
            </div>
            <div class="modal-field">
                <label for="autoAction">Action</label>
                <select id="autoAction" class="sa-input">
                    <option value="dispatch">Dispatch (notify agent to read email)</option>
                    <option value="summary">Summary (metadata only)</option>
                    <option value="drop">Drop</option>
                </select>
            </div>
            <label><input type="checkbox" id="autoFireOnce">Fire once</label>
            <div class="modal-field">
                <label><input type="checkbox" id="autoChatTargeting" aria-describedby="autoTargetHelp">Allow subject chat targeting</label>
                <p id="autoTargetHelp">Matching senders can route subjects containing [chat:1234abcd] to any existing chat whose ID they know. Busy chats queue messages. The rule must match; the token does not bypass rules.</p>
            </div>
            <div class="modal-field">
                <label for="autoBackend">Agent account</label>
                <select id="autoBackend" class="sa-input"></select>
            </div>`;
    const accounts = document.getElementById("autoBackend");
    accounts.replaceChildren(new Option("Subagents default", ""));
    providerProfiles
      .request("/api/provider-profiles")
      .then((data) => {
        if (accounts.isConnected)
          accounts.append(
            ...data.accounts
              .filter((account) => account.connected)
              .map(
                (account) =>
                  new Option(
                    account.name + " · " + account.backend,
                    account.id,
                  ),
              ),
          );
      })
      .catch((error) => showAlert(error.message));
  } else {
    action.innerHTML = `
            <div class="modal-heading"><h3>Instructions</h3></div>
            <div class="modal-field">
                <label for="autoTask">Task</label>
                <textarea id="autoTask" class="sa-input" rows="4"></textarea>
            </div>`;
    if (type === "schedule") {
      trigger.insertAdjacentHTML(
        "beforeend",
        `
            <div class="modal-field">
                <label for="autoSchedType">Schedule type</label>
                <select id="autoSchedType" class="sa-input" onchange="updateSchedInput()">
                    <option value="at">At specific time</option>
                    <option value="every">Recurring</option>
                </select>
            </div>
            <div id="autoSchedFields" class="modal-field"></div>`,
      );
      updateSchedInput();
    } else {
      action.insertAdjacentHTML(
        "beforeend",
        `
            <div class="modal-field">
                <label for="autoContext">Context file <span>(optional)</span></label>
                <input type="text" id="autoContext" class="sa-input">
            </div>`,
      );
    }
  }
}

function updateSchedInput() {
  const type = document.getElementById("autoSchedType").value;
  const c = document.getElementById("autoSchedFields");
  if (type === "at") {
    c.innerHTML =
      '<label for="autoSchedTime">Start time</label><input type="time" id="autoSchedTime" class="sa-input">';
  } else {
    c.innerHTML = `<label for="autoSchedInterval">Interval</label><select id="autoSchedInterval" class="sa-input">
            <option value="minute">Every minute</option>
            <option value="5 minutes">Every 5 minutes</option>
            <option value="15 minutes">Every 15 minutes</option>
            <option value="30 minutes">Every 30 minutes</option>
            <option value="hour">Every hour</option>
            <option value="day">Every day</option>
            <option value="week">Every week</option>
        </select>`;
  }
}

function createAutomationRule() {
  const name = document.getElementById("autoRuleName").value.trim();
  const type = document.getElementById("autoTriggerType").value;
  const rule = {
    name: name || undefined,
    trigger: { type },
    created_by: "owner",
  };

  if (type === "inbound") {
    const from = document.getElementById("autoFrom").value.trim();
    if (!from) {
      showAlert("From is required for inbound rules");
      return;
    }
    rule.trigger.from = from;
    const purpose = document.getElementById("autoPurpose").value.trim();
    if (!purpose) {
      showAlert("Purpose is required for inbound rules");
      return;
    }
    rule.purpose = purpose;
    const subj = document.getElementById("autoSubject").value.trim();
    if (subj) rule.trigger.subject_contains = subj;
    const body = document.getElementById("autoBody").value.trim();
    if (body) rule.trigger.body_contains = body;
    rule.trigger.channel = "email";
    rule.trigger.source = document.getElementById("autoSource").value;
    rule.action = document.getElementById("autoAction").value;
    rule.fire_once = document.getElementById("autoFireOnce").checked;
    rule.profile_id = document.getElementById("autoBackend").value || null;
    rule.allow_chat_targeting =
      document.getElementById("autoChatTargeting").checked;
  } else if (type === "schedule") {
    rule.task = document.getElementById("autoTask").value.trim();
    if (!rule.task) {
      showAlert("Task is required");
      return;
    }
    const schedType = document.getElementById("autoSchedType").value;
    if (schedType === "at") {
      rule.trigger.at = document.getElementById("autoSchedTime").value;
    } else {
      rule.trigger.cron = document.getElementById("autoSchedInterval").value;
    }
  } else {
    rule.task = document.getElementById("autoTask").value.trim();
    if (!rule.task) {
      showAlert("Task is required");
      return;
    }
    const ctx = document.getElementById("autoContext");
    if (ctx && ctx.value.trim()) rule.context_path = ctx.value.trim();
  }

  emitWithCsrf("automation_create_rule", { rule });
}

socket.on("automation_rule_created", () => {
  showAlert("Rule created");
  document.getElementById("autoRuleName").value = "";
  document.querySelector(".auto-tab").click();
  loadAutomationRules();
  loadSubagents();
});

function loadSubagents() {
  emitWithCsrf("list_subagents");
}

socket.on("subagents_list", (data) => {
  const list = document.getElementById("automationSubagentsList");
  const subagents = data.subagents;
  if (!subagents.length) {
    list.innerHTML = '<div class="sa-empty">No running subagents</div>';
    return;
  }
  list.innerHTML = subagents
    .map((s) => {
      const statusClass =
        s.status === "running"
          ? "running"
          : s.status === "completed"
            ? "completed"
            : s.status === "failed"
              ? "failed"
              : s.schedule
                ? "scheduled"
                : "";
      return `
        <div class="modal-section">
            <div class="modal-heading"><div class="modal-check">
                <h3>${escapeHtml(s.task_id)}</h3>
                <span class="sa-badge ${statusClass}">${escapeHtml(s.status)}${s.progress > 0 ? " " + Number(s.progress) + "%" : ""}</span>
            </div></div>
            ${automationDetails([
              ["Task", s.task],
              ["Schedule", s.schedule],
              ["Current step", s.current_step],
            ])}
            <div class="modal-actions">
                <button class="sa-btn sa-btn-danger danger" onclick="deleteSubagent('${escapeHtml(s.task_id)}')">Delete</button>
                <button class="sa-btn cancel" onclick="terminateSubagent('${escapeHtml(s.task_id)}')">Terminate</button>
                <button class="sa-btn" onclick="viewSubagent('${escapeHtml(s.task_id)}')">View</button>
            </div>
        </div>`;
    })
    .join("");
});

function viewSubagent(taskId) {
  emitWithCsrf("get_subagent_status", { task_id: taskId });
}

socket.on("subagent_status", (data) => {
  const s = data;
  const statusClass =
    s.status === "running"
      ? "running"
      : s.status === "completed"
        ? "completed"
        : s.status === "failed"
          ? "failed"
          : "scheduled";
  document.getElementById("alertMessage").innerHTML = `
    <div class="modal-sections"><div class="modal-section">
      <div class="modal-heading"><div class="modal-check"><h3>Subagent details</h3><span class="sa-badge ${statusClass}">${escapeHtml(s.status || "")}</span></div></div>
      ${automationDetails([
        ["Task ID", s.task_id],
        ["Task", s.task],
        ["Current step", s.current_step],
        ["Schedule", s.schedule],
        ["Progress", s.progress === undefined ? null : `${s.progress}%`],
      ])}
    </div></div>`;
  document.getElementById("alertButtons").innerHTML =
    '<button onclick="closeAlert()">Close</button>';
  document.getElementById("alertModal").classList.add("open");
});

async function terminateSubagent(taskId) {
  if (await showConfirm(`Terminate subagent ${taskId}?`))
    emitWithCsrf("terminate_subagent", { task_id: taskId });
}
socket.on("subagent_terminated", () => {
  showAlert("Subagent terminated");
  loadSubagents();
});

async function deleteSubagent(taskId) {
  if (
    await showConfirm(`Delete subagent ${taskId}? This will remove all data.`)
  )
    emitWithCsrf("delete_subagent", { task_id: taskId });
}
socket.on("subagent_deleted", () => {
  showAlert("Subagent deleted");
  loadSubagents();
});

socket.on("automation_history", (data) => {
  const list = document.getElementById("automationHistoryList");
  const history = data.history;
  if (!history.length) {
    list.innerHTML = '<div class="sa-empty">No history yet</div>';
    return;
  }
  list.innerHTML = history
    .slice()
    .reverse()
    .map((h) => {
      const inbound = h.trigger_type === "inbound";
      return `
        <div class="modal-section">
            <div class="modal-heading">
              <div class="modal-check"><h3>${escapeHtml(h.rule_name || h.rule_id)}</h3>
                <span class="sa-badge ${inbound ? "running" : "scheduled"}">${escapeHtml(inbound ? h.action : h.trigger_type)}</span>
              </div>
              <p>${new Date(h.timestamp).toLocaleString()}</p>
            </div>
            ${automationDetails([
              ["From", h.message_from],
              ["Subject", h.message_subject],
              ["Subagent", h.task_id],
              ["Chat", h.session_id],
              ["Routing", h.routing],
              ["Error", h.error],
            ])}
        </div>`;
    })
    .join("");
});

function loadMetaPolicy() {
  emitWithCsrf("automation_get_meta_policy");
}

socket.on("automation_meta_policy", (data) => {
  const p = data.policy;
  const actions = p.allowed_actions || [];
  document.getElementById("automationPolicyEditor").innerHTML = `
        <div class="modal-section">
          <div class="modal-heading"><h3>Agent rules</h3><p>Set permissions and limits for rules created by agents.</p></div>
          <div class="modal-fields aligned">
            <div class="modal-field">
              <span class="modal-field-title" id="mpActions">Allowed actions</span>
              <div class="auto-check-group" role="group" aria-labelledby="mpActions">
                <label><input type="checkbox" id="mpActionDispatch" ${actions.includes("dispatch") ? "checked" : ""}>Dispatch</label>
                <label><input type="checkbox" id="mpActionSummary" ${actions.includes("summary") ? "checked" : ""}>Summary</label>
              </div>
            </div>
            <div class="modal-field">
              <span class="modal-field-title" id="mpDomains">Allowed domains</span>
              <div id="mpDomainsContainer" role="group" aria-labelledby="mpDomains"></div>
            </div>
            <div class="modal-field">
              <label for="mpTtl">Maximum TTL (hours)</label>
              <input type="number" id="mpTtl" class="sa-input" value="${Number(p.max_ttl_hours || 72)}">
            </div>
            <div class="modal-field">
              <label for="mpMaxRules">Maximum active rules</label>
              <input type="number" id="mpMaxRules" class="sa-input" value="${Number(p.max_active_agent_rules || 10)}">
            </div>
            <label><input type="checkbox" id="mpFireOnce" ${p.require_fire_once_for_agent ? "checked" : ""}>Require agent rules to fire only once</label>
          </div>
        </div>
        <div class="modal-actions"><button class="sa-btn" onclick="saveMetaPolicy()">Save policy</button></div>
    `;
  bindNumberStepper(document.getElementById("mpTtl"));
  bindNumberStepper(document.getElementById("mpMaxRules"));
  _renderDomainInputs(p.allowed_domains || []);
});

function _renderDomainInputs(domains) {
  const c = document.getElementById("mpDomainsContainer");
  c.innerHTML = "";
  function _addRow(val) {
    const row = document.createElement("div");
    row.style.cssText =
      "display:flex;gap:6px;align-items:center;margin-bottom:4px";
    const inp = document.createElement("input");
    inp.type = "text";
    inp.className = "sa-input mp-domain-input";
    inp.value = val;
    inp.setAttribute("aria-label", "Allowed domain");
    inp.placeholder = "e.g. github.com";
    row.appendChild(inp);
    if (val) {
      const btn = document.createElement("button");
      btn.className = "icon-btn danger";
      btn.setAttribute("aria-label", "Remove domain");
      btn.innerHTML =
        '<svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><line x1="1" y1="1" x2="9" y2="9"/><line x1="9" y1="1" x2="1" y2="9"/></svg>';
      btn.onclick = () => {
        row.remove();
      };
      row.appendChild(btn);
    }
    inp.addEventListener("blur", () => {
      const inputs = c.querySelectorAll(".mp-domain-input");
      const last = inputs[inputs.length - 1];
      if (last.value.trim()) _addRow("");
    });
    c.appendChild(row);
    return inp;
  }
  domains.forEach((d) => _addRow(d));
  _addRow("");
}

function _getMpDomains() {
  return Array.from(document.querySelectorAll(".mp-domain-input"))
    .map((i) => i.value.trim())
    .filter(Boolean);
}

function saveMetaPolicy() {
  const actions = [];
  if (document.getElementById("mpActionDispatch").checked)
    actions.push("dispatch");
  if (document.getElementById("mpActionSummary").checked)
    actions.push("summary");
  emitWithCsrf("automation_update_meta_policy", {
    policy: {
      allowed_actions: actions,
      allowed_domains: _getMpDomains(),
      max_ttl_hours: parseInt(document.getElementById("mpTtl").value) || 72,
      max_active_agent_rules:
        parseInt(document.getElementById("mpMaxRules").value) || 10,
      require_fire_once_for_agent:
        document.getElementById("mpFireOnce").checked,
    },
  });
}

socket.on("automation_meta_policy_saved", () => {
  showAlert("Meta-policy saved");
});
