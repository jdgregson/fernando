const assert = require("node:assert/strict");
const fs = require("node:fs");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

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
