const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const http = require("node:http");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE);

const root = path.resolve(__dirname, "..");
const bootstrap = `
window.fixtureEvents = new Map();
window.fixtureEmitted = [];
window.socket = {connected: true, on: (name, handler) => fixtureEvents.set(name, handler), emit: (name, data) => fixtureEmitted.push({name, data}), timeout() {return this;}, io: {on() {}}};
window.io = () => window.socket;
window.emitWithCsrf = (name, data) => fixtureEmitted.push({name, data});
window.applyProviderSettings = () => {};
window.FERNANDO_API_KEY = 'fixture';
window.agentProviders = [{enabled: true, capabilities: {quota: true}}];
window.showConfirm = () => Promise.resolve(true);
window.showAlert = message => { throw new Error(message); };
`;
const hostScripts = [
  "modal",
  "provider-profiles",
  "sidebar-controls",
  "panes",
  "session-adapters",
  "file-session",
  "terminal",
  "pane-layout",
  "sessions",
  "chat",
  "mobile",
];
const server = http.createServer((request, response) => {
  const url = new URL(request.url, "http://localhost");
  if (url.pathname === "/") {
    let html = fs
      .readFileSync(path.join(root, "src/templates/index.html"), "utf8")
      .replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, "");
    html = html.replace(/\{%[\s\S]*?%\}/g, "").replace(/\{\{[\s\S]*?\}\}/g, "");
    const scripts =
      "<script>" +
      bootstrap +
      '</script><script src="/static/vendor/wterm/wterm.bundle.js"></script>' +
      hostScripts
        .map((name) => `<script src="/static/js/${name}.js"></script>`)
        .join("");
    response.setHeader("Content-Type", "text/html");
    response.end(
      html.replace(
        "</body>",
        scripts +
          "<script>paneController.installBridge();paneController.installFocusPolicy();window.fixtureReady=true;</script></body>",
      ),
    );
    return;
  }
  if (url.pathname.startsWith("/chat/")) {
    let html = fs.readFileSync(
      path.join(root, "src/templates/chat.html"),
      "utf8",
    );
    html = html
      .replaceAll("{{ acp_session_id }}", url.pathname.split("/")[2])
      .replaceAll("{{ api_key }}", "fixture")
      .replaceAll("{{ home_dir }}", "/home/fixture")
      .replaceAll("{{ agent_cwd }}", "/home/fixture");
    html = html.replace(/<script[^>]+socket.io-client[^>]*><\/script>/, "");
    response.setHeader("Content-Type", "text/html");
    response.end(
      html.replace("<head>", "<head><script>" + bootstrap + "</script>"),
    );
    return;
  }
  if (url.pathname.startsWith("/api/")) {
    response.setHeader("Content-Type", "application/json");
    if (url.pathname === "/api/provider-profiles") {
      response.end(JSON.stringify({ defaults: { chat: null }, accounts: [] }));
      return;
    }
    response.end(
      JSON.stringify(
        url.pathname === "/api/openai_quota"
          ? {
              plan_type: "fixture",
              windows: [
                { label: "5h", remaining_percent: 72 },
                { label: "7d", remaining_percent: 34 },
                { label: "Code Review", remaining_percent: 100 },
              ],
            }
          : { prompts: [], servers: [], enabled: false, authorized: false },
      ),
    );
    return;
  }
  const file = path.resolve(root, "src", "." + url.pathname);
  if (
    !file.startsWith(path.join(root, "src/static") + path.sep) ||
    !fs.existsSync(file) ||
    !fs.statSync(file).isFile()
  ) {
    response.writeHead(404).end();
    return;
  }
  const types = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".wasm": "application/wasm",
    ".svg": "image/svg+xml",
  };
  response.setHeader(
    "Content-Type",
    types[path.extname(file)] || "application/octet-stream",
  );
  response.end(fs.readFileSync(file));
});

async function verifyMacPaneCorners(page, rightPane, leftPane) {
  for (const [browser, radius] of [
    ["edge", "16px"],
    ["chrome", "21px"],
  ]) {
    for (const collapsed of [false, true]) {
      const panes = await page.evaluate(
        ({ browser, collapsed }) => {
          document.body.classList.remove("edge", "chrome");
          document.body.classList.add(browser, "mac");
          document
            .getElementById("sidebar")
            .classList.toggle("collapsed", collapsed);
          return paneController.visibleIds().map((id) => {
            const style = getComputedStyle(
              paneController.elements(id).container,
            );
            return {
              id,
              right: style.borderBottomRightRadius,
              left: style.borderBottomLeftRadius,
              topLeft: style.borderTopLeftRadius,
              topRight: style.borderTopRightRadius,
            };
          });
        },
        { browser, collapsed },
      );
      for (const pane of panes) {
        assert.equal(pane.right, pane.id === rightPane ? radius : "0px");
        assert.equal(
          pane.left,
          collapsed && pane.id === leftPane ? radius : "0px",
        );
        assert.equal(pane.topLeft, "0px");
        assert.equal(pane.topRight, "0px");
      }
    }
  }
  await page.evaluate(() => {
    document.body.classList.remove("edge", "chrome", "mac");
    document.getElementById("sidebar").classList.remove("collapsed");
  });
}

