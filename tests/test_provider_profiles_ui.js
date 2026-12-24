const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");
const { JSDOM } = require("jsdom");

function page(methodLabel = "Builder ID") {
  const dom = new JSDOM(
    '<div id="accountLaunchDefaults"></div><div id="authenticatedProfiles"></div><div class="account-launch-card" tabindex="0"><div class="session-card-title">Chat</div><div id="launcher"></div></div>',
    { url: "https://fernando.test", runScripts: "outside-only" },
  );
  const win = dom.window;
  const requests = [];
  win.FERNANDO_API_KEY = "fixture";
  win.agentProviders = ["kiro", "opencode", "claude-code", "bedrock"].map(
    (id) => ({
      id,
      name: {
        kiro: "Kiro",
        opencode: "OpenCode",
        "claude-code": "Claude Code",
        bedrock: "AWS · Amazon Bedrock",
      }[id],
      enabled: true,
      installed: true,
    }),
  );
  win.accountLauncherDefault = {
    id: "primary",
    name: "Primary",
    backend: "opencode",
    default_model: "openai/test",
  };
  win.bindModalBackdrop = () => {};
  win.showAlert = (message) => {
    throw new Error(message);
  };
  win.fetch = async (url, options) => {
    requests.push({ url, options });
    if (url === "/api/provider-profiles" && options.method === "POST")
      return {
        ok: true,
        json: async () => ({
          id: "new-account",
          name: JSON.parse(options.body).name,
        }),
      };
    if (url.endsWith("/providers"))
      return {
        ok: true,
        json: async () => ({
          providers: [{ backend: "kiro", id: "kiro", name: "Kiro" }],
        }),
      };
    if (url.endsWith("/new-account/catalog"))
      return {
        ok: true,
        json: async () => ({
          providers: [
            {
              id: "kiro",
              name: "Kiro",
              connected: false,
              methods: [{ type: "oauth", label: methodLabel }],
            },
          ],
        }),
      };
    if (url.endsWith("/authenticate"))
      return {
        ok: true,
        json: async () => ({
          id: "flow",
          status: "pending",
          method: "auto",
          url: "https://auth.example/device",
          instructions: "Enter code ABCD-EFGH",
        }),
      };
    if (url.endsWith("/authentication/flow"))
      return {
        ok: true,
        json: async () => ({ id: "flow", status: "pending" }),
      };
    if (url.endsWith("/cancel"))
      return { ok: true, json: async () => ({ ok: true }) };
    if (url === "/api/provider-profiles")
      return {
        ok: true,
        json: async () => ({
          defaults: {
            chat: "primary",
            subagent: "kiro-one",
            project: "primary",
            job: "claude-one",
          },
          accounts: [
            {
              id: "primary",
              name: "Primary",
              native_tools: [{ name: "shell", label: "Shell", enabled: false }],
              backend: "opencode",
              provider: "openai",
              type: "oauth",
              connected: true,
              default_model: "openai/test",
              account_id: "4133a4ad-77d0-4094-88bb-09c61b285d83",
            },
            {
              id: "secondary",
              name: "Secondary",
              native_tools: [{ name: "shell", label: "Shell", enabled: true }],
              backend: "opencode",
              provider: "openai",
              type: "oauth",
              connected: true,
              default_model: "openai/test",
            },
            {
              id: "kiro-one",
              name: "Kiro one",
              backend: "kiro",
              provider: "kiro",
              connected: true,
              default_model: "openai/test",
              account_id:
                "Logged in with IAM Identity Center https://example.awsapps.com/start Profile: ExampleProfile arn:aws:codewhisperer:example",
            },
            {
              id: "claude-one",
              name: "Claude one",
              backend: "claude-code",
              provider: "claude-code",
              connected: true,
              default_model: "openai/test",
            },
            {
              id: "never-connected",
              name: "Unconnected placeholder",
              backend: "claude-code",
              provider: "claude-code",
              connected: false,
            },
          ],
        }),
      };
    if (url.startsWith("/api/openai_quota"))
      return {
        ok: true,
        json: async () => ({
          email: "account@example.com",
          plan_type: "pro",
          windows: [
            {
              label: "5h",
              remaining_percent: url.includes("primary") ? 80 : 20,
            },
          ],
        }),
      };
    if (url.endsWith("/default"))
      return { ok: true, json: async () => ({ ok: true }) };
    if (
      url.endsWith("/default-model") ||
      url.endsWith("/compaction") ||
      url.endsWith("/native-tool")
    )
      return { ok: true, json: async () => ({ ok: true }) };
    if (url.endsWith("/models"))
      return {
        ok: true,
        json: async () => ({
          models: [
            { id: "openai/test", name: "Test" },
            { id: "openai/other", name: "Other" },
          ],
        }),
      };
    if (url.endsWith("/catalog"))
      return {
        ok: true,
        json: async () => ({
          providers: [
            {
              id: "openai",
              name: "OpenAI",
              connected: true,
              methods: [{ type: "oauth", label: "Device login" }],
              models: [{ id: "openai/test", name: "Test" }],
            },
          ],
        }),
      };
    throw new Error("Unexpected request " + url);
  };
  for (const path of [
    "openai-usage.js",
    "model-options.js",
    "number-stepper.js",
    "provider-profiles.js",
  ]) {
    vm.runInContext(
      fs.readFileSync("src/static/js/" + path, "utf8"),
      dom.getInternalVMContext(),
    );
  }
  return { win, requests };
}

