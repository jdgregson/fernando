const fs = require("node:fs");
const assert = require("node:assert/strict");
const test = require("node:test");
const { babel } = require("prettier/plugins/babel").parsers;
const { css } = require("prettier/plugins/postcss").parsers;

const controls = {
  button: new Set(
    "ui-action icon-btn attach-btn session-card archive-switch-label health-indicator tool-call-header pw-step-header task-bar-head thinking-header tool-server-header tool-list-item continuation agent-message stats-clickable session-meta-value close-btn pane-control search-control conversation-search-preview new-group-btn sa-tab terminal-key file-sort file-tile context-menu-item plus-menu-item msg-context-item tc-copy-btn task-title color-swatch image-control step-control quota-pill pin-nav-button message-unpin queued-agent-preview queued-agent-edit queued-agent-remove msg-actions-button".split(
      " ",
    ),
  ),
  input: new Set(
    "settings-input auth-card-input modal-input steering-inline-input archive-search terminal-input ui-checkbox ui-radio".split(
      " ",
    ),
  ),
  select: new Set(["settings-select"]),
  summary: new Set(["ui-summary"]),
  textarea: new Set(["auth-card-input", "modal-input", "chat-composer"]),
};
const files = (dir, pattern) =>
  fs
    .readdirSync(dir)
    .filter((name) => pattern.test(name))
    .map((name) => dir + "/" + name);
const html = [
  ...files("src/templates", /\.html$/),
  ...files("src/static", /\.html$/),
];
const scripts = files("src/static/js", /\.js$/).filter(
  (file) => !file.endsWith("-bundle.js"),
);
const read = (file) => fs.readFileSync(file, "utf8");
test("hover styles require a hover-capable primary input", () => {
  function check(file, source) {
    function visit(node, guarded) {
      if (node.type === "css-atrule" && node.name === "media") {
        guarded ||= /^\(hover:\s*hover\)(?:\s+and\s+\([^()]+\))*$/i.test(
          node.params.value,
        );
      }
      if (node.type === "css-rule" && !guarded)
        assert.doesNotMatch(
          node.selector.toString(),
          /:hover\b/i,
          `${file}:${node.source.start.line} requires @media (hover: hover)`,
        );
      for (const child of node.nodes || []) visit(child, guarded);
    }
    visit(css.parse(source), false);
  }
  for (const file of [
    ...files("src/static/css", /\.css$/),
    ...files("jupyter/custom", /\.css$/),
  ])
    check(file, read(file));
  for (const file of html)
    for (const [, style] of read(file).matchAll(
      /<style\b[^>]*>([\s\S]*?)<\/style>/gi,
    ))
      if (/:hover\b/i.test(style)) check(file, style);
});
const appearance =
  /^(?:background|border|font|padding|color|opacity|cursor|line-height|box-shadow|letter-spacing|text-align|outline)(?:-|$)/;

function check(tag, classes, where) {
  assert.ok(
    classes.split(/\s+/).some((token) => controls[tag].has(token)),
    `${where}: ${tag} needs a catalog class, got "${classes}"`,
  );
}

