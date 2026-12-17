(function (root) {
  function present(title, input) {
    const nameText = String(title || "").replace(
      /^(?:Running|Calling):\s*/,
      "",
    );
    const match = nameText.match(
      /^(?:@?fernando-tools[\/_]|mcp__fernando-tools__|functions\.fernando-tools_)?(call_tool|search_tools|describe_tools|service_status)$/,
    );
    if (!match) return { title, input };
    const name = match[1];
    if (
      name === "call_tool" &&
      input &&
      ["system.run_command", "system.run_steps"].includes(input.name)
    ) {
      return {
        title: input.name.slice("system.".length),
        input: input.arguments,
      };
    }
    return { title: name, input };
  }
  root.ToolPresentation = { present };
  if (typeof module !== "undefined") module.exports = root.ToolPresentation;
})(typeof globalThis !== "undefined" ? globalThis : window);
