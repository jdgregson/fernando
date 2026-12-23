const assert = require("node:assert/strict");
const fs = require("node:fs");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

function automationFixture(t) {
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"), {
    runScripts: "outside-only",
  });
  t.after(() => dom.window.close());
  const win = dom.window;
  const handlers = new Map();
  const sent = [];
  win.socket = { on: (key, handler) => handlers.set(key, handler) };
  win.emitWithCsrf = (key, data) => sent.push([key, JSON.stringify(data)]);
  win.showConfirm = async () => true;
  win.eval(
    ["modal", "number-stepper", "automation-tables", "automation"]
      .map((file) => fs.readFileSync(`src/static/js/${file}.js`, "utf8"))
      .join("\n"),
  );
  return { win, handlers, sent };
}

test("Add rule is the only editor entry point and Cancel returns to Rules", (t) => {
  const { win, handlers, sent } = automationFixture(t);
  const doc = win.document;
  assert.deepEqual(
    [...doc.querySelectorAll(".auto-tab")].map((tab) => tab.textContent),
    ["Rules", "Subagents", "History", "Policy"],
  );
  const add = doc.querySelector("#autoTabRules .auth-add-btn");
  const editor = doc.querySelector("#autoTabRules form");
  assert.ok(editor.hidden);
  add.click();
  assert.ok(!editor.hidden);
  assert.ok(add.closest(".settings-table").hidden);
  doc.querySelector("#autoRuleName").value = "Draft";
  editor.querySelector(".template-btn").click();
  assert.ok(editor.hidden);
  assert.equal(doc.activeElement, add);
  assert.equal(sent.length, 0);
  add.click();
  assert.equal(doc.querySelector("#autoRuleName").value, "");
  doc.querySelector("#autoTask").value = "Review notes";
  editor.requestSubmit();
  assert.equal(sent[0][0], "automation_create_rule");
  win.showAlert = () => {};
  handlers.get("automation_rule_created")();
  assert.ok(editor.hidden);
  assert.ok(!add.closest(".settings-table").hidden);
  add.click();
  win.closeAutomationPanel();
  assert.ok(editor.hidden);
});

test("domain policy loads and saves a newline list without changing empty-list semantics", (t) => {
  const { win, handlers, sent } = automationFixture(t);
  handlers.get("automation_meta_policy")({
    policy: { allowed_domains: ["example.com", "mail.example.org"] },
  });
  const domains = win.document.querySelector("textarea#mpDomains");
  assert.equal(domains.value, "example.com\nmail.example.org");
  domains.value = " example.org \r\n\n mail.example.com \n";
  win.saveMetaPolicy();
  assert.deepEqual(JSON.parse(sent.at(-1)[1]).policy.allowed_domains, [
    "example.org",
    "mail.example.com",
  ]);
  domains.value = "   \n";
  win.saveMetaPolicy();
  assert.deepEqual(JSON.parse(sent.at(-1)[1]).policy.allowed_domains, []);
});

test("Automation tables preserve rule permissions, actions, and newest-first history", async (t) => {
  const { win, handlers, sent } = automationFixture(t);
  const list = (id) =>
    win.document.querySelector(
      `#automationPanel .settings-table #automation${id}List`,
    );
  const rules = list("Rules");
  const data = {
    rules: [
      {
        id: "one",
        name: "Example",
        trigger: { type: "inbound" },
        created_by: "owner",
        enabled: true,
      },
      {
        id: "two",
        name: "Second",
        trigger: { type: "inbound" },
        created_by: "agent",
        fire_once: true,
      },
    ],
  };
  handlers.get("automation_rules")(data);
  assert.equal(rules.querySelectorAll(".context-list-row").length, 2);
  assert.equal(rules.querySelectorAll(".modal-check input").length, 1);
  const enabled = rules.querySelector(".context-col-enable input");
  enabled.focus();
  enabled.click();
  rules.querySelector(".modal-check input").click();
  handlers.get("automation_rules")(data);
  assert.equal(win.document.activeElement.id, enabled.id);
  await rules.querySelector(".danger").onclick();
  assert.deepEqual(sent, [
    ["automation_toggle_rule", '{"rule_id":"one","enabled":false}'],
    [
      "automation_update_rule",
      '{"rule_id":"one","updates":{"allow_chat_targeting":true}}',
    ],
    ["automation_delete_rule", '{"rule_id":"one"}'],
  ]);
  handlers.get("subagents_list")({
    subagents: [
      {
        task_id: "task",
        status: "running",
        progress: 35,
        task: "<b>literal</b>",
      },
    ],
  });
  const agents = list("Subagents");
  assert.match(agents.textContent, /35%/);
  assert.equal(agents.querySelector("b"), null);
  for (const button of agents.querySelectorAll(".icon-btn")) {
    await button.onclick();
  }
  assert.deepEqual(
    sent.slice(3).map(([key]) => key),
    ["get_subagent_status", "terminate_subagent", "delete_subagent"],
  );
  handlers.get("automation_history")({
    history: [
      { rule_name: "Old", timestamp: 0 },
      {
        rule_name: "Latest",
        timestamp: 1000,
        message_subject: "<img>",
        error: "Failed",
      },
    ],
  });
  const history = list("History");
  assert.equal(
    history.querySelector(".context-item-name").textContent,
    "Latest",
  );
  assert.equal(history.querySelector("img"), null);
  assert.match(history.textContent, /Error: Failed/);
  handlers.get("automation_history")({ history: [] });
  assert.ok(history.querySelector(".sa-empty"));
});

