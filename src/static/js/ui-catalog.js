const catalog = document.querySelector("main");
const nav = catalog.querySelector("nav");
const article = catalog.querySelector("article");
const controlsOnly = document.querySelector("#controls-only");
const examples = document.querySelector("#examples");
const layoutTargets = document.getElementById("layout-targets");
document.getElementById("layout-defender").onchange = ({ target }) => {
  layoutTargets.hidden = !target.checked;
};
for (const [name, options] of [
  ["Real-time protection", ["Enabled", "Disabled"]],
  ["Behavior monitoring", ["Enabled", "Disabled", "Default"]],
  ["Network protection", ["Enabled", "Disabled"]],
  ["Network enforcement", ["Block", "Audit", "Disabled"]],
  ["Cloud protection", ["Enabled", "Disabled"]],
  ["Tamper protection", ["Block", "Audit", "Disabled"]],
]) {
  const row = document.createElement("div");
  row.className = "modal-field";
  const label = document.createElement("label");
  const select = document.createElement("select");
  select.id =
    label.htmlFor = `layout-target-${layoutTargets.childElementCount}`;
  label.textContent = `${name} target`;
  select.className = "settings-select";
  for (const option of [...options, "Don’t check"])
    select.add(new Option(option));
  row.append(label, select);
  layoutTargets.append(row);
}
const layoutLimits = document.getElementById("layout-limits");
for (const [resource, warning, critical] of [
  ["Memory", 65, 80],
  ["Disk", 65, 80],
  ["CPU", 95, 100],
  ["Load (per core)", 1.5, 2],
]) {
  const load = resource === "Load (per core)";
  const row = document.createElement("div");
  row.className = "modal-field";
  const title = document.createElement("h4");
  title.className = "modal-field-title";
  title.textContent = resource;
  const measures = document.createElement("div");
  measures.className = "modal-measures";
  row.append(title, measures);
  layoutLimits.append(row);
  for (const [level, value] of [
    ["Warning", warning],
    ["Critical", critical],
  ]) {
    const measure = document.createElement("div");
    measure.className = "modal-measure";
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.id = label.htmlFor = `layout-${load ? "Load" : resource}-${level}`;
    input.type = "number";
    input.className = "settings-input";
    input.min = 0;
    input.max = load ? 10 : 100;
    input.step = load ? 0.1 : 1;
    input.value = value;
    label.textContent = level;
    measure.append(label, input);
    if (!load) measure.append("%");
    measures.append(measure);
  }
}
catalog.querySelectorAll('input[type="number"]').forEach(bindNumberStepper);
const paletteStyles = getComputedStyle(document.documentElement);
function addSwatch(grid, label, color, token) {
  const item = document.createElement("div");
  item.style.setProperty("--swatch", color);
  const value = document.createElement("code");
  value.textContent = color;
  item.append(label, value);
  if (token) {
    const name = document.createElement("code");
    name.textContent = token;
    item.append(name);
  }
  document.getElementById(grid).append(item);
}
for (const [key, label] of Object.entries({
  field: "Inset · fields, tools, inline code",
  panel: "Canvas · headers, code blocks",
  surface: "Surface · menus, dialogs, assistant",
  raised: "Raised · user messages, table headers",
  divider: "Divider · outlines and separators",
  highlight: "Highlight · progress and rows",
  accent: "Primary · buttons and checks",
  focus: "Focus · rings and underlines",
  secondary: "Secondary · labels and durations",
})) {
  const token = `--ui-${key}`;
  addSwatch(
    "ui-blues",
    label,
    paletteStyles.getPropertyValue(token).trim(),
    token,
  );
}
for (const hue of ["red", "yellow", "green", "cyan", "blue", "magenta"]) {
  const token = `--wheel-${hue}`;
  addSwatch(
    "wheel-stops",
    hue,
    paletteStyles.getPropertyValue(token).trim(),
    token,
  );
}
for (const color of GROUP_COLORS) addSwatch("group-presets", "", color);
const layout = new ResizeObserver((changes) => {
  const unit = parseFloat(getComputedStyle(examples).gridAutoRows);
  for (const { target, borderBoxSize } of changes) {
    const rows = Math.ceil((borderBoxSize[0].blockSize + 12) / unit);
    target.style.setProperty("--rows", rows);
  }
});
function setCatalogView() {
  article.classList.toggle("controls-only", controlsOnly.checked);
  layout.disconnect();
  if (controlsOnly.checked) {
    for (const section of examples.querySelectorAll(
      "section:not(#ui-palette)",
    )) {
      layout.observe(section, { box: "border-box" });
    }
  }
}
controlsOnly.onchange = setCatalogView;
setCatalogView();
const ios =
  /iPhone|iPad|iPod/.test(navigator.userAgent) ||
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
document.body.classList.toggle("ios", ios);
for (const heading of catalog.querySelectorAll(
  ".catalog-group, section h2 a",
)) {
  if (heading.matches(".catalog-group")) {
    const links = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = heading.textContent;
    links.append(title);
    nav.append(links);
  } else {
    nav.lastElementChild.append(heading.cloneNode(true));
  }
}
CopyControls.observe(document.querySelector("#copy-action"));

