const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("src/static/js/core.js", "utf8");
const start = source.indexOf("async function saveCleanupSetting(");
const end = source.indexOf("\nfunction saveBoolSetting(", start);
const requests = [];
const alerts = [];
let ok = true;
const context = vm.createContext({
  window: { FERNANDO_API_KEY: "fixture-key" },
  fetch: async (url, options) => {
    requests.push({ url, options });
    return { ok };
  },
  showAlert: (message) => alerts.push(message),
});
vm.runInContext(source.slice(start, end), context);

(async () => {
  const input = {
    checked: true,
    disabled: false,
    dataset: { cleanupSetting: "cleanup_docker_build_cache" },
  };
  const saving = context.saveCleanupSetting(input);
  assert.equal(input.disabled, true);
  await saving;
  assert.equal(input.checked, true);
  assert.equal(input.disabled, false);
  assert.equal(requests[0].url, "/api/settings");
  assert.equal(requests[0].options.headers["X-API-Key"], "fixture-key");
  assert.deepEqual(JSON.parse(requests[0].options.body), {
    key: "cleanup_docker_build_cache",
    value: true,
  });
  ok = false;
  input.checked = false;
  await context.saveCleanupSetting(input);
  assert.equal(input.checked, true);
  assert.equal(input.disabled, false);
  assert.equal(alerts.length, 1);
  const template = fs.readFileSync("src/templates/index.html", "utf8");
  for (const key of [
    "cleanup_docker_build_cache",
    "cleanup_docker_dangling_images",
    "cleanup_pip_cache",
  ]) {
    assert.equal(template.split(`data-cleanup-setting="${key}"`).length, 2);
  }
  console.log(
    "Disk cleanup UI save, authentication and rollback checks passed",
  );
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
