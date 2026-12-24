function openAutomationPanel() {
  document.getElementById("automationPanel").classList.add("open");
  if (window.innerWidth <= 500)
    document.getElementById("sidebar").classList.remove("open");
  loadAutomationRules();
  loadSubagents();
}

const closeAutomationRuleEditor = bindAutomationRuleEditor(
  createAutomationRule,
  updateTriggerFields,
);

function closeAutomationPanel() {
  closeAutomationRuleEditor();
  document.getElementById("automationPanel").classList.remove("open");
}

bindModalBackdrop(
  document.getElementById("automationPanel"),
  closeAutomationPanel,
);

function switchAutoTab(tab, btn) {
  closeAutomationRuleEditor();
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
  automationTables.rules(data.rules, {
    toggle: toggleAutomationRule,
    target: setRuleChatTargeting,
    remove: deleteAutomationRule,
  });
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
                <select id="autoSource" class="sa-input settings-select"><option value="microsoft365">Microsoft 365 Inbox</option></select>
            </div>
            <div class="modal-field">
                <label for="autoFrom">From (email or domain)</label>
                <input type="text" id="autoFrom" class="sa-input auth-card-input">
            </div>
            <div class="modal-field">
                <label for="autoSubject">Subject contains <span>(optional)</span></label>
                <input type="text" id="autoSubject" class="sa-input auth-card-input">
            </div>
            <div class="modal-field">
                <label for="autoBody">Body contains <span>(optional)</span></label>
                <input type="text" id="autoBody" class="sa-input auth-card-input">
            </div>`;
    action.innerHTML = `
            <div class="modal-heading"><h3>Message handling</h3></div>
            <div class="modal-field">
                <label for="autoPurpose">Purpose</label>
                <input type="text" id="autoPurpose" class="sa-input auth-card-input" placeholder="e.g. Summarize GitHub PR notifications">
            </div>
            <div class="modal-field">
                <label for="autoAction">Action</label>
                <select id="autoAction" class="sa-input settings-select">
                    <option value="dispatch">Dispatch (notify agent to read email)</option>
                    <option value="summary">Summary (metadata only)</option>
                    <option value="drop">Drop</option>
                </select>
            </div>
            <label><input type="checkbox" id="autoFireOnce" class="ui-checkbox">Fire once</label>
            <div class="modal-field">
                <label><input type="checkbox" id="autoChatTargeting" aria-describedby="autoTargetHelp" class="ui-checkbox">Allow subject chat targeting</label>
                <p id="autoTargetHelp">Matching senders can route subjects containing [chat:1234abcd] to any existing chat whose ID they know. Busy chats queue messages. The rule must match; the token does not bypass rules.</p>
            </div>
            <div class="modal-field">
                <label for="autoBackend">Agent account</label>
                <select id="autoBackend" class="sa-input settings-select"></select>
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
                <textarea id="autoTask" class="sa-input auth-card-input" rows="4"></textarea>
            </div>`;
    if (type === "schedule") {
      trigger.insertAdjacentHTML(
        "beforeend",
        `
            <div class="modal-field">
                <label for="autoSchedType">Schedule type</label>
                <select id="autoSchedType" class="sa-input settings-select" onchange="updateSchedInput()">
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
                <input type="text" id="autoContext" class="sa-input auth-card-input">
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
      '<label for="autoSchedTime">Start time</label><input type="time" id="autoSchedTime" class="sa-input auth-card-input">';
  } else {
    c.innerHTML = `<label for="autoSchedInterval">Interval</label><select id="autoSchedInterval" class="sa-input settings-select">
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
  closeAutomationRuleEditor();
  loadAutomationRules();
  loadSubagents();
});

function loadSubagents() {
  emitWithCsrf("list_subagents");
}

socket.on("subagents_list", (data) => {
  automationTables.subagents(data.subagents, {
    view: viewSubagent,
    terminate: terminateSubagent,
    remove: deleteSubagent,
  });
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
    '<button onclick="closeAlert()" class="ui-action cancel">Close</button>';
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
  automationTables.history(data.history);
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
                <label><input type="checkbox" id="mpActionDispatch" ${actions.includes("dispatch") ? "checked" : ""} class="ui-checkbox">Dispatch</label>
                <label><input type="checkbox" id="mpActionSummary" ${actions.includes("summary") ? "checked" : ""} class="ui-checkbox">Summary</label>
              </div>
            </div>
            <div class="modal-field" id="autoDomainField"></div>
            <div class="modal-field">
              <label for="mpTtl">Maximum TTL (hours)</label>
              <input type="number" id="mpTtl" class="sa-input settings-input" value="${Number(p.max_ttl_hours || 72)}">
            </div>
            <div class="modal-field">
              <label for="mpMaxRules">Maximum active rules</label>
              <input type="number" id="mpMaxRules" class="sa-input settings-input" value="${Number(p.max_active_agent_rules || 10)}">
            </div>
            <label><input type="checkbox" id="mpFireOnce" ${p.require_fire_once_for_agent ? "checked" : ""} class="ui-checkbox">Require agent rules to fire only once</label>
          </div>
        </div>
        <div class="modal-actions"><button class="sa-btn ui-action" onclick="saveMetaPolicy()">Save policy</button></div>
    `;
  bindNumberStepper(document.getElementById("mpTtl"));
  bindNumberStepper(document.getElementById("mpMaxRules"));
  renderAllowedDomains(p.allowed_domains || []);
});

function saveMetaPolicy() {
  const actions = [];
  if (document.getElementById("mpActionDispatch").checked)
    actions.push("dispatch");
  if (document.getElementById("mpActionSummary").checked)
    actions.push("summary");
  emitWithCsrf("automation_update_meta_policy", {
    policy: {
      allowed_actions: actions,
      allowed_domains: readAllowedDomains(),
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