const quota = createOpenAIUsage(
  document.querySelector("#quota-usage .provider-profile-quota"),
  null,
  { inline: true },
);
quota.data = {
  windows: [
    { label: "5h", remaining_percent: 72, reset_after_seconds: 8100 },
    { label: "7d", remaining_percent: 34, reset_after_seconds: 190800 },
  ],
};
quota.render();
const quotaPreview = createOpenAIUsage(
  document.querySelector(".quota-preview"),
  null,
);
quotaPreview.data = quota.data;
quotaPreview.render();
quota.destroy();

const sampleLogs = {
  flask: [
    ["14:03:10", "web", "INFO", "Application ready"],
    ["14:03:12", "sessions", "DEBUG", "Restored 3 sessions"],
    ["14:03:13", "web", "INFO", "GET /static/ui.html 200"],
    ["14:03:14", "web", "INFO", "GET /static/css/index.css 200"],
    ["14:03:15", "web", "INFO", "GET /static/js/ui-catalog.js 200"],
    ["14:03:16", "web", "WARNING", "Request exceeded 500 ms"],
    ["14:03:19", "preview", "ERROR", "Preview request timed out"],
    ["14:03:20", "preview", "INFO", "Retry scheduled"],
    ["14:03:23", "preview", "INFO", "Preview ready"],
  ],
  journal: [
    ["14:03:08", "runtime", "INFO", "Starting services"],
    ["14:03:09", "tools", "INFO", "Connected to local tools"],
    ["14:03:10", "runtime", "INFO", "Ready"],
  ],
};
sampleLogs.errors = sampleLogs.flask.filter(([, , level]) => level === "ERROR");
const logTabs = document.querySelectorAll("#healthLogTabs button");
const logPanel = document.querySelector("#healthLogs");
function selectLogSource(tab) {
  for (const item of logTabs) {
    item.classList.toggle("active", item === tab);
    item.setAttribute("aria-selected", String(item === tab));
    item.tabIndex = item === tab ? 0 : -1;
  }
  logPanel.replaceChildren();
  logPanel.setAttribute("aria-label", tab.textContent);
  for (const record of sampleLogs[tab.dataset.source]) {
    const line = document.createElement("span");
    line.className = "health-log-" + record[2].toLowerCase();
    ["timestamp", "logger", "level", "message"].forEach((field, index) => {
      if (index) line.append(" ");
      const span = document.createElement("span");
      span.className = "health-log-" + field;
      span.textContent = record[index];
      line.append(span);
    });
    if (logPanel.childNodes.length) logPanel.append("\n");
    logPanel.append(line);
  }
  logPanel.parentElement.scrollTop = 0;
}
logTabs.forEach((tab, index) => {
  tab.onclick = () => selectLogSource(tab);
  tab.onkeydown = (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const offset = event.key === "ArrowRight" ? 1 : -1;
    const next = logTabs[(index + offset + logTabs.length) % logTabs.length];
    selectLogSource(next);
    next.focus();
  };
});
selectLogSource(logTabs[0]);

