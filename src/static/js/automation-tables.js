function bindAutomationRuleEditor(create, prepare) {
  const form = document.getElementById("autoRuleEditor");
  const table = document.querySelector("#autoTabRules .settings-table");
  const add = table.querySelector(".auth-add-btn");
  function close() {
    form.hidden = true;
    table.hidden = false;
    form.reset();
  }
  add.onclick = () => {
    prepare?.();
    table.hidden = true;
    form.hidden = false;
    form.closest(".modal-body").scrollTop = 0;
    form.querySelector("input, textarea").focus();
  };
  form.querySelector(".template-btn").onclick = () => {
    close();
    add.focus();
  };
  form.onsubmit = (event) => {
    event.preventDefault();
    create();
  };
  return close;
}

function renderAllowedDomains(domains) {
  const field = document.getElementById("autoDomainField");
  field.innerHTML = `
    <label for="mpDomains">Allowed domains</label>
    <textarea id="mpDomains" class="sa-input auth-card-input" rows="4" autocapitalize="none" autocomplete="off" spellcheck="false" aria-describedby="mpDomainHelp" placeholder="example.com&#10;mail.example.org"></textarea>
    <p id="mpDomainHelp">Enter one exact domain per line. Leave blank to allow all domains.</p>`;
  field.querySelector("textarea").value = domains.join("\n");
}

function readAllowedDomains() {
  return document
    .getElementById("mpDomains")
    .value.split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

const automationTables = (() => {
  const icons = {
    View: '<path d="M1 8s3-5 7-5 7 5 7 5-3 5-7 5-7-5-7-5Z"/><circle cx="8" cy="8" r="2"/>',
    Terminate: '<rect x="3" y="3" width="10" height="10" rx="1"/>',
    Delete: '<path d="M2 2l12 12M14 2 2 14"/>',
  };
  function node(tag, className, text) {
    const el = document.createElement(tag);
    el.className = className;
    if (text != null) el.textContent = text;
    return el;
  }
  function action(label, name, run) {
    const button = node(
      "button",
      label === "Delete" ? "icon-btn danger" : "icon-btn",
    );
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", `${label} ${name}`);
    button.innerHTML = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[label]}</svg>`;
    button.onclick = run;
    return button;
  }
  function check(id, label, checked, change) {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.className = "ui-checkbox";
    input.id = id;
    input.checked = checked;
    input.setAttribute("aria-label", label);
    input.onchange = () => change(input.checked);
    return input;
  }
  function description(name, entries) {
    const cell = node("div", "context-col-name");
    cell.append(node("div", "context-item-name", name));
    for (const [label, value] of entries) {
      if (value == null || value === "") continue;
      cell.append(node("div", "context-item-desc", `${label}: ${value}`));
    }
    return cell;
  }
  function badge(text, status) {
    return node("span", `sa-badge ${status}`, text);
  }
  function table(id, columns, items, empty, cells) {
    const list = document.getElementById(id);
    if (!items.length) {
      list.replaceChildren(node("div", "sa-empty", empty));
      return;
    }
    const header = node("div", "context-list-header");
    for (const [key, text] of columns)
      header.append(node("span", `context-col-${key}`, text));
    const rows = items.map((item) => {
      const row = node("div", "context-list-row");
      row.append(...cells(item));
      return row;
    });
    const focused =
      list.contains(document.activeElement) && document.activeElement.id;
    list.replaceChildren(header, ...rows);
    if (focused)
      document.getElementById(focused)?.focus({ preventScroll: true });
  }
  function rules(items, { toggle, target, remove }) {
    table(
      "automationRulesList",
      [
        ["name", "Rule"],
        ["meta", "Trigger"],
        ["enable", "Enabled"],
        ["actions", ""],
      ],
      items,
      "No rules. Default: drop all inbound.",
      (r) => {
        const trigger = r.trigger || {};
        const inbound = trigger.type === "inbound";
        const name = r.name || r.id;
        const info = description(name, [
          ["From", trigger.from],
          [
            "Account",
            inbound && r.action !== "drop"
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
            r.expires_at
              ? new Date(r.expires_at).toLocaleString([], { hourCycle: "h23" })
              : null,
          ],
        ]);
        if (info.childElementCount === 1)
          info.append(node("div", "context-item-desc", "Any"));
        if (inbound && r.created_by === "owner") {
          const label = node("label", "modal-check");
          label.append(
            check(
              `auto-target-${r.id}`,
              `Allow subject chat targeting for ${name}`,
              r.allow_chat_targeting,
              (value) => target(r.id, value),
            ),
            "Allow subject chat targeting",
          );
          info.append(
            label,
            node(
              "div",
              "context-item-desc",
              "Matching senders can route [chat:1234abcd] to any existing chat whose ID they know. Busy chats queue messages.",
            ),
          );
        }
        const type = node("div", "context-col-meta sa-badges");
        type.append(
          badge(
            trigger.type || "?",
            r.enabled ? (inbound ? "running" : "scheduled") : "",
          ),
        );
        if (r.created_by === "agent") type.append(badge("agent", "agent"));
        if (r.fire_once) type.append(badge("once", "scheduled"));
        const enabled = node("label", "context-col-enable");
        enabled.append(
          check(`auto-enabled-${r.id}`, `Enable ${name}`, r.enabled, (value) =>
            toggle(r.id, value),
          ),
          node("span", "", "Enabled"),
        );
        const actions = node("div", "context-col-actions");
        actions.append(action("Delete", name, () => remove(r.id)));
        return [info, type, enabled, actions];
      },
    );
  }
  function subagents(items, { view, terminate, remove }) {
    table(
      "automationSubagentsList",
      [
        ["name", "Subagent"],
        ["meta", "Status"],
        ["actions", ""],
      ],
      items,
      "No running subagents",
      (s) => {
        const info = description(s.task_id, [
          ["Task", s.task],
          ["Schedule", s.schedule],
          ["Current step", s.current_step],
        ]);
        const status = node("div", "context-col-meta");
        const tone = ["running", "completed", "failed"].includes(s.status)
          ? s.status
          : s.schedule
            ? "scheduled"
            : "";
        status.append(
          badge(
            s.status + (s.progress > 0 ? ` ${Number(s.progress)}%` : ""),
            tone,
          ),
        );
        const actions = node("div", "context-col-actions");
        actions.append(
          action("View", s.task_id, () => view(s.task_id)),
          action("Terminate", s.task_id, () => terminate(s.task_id)),
          action("Delete", s.task_id, () => remove(s.task_id)),
        );
        return [info, status, actions];
      },
    );
  }
  function history(items) {
    table(
      "automationHistoryList",
      [
        ["name", "Rule"],
        ["meta", "Action"],
        ["meta", "Time"],
      ],
      items.slice().reverse(),
      "No history yet",
      (h) => {
        const info = description(h.rule_name || h.rule_id, [
          ["From", h.message_from],
          ["Subject", h.message_subject],
          ["Subagent", h.task_id],
          ["Chat", h.session_id],
          ["Routing", h.routing],
          ["Error", h.error],
        ]);
        const inbound = h.trigger_type === "inbound";
        const type = node("div", "context-col-meta");
        type.append(
          badge(
            inbound ? h.action : h.trigger_type,
            inbound ? "running" : "scheduled",
          ),
        );
        return [
          info,
          type,
          node(
            "span",
            "context-col-meta",
            new Date(h.timestamp).toLocaleString([], { hourCycle: "h23" }),
          ),
        ];
      },
    );
  }
  return { rules, subagents, history };
})();
