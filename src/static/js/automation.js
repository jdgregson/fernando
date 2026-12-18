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
        `<span class="sa-badge ${r.enabled ? (trigger.type === "inbound" ? "running" : "scheduled") : ""}">${trigger.type || "?"}</span>`,
      );
      if (r.created_by === "agent")
        badges.push('<span class="sa-badge agent">agent</span>');
      if (r.fire_once)
        badges.push('<span class="sa-badge scheduled">once</span>');
      const details = [];
      if (trigger.from) details.push("from: " + escapeHtml(trigger.from));
      if (trigger.type === "inbound" && r.action !== "drop")
        details.push(
          "account: " + escapeHtml(r.profile_id || "Subagents default"),
        );
      if (trigger.subject_contains)
        details.push("subj: " + escapeHtml(trigger.subject_contains));
      if (trigger.body_contains)
        details.push("body: " + escapeHtml(trigger.body_contains));
      if (trigger.cron) details.push("cron: " + escapeHtml(trigger.cron));
      if (trigger.at) details.push("at: " + escapeHtml(trigger.at));
      return `
        <div class="subagent-card">
            <div class="sa-header">
                <span class="sa-id">${escapeHtml(r.name || r.id)}</span>
                <span class="sa-badges">${badges.join(" ")}</span>
            </div>
            <div class="sa-meta">${details.join(" · ") || "any"}</div>
            ${r.purpose ? `<div class="sa-meta">purpose: ${escapeHtml(r.purpose)}</div>` : ""}
            ${trigger.type === "inbound" && r.created_by === "owner" ? `<label class="auto-check"><input type="checkbox" ${r.allow_chat_targeting ? "checked" : ""} onchange="setRuleChatTargeting('${escapeHtml(r.id)}', this.checked)">Allow subject chat targeting</label><div class="sa-meta">Matching senders can route [chat:1234abcd] to any existing chat whose ID they know. Busy chats queue messages.</div>` : ""}
            ${r.task ? `<div class="sa-task">${escapeHtml(r.task.substring(0, 200))}</div>` : ""}
            ${r.expires_at ? `<div class="sa-meta">expires: ${new Date(r.expires_at).toLocaleString()}</div>` : ""}
            <div class="sa-actions">
                <button class="sa-btn" onclick="toggleAutomationRule('${escapeHtml(r.id)}', ${!r.enabled})">${r.enabled ? "Disable" : "Enable"}</button>
                <button class="sa-btn sa-btn-danger" onclick="deleteAutomationRule('${escapeHtml(r.id)}')">Delete</button>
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
  const c = document.getElementById("autoTriggerFields");
  if (type === "inbound") {
    c.innerHTML = `
            <label class="sa-form-label" for="autoSource">Source</label>
            <select id="autoSource" class="sa-input"><option value="microsoft365">Microsoft 365 Inbox</option></select>
            <div style="margin-bottom:14px">
                <label class="sa-form-label">From (email or domain)</label>
                <input type="text" id="autoFrom" class="sa-input">
            </div>
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Subject contains (optional)</label>
                <input type="text" id="autoSubject" class="sa-input">
            </div>
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Body contains (optional)</label>
                <input type="text" id="autoBody" class="sa-input">
            </div>
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Purpose</label>
                <input type="text" id="autoPurpose" class="sa-input" placeholder="e.g. Summarize GitHub PR notifications">
            </div>
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Action</label>
                <select id="autoAction" class="sa-input">
                    <option value="dispatch">Dispatch (notify agent to read email)</option>
                    <option value="summary">Summary (metadata only)</option>
                    <option value="drop">Drop</option>
                </select>
            </div>
            <div class="auto-check">
                <input type="checkbox" id="autoFireOnce">
                <label for="autoFireOnce">Fire once</label>
            </div>
            <div class="auto-check" style="margin-top:14px">
                <input type="checkbox" id="autoChatTargeting">
                <label for="autoChatTargeting">Allow subject chat targeting</label>
            </div>
            <div class="sa-meta">
                Matching senders can route subjects containing [chat:1234abcd] to any existing chat whose ID they know. Busy chats queue messages. The rule must match; the token does not bypass rules.
            </div>
            <div style="margin-top:14px">
                <label class="sa-form-label" for="autoBackend">Agent account</label>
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
  } else if (type === "schedule") {
    c.innerHTML = `
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Task</label>
                <textarea id="autoTask" class="sa-input sa-textarea"></textarea>
            </div>
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Schedule type</label>
                <select id="autoSchedType" class="sa-input" onchange="updateSchedInput()">
                    <option value="at">At specific time</option>
                    <option value="every">Recurring</option>
                </select>
            </div>
            <div id="autoSchedFields"></div>`;
    updateSchedInput();
  } else {
    c.innerHTML = `
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Task</label>
                <textarea id="autoTask" class="sa-input sa-textarea"></textarea>
            </div>
            <div style="margin-bottom:14px">
                <label class="sa-form-label">Context file (optional)</label>
                <input type="text" id="autoContext" class="sa-input">
            </div>`;
  }
}

