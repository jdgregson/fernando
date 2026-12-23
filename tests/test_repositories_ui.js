const assert = require("node:assert/strict");
const fs = require("node:fs");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

const repository = () => ({
  id: "fixture",
  name: "cockpit-machines",
  remote: "git@github.com:jdgregson/cockpit-machines.git",
  public_key: "ssh-ed25519 AAAA-fixture",
  fingerprint: "SHA256:fixture",
  encrypted: 1,
  unlocked: false,
  expires_at: null,
  deploy_keys_url:
    "https://github.com/jdgregson/cockpit-machines/settings/keys",
});
const tick = () => new Promise((resolve) => setTimeout(resolve, 25));
function setup(initial) {
  const dom = new JSDOM(
    '<!doctype html><body><iframe title="chat"></iframe><div id="settingsModal"><div id="settingsTabRepositories"><button id="repositoriesTabButton"></button><div id="repositoryMessage"></div><div id="repositoryList"></div></div></div></body>',
    {
      url: "https://fernando.test/",
      runScripts: "outside-only",
      pretendToBeVisual: true,
    },
  );
  const win = dom.window;
  win.FERNANDO_API_KEY = "fixture";
  win.socket = { connected: false };
  win.chatReferenceSidebar = {
    requester: (id) => win.document.createTextNode(id),
  };
  win.HTMLElement.prototype.scrollIntoView = function () {};
  win.bindModalBackdrop = (element, callback) => {
    element.onclick = (event) => {
      if (event.target === element) callback();
    };
  };
  win.openSettings = () =>
    win.document.getElementById("settingsModal").classList.add("open");
  win.switchSettingsTab = () => win.loadRepositories();
  let data = {
    repositories: [],
    requests: [],
    clones: [],
    clone_root: "/home/fernando/fernando/data/repositories",
    ...initial,
  };
  const requests = [];
  win.fetch = async (url, options) => {
    if (options.method === "GET")
      return { ok: true, json: async () => structuredClone(data) };
    const body = JSON.parse(options.body);
    const action = url.split("/").pop();
    requests.push({ action, body });
    let result;
    if (action === "create") {
      result = { ...repository(), ...body, public_key: null };
      data.repositories.push(result);
    } else if (action === "generate") {
      data.repositories[0].public_key = "ssh-ed25519 generated-fixture";
      data.repositories[0].encrypted = !!body.passphrase;
      result = { ...data.repositories[0] };
    } else if (action === "unlock") {
      data.repositories[0].unlocked = true;
      data.repositories[0].expires_at =
        Date.now() / 1000 + body.duration_seconds;
      data.requests = [];
      result = { ...data.repositories[0] };
    } else if (action === "dismiss") {
      data.requests = data.requests.filter(
        (item) => item.id !== body.request_id,
      );
      result = { ok: true };
    } else if (action === "clone") {
      result = {
        id: "clone",
        repository_id: body.repository_id,
        destination: data.clone_root + "/" + body.folder,
        status: "running",
      };
      data.clones = [result];
    } else if (action === "update") {
      const item = data.repositories.find(
        (item) => item.id === body.repository_id,
      );
      Object.assign(item, { name: body.name, remote: body.remote });
      result = { ...item };
    } else if (action === "delete") {
      data.repositories = data.repositories.filter(
        (item) => item.id !== body.repository_id,
      );
      data.requests = data.requests.filter(
        (item) => item.repository_id !== body.repository_id,
      );
      data.clones = data.clones.filter(
        (item) => item.repository_id !== body.repository_id,
      );
      result = { deleted: true, checkout_preserved: true };
    }
    return { ok: true, json: async () => result };
  };
  win.eval(fs.readFileSync("src/static/js/number-stepper.js", "utf8"));
  win.eval(fs.readFileSync("src/static/js/repositories.js", "utf8"));
  const click = (text) => {
    const scope =
      win.document.querySelector("#repositoryDialog.open") || win.document;
    [...scope.querySelectorAll("button")]
      .find(
        (button) =>
          button.textContent === text ||
          button.getAttribute("aria-label") === text,
      )
      .click();
  };
  return {
    dom,
    win,
    requests,
    click,
    get data() {
      return data;
    },
    set data(value) {
      data = value;
    },
  };
}

test("repository creation stays in Settings through refresh and opens key setup after creation", async (t) => {
  const w = setup({});
  t.after(() => w.dom.window.close());
  await tick();
  w.click("+ Add Repository");
  const doc = w.win.document;
  assert.equal(doc.querySelector("#repositoryDialog.open"), null);
  w.click("Cancel");
  assert.equal(w.requests.length, 0);
  w.click("+ Add Repository");
  const remote = doc.querySelector("#repositoryList form input[required]");
  remote.value = repository().remote;
  w.data.clone_root = "/other";
  await w.win.loadRepositories();
  assert.equal(remote.isConnected, true);
  w.click("Continue");
  await tick();
  assert.deepEqual(w.requests, [
    { action: "create", body: { name: "", remote: repository().remote } },
  ]);
  assert.ok(doc.querySelector("#repositoryDialog.open input[type=password]"));
  assert.equal(doc.querySelector("#repositoryList form"), null);
});