(async () => {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: true,
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.stack));
  const address = `http://127.0.0.1:${server.address().port}`;
  await page.goto(address);
  await page.waitForFunction(() => window.fixtureReady);
  await page.evaluate(async () => {
    await paneController.open("chat:first");
    window.fixtureFirstFrame = document.querySelector("#browser1 iframe");
  });
  await page
    .getByRole("button", { name: "Split top/bottom", exact: true })
    .click();
  await page.waitForFunction(() => isSplit && activeTerminal === 2);
  await page.evaluate(() => paneController.open("chat:second"));
  await page.frameLocator("#browser1 iframe").locator("#chat-message").click();
  await page
    .getByRole("button", { name: "Split left/right", exact: true })
    .click();
  await page.waitForFunction(() => activeTerminal === 3);
  await page.evaluate(async () => {
    closeNewSessionModal();
    await paneController.open("chat:third");
  });
  await page.frameLocator("#browser2 iframe").locator("#chat-message").click();
  await page
    .getByRole("button", { name: "Split left/right", exact: true })
    .click();
  await page.waitForFunction(() => activeTerminal === 4);
  await page.evaluate(async () => {
    closeNewSessionModal();
    await paneController.open("chat:fourth");
    window._urlParamsProcessed = true;
    syncUrlParams();
  });
  await page
    .frameLocator("#browser4 iframe")
    .locator("#chat-message")
    .waitFor();
  const boxes = await page.evaluate(() =>
    paneLayout.ids().map((id) => {
      const rect = paneController
        .elements(id)
        .container.getBoundingClientRect();
      return {
        id,
        x: rect.x,
        y: rect.y,
        width: rect.width,
        height: rect.height,
      };
    }),
  );
  assert.equal(boxes.length, 4);
  assert.ok(boxes.every((box) => box.width >= 240 && box.height >= 160));
  assert.ok(
    boxes.every(
      (box) => box.x + box.width <= 1441 && box.y + box.height <= 1001,
    ),
  );
  assert.equal(boxes[0].x, boxes[2].x);
  assert.equal(boxes[1].x, boxes[3].x);
  await verifyMacPaneCorners(page, 4, 2);
  assert.equal(
    await page.evaluate(
      () => fixtureFirstFrame === document.querySelector("#browser1 iframe"),
    ),
    true,
  );
  await page
    .frameLocator("#browser3 iframe")
    .locator("#chat-message")
    .fill("retained draft in third pane");
  await page.frameLocator("#browser3 iframe").locator("#chat-message").click();
  await page.waitForFunction(() => activeTerminal === 3);
  const divider = page.locator(".pane-divider-x").first();
  const box = await divider.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + 30);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 80, box.y + 30);
  await page.mouse.up();
  assert.equal(
    await page
      .frameLocator("#browser3 iframe")
      .locator("#chat-message")
      .inputValue(),
    "retained draft in third pane",
  );
  assert.equal(
    await page.evaluate(
      () => fixtureFirstFrame === document.querySelector("#browser1 iframe"),
    ),
    true,
  );
  assert.equal(
    await page.evaluate(() =>
      paneLayout
        .ids()
        .every(
          (id) =>
            !paneLayout.canSplit(id, "right") &&
            !paneLayout.canSplit(id, "bottom"),
        ),
    ),
    true,
  );
  assert.equal(
    await page.locator('[aria-label="Split top/bottom"]:visible').count(),
    0,
  );
  assert.equal(
    await page
      .frameLocator("#browser4 iframe")
      .locator("#chatLayoutActions button")
      .count(),
    0,
  );
  await page.frameLocator("#browser4 iframe").locator("#chat-message").click();
  await page
    .getByRole("button", { name: "Close selected pane", exact: true })
    .click();
  await page.waitForFunction(() => paneLayout.ids().length === 3);
  await verifyMacPaneCorners(page, 2, 2);
  await page.frameLocator("#browser2 iframe").locator("#chat-message").click();
  await page
    .getByRole("button", { name: "Split left/right", exact: true })
    .waitFor();
  await page.evaluate(() => {
    const adapter = paneController.sessionTypes.get("terminal");
    document.getElementById("sessionList").replaceChildren(
      paneController.sidebarItem({
        key: "Shell-fixture",
        name: "Shell-fixture",
        adapter,
      }),
    );
  });
  await page
    .locator('.session-item[data-session="Shell-fixture"]')
    .dragTo(page.locator(".terminals-wrapper"), {
      targetPosition: { x: 1100, y: 700 },
    });
  await page.waitForFunction(
    () =>
      paneLayout.ids().length === 4 && termInstances["Shell-fixture"]?.ready,
  );
  assert.equal(
    await page.evaluate(() => paneController.get(5).terminalSession),
    "Shell-fixture",
  );
  await page.locator("#terminal5 .wterm").click();
  await page.keyboard.type("echo routing");
  assert.equal(
    await page.evaluate(() =>
      fixtureEmitted.some(
        (event) => event.name === "input" && event.data.terminal === 5,
      ),
    ),
    true,
  );
  const saved = await page.evaluate(() => paneLayout.serialize());
  await page.reload();
  await page.waitForFunction(() => window.fixtureReady);
  await page.evaluate(() => paneController.restore());
  assert.equal(await page.evaluate(() => paneLayout.serialize()), saved);
  await page.frameLocator("#browser3 iframe").locator("#chat-message").click();
  await page.waitForFunction(() => activeTerminal === 3);
  const phone = await browser.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    userAgent:
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148",
  });
  phone.on("pageerror", (error) => errors.push(error.stack));
  await phone.goto(
    address + "/?session=chat:phone1&session2=chat:phone2&split=1",
  );
  await phone.waitForFunction(() => window.fixtureReady);
  await phone.evaluate(() => paneController.restore());
  assert.equal(await phone.evaluate(() => paneLayout.columnsEnabled), false);
  assert.equal(
    await phone.locator(".top-bar .pane-layout-controls:visible").count(),
    1,
  );
  assert.equal(
    await phone.locator(".terminals-wrapper > .terminal-container").count(),
    2,
  );
  assert.equal(
    await phone
      .locator("#terminal1-container")
      .evaluate((element) => element.style.width),
    "",
  );
  await phone.frameLocator("#browser2 iframe").locator("#chat-message").tap();
  await phone
    .getByRole("button", { name: "Unsplit: keep selected pane", exact: true })
    .tap();
  await phone.waitForFunction(() => !isSplit && activeTerminal === 2);
  assert.equal(await phone.locator("#terminal1-container").isVisible(), false);
  const phoneSplit = phone.getByRole("button", {
    name: "Split top/bottom",
    exact: true,
  });
  await phoneSplit.waitFor();
  for (const frame of [
    phone.frameLocator("#browser2 iframe"),
    page.frameLocator("#browser1 iframe"),
  ]) {
    assert.equal(await frame.locator("#chatLayoutActions").count(), 0);
    assert.equal(
      await frame
        .locator("#chatHeader")
        .evaluate((header) => getComputedStyle(header).padding),
      "8px 16px",
    );
  }
  await phoneSplit.tap();
  await phone.waitForFunction(() => isSplit);
  assert.equal(
    await phone.locator(".pane-layout-controls button:visible").count(),
    1,
  );
  await page
    .getByRole("button", { name: "Close selected pane", exact: true })
    .click();
  await page.waitForFunction(() => paneLayout.ids().length === 3);
  await page.frameLocator("#browser1 iframe").locator("#chat-message").click();
  await page
    .getByRole("button", { name: "Unsplit: keep selected pane", exact: true })
    .click();
  await page.waitForFunction(
    () => paneLayout.ids().length === 1 && activeTerminal === 1,
  );
  await verifyMacPaneCorners(page, 1, 1);
  await page
    .getByRole("button", { name: "Split top/bottom", exact: true })
    .waitFor();
  for (const surface of [page, phone]) {
    assert.equal(await surface.locator("#workspaceSplitButton").count(), 0);
    const header = await surface.locator(".top-bar").evaluate((element) => ({
      height: element.getBoundingClientRect().height,
      width: element.clientWidth,
      scrollWidth: element.scrollWidth,
    }));
    assert.equal(header.height, 33);
    assert.equal(header.scrollWidth, header.width);
    const chat = surface.frameLocator(
      surface === phone ? "#browser2 iframe" : "#browser1 iframe",
    );
    const usage = chat.locator("#chatOpenAIUsage");
    await usage.evaluate(() =>
      openAIUsage.configure({
        backend: "opencode",
        model: "openai/test",
        profileId: "fixture",
      }),
    );
    await chat.getByRole("button", { name: "OpenAI usage details" }).click();
    await chat.getByRole("dialog", { name: "OpenAI usage" }).waitFor();
    assert.match(await chat.locator(".quota-modal").textContent(), /72% left/);
    await chat.getByRole("button", { name: "Close OpenAI usage" }).click();
    await usage.evaluate(() => openAIUsage.configure({ backend: "kiro" }));
    assert.equal(await usage.isVisible(), false);
  }
  console.log(
    JSON.stringify(
      {
        boxes,
        browserErrors: errors,
        phoneLegacyLayout: true,
        actualComposerActivation: true,
        draftSurvivedResize: true,
        restoration: true,
        nativeSidebarDrag: true,
        replacementPaneTerminalInput: true,
        gridLimit: true,
      },
      null,
      2,
    ),
  );
  assert.deepEqual(errors, []);
  await browser.close();
  await new Promise((resolve) => server.close(resolve));
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