function updateSchedInput() {
  const type = document.getElementById("autoSchedType").value;
  const c = document.getElementById("autoSchedFields");
  if (type === "at") {
    c.innerHTML =
      '<input type="time" id="autoSchedTime" class="sa-input" style="margin-top:8px">';
  } else {
    c.innerHTML = `<select id="autoSchedInterval" class="sa-input" style="margin-top:8px">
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
        <div class="subagent-card">
            <div class="sa-header">
                <span class="sa-id">${escapeHtml(s.task_id)}</span>
                <span class="sa-badge ${statusClass}">${escapeHtml(s.status)}${s.progress > 0 ? " " + s.progress + "%" : ""}</span>
            </div>
            <div class="sa-task">${escapeHtml(s.task || "")}</div>
            ${s.schedule ? `<div class="sa-schedule"><svg width="14" height="14" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="10" cy="10" r="7"/><path d="M10 5v5l3 2"/></svg>${escapeHtml(s.schedule)}</div>` : ""}
            ${s.current_step ? `<div class="sa-meta">${escapeHtml(s.current_step)}</div>` : ""}
            <div class="sa-actions">
                <button class="sa-btn" onclick="viewSubagent('${escapeHtml(s.task_id)}')">View</button>
                <button class="sa-btn" onclick="terminateSubagent('${escapeHtml(s.task_id)}')">Terminate</button>
                <button class="sa-btn sa-btn-danger" onclick="deleteSubagent('${escapeHtml(s.task_id)}')">Delete</button>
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
  const sections = [
    `<div class="sa-detail-section"><div class="sa-detail-label">Task ID</div><div class="sa-detail-value"><code>${escapeHtml(s.task_id || "")}</code></div></div>`,
    `<div class="sa-detail-section"><div class="sa-detail-label">Status</div><div class="sa-detail-value"><span class="sa-badge ${statusClass}">${escapeHtml(s.status || "")}</span></div></div>`,
    `<div class="sa-detail-section"><div class="sa-detail-label">Task</div><div class="sa-detail-value">${escapeHtml(s.task || "")}</div></div>`,
    s.current_step
      ? `<div class="sa-detail-section"><div class="sa-detail-label">Current Step</div><div class="sa-detail-value">${escapeHtml(s.current_step)}</div></div>`
      : "",
    s.schedule
      ? `<div class="sa-detail-section"><div class="sa-detail-label">Schedule</div><div class="sa-detail-value">${escapeHtml(s.schedule)}</div></div>`
      : "",
    typeof s.progress !== "undefined"
      ? `<div class="sa-detail-section"><div class="sa-detail-label">Progress</div><div class="sa-detail-value">${s.progress}%</div></div>`
      : "",
  ]
    .filter(Boolean)
    .join("");
  document.getElementById("alertMessage").innerHTML = sections;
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
      const badge =
        h.trigger_type === "inbound"
          ? `<span class="sa-badge running">${h.action}</span>`
          : `<span class="sa-badge scheduled">${h.trigger_type}</span>`;
      return `
        <div class="auto-history-entry">
            <div class="auto-history-time">${new Date(h.timestamp).toLocaleString()}</div>
            <div>
                ${badge} ${escapeHtml(h.rule_name || h.rule_id)}
                ${h.message_from ? " — " + escapeHtml(h.message_from) : ""}
                ${h.message_subject ? " — " + escapeHtml(h.message_subject) : ""}
            </div>
            ${h.task_id ? `<div class="sa-meta">subagent: ${escapeHtml(h.task_id)}</div>` : ""}
            ${h.session_id ? `<div class="sa-meta">chat: ${escapeHtml(h.session_id)}</div>` : ""}
            ${h.routing ? `<div class="sa-meta">routing: ${escapeHtml(h.routing)}</div>` : ""}
            ${h.error ? `<div class="sa-meta">error: ${escapeHtml(h.error)}</div>` : ""}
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
        <div style="margin-bottom:14px">
            <label class="sa-form-label">Allowed actions for agent rules</label>
            <div class="auto-check-group">
                <label class="auto-check">
                    <input type="checkbox" id="mpActionDispatch" ${actions.includes("dispatch") ? "checked" : ""}> dispatch
                </label>
                <label class="auto-check">
                    <input type="checkbox" id="mpActionSummary" ${actions.includes("summary") ? "checked" : ""}> summary
                </label>
            </div>
        </div>
        <div style="margin-bottom:14px">
            <label class="sa-form-label">Allowed domains for agent rules</label>
            <div id="mpDomainsContainer" style="margin-top:6px"></div>
        </div>
        <div style="margin-bottom:14px">
            <label class="sa-form-label">Max TTL (hours) for agent rules</label>
            <input type="number" id="mpTtl" class="sa-input" value="${p.max_ttl_hours || 72}">
        </div>
        <div style="margin-bottom:14px">
            <label class="sa-form-label">Max active agent rules</label>
            <input type="number" id="mpMaxRules" class="sa-input" value="${p.max_active_agent_rules || 10}">
        </div>
        <div class="auto-check auto-policy-once">
            <input type="checkbox" id="mpFireOnce" ${p.require_fire_once_for_agent ? "checked" : ""}>
            <label for="mpFireOnce">Require fire_once for agent rules</label>
        </div>
        <button class="sa-btn sa-btn-primary" onclick="saveMetaPolicy()">Save Policy</button>
    `;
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
    inp.placeholder = "e.g. github.com";
    row.appendChild(inp);
    if (val) {
      const btn = document.createElement("button");
      btn.className = "icon-btn";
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
