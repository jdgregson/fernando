const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE);
const WebSocket = require(
  require.resolve("ws", { paths: [process.env.PLAYWRIGHT_MODULE] }),
);
const terminal = "Reference-check-75c33a79";
const reference = "terminal:Reference-check-75c33a79";
let browser;
let page;
let createdName = null;

(async () => {
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
    headless: true,
    args: ["--no-sandbox"],
  });
  page = await browser.newPage({ viewport: { width: 1500, height: 1100 } });
  await page.routeWebSocket("**/socket.io/**", (route) => {
    const upstream = new WebSocket(route.url(), {
      origin: process.env.FERNANDO_TEST_ORIGIN,
    });
    const pending = [];
    route.onMessage((message) => {
      if (upstream.readyState === WebSocket.OPEN) upstream.send(message);
      else pending.push(message);
    });
    upstream.on("open", () =>
      pending.splice(0).forEach((message) => upstream.send(message)),
    );
    upstream.on("message", (message, binary) =>
      route.send(binary ? message : message.toString()),
    );
    upstream.on("close", () => route.close());
    upstream.on("error", () => {
      throw new Error("Live WebSocket relay failed");
    });
    route.onClose(() => {
      if (upstream.readyState === WebSocket.OPEN) upstream.close();
    });
  });
  await page.goto(
    process.env.FERNANDO_TEST_URL +
      "/?session=chat%3A" +
      process.env.FERNANDO_TEST_CHAT,
  );
  await page.waitForFunction(() => Array.isArray(_cachedData.sessions));
  console.log(
    JSON.stringify(
      await page.evaluate(() => ({
        terminals: _cachedSessions,
        rawInventoryTerminals: _cachedData.sessions,
      })),
      null,
      2,
    ),
  );
  createdName = await page.evaluate(
    () =>
      new Promise((resolve) => {
        socket.once("session_created", (data) => resolve(data.name));
        emitWithCsrf("create_session", { type: "shell", group_id: null });
      }),
  );
  await page.evaluate(
    ({ oldName, newName }) =>
      emitWithCsrf("rename_session", { old_name: oldName, new_name: newName }),
    { oldName: createdName, newName: terminal },
  );
  createdName = terminal;
  await page.waitForFunction(
    (name) => _cachedSessions.includes(name),
    terminal,
  );
  await page.goto(
    process.env.FERNANDO_TEST_URL +
      "/?session=chat%3A" +
      process.env.FERNANDO_TEST_CHAT,
  );
  await page.waitForFunction(
    (name) => _cachedSessions.includes(name),
    terminal,
  );
  const frame = page.frameLocator("#browser1 iframe");
  const reveal = async (selector) => {
    await frame.locator(selector).first().waitFor({ state: "attached" });
    const visible = frame.locator(selector + ":visible");
    const link = (await visible.count())
      ? visible.first()
      : frame.locator(selector).first();
    const tool = link.locator('xpath=ancestor::div[@class="tool-call"][1]');
    if ((await tool.count()) && !(await link.isVisible())) {
      if (!(await tool.locator(".tool-call-body").isVisible()))
        await tool.locator(".tool-call-header").click();
      const panel = await link.evaluate((element) => {
        const panel = element.closest(".tc-panel");
        return [
          ...panel.parentElement.querySelectorAll(":scope > .tc-panel"),
        ].indexOf(panel);
      });
      await tool.locator(".tc-tab").nth(panel).click();
    }
    await link.locator(".chat-reference-id svg").waitFor();
    return link;
  };
  const measurements = [];
  for (const selector of [
    '[data-reference="files:/home/fernando/fernando"]',
    '[data-reference="notebook:fernando#index"]',
    '[data-reference="session:desktop"]',
    ".session-reference[data-chat-id]",
    '[data-reference="' + reference + '"]',
  ]) {
    const link = await reveal(selector);
    const measurement = await link.evaluate((element) => {
      const badge = element.querySelector(".chat-reference-id");
      const svg = badge.querySelector("svg");
      return {
        reference: element.dataset.reference,
        height: element.getBoundingClientRect().height,
        iconWidth: svg.getBoundingClientRect().width,
        iconHeight: svg.getBoundingClientRect().height,
        svgNamespace: svg.namespaceURI,
        badgeText: badge.textContent,
      };
    });
    assert.equal(measurement.height, 20);
    assert.equal(measurement.iconWidth, 12);
    assert.equal(measurement.iconHeight, 12);
    assert.equal(measurement.svgNamespace, "http://www.w3.org/2000/svg");
    assert.equal(measurement.badgeText, "");
    measurements.push(measurement);
  }
  const link = await reveal('[data-reference="' + reference + '"]');
  await link.scrollIntoViewIfNeeded();
  const source = await link.boundingBox();
  const target = await page.locator("#terminal1-container").boundingBox();
  await page.mouse.move(
    source.x + source.width / 2,
    source.y + source.height / 2,
  );
  await page.mouse.down();
  await page.mouse.move(
    source.x + source.width / 2 + 15,
    source.y + source.height / 2,
    { steps: 5 },
  );
  await page.locator(".pane-drop-layer").waitFor();
  await page.mouse.move(
    target.x + target.width / 2,
    target.y + target.height / 2,
    { steps: 10 },
  );
  await page.mouse.up();
  await page.waitForFunction(
    (name) => paneController.sessionKey(1) === name && _paneSession[1] === name,
    terminal,
  );
  console.log(
    JSON.stringify(
      {
        measurements,
        terminalDrop: "native drag attached the existing live terminal",
      },
      null,
      2,
    ),
  );
})()
  .finally(async () => {
    if (createdName) {
      await page.evaluate(
        (name) => emitWithCsrf("close_session", { session: name }),
        createdName,
      );
      await page.waitForFunction(
        (name) => !_cachedSessions.includes(name),
        createdName,
      );
    }
  })
  .finally(() => browser?.close())
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