const filters = catalog.querySelector("[data-filters]");
const conversations = catalog.querySelector("[data-conversations]");
const entries = [...conversations.children];
filters.oninput = () => {
  const term = filters.querySelector("input").value.trim().toLowerCase();
  const status = filters.querySelector("select");
  const visible = entries.filter((row) => {
    const matches = row
      .querySelector(".context-col-name")
      .textContent.toLowerCase()
      .includes(term);
    const inList =
      !status.selectedIndex ||
      row.querySelector(".context-col-meta").textContent === status.value;
    return matches && inList;
  });
  conversations.replaceChildren(...visible);
  const count = visible.length;
  catalog.querySelector("[data-count]").textContent =
    `${count} ${count === 1 ? "conversation" : "conversations"}`;
};
filters.oninput();

document.addEventListener("keydown", (event) => {
  if (
    event.target.matches('[role="button"]') &&
    ["Enter", " "].includes(event.key)
  ) {
    event.preventDefault();
    event.target.click();
  }
});

const editor = document.querySelector("#edit-dialog form");
const field = editor.querySelector("input");
const addConnector = document.querySelector("#settings-table .auth-add-btn");
const connectorRows = document.querySelector("#connectorRows");
const rowTemplate = connectorRows
  .querySelector(".context-list-row")
  .cloneNode(true);
let opener;

function setRowName(row, name) {
  row.querySelector(".context-item-name").textContent = name;
  for (const button of row.querySelectorAll(".icon-btn")) {
    button.setAttribute("aria-label", `${button.title} ${name}`);
  }
}

const offlineRow = connectorRows.lastElementChild;
offlineRow.lastElementChild.replaceChildren(
  ...rowTemplate.querySelectorAll("button"),
);
setRowName(offlineRow, "Storage");

function validateName() {
  const empty = !field.value.trim();
  editor.querySelector("[type=submit]").disabled = empty;
  editor.querySelector(".repository-error").hidden = !empty;
  field.setAttribute("aria-invalid", String(empty));
}

field.oninput = validateName;
editor.onsubmit = (event) => {
  event.preventDefault();
  document.querySelector("#editor output").textContent = field.value.trim();
  dismissDialog();
};

const connectorEditor = document.querySelector("#connector-example-editor");
const connectorTable = connectorRows.closest(".settings-table");
const connectorName = connectorEditor.querySelector("input");
let connectorTrigger;
connectorTable.onclick = (event) => {
  const trigger = event.target.closest("[data-connector-editor]");
  if (!trigger) return;
  connectorTrigger = trigger;
  const row = trigger.closest(".context-list-row");
  connectorEditor.querySelector("h3").textContent = row
    ? "Edit connector"
    : "Add connector";
  connectorEditor.querySelector("[type=submit]").textContent = row
    ? "Save"
    : "Create";
  connectorName.value = row
    ? row.querySelector(".context-item-name").textContent
    : "";
  connectorTable.hidden = true;
  connectorEditor.hidden = false;
  connectorName.focus();
};
function closeConnectorEditor() {
  connectorEditor.hidden = true;
  connectorTable.hidden = false;
  connectorTrigger.focus();
}
connectorEditor.querySelector("[type=button]").onclick = closeConnectorEditor;
connectorEditor.onsubmit = (event) => {
  event.preventDefault();
  const name = connectorName.value.trim();
  if (!name) return;
  if (connectorTrigger === addConnector) {
    const row = offlineRow.cloneNode(true);
    setRowName(row, name);
    row.querySelector(".context-item-desc").textContent = "Sample connector";
    connectorRows.append(row);
  } else {
    setRowName(connectorTrigger.closest(".context-list-row"), name);
  }
  closeConnectorEditor();
};