test("Add account reports an HTML error by HTTP status", async (t) => {
  const { win } = page();
  t.after(() => win.close());
  win.fetch = async () =>
    new Response("<html>internal error</html>", {
      status: 500,
      headers: { "Content-Type": "text/html" },
    });
  await win.providerProfiles.add();
  const provider = win.document.querySelector("select");
  provider.value = "opencode";
  await provider.onchange();
  assert.match(
    win.document.body.textContent,
    /Account request failed \(HTTP 500\)/,
  );
});

test("OpenCode gets one runtime entry and a separate provider selection", async (t) => {
  const { win, requests } = page();
  t.after(() => win.close());
  const fetch = win.fetch;
  let loads = 0;
  win.fetch = async (url, options) => {
    if (!url.endsWith("/providers")) return fetch(url, options);
    loads++;
    return Response.json({
      providers: [
        { backend: "kiro", id: "kiro", name: "Kiro" },
        {
          backend: "opencode",
          id: "custom-inference",
          name: "OpenCode · Custom OpenAI-compatible",
        },
        { backend: "opencode", id: "openai", name: "OpenCode · OpenAI" },
      ],
    });
  };
  await win.providerProfiles.add();
  const form = win.document.querySelector("form.provider-account-editor");
  assert.equal(form.nextElementSibling.id, "authenticatedProfiles");
  assert.equal(win.document.querySelector('[role="dialog"]'), null);
  const [runtime, upstream] = form.querySelectorAll("select");
  const save = form.querySelector("button[type=submit]");
  assert.deepEqual(
    Array.from(runtime.options, (o) => o.text),
    ["Kiro", "OpenCode", "Claude Code", "AWS · Amazon Bedrock"],
  );
  assert.equal(loads, 0);
  assert.equal(upstream.parentElement.hidden, true);
  runtime.value = "opencode";
  await runtime.onchange();
  assert.equal(upstream.parentElement.hidden, false);
  assert.equal(save.disabled, true);
  assert.deepEqual(
    Array.from(upstream.options, (o) => o.text),
    ["Choose an OpenCode provider", "Custom OpenAI-compatible", "OpenAI"],
  );
  upstream.value = "custom-inference";
  upstream.onchange();
  assert.equal(save.textContent, "Configure");
  runtime.value = "kiro";
  await runtime.onchange();
  assert.equal(upstream.parentElement.hidden, true);
  assert.equal(save.textContent, "Sign in");
  runtime.value = "opencode";
  await runtime.onchange();
  assert.equal(loads, 1);
  upstream.value = "openai";
  upstream.onchange();
  assert.equal(save.textContent, "Sign in");
  save.click();
  await new Promise((resolve) => setImmediate(resolve));
  const creation = requests.find((item) => item.options.method === "POST");
  assert.deepEqual(JSON.parse(creation.options.body), {
    name: "OpenCode · OpenAI",
    backend: "opencode",
    provider: "openai",
  });
});