test("passphrase is optional and confirmation appears only when populated", async (t) => {
  const w = setup({ repositories: [{ ...repository(), public_key: null }] });
  t.after(() => w.dom.window.close());
  await tick();
  const fields = w.win.document.querySelectorAll(
    "#repositoryDialog input[type=password]",
  );
  assert.equal(fields.length, 2);
  assert.match(fields[0].parentElement.textContent, /\(optional\)/);
  assert.equal(fields[0].required, false);
  assert.equal(fields[1].parentElement.hidden, true);
  assert.equal(
    w.win.document.querySelectorAll("input[type=checkbox]").length,
    0,
  );
  fields[0].value = "example";
  fields[0].dispatchEvent(new w.win.Event("input"));
  assert.equal(fields[1].parentElement.hidden, false);
  assert.equal(fields[1].required, true);
  fields[0].value = "";
  fields[0].dispatchEvent(new w.win.Event("input"));
  assert.equal(fields[1].parentElement.hidden, true);
  w.click("Create key");
  await tick();
  assert.equal(w.requests[0].body.no_passphrase, true);
  assert.match(
    w.win.document.getElementById("repositoryDialogTitle").textContent,
    /Add the key to GitHub/,
  );
  assert.equal(
    w.requests.some((item) => item.action === "clone"),
    false,
  );
});

test("pending unlock opens over the chat without opening Settings, including on first load", async (t) => {
  const w = setup({
    repositories: [repository()],
    requests: [
      {
        id: "request",
        chat_id: "12345678",
        repository_id: "fixture",
        duration: 3600,
        reason: "Push requested changes",
      },
    ],
  });
  t.after(() => w.dom.window.close());
  await tick();
  assert.equal(
    w.win.document.getElementById("settingsModal").classList.contains("open"),
    false,
  );
  assert.equal(
    w.win.document
      .getElementById("repositoryDialog")
      .classList.contains("open"),
    true,
  );
  assert.match(
    w.win.document.getElementById("repositoryDialog").textContent,
    /Push requested changes/,
  );
  const password = w.win.document.querySelector(
    "#repositoryDialog input[type=password]",
  );
  password.value = "fixture-password";
  const minutes = w.win.document.querySelector(
    '#repositoryDialog input[type="number"]',
  );
  assert.equal(minutes.value, "60");
  w.win.document.querySelector('#repositoryDialog [data-step="up"]').click();
  assert.equal(minutes.value, "61");
  await w.win.loadRepositories();
  assert.equal(password.value, "fixture-password");
  w.win.document.querySelector("#repositoryDialog button[type=submit]").click();
  await tick();
  assert.equal(w.requests[0].action, "unlock");
  assert.equal(w.requests[0].body.duration_seconds, 3660);
  assert.equal(w.requests[0].body.request_id, "request");
  assert.equal(
    w.win.document
      .getElementById("repositoryDialog")
      .classList.contains("open"),
    false,
  );
});

test("repository rows share the context table and retain edit fields across polling", async (t) => {
  const w = setup({ repositories: [repository()] });
  t.after(() => w.dom.window.close());
  await tick();
  const row = w.win.document.querySelector(".context-list-row.repository-row");
  assert(row.querySelector(".context-col-name .context-item-name"));
  assert(row.querySelector(".context-col-actions .repository-lock"));
  assert.equal(
    row.querySelector(".repository-lock").getAttribute("aria-label"),
    "Unlock",
  );
  assert.equal(row.querySelector(".repository-access-status"), null);
  assert(row.querySelector(".context-col-actions button[aria-label=Edit]"));
  assert.equal(
    [...row.querySelectorAll("button")].some(
      (button) => button.textContent === "Clone",
    ),
    false,
  );
  w.click("Edit");
  await tick();
  const name = w.win.document.querySelector(".repository-edit input");
  name.value = "Edited project";
  await w.win.loadRepositories();
  assert.equal(name.value, "Edited project");
  w.click("Save");
  await tick();
  assert.equal(w.requests[0].action, "update");
  assert.match(
    w.win.document.querySelector(".context-item-name").textContent,
    /Edited project/,
  );
});

test("clone is explicit and unlocks before starting; progress survives dialog closing", async (t) => {
  const w = setup({ repositories: [repository()] });
  t.after(() => w.dom.window.close());
  await tick();
  assert.equal(w.requests.length, 0);
  w.click("Edit");
  await tick();
  w.click("Clone");
  await tick();
  w.win.document.querySelector("#repositoryDialog input[type=password]").value =
    "fixture-password";
  w.click("Unlock and clone");
  await tick();
  assert.deepEqual(
    w.requests.map((item) => item.action),
    ["unlock", "clone"],
  );
  assert.equal(w.requests[1].body.folder, "cockpit-machines");
  assert.match(
    w.win.document.getElementById("repositoryDialogTitle").textContent,
    /Cloning/,
  );
  w.click("Run in background");
  await tick();
  w.data.clones[0].status = "completed";
  await w.win.loadRepositories();
  assert.match(
    w.win.document.getElementById("repositoryList").textContent,
    /Local folder/,
  );
  assert.match(
    w.win.document.getElementById("repositoryList").textContent,
    /completed/,
  );
});

test("Delete confirms local key removal and keeps the checkout", async (t) => {
  const w = setup({ repositories: [repository()] });
  t.after(() => w.dom.window.close());
  await tick();
  w.click("Delete");
  await tick();
  assert.match(
    w.win.document.getElementById("repositoryDialog").textContent,
    /code checkout will be kept/,
  );
  assert.match(
    w.win.document.getElementById("repositoryDialog").textContent,
    /GitHub separately/,
  );
  w.click("Delete repository");
  await tick();
  assert.equal(w.requests[0].action, "delete");
  assert.equal(w.requests[0].body.repository_id, "fixture");
  assert.equal(w.win.document.querySelector(".repository-row"), null);
});