function dismissDialog() {
  if (document.getElementById("automationPanel").classList.contains("open"))
    closeSampleRule();
  document.querySelector("body > .open").classList.remove("open");
  catalog.inert = false;
  opener.focus({ preventScroll: true });
}

const targetGroup = document.querySelector(".group-target");
targetGroup.onchange = () =>
  targetGroup.style.setProperty("--target-group-color", targetGroup.value);
targetGroup.onchange();
const detailsSample = document.querySelector("#chat-disclosures");
for (const header of detailsSample.querySelectorAll("[aria-expanded]")) {
  header.onclick = () => {
    const expanded = header.getAttribute("aria-expanded") !== "true";
    header.setAttribute("aria-expanded", String(expanded));
    if (header.matches(".stats-clickable")) {
      detailsSample.querySelector(".session-meta-section").hidden = !expanded;
    } else if (header.matches(".task-bar-head")) {
      header.parentElement.classList.toggle("open", expanded);
    } else {
      header.nextElementSibling.hidden = !expanded;
      if (header.matches(".thinking-header"))
        header.querySelector(".thinking-arrow").textContent = expanded
          ? "▼"
          : "▶";
      else
        header
          .querySelector(".tool-server-arrow")
          .classList.toggle("open", expanded);
    }
  };
}
for (const choice of detailsSample.querySelectorAll(
  ".tool-list-item, .session-meta-value, .msg",
)) {
  choice.onclick = () => {
    detailsSample.querySelector("output").textContent =
      `Selected: ${choice.firstChild.textContent}`;
  };
}

function openDialog(id, trigger) {
  opener = trigger;
  const dialog = document.getElementById(id);
  if (id === "edit-dialog") {
    field.value = document.querySelector("#editor output").textContent;
    validateName();
  }
  catalog.inert = true;
  dialog.classList.add("open");
  dialog.querySelector("input, button, [tabindex]").focus();
}

for (const dialog of document.querySelectorAll("body > [aria-modal]")) {
  bindModalBackdrop(dialog, dismissDialog);
  dialog.onkeydown = (event) => {
    if (event.key === "Escape") dismissDialog();
    if (event.key !== "Tab") return;
    const focusable = [
      ...dialog.querySelectorAll("button:enabled, input, textarea, [tabindex]"),
    ].filter((el) => el.getClientRects().length);
    const first = focusable[0];
    const last = focusable.at(-1);
    if (document.activeElement === (event.shiftKey ? first : last)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    }
  };
  dialog.onclick = (event) => {
    const choice = event.target.closest(
      ".alert-modal-buttons button, [data-choice], .modal-close, [data-dismiss], .session-card",
    );
    if (!choice) return;
    const output = opener.closest(".sample").querySelector("output");
    if (
      choice.matches(
        ".alert-modal-buttons button:not(.cancel), [data-choice]",
      ) &&
      output
    ) {
      output.textContent = `Selected: ${choice.textContent}`;
    }
    if (choice.matches(".session-card"))
      output.textContent = `Selected: ${choice.querySelector(".session-card-title").textContent}`;
    if (choice.matches(".danger") && opener.closest(".context-list-row")) {
      opener.closest(".context-list-row").remove();
      opener = addConnector;
    }
    if (choice.matches(".danger") && opener.closest("#layout-rule")) {
      layoutDetails.hidden = true;
      layoutEditTab.disabled = true;
      layoutRestore.hidden = false;
      opener = layoutRestore;
      layoutOutput.textContent = "Sample task deleted.";
    }
    dismissDialog();
  };
}

catalog.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-dialog]");
  if (trigger) openDialog(trigger.dataset.dialog, trigger);
});
document.querySelector("[data-result]").onclick = ({ currentTarget }) => {
  currentTarget.closest(".sample").querySelector("output").textContent =
    currentTarget.dataset.result;
};
document.querySelector("#show-toast").onclick = () => {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.setAttribute("role", "status");
  toast.textContent = "Could not save sample";
  toast.onanimationend = () => toast.remove();
  document.body.append(toast);
};