test("custom endpoint setup stays in the account form and cancels without a write", async (t) => {
  const { win } = page();
  t.after(() => win.close());
  win.fetch = async (url, options) => {
    assert.equal(options.method, "GET");
    assert.equal(url, "/api/provider-profiles/providers");
    return Response.json({
      providers: [
        { backend: "opencode", id: "custom-inference", name: "Custom" },
      ],
    });
  };
  await win.providerProfiles.add();
  const [runtime, provider] = win.document.querySelectorAll(
    ".provider-account-editor select",
  );
  runtime.value = "opencode";
  await runtime.onchange();
  provider.value = "custom-inference";
  provider.onchange();
  runtime.form.requestSubmit();
  const form = win.document.querySelector("form.provider-account-editor");
  assert.ok(form.querySelector("input[type=url]"));
  assert.equal(win.document.querySelector('[role="dialog"]'), null);
  form.querySelector(".repository-actions button").click();
  assert.ok(form.querySelector("input[type=password]"));
  form.querySelector(".modal-actions .cancel").click();
  assert.equal(form.isConnected, false);
  assert.equal(win.document.querySelector(".provider-account-editor"), null);
});

test("Bedrock groups cacheable models first and preserves the saved selection", async (t) => {
  const { win } = page();
  t.after(() => win.close());
  const account = {
    id: "work",
    backend: "bedrock",
    provider: "bedrock",
    name: "Work",
    default_model: "other",
    connected: true,
  };
  const data = { accounts: [account], defaults: { chat: "work" } };
  win.launchProfiles = data;
  win.accountLauncherDefault = account;
  win.fetch = async (url) =>
    Response.json(
      url.endsWith("/models")
        ? {
            models: [
              { id: "other", name: "Other", explicit_caching: false },
              { id: "cached", name: "Cached", explicit_caching: true },
            ],
          }
        : data,
    );
  const check = (select) => {
    assert.deepEqual(
      Array.from(select.querySelectorAll("optgroup"), (g) => g.label),
      ["Explicit prompt caching", "No explicit prompt caching"],
    );
    assert.deepEqual(
      Array.from(select.options, (o) => o.value),
      ["", "cached", "other"],
    );
    assert.equal(select.value, "other");
  };
  const launcher = win.document.getElementById("launcher");
  await win.providerProfiles.launcher(launcher, () => {});
  await new Promise((resolve) => setImmediate(resolve));
  check(launcher.querySelectorAll("select")[1]);
  await win.providerProfiles.pick({
    backend: "bedrock",
    profileId: "work",
    switching: true,
    modelId: "other",
  });
  check(win.document.querySelectorAll(".modal select")[1]);
  win.document
    .querySelector(".modal .template-form-actions button:last-child")
    .click();
  await win.providerProfiles.render();
  win.document.querySelector('[aria-label="Edit account"]').click();
  await new Promise((resolve) => setImmediate(resolve));
  check(win.document.querySelector(".provider-account-editor select"));
});

