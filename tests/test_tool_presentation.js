const assert = require("node:assert/strict");
const { present } = require("../src/static/js/tool_presentation.js");

for (const prefix of [
  "",
  "fernando-tools_",
  "@fernando-tools/",
  "mcp__fernando-tools__",
  "functions.fernando-tools_",
]) {
  assert.deepEqual(present(prefix + "search_tools", { query: "command" }), {
    title: "search_tools",
    input: { query: "command" },
  });
  assert.deepEqual(
    present(prefix + "call_tool", {
      name: "system.run_command",
      arguments: { command: "pwd", timeout: 10 },
    }),
    { title: "run_command", input: { command: "pwd", timeout: 10 } },
  );
  assert.deepEqual(
    present(prefix + "call_tool", {
      name: "system.run_steps",
      arguments: { steps: [] },
    }),
    { title: "run_steps", input: { steps: [] } },
  );
  assert.deepEqual(
    present(prefix + "call_tool", {
      name: "chat.set_chat_name",
      arguments: { name: "test" },
    }),
    {
      title: "call_tool",
      input: { name: "chat.set_chat_name", arguments: { name: "test" } },
    },
  );
  assert.equal(present(prefix + "call_tool", {}).title, "call_tool");
}
assert.equal(present("desktop_run_command", {}).title, "desktop_run_command");
assert.equal(present("system_run_command", {}).title, "system_run_command");