const actions = document.querySelector("#actions");
const menuOutput = document.querySelector("#context-menu output");
const menu = document.querySelector("#menu-example").content.firstElementChild;
const deleteSample = createContextAction("Delete sample", menuIcons.delete);
deleteSample.classList.add("danger");
deleteSample.dataset.dialog = "delete-dialog";
menu.append(deleteSample);
const move = menu.querySelector("[data-submenu]");
markSubmenu(move);
menu.querySelector("label").onclick = (event) => event.stopPropagation();
menu.querySelector("input").onchange = (event) => {
  menuOutput.textContent = event.target.checked
    ? "Details visible"
    : "Details hidden";
};
menu.onclick = (event) => {
  const trigger = event.target.closest("[data-dialog]");
  if (trigger) openDialog(trigger.dataset.dialog, actions);
};

function positionPopup(popup, trigger) {
  document.body.append(popup);
  const rect = trigger.getBoundingClientRect();
  popup.style.left =
    Math.max(8, Math.min(rect.left, innerWidth - popup.offsetWidth - 8)) + "px";
  popup.style.top =
    Math.max(8, Math.min(rect.bottom, innerHeight - popup.offsetHeight - 8)) +
    "px";
}

actions.onclick = () => {
  dismissContextMenus();
  positionPopup(menu, actions);
  trackContextMenu(menu, move, (left, top) => {
    closeActiveSubmenu();
    const submenu = document
      .querySelector("#submenu-example")
      .content.firstElementChild.cloneNode(true);
    submenu.style.left = left + "px";
    submenu.style.top = top + "px";
    submenu.onclick = (event) => {
      const item = event.target.closest("button");
      if (!item) return;
      menuOutput.textContent = `Moved to ${item.textContent}`;
      dismissContextMenus();
      actions.focus();
    };
    mountSubmenu(submenu);
    if (document.activeElement === move)
      submenu.querySelector("button").focus();
  });
  menu.querySelector("button").focus({ preventScroll: true });
};

const reveal = document.querySelector("#reveal");
const sampleValue = document.querySelector("#sample-value");
reveal.onclick = () => {
  const visible = sampleValue.type === "password";
  sampleValue.type = visible ? "text" : "password";
  reveal.setAttribute("aria-pressed", String(visible));
};

function bindChoice(selector, select) {
  const buttons = document.querySelectorAll(selector);
  buttons.forEach((button, index) => {
    button.onclick = () => {
      for (const item of buttons) {
        item.classList.toggle("active", item === button);
        item.setAttribute("aria-pressed", String(item === button));
      }
      select(index);
    };
  });
}
bindChoice("#panel-tabs .sa-tab", (index) => {
  document
    .querySelectorAll("#panel-tabs .sample p")
    .forEach((panel, i) => (panel.hidden = i !== index));
});
const layouts = document.querySelector("#modal-layouts");
const layoutPanels = layouts.querySelectorAll(".modal-sections");
const layoutOutput = layouts.querySelector("output");
const layoutRule = layouts.querySelector("#layout-rule");
const layoutRestore = layouts.querySelector("#layout-restore");
layouts.querySelector("#layout-cards").onchange = ({ target }) => {
  for (const panel of layoutPanels)
    panel.classList.toggle("framed", target.checked);
};
const layoutEditor = layouts.querySelector("#layout-editor");
const layoutDetails = layouts.querySelector("#layout-details");
const [, layoutViewTab, layoutEditTab, layoutCreateTab] =
  layouts.querySelectorAll(".sa-tab");