test("Bedrock saves a host profile without credentials", async (t) => {
  const { win } = page();
  t.after(() => win.close());
  let account;
  const provider = {
    backend: "bedrock",
    id: "bedrock",
    name: "AWS · Amazon Bedrock",
  };
  win.fetch = async (url, options) => {
    if (options.method === "POST") account = JSON.parse(options.body);
    return {
      ok: true,
      json: async () => ({
        providers: [provider],
        id: "work",
        accounts: [{ ...account, id: "work", connected: true }],
        defaults: {},
        models: [],
      }),
    };
  };
  await win.providerProfiles.add();
  const runtime = win.document.querySelector("select");
  runtime.value = "bedrock";
  await runtime.onchange();
  const button = (label) =>
    [...win.document.querySelectorAll("button")].find(
      (b) => b.textContent === label,
    );
  button("Configure").click();
  const inputs = win.document.querySelectorAll(
    "form.provider-account-editor input",
  );
  assert.equal(inputs.length, 3);
  assert.equal(win.document.querySelector('input[type="password"]'), null);
  inputs[0].value = "work";
  inputs[2].value = "test.one, us.test.two";
  button("Save profile").click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(account, {
    name: provider.name,
    backend: "bedrock",
    provider: "bedrock",
    aws_profile: "work",
    region: "",
    model_ids: ["test.one", "us.test.two"],
  });
  button("Edit AWS profile").click();
  assert.equal(
    win.document.querySelector(".provider-account-editor input").value,
    "work",
  );
});

test("provider rows display account quota inline without opening a modal", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.render();
  await new Promise((resolve) => setImmediate(resolve));
  const cards = p.win.document.querySelectorAll(
    ".context-list-row.provider-profile-row",
  );
  assert.equal(cards.length, 4);
  assert.doesNotMatch(cards[0].textContent, /Default:/);
  assert.match(cards[0].textContent, /Connected/);
  assert.doesNotMatch(
    cards[0].textContent,
    /Use as default|Set default|Connect provider|working/,
  );
  assert.equal(cards[0].querySelectorAll(".quota-pill").length, 0);
  assert.equal(
    cards[0]
      .querySelector('[role="progressbar"]')
      .getAttribute("aria-valuenow"),
    "80",
  );
  assert.equal(
    cards[1]
      .querySelector('[role="progressbar"]')
      .getAttribute("aria-valuenow"),
    "20",
  );
  assert.match(cards[0].textContent, /80% remaining/);
  assert.match(cards[1].textContent, /20% remaining/);
  assert.match(cards[0].firstElementChild.textContent, /account@example.com/);
  assert.match(cards[0].firstElementChild.textContent, /OpenAI \(OpenCode\)/);
  assert.doesNotMatch(cards[0].textContent, /Email:|Plan:|Status:/);
  assert.match(cards[0].firstElementChild.textContent, /Connected/);
  assert.doesNotMatch(
    cards[0].querySelector(".provider-profile-quota").textContent,
    /account@example.com|pro/,
  );
  assert.equal(p.win.document.querySelector(".quota-modal-overlay"), null);
});

test("default account action does not open a model picker or alter chats", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.render();
  const selects = p.win.document.querySelectorAll(
    "#accountLaunchDefaults select",
  );
  assert.deepEqual(
    [...selects].map((select) => select.value),
    ["primary", "primary", "kiro-one", "claude-one", "off"],
  );
  selects[1].value = "secondary";
  await selects[1].onchange();
  await new Promise((resolve) => setImmediate(resolve));
  const posts = p.requests.filter((item) => item.options.method === "POST");
  assert.equal(posts.length, 1);
  assert.equal(posts[0].url, "/api/provider-profiles/secondary/default");
  assert.equal(posts[0].options.body, '{"purpose":"project"}');
  assert.equal(p.win.document.querySelector('[role="dialog"]'), null);
});

test("account rows omit unconnected placeholders, internal identifiers and reauthentication actions", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.render();
  const list = p.win.document.getElementById("authenticatedProfiles");
  assert.doesNotMatch(
    list.textContent,
    /Unconnected placeholder|4133a4ad|IAM Identity Center|arn:aws|Sign in/,
  );
  const rows = list.querySelectorAll(".context-list-row");
  rows[0].querySelector("button").click();
  assert.equal(p.win.document.querySelector('[role="dialog"]'), null);
  assert.doesNotMatch(
    p.win.document.querySelector(".provider-account-editor").textContent,
    /Account identifier|4133a4ad|Sign in again only if/,
  );
  [...p.win.document.querySelectorAll(".provider-account-editor button")]
    .find((button) => button.textContent === "Done")
    .click();
  rows[2].querySelector("button").click();
  assert.doesNotMatch(
    p.win.document.querySelector(".provider-account-editor").textContent,
    /IAM Identity Center|arn:aws/,
  );
});

