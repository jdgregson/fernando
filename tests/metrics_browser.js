const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require(process.env.PLAYWRIGHT_MODULE);
const read = (path) => fs.readFileSync(path, "utf8");
const core = read("src/static/js/core.js");
const html = read("src/templates/index.html")
  .replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, "")
  .replace(/\{%[\s\S]*?%\}|\{\{[\s\S]*?\}\}/g, "");
async function test() {
  const browser = await chromium.connectOverCDP(process.env.CHROME_CDP_URL);
  const errors = [];
  for (const width of [1440, 390]) {
    const page = await browser.newPage({
      viewport: { width, height: 860 },
      hasTouch: width === 390,
    });
    page.setDefaultTimeout(4000);
    page.on("pageerror", (e) => {
      errors.push(e.message);
      console.error(e.message);
    });
    await page.route("**/*", (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === "/")
        return route.fulfill({ contentType: "text/html", body: html });
      if (url.pathname === "/api/metrics") {
        const start = Number(url.searchParams.get("start"));
        assert.equal(route.request().headers()["x-api-key"], "fixture");
        return route.fulfill({
          json: {
            updated: start,
            dimensions: [
              {
                model: "provider/model",
                chat: "abcd1234",
                account: "a",
                label: "Example",
                tool: "read",
              },
            ],
            samples: [
              [
                start + 1,
                0,
                {
                  input: 100,
                  cached: 90,
                  fresh: 10,
                  output: 3,
                  reasoning: 4,
                  observed: 90,
                  predicted: 85,
                  requests: 1,
                  context: 12,
                  received: 1,
                  sent: 1,
                  calls: 2,
                  week: 32,
                  total: 107,
                },
              ],
              [
                start + 2,
                0,
                { input: 900, cached: 10, fresh: 890, requests: 1 },
              ],
              [start + 3, 0, { weeklyPoints: 1, totalPerPoint: [30, 1] }],
              [
                start + 4,
                0,
                {
                  weeklyPoints: 3,
                  totalPerPoint: [
                    start === new Date("2026-12-14T09:00").getTime()
                      ? 130
                      : 210,
                    3,
                  ],
                },
              ],
            ],
          },
        });
      }
      if (
        url.pathname.startsWith("/static/css/") &&
        fs.existsSync("src" + url.pathname)
      )
        return route.fulfill({ path: "src" + url.pathname });
      return route.abort();
    });
    await page.goto("http://metrics.test/");
    await page.addScriptTag({
      content: `window.FERNANDO_API_KEY="fixture";document.querySelector("#settingsModal").classList.add("open");${core.slice(core.indexOf("function updateTabsOverflow"), core.indexOf("function switchSettingsTab")).split("window.addEventListener")[0]}${core.slice(core.indexOf("function switchSettingsTab")).split("\n}")[0]}\n}`,
    });
    await page.addScriptTag({ path: "src/static/js/number-stepper.js" });
    await page.addScriptTag({ path: "src/static/js/metrics.js" });
    await page.getByRole("button", { name: "Metrics", exact: true }).click();
    await page.waitForSelector(".mx-plot svg");
    const icons = page.locator("#settingsTabMetrics .icon-btn");
    assert.ok((await icons.count()) > 0);
    for (const button of await icons.all()) {
      const svg = button.locator("svg");
      assert.equal(await svg.getAttribute("width"), "16");
      assert.equal(await svg.getAttribute("height"), "16");
      const { width, height } = await svg.boundingBox();
      assert.equal(width, 14);
      assert.equal(height, 14);
    }
    assert.equal(await page.locator(".mx-card").count(), 11);
    const weekly = page
      .locator(".mx-card")
      .filter({ hasText: "Tokens per 1% of weekly quota" });
    assert.equal(await weekly.locator(".mx-legend b").textContent(), "60");
    assert.match(await weekly.innerText(), /across 4 pp/);
    assert.deepEqual(
      await page
        .locator(".mx-card")
        .first()
        .locator(".mx-legend > span")
        .allTextContents(),
      [
        "Cached input100",
        "Fresh input including cache writes900",
        "Output3",
        "Reasoning4",
      ],
    );
    assert.match(await page.locator(".mx-card").nth(1).innerText(), /10%/);
    assert.match(await page.locator(".mx-card").nth(2).innerText(), /85/);
    assert.equal(
      await page
        .locator("#settingsModal .modal-body")
        .evaluate((n) => n.scrollWidth <= n.clientWidth + 1),
      true,
    );
    const plot = page.locator(".mx-plot").first();
    if (width === 390) {
      const body = await page
        .locator("#settingsModal .modal-body")
        .boundingBox();
      const first = await plot.boundingBox();
      assert.ok(first.y + first.height <= body.y + body.height);
      assert.equal(await page.locator("#mxCompare").isVisible(), false);
      for (const group of [".mx-periods", ".mx-navigation"]) {
        const centers = await page
          .locator(`${group} button`)
          .evaluateAll((buttons) =>
            buttons.map((button) => {
              const box = button.getBoundingClientRect();
              return box.y + box.height / 2;
            }),
          );
        assert.ok(Math.max(...centers) - Math.min(...centers) < 1);
      }
    }
    await plot.scrollIntoViewIfNeeded();
    const box = await plot.boundingBox();
    await page.mouse.move(box.x + 70, box.y + 30);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.75, box.y + 35);
    assert.equal(await page.locator(".mx-cursor:not([hidden])").count(), 11);
    await page.mouse.up();
    await page.locator(".mx-controls").getByText("Back").click();
    await page.locator(".mx-navigation").getByText("Custom").click();
    await page
      .locator(".mx-controls [aria-label=Start]")
      .fill("2026-12-21T09:00");
    await page
      .locator(".mx-controls [aria-label=End]")
      .fill("2026-12-21T12:00");
    await page.locator(".mx-controls").getByText("Apply").click();
    await page
      .locator(".mx-meta")
      .getByText(/09:00 to .*12:00/)
      .waitFor();
    if (width === 390) await page.locator(".mx-options summary").tap();
    await page
      .locator(".mx-filters [aria-label=Resolution]")
      .selectOption("300000");
    await page
      .locator(".mx-filters [aria-label=Model]")
      .selectOption("provider/model");
    assert.match(await page.locator(".mx-meta").innerText(), /5m intervals/);
    assert.match(
      await page.locator(".mx-options summary").textContent(),
      /Filters \(1\)/,
    );
    await page.locator("#mxCompare").selectOption("week");
    await page
      .locator(".mx-meta")
      .getByText(/Earlier: 14 Dec 2026/)
      .waitFor();
    assert.equal(await weekly.locator(".mx-legend b").count(), 2);
    assert.match(await weekly.innerText(), /\+20/);
    await page.locator("#mxCompare").selectOption("custom");
    await page
      .locator(".mx-meta")
      .getByText(/Earlier: 07 Dec 2026/)
      .waitFor();
    const reference = await browser.newPage({
      viewport: { width, height: 860 },
      hasTouch: width === 390,
    });
    await reference.route("**/*", (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === "/static/ui.html")
        return route.fulfill({
          contentType: "text/html",
          body: read("src/static/ui.html")
            .replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, "")
            .replace(/<iframe\b[^>]*>[\s\S]*?<\/iframe>/g, ""),
        });
      if (url.pathname.startsWith("/static/css/"))
        return route.fulfill({ path: "src" + url.pathname });
      return route.abort();
    });
    await reference.goto("http://metrics.test/static/ui.html");
    await reference.addScriptTag({ path: "src/static/js/number-stepper.js" });
    await reference.evaluate(() =>
      bindNumberStepper(document.getElementById("interval")),
    );
    const styles = async (locator) => {
      const states = [];
      await locator.evaluate((n) => n.blur());
      await locator.page().mouse.move(0, 0);
      for (const state of ["default", "hover", "focus", "disabled"]) {
        if (state === "hover") await locator.hover();
        if (state === "focus") {
          await locator.focus();
          await locator.page().keyboard.press("Shift+Tab");
          await locator.page().keyboard.press("Tab");
          assert(await locator.evaluate((n) => n.matches(":focus-visible")));
        }
        if (state === "disabled")
          await locator.evaluate((n) => (n.disabled = true));
        await locator.evaluate((n) =>
          Promise.all(n.getAnimations().map((a) => a.finished)),
        );
        states.push(
          await locator.evaluate((n) =>
            [null, "::before", "::after"].map((p) => {
              const s = getComputedStyle(n, p);
              return [
                s.backgroundColor,
                s.backgroundImage,
                s.color,
                s.fontSize,
                s.borderColor,
                s.padding,
                s.boxShadow,
                s.appearance,
                s.content,
                s.opacity,
                s.cursor,
                s.borderRadius,
                s.fontWeight,
                s.minHeight,
              ];
            }),
          ),
        );
      }
      await locator.evaluate((n) => (n.disabled = false));
      return states;
    };
    for (const [actual, sample] of [
      ["#mxCompare", "#settings-select select"],
      ["#mxDays", "#settings-number input"],
      [
        ".mx-controls .ui-action.mx-primary",
        "#modal-action .ui-action:first-child",
      ],
      [".mx-controls [title='Previous period']", "#reveal"],
    ]) {
      assert.deepEqual(
        await styles(page.locator(actual)),
        await styles(reference.locator(sample)),
      );
    }
    await reference.close();
    if (width === 390) await page.locator("#mxDays").tap();
    await page.locator("#mxDays").fill("2");
    await page.locator("#mxDays").press("Tab");
    await page
      .locator(".mx-meta")
      .getByText(/Earlier: 19 Dec 2026/)
      .waitFor();
    await page.locator("#mxCompare").selectOption("off");
    await page.locator("#mxDays").waitFor({ state: "detached" });
    await page.getByText("+ Add graph", { exact: true }).click();
    await page.getByPlaceholder("Graph title").fill("Custom");
    await page.getByPlaceholder("Search metrics").fill("Predicted");
    await page.locator(".mx-catalog input").check();
    await page.getByText("Save graph", { exact: true }).click();
    assert.equal(await page.locator(".mx-card").count(), 12);
    assert.equal(
      await page.evaluate(
        () =>
          JSON.parse(localStorage.getItem("fernando.metrics.graphs.v1"))[0]
            .keys[0],
      ),
      "predicted",
    );
    await page.locator(".mx-card").first().getByLabel("Expand graph").click();
    assert.equal(await page.locator(".mx-card").count(), 1);
    await page.locator(".mx-card").first().getByLabel("Edit graph").click();
    await page
      .locator(".mx-editor")
      .getByText("Remove", { exact: true })
      .click();
    assert.equal(await page.locator(".mx-card").count(), 11);
    await page.getByText("+ Add graph", { exact: true }).click();
    await page.locator("#mxOp").selectOption("divide");
    await page.locator("#mxleft").selectOption("fresh");
    await page.locator("#mxright").selectOption("requests");
    await page.getByText("Save graph", { exact: true }).click();
    assert.equal(
      await page
        .locator(".mx-card")
        .first()
        .locator(".mx-legend b")
        .textContent(),
      "450",
    );
    await page.close();
    console.log(`${width}px passed`);
  }
  await browser.close();
  assert.deepEqual(errors, []);
}
test().catch((error) => {
  console.error(error);
  process.exit(1);
});