const layoutName = layouts.querySelector("#layout-name");
const layoutTrigger = layouts.querySelector("#layout-trigger");
const layoutTime = layouts.querySelector("#layout-time");
const layoutTask = layouts.querySelector("#layout-task");
const layoutContext = layouts.querySelector("#layout-context");
const layoutToggle = layouts.querySelector("#layout-toggle");
let savedTask = {
  name: "Review build results",
  trigger: 1,
  time: "2027-01-04T09:00",
  task: "Summarize failures from the latest build.",
  context: "docs/builds.md",
  enabled: true,
};
function showTask() {
  layoutRule.querySelector("h3").textContent =
    savedTask.name || "Untitled task";
  layoutRule.querySelector("#layout-view-trigger").textContent =
    layoutTrigger.options[savedTask.trigger].textContent;
  const time = layoutRule.querySelector("#layout-view-time");
  time.parentElement.hidden = !savedTask.trigger;
  time.textContent = savedTask.time.replace("T", " ");
  layoutRule.querySelector("#layout-view-task").textContent = savedTask.task;
  layoutRule.querySelector("#layout-view-context").textContent =
    savedTask.context || "None";
  const badge = layoutRule.querySelector(".sa-badge");
  badge.classList.toggle("running", savedTask.enabled);
  badge.textContent = savedTask.enabled ? "Enabled" : "Disabled";
  layoutToggle.textContent = savedTask.enabled ? "Disable" : "Enable";
}
function updateLayoutTime() {
  layoutTime.disabled = layoutTime.parentElement.hidden =
    !layoutTrigger.selectedIndex;
}
layoutTrigger.onchange = updateLayoutTime;
let currentLayout = 0;
bindChoice("#modal-layouts .sa-tab", (index) => {
  if (currentLayout === index) return;
  currentLayout = index;
  const tab = layouts.querySelectorAll(".sa-tab")[index];
  layoutPanels.forEach(
    (panel) => (panel.hidden = panel.id !== tab.getAttribute("aria-controls")),
  );
  layoutOutput.textContent = "";
  if (tab === layoutViewTab) showTask();
  if (layoutEditor.hidden) return;
  const create = tab === layoutCreateTab;
  layoutEditor.querySelector("h3").textContent = create
    ? "New task"
    : "Edit task";
  layoutEditor.querySelector('[type="submit"]').textContent = create
    ? "Create"
    : "Save";
  layoutEditor.reset();
  if (!create) {
    layoutName.value = savedTask.name;
    layoutTrigger.selectedIndex = savedTask.trigger;
    layoutTime.value = savedTask.time;
    layoutTask.value = savedTask.task;
    layoutContext.value = savedTask.context;
  }
  updateLayoutTime();
});
layouts.querySelector("#layout-edit").onclick = () => {
  layoutEditTab.click();
  layoutName.focus();
};
function returnToView() {
  layoutViewTab.click();
  layoutViewTab.focus();
}
layouts.querySelector("#layout-cancel").onclick = returnToView;
layoutEditor.onsubmit = (event) => {
  event.preventDefault();
  const create = layoutCreateTab.classList.contains("active");
  savedTask = {
    name: layoutName.value.trim(),
    trigger: layoutTrigger.selectedIndex,
    time: layoutTime.disabled ? "" : layoutTime.value,
    task: layoutTask.value,
    context: layoutContext.value.trim(),
    enabled: create || savedTask.enabled,
  };
  layoutDetails.hidden = layoutEditTab.disabled = false;
  layoutRestore.hidden = true;
  returnToView();
  layoutOutput.textContent = create ? "Sample task created." : "Changes saved.";
};
layoutToggle.onclick = () => {
  savedTask.enabled = !savedTask.enabled;
  showTask();
};
layoutRestore.onclick = () => {
  layoutDetails.hidden = layoutEditTab.disabled = false;
  layoutRestore.hidden = true;
  layoutOutput.textContent = "Sample task restored.";
  layoutToggle.focus();
};
bindChoice("#automationPanel .auto-tab", (index) => {
  closeSampleRule();
  document
    .querySelectorAll(".auto-tab-content")
    .forEach((panel, i) => panel.classList.toggle("active", i === index));
});
let sampleRuleId = 0;
const sampleRules = [
  {
    id: "inbox",
    name: "Review build notifications",
    trigger: { type: "inbound", from: "builds@example.org" },
    created_by: "owner",
    enabled: true,
    purpose: "Report failed builds.",
  },
  {
    id: "notes",
    name: "Weekly review",
    trigger: { type: "schedule", cron: "0 9 * * 1" },
    task: "Review project notes",
    enabled: false,
  },
];
const sampleAgents = ["running", "scheduled", "completed", "failed"].map(
  (status, i) => ({
    task_id: `review-${i + 1}`,
    task: "Review project notes",
    status,
    progress: i ? 0 : 35,
    schedule: i === 1 ? "Monday at 09:00" : null,
  }),
);
function renderSampleRules() {
  automationTables.rules(sampleRules, {
    toggle(id, enabled) {
      sampleRules.find((rule) => rule.id === id).enabled = enabled;
      renderSampleRules();
    },
    target(id, value) {
      sampleRules.find((rule) => rule.id === id).allow_chat_targeting = value;
    },
    remove(id) {
      sampleRules.splice(
        sampleRules.findIndex((rule) => rule.id === id),
        1,
      );
      renderSampleRules();
    },
  });
}
function renderSampleAgents() {
  const output = document.querySelector("#automationPanel output");
  automationTables.subagents(sampleAgents, {
    view(id) {
      const agent = sampleAgents.find((item) => item.task_id === id);
      output.textContent = `${id}: ${agent.task} (${agent.status})`;
    },
    terminate(id) {
      const agent = sampleAgents.find((item) => item.task_id === id);
      agent.status = "terminated";
      agent.progress = 0;
      agent.schedule = null;
      renderSampleAgents();
    },
    remove(id) {
      sampleAgents.splice(
        sampleAgents.findIndex((item) => item.task_id === id),
        1,
      );
      output.textContent = "";
      renderSampleAgents();
    },
  });
}
renderSampleRules();
renderSampleAgents();
automationTables.history([
  {
    rule_name: "Weekly review",
    trigger_type: "schedule",
    task_id: "review-1",
    timestamp: Date.now() - 3600000,
  },
  {
    rule_name: "Review build notifications",
    trigger_type: "inbound",
    action: "summary",
    message_from: "builds@example.org",
    message_subject: "Build complete",
    timestamp: Date.now(),
  },
]);
const closeSampleRule = bindAutomationRuleEditor(() => {
  const task = document.querySelector("#task").value.trim();
  if (!task) return;
  sampleRules.push({
    id: `sample-${++sampleRuleId}`,
    name: task,
    enabled: true,
    trigger: { type: "immediate" },
    fire_once: document.querySelector("#autoRuleEditor input").checked,
  });
  renderSampleRules();
  document.querySelector("#automationPanel .auto-tab").click();
});
renderAllowedDomains(["example.com", "mail.example.org"]);
document.querySelector("#autoTabPolicy .sa-btn").onclick = () => {
  const domains = readAllowedDomains();
  renderAllowedDomains(domains);
  document.querySelector("#autoTabPolicy output").textContent =
    "Sample policy saved.";
};
bindChoice(".archive-switch-label", (index) => {
  document.querySelector("#active-list").hidden = index === 1;
  document.querySelector("#archived-list").hidden = index === 0;
  document.querySelector("#archiveSubagentFilter").hidden = index === 0;
});
document.querySelector("#archiveSubagentFilter input").onchange = (event) => {
  document.querySelector("#archived-child").hidden = !event.target.checked;
};
document.querySelector(".restore-btn").onclick = () => {
  document.querySelector("#active-list .session-name").textContent =
    "Previous draft";
  document.querySelector("#switchLabelActive").click();
};