test("account picker uses existing settings-dialog markup and retains explicit selection", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.pick({
    profileId: "secondary",
    modelId: "openai/test",
    switching: true,
    onSelect: () => {},
  });
  assert.ok(
    p.win.document.querySelector(
      ".modal.repository-dialog.open .modal-content .modal-header",
    ),
  );
  const select = p.win.document.querySelector(".settings-select");
  assert.equal(select.value, "secondary");
  assert.equal(p.win.document.querySelector('[class*="profile-dialog"]'), null);
  assert.equal(
    p.win.document.querySelector(".modal-header").textContent,
    "Current account and model",
  );
});

test("ordinary new-chat creation uses defaults without showing an account picker", () => {
  const emitted = [];
  let pickCount = 0;
  const sandbox = {
    window: { defaultAgentProvider: "opencode", agentProviders: [] },
    getNewSessionGroupId: () => "group",
    closeNewSessionModal() {},
    emitWithCsrf: (...args) => emitted.push(args),
    providerProfiles: {
      pick() {
        pickCount++;
      },
    },
    socket: { on() {} },
    console,
  };
  vm.createContext(sandbox);
  const source = fs.readFileSync("src/static/js/chat.js", "utf8");
  vm.runInContext(
    source.slice(0, source.indexOf("socket.on('acp_created'")),
    sandbox,
  );
  sandbox.createChatSession();
  assert.equal(pickCount, 0);
  assert.deepEqual(JSON.parse(JSON.stringify(emitted)), [
    ["acp_create", { group_id: "group" }],
  ]);
  sandbox.createChatSession("secondary", "openai/test");
  assert.equal(pickCount, 0);
  assert.deepEqual(JSON.parse(JSON.stringify(emitted[1])), [
    "acp_create",
    { group_id: "group", profile_id: "secondary", model: "openai/test" },
  ]);
});

test("account selection works for each runtime without a provider-within-profile selector", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  for (const backend of ["opencode", "kiro", "claude-code"]) {
    let selected;
    const profileId = {
      opencode: "primary",
      kiro: "kiro-one",
      "claude-code": "claude-one",
    }[backend];
    await p.win.providerProfiles.pick({
      backend,
      profileId,
      modelId: "openai/test",
      switching: true,
      onSelect: (id) => {
        selected = id;
      },
    });
    const dialog = p.win.document.querySelector('[role="dialog"]');
    assert.equal(dialog.querySelectorAll("select").length, 2);
    const account = dialog.querySelector("select");
    assert.deepEqual(
      Array.from(account.options, (option) => option.value),
      backend === "opencode" ? ["primary", "secondary"] : [profileId],
    );
    [...dialog.querySelectorAll("button")]
      .find((node) => node.textContent === "Apply")
      .click();
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(
      selected,
      { opencode: "primary", kiro: "kiro-one", "claude-code": "claude-one" }[
        backend
      ],
    );
  }
});

test("headless login completes while the account form is closed", async (t) => {
  const p = page("ChatGPT Pro/Plus (headless)");
  const w = p.win;
  t.after(() => w.close());
  let poll, notice;
  w.setTimeout = (fn) => {
    poll = fn;
  };
  w.showAlert = (message) => {
    notice = message;
  };
  await w.providerProfiles.add();
  for (const label of ["Sign in", "Sign in", "Close"]) {
    [...w.document.querySelectorAll("button")]
      .find((b) => b.textContent === label)
      .click();
    await new Promise((resolve) => setImmediate(resolve));
  }
  assert.match(w.document.body.textContent, /Sign-in pending/);
  assert.ok(!p.requests.some((r) => r.url.endsWith("/cancel")));
  const fetch = w.fetch;
  w.fetch = async (url, options) =>
    url.endsWith("/authentication/flow")
      ? { ok: true, json: async () => ({ status: "complete" }) }
      : fetch(url, options);
  await poll();
  assert.match(notice, /signed in/);
  assert.doesNotMatch(w.document.body.textContent, /Sign-in pending/);
});

