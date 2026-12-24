const { chromium } = require(process.env.PLAYWRIGHT_MODULE);
const fs = require("node:fs");
const assert = require("node:assert/strict");
const base = "https://catalog.test";
const template = (name) =>
  fs
    .readFileSync(`src/templates/${name}.html`, "utf8")
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
    .replace(/{%[\s\S]*?%}|{{[\s\S]*?}}/g, "");

async function appearance(locator) {
  return locator.first().evaluate(async (node) => {
    await Promise.all(
      node
        .getAnimations()
        .filter((animation) => animation instanceof CSSTransition)
        .map((animation) => animation.finished),
    );
    return [null, "::before", "::after"].map((pseudo) => {
      const style = getComputedStyle(node, pseudo);
      if (pseudo && style.content === "none") return null;
      return Object.fromEntries(
        [
          "fontFamily",
          "fontSize",
          "fontWeight",
          "lineHeight",
          "padding",
          "border",
          "borderRadius",
          "color",
          "backgroundColor",
          "boxShadow",
          "opacity",
          "cursor",
          "minHeight",
          "letterSpacing",
          "content",
          "transform",
        ].map((key) => [key, style[key]]),
      );
    });
  });
}

async function run(browser, width) {
  const context = await browser.newContext({
    viewport: { width, height: 900 },
    hasTouch: width === 390,
    isMobile: width === 390,
  });
  const errors = [];
  context.setDefaultTimeout(10000);
  context.on("weberror", (event) => errors.push(event.error().message));
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== base) return route.abort();
    if (/^\/static\/[\w./-]+\.(html|js|css)$/.test(url.pathname))
      return route.fulfill({ path: "src" + url.pathname });
    const name = url.pathname.slice(1);
    if (["index", "jobs", "chat", "file_browser"].includes(name))
      return route.fulfill({ contentType: "text/html", body: template(name) });
    return route.abort();
  });
  const sample = await context.newPage();
  await sample.goto(base + "/static/ui.html");
  const row = sample.locator("#settings-table .context-list-row").first();
  const background = () =>
    row.evaluate((el) => getComputedStyle(el).backgroundColor);
  const idle = await background();
  if (width === 390) await row.tap();
  else await row.hover();
  assert.equal(await background(), width === 390 ? idle : "rgb(23, 60, 96)");
  for (const selector of [".new-group-btn", ".conversation-search-preview"]) {
    const action = sample.locator(`#sidebar-items ${selector}`);
    if (width === 390) await action.tap();
    else await action.press("Enter");
    assert.equal(
      await sample.locator("#sidebar-items output").textContent(),
      (await action.textContent()).trim(),
    );
  }
  await sample.locator(".health-indicator").press("Space");
  assert.equal(
    await sample.locator(".health-indicator").getAttribute("title"),
    "System warning",
  );
  await sample.locator("#healthLogTabs .has-recent-errors").click();
  assert.equal(
    (await appearance(sample.locator("#healthLogTabs .has-recent-errors")))[0]
      .color,
    "rgb(255, 107, 107)",
  );
  const page = await context.newPage();
  const load = (name) => page.goto(base + "/" + name);
  const script = (name) =>
    page.addScriptTag({ url: base + "/static/js/" + name + ".js" });
  const compare = async (actual, expected, reference = sample) => {
    const a = await appearance(page.locator(actual));
    const b = await appearance(reference.locator(expected));
    for (const i of [0, 1, 2])
      for (const key of Object.keys(a[i] || b[i] || {}))
        if (a[i]?.[key] !== b[i]?.[key])
          errors.push(
            `${width}: ${actual} vs ${expected} ${i} ${key}: ${a[i]?.[key]} / ${b[i]?.[key]}`,
          );
  };
  await page.goto(base + "/static/microsoft365.html");
  await compare("#appName", "#modal-input .modal-input");
  await compare("#setup [type=submit]", "#modal-action .ui-action");
  await compare("#permissions input", "#card-checkbox input:not(:checked)");
  await compare("#setup [name=shell]", "#radio-choice input");
  await compare("#manual summary", "#disclosure summary");
  await page.locator("#manual summary").press("Enter");
  assert.equal(await page.locator("#manual").evaluate((n) => n.open), true);
  await page.locator("[name=method][value=browser]").check();
  await page.locator("#uris").waitFor({ state: "visible" });
  await page.locator("#all").click();
  assert.equal(
    await page.locator("#permissions input:not(:checked)").count(),
    0,
  );
  await page.locator("#clear").click();
  assert.equal(await page.locator("#permissions input:checked").count(), 0);
  await sample.locator("#image-controls img").click();
  const controls = sample.locator(".image-viewer[open] button");
  assert.equal(await controls.count(), 6);
  assert.ok(
    await controls.evaluateAll((nodes) =>
      nodes.every(
        (node) =>
          node.offsetWidth >= 44 &&
          node.offsetHeight >= 44 &&
          node.getBoundingClientRect().right <= innerWidth,
      ),
    ),
  );
  await sample.locator('[data-action="in"]').click();
  await sample.locator('.image-viewer [data-action="close"]').click();
  await sample.locator("#terminal-controls button").first().click();
  assert.equal(
    await sample.locator("#terminal-controls output").textContent(),
    "^C",
  );
  await sample.locator(".quota-preview .quota-pill").click();
  await sample.locator(".quota-modal-close").click();
  await sample.locator(".quota-modal-close").waitFor({ state: "hidden" });
  await sample.locator('[data-dialog="newSessionModal"]').click();
  await sample.locator(".group-target").selectOption("#4ec9b0");
  assert.equal(
    (await appearance(sample.locator(".group-target")))[0].border,
    "2px solid rgb(78, 201, 176)",
  );
  await sample.locator("#newSessionModal .session-card").first().press("Enter");
  await sample.locator("#newSessionModal").waitFor({ state: "hidden" });
  assert.match(
    await sample.locator("#session-cards output").textContent(),
    /^Selected:/,
  );
  for (const [id, selector, prefix] of [
    ["tool-progress", ".tool-call-header", "tc"],
    ["step-progress", ".pw-step-header", "pw"],
  ]) {
    const frame = sample.frameLocator(`#${id} iframe`);
    const header = frame.locator(selector).first();
    await header.press("Enter");
    assert.equal(await header.getAttribute("aria-expanded"), "true");
    await frame.locator(`.${prefix}-tab`).nth(1).press("Space");
    assert.equal(
      await frame.locator(`.${prefix}-tab.active`).first().textContent(),
      "Output",
    );
    await header.press("Space");
    assert.equal(await header.getAttribute("aria-expanded"), "false");
  }
  for (const selector of [
    ".stats-clickable",
    ".task-bar-head",
    ".thinking-header",
    ".tool-server-header",
  ]) {
    const button = sample.locator(`#chat-disclosures ${selector}`);
    await button.press("Enter");
    assert.equal(await button.getAttribute("aria-expanded"), "true");
    assert.equal(
      await button.evaluate((node) => getComputedStyle(node).outlineWidth),
      "2px",
    );
    if (selector === ".stats-clickable")
      await sample
        .locator("#chat-disclosures .session-meta-value")
        .waitFor({ state: "visible" });
    if (selector === ".tool-server-header") {
      await sample.locator(".tool-list-item").click();
      assert.equal(
        await sample.locator("#chat-disclosures output").textContent(),
        "Selected: Read file",
      );
    }
    await button.press("Space");
  }
  await load("jobs");
  await page.locator("#jobCreate").evaluate((form) => (form.hidden = false));
  await script("number-stepper");
  await page.evaluate(() =>
    bindNumberStepper(document.querySelector("#jobMaxWorkers")),
  );
  await compare("#jobName", "#item-name");
  await compare("#jobChooseDocument", "#modal-action .ui-action");
  await compare("#jobReuseControl input", "#card-checkbox input:not(:checked)");
  await compare("#jobMaxWorkers", "#settings-number input");
  await compare("#jobCreate select", "#settings-select select");
  if (width === 1440) {
    await sample.locator("#modal-action .ui-action").first().hover();
    await page.locator("#jobChooseDocument").hover();
    await compare("#jobChooseDocument", "#modal-action .ui-action");
    await page.mouse.move(0, 0);
    await sample.mouse.move(0, 0);
  }
  await page.locator("#jobName").focus();
  await sample.locator("#item-name").focus();
  await compare("#jobName", "#item-name");
  await load("file_browser");
  const files = sample.frameLocator("#file-table iframe");
  await compare("#refreshButton", "#refreshButton", files);
  await compare(".file-sort", ".file-sort", files);
  await compare("#saveButton", "#modal-action .ui-action");
  await load("chat");
  const chat = sample.frameLocator("#chat-controls iframe");
  await script("chat-header");
  const color = await chat
    .locator("html")
    .evaluate((root) => root.style.getPropertyValue("--group-btn-color"));
  assert.match(color, /^#[\da-f]{6}$/i);
  await page.evaluate((color) => {
    themeChatPane(document, color, true);
    document.querySelector("#sendBtn").classList.remove("disabled");
  }, color);
  await compare("#chat-message", "#chat-message", chat);
  await compare("#sendBtn", "#sendBtn", chat);
  await compare("#queueSendBtn", "#queueSendBtn", chat);
  await compare("#attachBtn", "#attachBtn", chat);
  await compare(".plus-menu-item", ".plus-menu-item", chat);
  await chat.locator("#attachBtn").press("Enter");
  await chat.locator(".plus-menu-item").first().click();
  await chat.locator(".plus-menu").waitFor({ state: "hidden" });
  await chat.locator(".msg-actions-button").click();
  await chat.locator(".msg-context-item").click();
  await chat.locator(".message-unpin").click();
  assert.equal(await chat.locator(".pinned").count(), 0);
  const composer = chat.locator("#chat-message");
  const aligned = async (selector) => {
    const input = await composer.boundingBox();
    const control = await chat.locator(selector).boundingBox();
    assert.equal(input.height, 40);
    assert.equal(control.height, input.height);
    assert.equal(control.y, input.y);
  };
  await aligned("#sendBtn");
  await chat.locator("#chat-message").fill("Sample request");
  await chat.locator("#sendBtn").click();
  await composer.fill("Sample follow-up");
  await chat
    .locator("#queueSendBtn")
    .evaluate((button) =>
      Promise.all(
        button.getAnimations().map((animation) => animation.finished),
      ),
    );
  await aligned("#queueSendBtn");
  await aligned("#sendBtn");
  const activity = await composer.evaluate((field) => {
    const border = field.nextElementSibling;
    const animations = () => border.getAnimations({ subtree: true });
    const [before] = animations();
    field.blur();
    const after = animations();
    return [
      after.length,
      after[0] === before,
      before.animationName,
      getComputedStyle(border, "::before").backgroundImage.startsWith(
        "conic-gradient(",
      ),
    ];
  });
  assert.deepEqual(activity, [1, true, "chat-activity-border", true]);
  await aligned("#response-border");
  await aligned("#queueSendBtn");
  await aligned("#sendBtn");
  await chat.locator("#queueSendBtn").click();
  await chat.locator(".queued-agent-edit").click();
  assert.equal(
    await chat.locator("#chat-message").inputValue(),
    "Sample follow-up",
  );
  await chat.locator("#queueSendBtn").click();
  await chat.locator(".queued-agent-remove").click();
  assert.equal(await chat.locator(".queued-agent-message").count(), 0);
  await chat.locator("#sendBtn").click();
  await compare("#turnSave", "#modal-action .ui-action:disabled");
  await script("recording-view");
  await page.evaluate(() =>
    FernandoRecording.render(
      { div: document.querySelector("#messages") },
      "FERNANDO_RECORDING: " +
        JSON.stringify({
          recording_id: "a".repeat(32),
          path: "/sample.mp4",
          duration: 2,
          delivery: "inline",
          frames: [{ path: "/frame.png", seconds: 1 }],
        }),
      (path) => path + "?test",
      { set: () => {} },
    ),
  );
  await compare(".recording-tabs button", "#panel-tabs .active");
  await page.locator(".recording-tabs button").first().press("ArrowRight");
  assert.equal(
    await page.locator(".recording-tabs [aria-selected=true]").textContent(),
    "Model frames",
  );
  await compare(".recording-tabs button", "#panel-tabs .sa-tab:not(.active)");
  await load("index");
  await compare(".pane-control", "#outline-buttons .pane-control");
  await compare(".auto-tab.active", "#panel-tabs .active");
  await compare("#dictationInput", ".terminal-input");
  await page.evaluate(() => {
    document.body.innerHTML = '<div class="sb-actions"></div><main></main>';
    window.paneController = {
      register: (type, adapter) => (window.dashboard = adapter),
    };
    window.activeTerminal = 1;
    window.setActiveTerminal = () => {};
    window.SessionReferences = { bind: () => {} };
    window.socket = { connected: false };
    window.emitWithCsrf = (event, { action }, reply) => {
      if (action === "read")
        reply({
          group: { name: "Sample", notebook: "Test", color: "#123456" },
          revision: 1,
          items: [{ text: "Sample", done: false, line: 1 }],
        });
      if (action === "conversations") reply({ conversations: [] });
    };
  });
  await script("chat-header");
  await script("group-dashboard");
  await page.evaluate(() =>
    dashboard.mount({
      browser: document.querySelector("main"),
      key: "group:12345678",
      pane: 1,
    }),
  );
  await page.locator("[data-view=todo]").click();
  await compare("[data-active] input", "#card-checkbox input:not(:checked)");
  await compare("[data-add] button", "#modal-action .ui-action");
  await appearance(page.locator("[data-view=todo]"));
  assert.equal(
    await page
      .locator("[data-view=todo]")
      .evaluate((n) => getComputedStyle(n).borderBottomColor),
    "rgb(18, 52, 86)",
  );
  await script("notes-controls");
  await page.evaluate(() => {
    document.body.insertAdjacentHTML(
      "beforeend",
      '<div id="sb-top"><div class="sb-mini-editor"><div class="cm-line">Folder/Page</div></div></div>',
    );
    window.FernandoPane = { navigate: () => {} };
    window.client = { navigate: ({ path }) => (window.openedPath = path) };
  });
  await script("notes-breadcrumbs");
  await page.locator("#f-bc .breadcrumb-link").nth(1).press("Enter");
  assert.equal(await page.evaluate(() => window.openedPath), "Folder.md");
  assert.equal(
    await page.locator("#f-bc [aria-current]").textContent(),
    "Page",
  );
  await script("notes-graph");
  await script("notes-layout");
  await page.locator("#f-new-btn button").click();
  await compare(".f-np-create", "#modal-action .ui-action");
  await compare("#f-graph-btn button", "#reveal");
  await page.locator(".f-np-cancel").click();
  assert.deepEqual(errors, []);
  await context.close();
  console.log(`${width}px passed`);
}

(async () => {
  const browser = await chromium.connectOverCDP(process.env.CHROME_CDP_URL);
  for (const width of [1440, 390]) await run(browser, width);
  await browser.close();
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
