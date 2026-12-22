const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE);
const WebSocket = require(
  require.resolve("ws", { paths: [process.env.PLAYWRIGHT_MODULE] }),
);
let browser;
let page;
let initial;
let openedNotebook = false;
const created = new Set();

(async () => {
  const address = process.env.FERNANDO_TEST_URL;
  const chat = process.env.FERNANDO_TEST_CHAT;
  const notebook = process.env.FERNANDO_TEST_NOTEBOOK;
  const directory = process.env.FERNANDO_TEST_DIRECTORY;
  const document = process.env.FERNANDO_TEST_DOCUMENT;
  assert.ok(address && chat && notebook && directory && document);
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
  const errors = [];
  page.on("pageerror", (error) => {
    errors.push(error.message);
    console.error(error.message);
  });
  page.on("requestfailed", (request) =>
    console.error("Request failed: " + new URL(request.url()).pathname),
  );
  page.on("response", async (response) => {
    const path = new URL(response.url()).pathname;
    if (response.status() >= 400)
      console.error("HTTP " + response.status() + ": " + path);
    if (
      path === "/api/file-browser/sessions" &&
      response.ok() &&
      !response.request().postDataJSON().id
    )
      created.add((await response.json()).id);
  });
  const response = await page.goto(
    address + "/?session=" + encodeURIComponent("chat:" + chat),
  );
  console.log(
    JSON.stringify({ status: response.status(), title: await page.title() }),
  );
  await page.waitForFunction(
    () =>
      window._urlParamsProcessed &&
      typeof sessionReferenceHost !== "undefined" &&
      Array.isArray(_cachedData.sessions),
  );
  initial = await page.evaluate(
    (name) => ({
      files: (_cachedData.file_sessions || []).map((session) => session.id),
      running: (_cachedData.running_notebooks || []).includes(name),
      group: _cachedSessionGroups["notebook:" + name] || null,
    }),
    notebook,
  );
  const chatFrame = page.frameLocator("#browser1 iframe");
  await chatFrame.locator("#chat-message").waitFor();
  await chatFrame.locator(".msg").first().waitFor();
  const chip = async (value) => {
    const link = chatFrame
      .locator("[data-reference=" + JSON.stringify(value) + "]")
      .first();
    await link.waitFor({ state: "attached" });
    const tool = link.locator('xpath=ancestor::div[@class="tool-call"][1]');
    if (await tool.count()) {
      if (!(await tool.locator(".tool-call-body").isVisible()))
        await tool.locator(".tool-call-header").click();
      await tool.locator(".tc-tab").filter({ hasText: "Output" }).click();
    }
    return link;
  };
  const fileChip = await chip("files:" + document);
  await fileChip.click({ button: "right" });
  await chatFrame.locator(".msg-context-item.has-submenu").click();
  await chatFrame
    .getByRole("button", { name: "Pane below", exact: true })
    .click();
  await page.waitForFunction(() => !!paneController.adjacentPanes(1).down);
  const filePane = await page.evaluate(
    () => paneController.adjacentPanes(1).down,
  );
  const filesFrame = page.frameLocator("#browser" + filePane + " iframe");
  await filesFrame
    .locator("#viewerName")
    .filter({ hasText: document.split("/").pop() })
    .waitFor();
  const fileKey = await page.evaluate(
    (id) => paneController.sessionKey(id),
    filePane,
  );
  assert.match(fileKey, /^files:/);
  assert.equal(
    await page.evaluate((id) => paneController.get(id).fileTarget, filePane),
    document,
  );
  await chatFrame.locator("#chat-message").click();
  await filesFrame.locator("#editor").click({ position: { x: 40, y: 40 } });
  await page.waitForFunction((id) => activeTerminal === id, filePane);
  assert.equal(await page.evaluate(() => activeTerminal), filePane);
  await chatFrame.locator("#chat-message").click();
  const notebookChip = await chip("notebook:" + notebook + "#index");
  openedNotebook = true;
  await notebookChip.click({ button: "right" });
  await chatFrame.locator(".msg-context-item.has-submenu").click();
  await chatFrame
    .getByRole("button", { name: "Pane to the right", exact: true })
    .click();
  await page.waitForFunction(() => !!paneController.adjacentPanes(1).right);
  const notesPane = await page.evaluate(
    () => paneController.adjacentPanes(1).right,
  );
  const notesFrame = page.frameLocator("#browser" + notesPane + " iframe");
  await notesFrame.locator("#sb-editor .cm-editor").waitFor({ timeout: 60000 });
  assert.equal(
    await page.evaluate((id) => paneController.sessionKey(id), notesPane),
    "notebook:" + notebook,
  );
  assert.equal(
    await page.evaluate((id) => paneController.get(id).location, notesPane),
    "index",
  );
  await chatFrame.locator("#chat-message").click();
  await notesFrame.locator("#sb-editor .cm-content").click();
  await page.waitForFunction((id) => activeTerminal === id, notesPane);
  assert.equal(await page.evaluate(() => activeTerminal), notesPane);
  const directoryChip = await chip("files:" + directory);
  await directoryChip.scrollIntoViewIfNeeded();
  const source = await directoryChip.boundingBox();
  const destination = await page
    .locator("#terminal" + filePane + "-container")
    .boundingBox();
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
    destination.x + destination.width / 2,
    destination.y + destination.height / 2,
    { steps: 15 },
  );
  await page.mouse.up();
  await page.waitForFunction(
    ({ path, id }) =>
      paneController.get(id).location === path &&
      !paneController.get(id).fileTarget,
    { path: directory, id: filePane },
  );
  await filesFrame
    .locator("#breadcrumbs")
    .filter({ hasText: directory.split("/").pop() })
    .waitFor();
  const directoryKey = await page.evaluate(
    (id) => paneController.sessionKey(id),
    filePane,
  );
  const serialized = await page.evaluate(() => paneLayout.serialize());
  await page.reload();
  await filesFrame
    .locator("#breadcrumbs")
    .filter({ hasText: directory.split("/").pop() })
    .waitFor();
  await notesFrame.locator("#sb-editor .cm-editor").waitFor({ timeout: 60000 });
  assert.equal(await page.evaluate(() => paneLayout.serialize()), serialized);
  await (await chip("files:" + directory)).click();
  await page
    .frameLocator("#browser1 iframe")
    .locator("#breadcrumbs")
    .filter({ hasText: directory.split("/").pop() })
    .waitFor();
  assert.equal(
    await page.evaluate(() => paneController.sessionKey(1)),
    directoryKey,
  );
  const baseline = await browser.newPage();
  const baselineErrors = [];
  baseline.on("pageerror", (error) => baselineErrors.push(error.message));
  const apiKey = await page.evaluate(() => window.FERNANDO_API_KEY);
  await baseline.goto(
    address +
      "/notes/" +
      encodeURIComponent(notebook) +
      "/?api_key=" +
      encodeURIComponent(apiKey),
  );
  await baseline.locator("#sb-editor .cm-content").waitFor();
  await baseline.locator("#sb-editor .cm-content").click();
  const unexpected = errors.filter((error) => !baselineErrors.includes(error));
  assert.deepEqual(unexpected, []);
  console.log(
    JSON.stringify(
      {
        files: "actual editor and directory loaded",
        notebook: "actual SilverBullet editor loaded",
        coldStart: !initial.running,
        drag: "native cross-frame drop",
        focus: "actual document clicks",
        restoration: "three-pane layout and locations retained",
        unexpectedErrors: unexpected,
        existingNotebookErrors: [...new Set(baselineErrors)],
      },
      null,
      2,
    ),
  );
})()
  .finally(async () => {
    if (!page || !initial) return;
    const notebook = process.env.FERNANDO_TEST_NOTEBOOK;
    await page.evaluate(
      async ({ ids, initial, notebook, openedNotebook }) => {
        for (const id of ids) await fileSessionRequest({ id });
        if (!openedNotebook) return;
        if (!initial.running) emitWithCsrf("stop_notebook", { name: notebook });
        if (
          (_cachedSessionGroups["notebook:" + notebook] || null) !==
          initial.group
        )
          emitWithCsrf("group_move_session", {
            session_key: "notebook:" + notebook,
            group_id: initial.group,
          });
      },
      { ids: [...created], initial, notebook, openedNotebook },
    );
    if (openedNotebook && !initial.running)
      await page.waitForFunction(
        (name) => !(_cachedData.running_notebooks || []).includes(name),
        notebook,
      );
  })
  .finally(() => browser?.close())
  .catch((error) => {
    console.error(error);
    process.exit(1);
  });