test("adding an account binds its provider once and keeps the sign-in link visible while polling", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.add();
  const button = [...p.win.document.querySelectorAll("button")].find(
    (node) => node.textContent === "Sign in",
  );
  button.click();
  await new Promise((resolve) => setImmediate(resolve));
  const creation = p.requests.find(
    (item) =>
      item.url === "/api/provider-profiles" && item.options.method === "POST",
  );
  assert.deepEqual(JSON.parse(creation.options.body), {
    backend: "kiro",
    provider: "kiro",
    name: "Kiro",
  });
  const dialog = p.win.document.querySelector("form.provider-account-editor");
  assert.equal(p.win.document.querySelector('[role="dialog"]'), null);
  assert.equal(dialog.querySelectorAll("select").length, 1);
  [...dialog.querySelectorAll("button")]
    .find((node) => node.textContent === "Sign in")
    .click();
  await new Promise((resolve) => setImmediate(resolve));
  const link = dialog.querySelector("a");
  assert.equal(link.href, "https://auth.example/device");
  assert.equal(link.hidden, false);
  const login = p.requests.find((item) => item.url.endsWith("/authenticate"));
  assert.equal(JSON.parse(login.options.body).provider, "kiro");
  [...dialog.querySelectorAll("button")]
    .find((node) => node.textContent === "Close")
    .click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.ok(
    !p.requests.some((item) =>
      item.url.endsWith("/authentication/flow/cancel"),
    ),
  );
  assert.equal(dialog.isConnected, false);
  [...p.win.document.querySelectorAll("button")]
    .find((node) => node.textContent.includes("Sign-in pending"))
    .click();
  assert.equal(dialog.isConnected, true);
  assert.equal(link.href, "https://auth.example/device");
});

test("inline launcher uses the chat default and overrides do not save defaults", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  const container = p.win.document.getElementById("launcher");
  let chosen;
  await p.win.providerProfiles.launcher(container, (...values) => {
    chosen = values;
  });
  const [account, model] = container.querySelectorAll("select");
  assert.equal(account.value, "primary");
  assert.equal(model.value, "openai/test");
  account.value = "kiro-one";
  await account.onchange();
  assert.equal(container.querySelector("button"), null);
  container.parentElement.click();
  assert.deepEqual(chosen, ["kiro-one", "openai/test"]);
  assert.equal(
    p.requests.filter((item) => item.options.method === "POST").length,
    0,
  );
  assert.equal(p.win.document.querySelector('[role="dialog"]'), null);
});

test("native tool switches save on the edited OpenCode profile", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.render();
  const doc = p.win.document;
  const rows = doc.querySelectorAll("#authenticatedProfiles .context-list-row");
  rows[1].querySelector("button").click();
  const input = doc.querySelector(
    '.provider-account-editor input[name="shell"]',
  );
  assert.equal(input.checked, true);
  input.checked = false;
  await input.onchange();
  const post = p.requests.find((item) => item.options.method === "POST");
  assert.equal(post.url, "/api/provider-profiles/secondary/native-tool");
  assert.deepEqual(JSON.parse(post.options.body), {
    name: "shell",
    enabled: false,
  });
  doc.querySelector(".provider-account-editor .modal-actions button").click();
  rows[2].querySelector("button").click();
  assert.equal(
    doc.querySelector('.provider-account-editor input[name="shell"]'),
    null,
  );
});

test("OpenCode accounts save and clear the compaction token count", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.render();
  const doc = p.win.document;
  const rows = doc.querySelectorAll("#authenticatedProfiles .context-list-row");
  rows[0].querySelector("button").click();
  await new Promise((resolve) => setImmediate(resolve));
  const input = doc.getElementById("providerCompactAt");
  assert.equal(input.value, "");
  assert.equal(input.labels[0].textContent, "Compact at (tokens)");
  input.value = "0";
  await input.onchange();
  assert.equal(input.value, "");
  input.value = "230000";
  await input.onchange();
  input.value = "";
  await input.onchange();
  const posts = p.requests.filter((item) => item.options.method === "POST");
  assert.deepEqual(
    posts.map((item) => JSON.parse(item.options.body)),
    [{ compact_at: 230000 }, { compact_at: null }],
  );
  assert.equal(posts[0].url, "/api/provider-profiles/primary/compaction");
  doc.querySelector(".provider-account-editor .modal-actions button").click();
  rows[2].querySelector("button").click();
  assert.equal(doc.getElementById("providerCompactAt"), null);
});