const rail = document.querySelector("#sidebar-items");
for (const action of rail.querySelectorAll(
  ".conversation-search-preview, .new-group-btn",
)) {
  action.onclick = () =>
    (rail.querySelector("output").textContent = action.textContent.trim());
}
const healthIndicator = document.querySelector(".health-indicator");
healthIndicator.onclick = () => {
  const status = healthIndicator.classList.contains("warning")
    ? "unhealthy"
    : healthIndicator.classList.contains("unhealthy")
      ? "healthy"
      : "warning";
  healthIndicator.classList.toggle("warning", status === "warning");
  healthIndicator.classList.toggle("unhealthy", status === "unhealthy");
  healthIndicator.title = `System ${status}`;
};
for (const control of rail.querySelectorAll('[role="button"]'))
  bindSidebarButton(control);
const group = rail.querySelector(".group-wrapper");
const parent = rail.querySelector(".parent-chevron");
const chevron = rail.querySelector(".group-chevron");
chevron.onclick = () => {
  setSidebarGroupExpanded(group, !chevron.classList.contains("expanded"));
};
parent.onclick = () => {
  const expanded = parent.classList.toggle("expanded");
  parent.setAttribute("aria-expanded", String(expanded));
  parent.parentElement.classList.toggle("tree-joined", expanded);
  parent.parentElement.nextElementSibling.style.display = expanded
    ? ""
    : "none";
};
for (const row of rail.querySelectorAll(".group-header, .session-item")) {
  row.onclick = (event) => {
    if (
      event.target.closest(
        "button, .parent-chevron, .group-color-dot, .group-chevron",
      )
    )
      return;
    rail.querySelector(".active").classList.remove("active");
    row.classList.remove("secondary");
    row.classList.add("active");
  };
}
const dot = rail.querySelector(".group-color-dot");
const customColor = document.querySelector("#custom-color .sample");
const terminalSample = document.querySelector("#terminal-controls");
terminalSample.addEventListener("click", (event) => {
  if (event.target.matches(".terminal-key"))
    terminalSample.querySelector("output").textContent =
      event.target.textContent;
});
terminalSample.addEventListener("input", (event) => {
  terminalSample.querySelector("output").textContent = event.target.value;
});
const chatPreview = document.querySelector("#chat-controls iframe");
function themePreview() {
  const color = group.style.getPropertyValue("--group-color");
  chatPreview.style.borderColor = color;
  if (chatPreview.contentDocument?.getElementById("chatHeader"))
    themeChatPane(chatPreview.contentDocument, color, true);
}
chatPreview.addEventListener("load", themePreview);
function applyGroupColor(color) {
  group.style.setProperty("--group-color", color);
  group.style.setProperty("--group-foreground", groupColorForeground(color));
  themePreview();
}
function selectPreset(color) {
  applyGroupColor(color);
  customColor.replaceChildren(createCustomColorPanel(color, applyGroupColor));
}
selectPreset(group.style.getPropertyValue("--group-color"));
document.querySelector("#color-palette .sample").append(
  createColorPalette(selectPreset, () => {
    customColor.scrollIntoView({ block: "center" });
    customColor
      .querySelector(".group-color-ring")
      .focus({ preventScroll: true });
  }),
);
dot.onclick = () => {
  dismissContextMenus();
  showColorPicker(
    dot,
    group.style.getPropertyValue("--group-color"),
    selectPreset,
  );
};

const search = document.querySelector(".conversation-search");
const query = search.querySelector("input");
const clearSearch = search.querySelector(".conversation-search-field button");
const statusText = search.querySelector("[role=status]");
query.oninput = () => {
  const term = query.value.trim().toLowerCase();
  search.classList.toggle("searching", Boolean(term));
  clearSearch.hidden = !query.value;
  statusText.hidden = !term;
  statusText.textContent =
    ["Design review", "Research notes"]
      .filter((name) => name.toLowerCase().includes(term))
      .join(", ") || "No results";
};
clearSearch.onclick = () => {
  query.value = "";
  query.oninput();
  query.focus();
};
query.onkeydown = (event) => {
  if (event.key === "Escape") clearSearch.click();
};

const toolbar = document.querySelector("#outline-buttons");
const unsplit = toolbar.querySelector("[disabled]");
toolbar.querySelector(".top-bar").onclick = (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  if (button.matches(".pane-layout-controls button"))
    unsplit.disabled = !button.title.startsWith("Split");
  toolbar.querySelector("output").textContent = button.title;
};