test("MCP, Steering, Templates and Repositories share table containers and editing patterns", async (t) => {
  const dom = new JSDOM(fs.readFileSync("src/templates/index.html", "utf8"), {
    url: "https://fernando.test/",
    runScripts: "outside-only",
    pretendToBeVisual: true,
  });
  t.after(() => dom.window.close());
  const win = dom.window;
  win.FERNANDO_API_KEY = "fixture";
  win.fetch = async () => ({
    ok: true,
    json: async () => ({
      repositories: [
        {
          id: "repo",
          name: "Project",
          remote: "git@github.com:owner/project.git",
          public_key: "ssh-ed25519 fixture",
          unlocked: false,
          encrypted: true,
        },
      ],
      requests: [],
      clones: [],
      clone_root: "/fixture/repos",
    }),
  });
  win.eval(fs.readFileSync("src/static/js/modal.js", "utf8"));
  win.eval(
    fs.readFileSync("src/static/js/context.js", "utf8") +
      `\ncontextConfig = ${JSON.stringify({ servers: { system: { description: "Tools", global: true, kiro: { command: "python", args: ["tool.py"] } } }, documents: { policy: { name: "Policy", path: "/fixture/policy.md", global: true } }, templates: { standard: { name: "Standard", servers: ["system"], documents: ["policy"] } } })}; renderMcpServerList(); renderSteeringList(); renderTemplatesList();`,
  );
  win.eval(fs.readFileSync("src/static/js/number-stepper.js", "utf8"));
  win.eval(fs.readFileSync("src/static/js/repositories.js", "utf8"));
  await new Promise((resolve) => setTimeout(resolve, 30));
  for (const id of [
    "mcpServerList",
    "steeringList",
    "templatesList",
    "repositoryList",
  ]) {
    const list = win.document.getElementById(id);
    assert(list.classList.contains("settings-table"));
    assert(list.querySelector(".context-list-header .context-col-name"));
    assert(
      list.querySelector(
        ".context-list-row .context-col-actions button[title=Edit]",
      ),
    );
    assert.equal(
      list.querySelectorAll(".context-list-row .context-col-actions button")
        .length,
      id === "repositoryList" ? 3 : 2,
    );
    assert(list.lastElementChild.classList.contains("settings-add-row"));
  }
  assert.equal(
    win.document.querySelectorAll(".steering-row input[type=text]").length,
    0,
  );
  const saved = [];
  win.contextAction = async (event, payload) => {
    saved.push(payload.config);
    return payload.config;
  };
  win.startEditSteering("policy");
  win.document.getElementById("steeringNameInput").value = "Edited policy";
  win.document.getElementById("steeringPathInput").value = "/fixture/edited.md";
  await win.saveSteeringEdit();
  assert.equal(saved[0].documents.policy.global, true);
  assert.equal(saved[0].documents.policy.path, "/fixture/edited.md");
  assert.match(
    win.document.getElementById("steeringList").textContent,
    /Edited policy/,
  );
  win.startEditSteering("policy");
  win.document.getElementById("steeringNameInput").value = "Unsaved";
  win.cancelSteeringEdit();
  assert.equal(saved.length, 1);
  assert.doesNotMatch(
    win.document.getElementById("steeringList").textContent,
    /Unsaved/,
  );
  win.startEditTemplate("standard");
  assert.equal(win.document.getElementById("templateServersChecklist"), null);
  assert.doesNotMatch(
    win.document.getElementById("templatesList").textContent,
    /MCP/,
  );
  await win.saveTemplate();
  assert.deepEqual(Object.keys(saved[1].templates.standard).sort(), [
    "documents",
    "initial_prompt",
    "name",
  ]);
  assert.equal(saved[1].servers.system.global, true);
});