test("account details save on change and stay open without changing a purpose default", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.render();
  p.win.document.querySelector(".context-list-row button").click();
  await new Promise((resolve) => setImmediate(resolve));
  const dialog = p.win.document.querySelector(".provider-account-editor");
  const model = dialog.querySelector("select");
  assert.equal(model.value, "openai/test");
  assert.equal(
    [...dialog.querySelectorAll("button")].some(
      (button) => button.textContent === "Save default model",
    ),
    false,
  );
  assert.equal(dialog.querySelector("dt").textContent, "Account");
  assert.equal(dialog.querySelector("dd").textContent, "Primary");
  model.value = "openai/other";
  await model.onchange();
  const posts = p.requests.filter((item) => item.options.method === "POST");
  assert.equal(posts.length, 1);
  assert.equal(posts[0].url, "/api/provider-profiles/primary/default-model");
  assert.deepEqual(JSON.parse(posts[0].options.body), {
    model: "openai/other",
  });
  assert.equal(dialog.isConnected, true);
  assert.equal(dialog.querySelector('[role="status"]').textContent, "Saved");
  assert.equal(model.disabled, false);
  assert.equal(p.win.accountLauncherDefault.default_model, "openai/other");
  await model.onchange();
  assert.equal(
    p.requests.filter((item) => item.options.method === "POST").length,
    1,
  );
});

test("failed model autosave restores the saved selection and permits retry", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  await p.win.providerProfiles.render();
  p.win.document.querySelector(".context-list-row button").click();
  await new Promise((resolve) => setImmediate(resolve));
  const dialog = p.win.document.querySelector(".provider-account-editor");
  const model = dialog.querySelector("select");
  const fetch = p.win.fetch;
  let finish;
  p.win.fetch = (url, options) =>
    url.endsWith("/default-model")
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : fetch(url, options);
  model.value = "openai/other";
  const saving = model.onchange();
  assert.equal(model.disabled, true);
  assert.equal(
    dialog.querySelector('[role="status"]').textContent,
    "Saving...",
  );
  finish(Response.json({ error: "Model unavailable" }, { status: 400 }));
  await saving;
  assert.equal(model.value, "openai/test");
  assert.equal(model.disabled, false);
  assert.equal(
    dialog.querySelector('[role="status"]').textContent,
    "Model unavailable",
  );
  assert.equal(dialog.isConnected, true);
  p.win.fetch = fetch;
  model.value = "openai/other";
  await model.onchange();
  assert.equal(dialog.querySelector('[role="status"]').textContent, "Saved");
  assert.equal(
    dialog
      .querySelector('[role="status"]')
      .classList.contains("repository-error"),
    false,
  );
});

test("cold launcher displays usable saved defaults before discovery returns", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  p.win.fetch = () => new Promise(() => {});
  const container = p.win.document.getElementById("launcher");
  const chosen = [];
  p.win.providerProfiles.launcher(container, (...values) =>
    chosen.push(values),
  );
  const [account, model] = container.querySelectorAll("select");
  assert.equal(account.value, "primary");
  assert.equal(model.value, "openai/test");
  assert.equal(model.disabled, false);
  assert.equal(container.querySelector("button"), null);
  container.parentElement.click();
  assert.deepEqual(chosen, [[]]);
});