const sidebarControls = new Set(
  "group-chevron group-color-dot group-name session-name parent-chevron".split(
    " ",
  ),
);
const roleButtons = new Map([
  ["src/static/js/image-viewer.js", "img"],
  ["src/static/js/pane-layout.js", "handle"],
  ["src/static/js/sessions.js", "nameSpan"],
  ["src/static/js/sidebar-controls.js", "control"],
]);
const tagFactories = new Set(
  [
    "automation-tables",
    "context-menu",
    "job-panel",
    "metrics",
    "provider-profiles",
    "repositories",
  ].map((name) => `src/static/js/${name}.js`),
);
function checkInteractive(source, file) {
  for (const [markup] of source.matchAll(
    /<(?:span|div|a)\b(?:[^"'<>]|"[^"]*"|'[^']*')*>/gi,
  )) {
    if (!/\s(?:role=["']button["']|onclick=)/i.test(markup)) continue;
    if (/\sonclick=["']event\.stopPropagation\(\);?["']/.test(markup)) continue;
    const classes = markup.match(/\sclass=["']([^"']*)["']/)?.[1] || "";
    assert.ok(
      classes.split(/\s+/).some((name) => sidebarControls.has(name)),
      `${file}: use a catalog button for ${markup}`,
    );
  }
}

test("literal controls use catalog classes and leave appearance to ui.css", () => {
  for (const file of [...html, ...scripts]) {
    const source = read(file);
    checkInteractive(source, file);
    for (const [markup, tag] of source.matchAll(
      /<(input|button|textarea|select|summary)\b(?:[^"'<>]|"[^"]*"|'[^']*')*>/gi,
    )) {
      if (tag === "input" && /\btype=["'](?:hidden|file)["']/.test(markup))
        continue;
      const classes = markup.match(/\sclass=["']([^"']*)["']/)?.[1] || "";
      check(tag, classes, `${file}: ${markup.slice(0, 100)}`);
      if (/\btype=["']checkbox["']/.test(markup))
        assert.match(classes, /\bui-checkbox\b/, file);
      if (/\btype=["']radio["']/.test(markup))
        assert.match(classes, /\bui-radio\b/, file);
      if (classes.split(" ").includes("settings-input"))
        assert.match(markup, /\btype="number"/, file);
      const style = markup.match(/\sstyle=["']([^"']*)["']/)?.[1];
      for (const decl of style?.split(";") || [])
        assert.doesNotMatch(
          decl.trim().split(":")[0],
          appearance,
          file + ": " + markup,
        );
    }
  }
});

function values(node) {
  if (node?.type === "StringLiteral") return [node.value];
  if (node?.type === "ConditionalExpression")
    return [...values(node.consequent), ...values(node.alternate)];
  if (node?.type === "BinaryExpression" && node.operator === "+")
    return values(node.left);
  if (node?.type === "TemplateLiteral") return [node.quasis[0].value.cooked];
  return [""];
}

function audit(script, file) {
  const pending = new Set();
  const text = (node) => script.slice(node.start, node.end);
  const factories = { "document.createElement": 0, node: 0, element: 0, el: 1 };
  const buttons = new Set([
    "button",
    "CopyControls.button",
    "createContextAction",
    "iconButton",
    "notebookToolbarButton",
    "createCopyBtn",
  ]);
  const creations = new Set();
  function visit(node, scope) {
    if (!node?.type) return;
    if (["BlockStatement", "Program"].includes(node.type))
      scope = new Map(scope);
    const where = `${file}:${node.loc.start.line}`;
    if (
      node.type === "CallExpression" &&
      Object.hasOwn(factories, text(node.callee))
    ) {
      const fn = text(node.callee);
      const arg = node.arguments[factories[fn]];
      for (const tag of values(arg).filter((v) => Object.hasOwn(controls, v))) {
        const start = node.end;
        if (fn === "document.createElement") continue;
        const index =
          fn === "el"
            ? 3
            : fn === "element" || file.endsWith("/repositories.js")
              ? 2
              : 1;
        if (!node.arguments[index] && fn === "element") {
          const rule = Array.from(
            script.matchAll(/tag === "(\w+)"\) node\.className = "([^"]+)"/g),
          ).find((match) => match[1] === tag);
          check(tag, rule?.[2] || "", where);
        } else if (
          !(
            tag === "input" &&
            /^\s*;\s*input.type = "hidden"/.test(script.slice(start))
          )
        ) {
          for (const value of values(node.arguments[index]))
            check(tag, value, where);
        }
      }
    }
    const expr =
      node.type === "VariableDeclarator"
        ? node.init
        : node.type === "AssignmentExpression"
          ? node.right
          : null;
    if (node.type === "VariableDeclarator") scope.delete(text(node.id));
    const init = expr?.type === "LogicalExpression" ? expr.right : expr;
    if (init?.type === "Identifier" && scope.has(init.name))
      scope.set(text(node.id || node.left), scope.get(init.name));
    if (init?.type === "CallExpression") {
      const fn = text(init.callee);
      const name = text(node.id || node.left);
      if (Object.hasOwn(factories, fn) || buttons.has(fn)) {
        const tag = buttons.has(fn)
          ? "button"
          : values(init.arguments[factories[fn]]).find((v) =>
              Object.hasOwn(controls, v),
            );
        if (tag) {
          creations.add(init);
          const control = { name, tag, where };
          scope.set(name, control);
          if (fn === "document.createElement") pending.add(control);
        }
      }
    }
    if (
      node.type === "CallExpression" &&
      node.callee.type === "MemberExpression"
    ) {
      const owner = text(node.callee.object);
      const method = node.callee.property.name;
      const [key, value] = node.arguments;
      if (
        method === "setAttribute" &&
        key.value === "role" &&
        value?.value === "button"
      )
        assert.equal(owner, roleButtons.get(file), where);
      if (
        text(node.callee) === "document.createElement" &&
        values(key).includes("")
      )
        assert.ok(
          tagFactories.has(file) && text(key) === "tag",
          `${where}: unknown control factory`,
        );
      if (
        text(node.callee) === "document.createElement" &&
        values(key).some((tag) => Object.hasOwn(controls, tag))
      )
        assert.ok(
          creations.has(node),
          `${where}: assign the control before using it`,
        );
      if (scope.has(owner) && method === "setAttribute") {
        assert.notEqual(key.value, "style", where);
        if (key.value === "class")
          for (const cls of values(value))
            check(scope.get(owner).tag, cls, where);
      }
      if (
        owner.endsWith(".style") &&
        scope.has(owner.slice(0, -6)) &&
        method === "setProperty"
      )
        assert.doesNotMatch(key.value, appearance, where);
      if (
        owner.endsWith(".classList") &&
        scope.has(owner.slice(0, -10)) &&
        ["remove", "replace", "toggle"].includes(method)
      )
        for (const arg of method === "replace" ? [key] : node.arguments)
          assert.ok(
            !controls[scope.get(owner.slice(0, -10)).tag].has(arg.value),
            `${where}: removing catalog class`,
          );
    }
    if (
      node.type === "AssignmentExpression" &&
      node.left.type === "MemberExpression"
    ) {
      const owner = text(node.left.object);
      const control =
        node.left.object.type === "CallExpression" &&
        buttons.has(text(node.left.object.callee))
          ? { tag: "button" }
          : scope.get(owner);
      if (node.left.property.name === "role")
        assert.notEqual(node.right.value, "button", where);
      if (control) assert.notEqual(node.left.property.name, "style", where);
      if (control && node.left.property.name === "className") {
        for (const value of values(node.right))
          check(control.tag, value, where);
        pending.delete(control);
      }
      if (owner.endsWith(".style") && scope.has(owner.slice(0, -6))) {
        const prop = (
          node.left.property.name ?? node.left.property.value
        ).replace(/[A-Z]/g, (c) => "-" + c.toLowerCase());
        assert.notEqual(prop, "css-text", where);
        assert.doesNotMatch(prop, appearance, where);
      }
    }
    for (const child of Object.values(node)) {
      if (Array.isArray(child)) child.forEach((item) => visit(item, scope));
      else if (child?.type) visit(child, scope);
    }
  }
  visit(babel.parse(script).program, new Map());
  assert.deepEqual([...pending], [], file);
}

test("dynamic controls and class replacements use catalog classes", () => {
  for (const file of scripts) audit(read(file), file);
  for (const file of html)
    for (const [, script] of read(file).matchAll(
      /<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g,
    )) {
      if (script.trim())
        audit(script.replace(/{{[^]*?\|\s*tojson\s*}}/g, "null"), file);
    }
});

test("reject controls that bypass the catalog", () => {
  for (const statement of [
    'button("Save").className = "local"',
    'const b=CopyControls.button(fn); b.className="local"',
    'const b=button("Save"); const alias=b; alias.setAttribute("class","local")',
    'const b=button("Save"); b.classList.remove("ui-action")',
    'const b=button("Save"); b.style.setProperty("background-color","red")',
    'const b=button("Save"); b.style["padding"]="4px"',
    'returnValue(document.createElement("button"))',
    "const b=document.createElement(tag)",
    'const b=document.createElement("span"); b.setAttribute("role","button")',
    'const b=button("Save"); b.style="color:red"',
    'el(parent,"button","Save","local")',
  ])
    assert.throws(
      () => audit(statement, "fixture"),
      assert.AssertionError,
      statement,
    );
  assert.throws(
    () => checkInteractive('<div onclick="save()">Save</div>', "fixture"),
    assert.AssertionError,
  );
});

test("feature styles cannot redefine catalog control appearance", () => {
  const names = [
    ...new Set(Object.values(controls).flatMap((set) => [...set])),
    ...sidebarControls,
    "breadcrumb-link",
    "image-trigger",
    "pane-junction",
  ];
  const catalog = new RegExp(`\\.(?:${names.join("|")})(?![\\w-])`);
  const legacy =
    /\.(?:template-btn|sa-btn|wf-btn|auth-add-btn|auto-tab|modal-close|tool-exec-run|tool-exec-back|pw-cancel|tc-tab|pw-tab|canvas-tab|sa-input|wf-input)(?![\w-])/;
  for (const file of files("src/static/css", /\.css$/)) {
    function visit(node, selector = "") {
      if (node.type === "css-rule")
        selector = (selector + " " + node.selector.toString()).trim();
      if (node.type === "css-decl" && appearance.test(node.prop)) {
        const where = `${file}: ${selector} ${node.prop}`;
        assert.doesNotMatch(selector, legacy, where);
        if (selector !== ".group-dashboard .sa-tab.active")
          assert.doesNotMatch(
            selector,
            /(?:^|,\s*)[.#][\w-]+\s+>?\s*\.(?:ui-action|icon-btn|settings-input|settings-select|ui-checkbox|auth-card-input|modal-input|sa-tab)(?![\w-])/,
            where,
          );
        if (!file.endsWith("/ui.css"))
          assert.doesNotMatch(selector, catalog, where);
      }
      for (const child of node.nodes || []) visit(child, selector);
    }
    visit(css.parse(read(file)));
  }
});