test("reopening reuses account and model discovery and writes invalidate cached defaults", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  const container = p.win.document.getElementById("launcher");
  await p.win.providerProfiles.launcher(container, () => {});
  await new Promise((resolve) => setImmediate(resolve));
  const count = p.requests.length;
  await p.win.providerProfiles.launcher(container, () => {});
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(p.requests.length, count);
  const fetch = p.win.fetch;
  p.win.fetch = async (url, options) => {
    const response = await fetch(url, options);
    if (url !== "/api/provider-profiles") return response;
    const data = await response.json();
    data.defaults.chat = "secondary";
    return { ok: true, json: async () => data };
  };
  await p.win.providerProfiles.request(
    "/api/provider-profiles/secondary/default",
    { purpose: "chat" },
  );
  await p.win.providerProfiles.launcher(container, () => {});
  assert.equal(container.querySelector("select").value, "secondary");
  assert.equal(
    p.requests.filter((item) => item.url === "/api/provider-profiles").length,
    2,
  );
  await new Promise((resolve) => setImmediate(resolve));
});

test("card click uses changed selections and keyboard uses defaults while controls do not launch", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  const container = p.win.document.getElementById("launcher");
  const card = container.parentElement;
  const chosen = [];
  const select = (...values) => chosen.push(values);
  await p.win.providerProfiles.launcher(container, select);
  for (const control of container.querySelectorAll("select, label"))
    control.click();
  assert.equal(chosen.length, 0);
  const account = container.querySelector("select");
  account.value = "secondary";
  await account.onchange();
  card.querySelector(".session-card-title").click();
  card.click();
  assert.deepEqual(chosen, [["secondary", "openai/test"]]);
  await p.win.providerProfiles.launcher(container, select);
  card.dispatchEvent(
    new p.win.KeyboardEvent("keydown", { key: "Enter", bubbles: true }),
  );
  assert.deepEqual(chosen, [["secondary", "openai/test"], []]);
  await p.win.providerProfiles.launcher(container, select);
  container
    .querySelector("select")
    .dispatchEvent(
      new p.win.KeyboardEvent("keydown", { key: "Enter", bubbles: true }),
    );
  assert.equal(chosen.length, 2);
  card.dispatchEvent(
    new p.win.KeyboardEvent("keydown", { key: " ", bubbles: true }),
  );
  assert.equal(chosen.length, 3);
});

test("account status distinguishes expired authentication from other quota failures", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  const fetch = p.win.fetch;
  let status = 401;
  p.win.fetch = (url, options) =>
    url.startsWith("/api/openai_quota")
      ? Promise.resolve({
          ok: false,
          status,
          json: async () => ({
            error:
              status === 401
                ? "OpenAI authentication expired"
                : "OpenAI rate limited",
          }),
        })
      : fetch(url, options);
  await p.win.providerProfiles.render();
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(
    p.win.document.querySelector(".provider-profile-status").textContent,
    /Authentication expired/,
  );
  status = 429;
  await p.win.providerProfiles.render();
  await new Promise((resolve) => setImmediate(resolve));
  const row = p.win.document.querySelector(".context-list-row");
  assert.match(
    row.querySelector(".provider-profile-status").textContent,
    /Credentials saved/,
  );
  assert.doesNotMatch(row.textContent, /Authentication expired/);
});

test("late discovery preserves a model override and an old launcher cannot alter a new one", async (t) => {
  const p = page();
  t.after(() => p.win.close());
  const container = p.win.document.getElementById("launcher");
  const fetch = p.win.fetch;
  let resolveModels;
  p.win.fetch = (url, options) =>
    url.endsWith("/models")
      ? new Promise((resolve) => {
          resolveModels = resolve;
        })
      : fetch(url, options);
  await p.win.providerProfiles.launcher(container, () => {});
  await p.win.providerProfiles.launcher(container, () => {});
  const model = container.querySelectorAll("select")[1];
  model.append(new p.win.Option("Override", "openai/override"));
  model.value = "openai/override";
  model.onchange();
  resolveModels({
    ok: true,
    json: async () => ({
      models: [
        { id: "openai/test", name: "Test" },
        { id: "openai/override", name: "Override" },
      ],
    }),
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(container.querySelectorAll("select")[1], model);
  assert.equal(model.value, "openai/override");
});
