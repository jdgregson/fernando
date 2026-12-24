const metricsDashboard = (() => {
  const minute = 60000,
    hour = 60 * minute,
    day = 24 * hour;
  const catalog = {};
  function register(category, unit, stat, entries) {
    for (const [key, label] of Object.entries(entries))
      catalog[key] = { category, unit, stat, label };
  }
  register("Tokens", "tokens", "sum", {
    input: "Input including cache",
    output: "Output",
    reasoning: "Reasoning",
    total: "All tokens",
    fresh: "Fresh input including cache writes",
    cached: "Cached input",
    writes: "Cache writes",
  });
  register("Cache", "tokens", "sum", {
    predicted: "Predicted cache reads",
    observed: "Actual reads on matched turns",
  });
  register("Cache", "%", "ratio", {
    hit: "Input cache hit rate",
    miss: "Input cache miss rate",
  });
  register("Quota", "%", "last", {
    five: "5h used",
    week: "7d used",
    review: "Code review used",
    fiveLeft: "5h remaining",
    weekLeft: "7d remaining",
    reviewLeft: "Code review remaining",
  });
  register("Quota", "tokens/pp", "perPoint", {
    totalPerPoint: "All tokens per weekly point",
    freshPerPoint: "Fresh input per weekly point",
    cachedPerPoint: "Cached input per weekly point",
    outputPerPoint: "Output per weekly point",
    reasoningPerPoint: "Reasoning per weekly point",
  });
  register("Quota", "pp", "sum", { weeklyPoints: "Matched weekly points" });
  register("Activity", "count", "sum", {
    requests: "Model requests",
    aborted: "Aborted requests",
    missingUsage: "Requests missing token counts",
    retryPrompts: "Automatic retry prompts",
    errors: "Request errors",
    sent: "User messages",
    received: "Assistant messages",
    resumes: "Continuations and agent messages",
    cancelled: "Cancelled prompts",
    calls: "Tool calls",
    failures: "Tool failures",
    created: "Chats created",
    archived: "Chats archived",
  });
  register("Activity", "count", "unique", {
    chats: "Active chats",
    accounts: "Active accounts",
  });
  register("Size", "characters", "sum", {
    sentChars: "User characters",
    replyChars: "Assistant characters",
  });
  register("Size", "bytes", "sum", {
    sentBytes: "User message bytes",
    replyBytes: "Assistant message bytes",
    toolBytes: "Tool result bytes",
  });
  register("Compaction", "count", "sum", {
    compactions: "Compaction requests",
    autoCompactions: "Automatic compactions",
    manualCompactions: "Manual compactions",
  });
  register("Compaction", "tokens", "sum", {
    compactionTotal: "Total compaction tokens",
    compactionFresh: "Fresh compaction input",
    compactionCached: "Cached compaction input",
    compactionOutput: "Compaction output",
    compactionReasoning: "Compaction reasoning",
  });
  register("Context", "tokens", "avg", {
    context: "Context tokens",
    requestContext: "Input per request",
    beforeCompaction: "Last request input before compaction",
    afterCompaction: "First request input after compaction",
  });
  register("Context", "%", "avg", { utilization: "Context used" });
  register("Timing", "ms", "avg", {
    duration: "Turn duration",
    latency: "Request duration",
    requestGap: "Time since prior request completed",
    first: "Time to first token",
    toolTime: "Tool duration",
  });
  const groups = {
    none: "No grouping",
    model: "Model",
    effort: "Reasoning variant",
    tier: "Service tier",
    account: "Account",
    provider: "Provider",
    chat: "Chat",
    group: "Chat group",
    tool: "Tool",
  };
  const styles = {
    line: "Line",
    bar: "Bars",
    stack: "Stacked bars",
    area: "Area",
  };
  const stats = {
    sum: "Sum",
    avg: "Average",
    min: "Minimum",
    max: "Maximum",
    p50: "P50",
    p95: "P95",
    last: "Last",
    unique: "Distinct",
    ratio: "Weighted %",
    perPoint: "Tokens / point",
    calculation: "Calculation",
  };
  const colors = [
    "#58c9fa",
    "#fbb464",
    "#a79bff",
    "#54deaa",
    "#ff819b",
    "#e0d76b",
    "#77a3ff",
    "#db96f4",
    "#95d4d6",
    "#ee9777",
  ];
  const presets = [
    [
      "Token usage",
      ["cached", "fresh", "output", "reasoning"],
      "none",
      "stack",
    ],
    ["Input cache hit rate", ["hit"], "none", "line"],
    [
      "Predicted vs. actual cache reads",
      ["predicted", "observed"],
      "none",
      "bar",
    ],
    ["Requests by model", ["requests"], "model", "stack"],
    ["Input composition", ["cached", "fresh"], "none", "stack"],
    ["Quota used", ["five", "week"], "account", "line"],
    [
      "Tokens per 1% of weekly quota",
      [
        "totalPerPoint",
        "freshPerPoint",
        "cachedPerPoint",
        "outputPerPoint",
        "reasoningPerPoint",
      ],
      "account",
      "line",
    ],
    ["Messages", ["sent", "received"], "none", "bar"],
    ["Tool calls", ["calls"], "tool", "stack"],
    ["Context usage", ["context"], "none", "line"],
    ["Tokens by account", ["total"], "account", "stack"],
  ].map(([title, keys, group, style]) => ({
    title,
    keys,
    group,
    style,
    stats: {},
  }));
  const storageKey = "fernando.metrics.graphs.v1";
  const saved = localStorage.getItem(storageKey);
  let graphs = saved === null ? structuredClone(presets) : JSON.parse(saved);
  const efficiencyPreset = presets.find((g) =>
    g.keys.includes("totalPerPoint"),
  );
  if (
    saved !== null &&
    !localStorage.getItem("fernando.metrics.weekly.v1") &&
    !graphs.some((g) => g.keys.includes("totalPerPoint"))
  ) {
    graphs.push(structuredClone(efficiencyPreset));
    localStorage.setItem(storageKey, JSON.stringify(graphs));
  }
  localStorage.setItem("fernando.metrics.weekly.v1", "1");
  if (saved !== null) {
    const oldTokenGraph = JSON.stringify({
      ...presets[0],
      keys: ["input", "output", "reasoning"],
    });
    const index = graphs.findIndex((g) => JSON.stringify(g) === oldTokenGraph);
    if (index !== -1) {
      graphs[index] = structuredClone(presets[0]);
      localStorage.setItem(storageKey, JSON.stringify(graphs));
    }
  }
  let root,
    grid,
    status,
    editor,
    controls,
    filterSummary,
    filters,
    info,
    tooltip,
    snapshot,
    expanded = -1;
  let end,
    start,
    relative = day,
    resolution = 0,
    step,
    count,
    offset,
    revision = 0;
  let visible = [],
    charts = [],
    selection = {},
    previous = [];
  let compareMode = "off",
    customDays = 14,
    comparison = null,
    comparisonControls;
  const operators = {
    none: "No calculation",
    add: "Add",
    subtract: "Subtract",
    multiply: "Multiply",
    divide: "Divide",
    change: "Change since previous interval",
    rate: "Change per hour",
  };
  const binary = ["add", "subtract", "multiply", "divide"];
  function calculatedUnit({ left, right, op }) {
    const a = catalog[left].unit,
      b = catalog[right].unit;
    if (op === "rate") return `${a}/h`;
    if (op === "divide") return a === b ? "ratio" : `${a}/${b}`;
    if (op === "multiply") return `${a} × ${b}`;
    if (a === "%" && op !== "add") return "pp";
    return a;
  }
  const formatTime = (ts, date = true) =>
    new Date(ts).toLocaleString("en-GB", {
      ...(date ? { day: "2-digit", month: "short", year: "numeric" } : {}),
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
  const compact = new Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 2,
  });
  function format(value, unit, exact = false) {
    if (value == null) return "No data";
    if (unit === "ms" && value >= 1000) return `${(value / 1000).toFixed(2)}s`;
    return (
      (exact
        ? value.toLocaleString("en-US", { maximumFractionDigits: 2 })
        : compact.format(value)) +
      ({ "%": "%", ms: "ms", bytes: " B", pp: " pp" }[unit] || "")
    );
  }
  function el(parent, tag, text, cls) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  }
  function button(parent, text, fn, title = text) {
    const b = el(parent, "button", text, text ? "ui-action" : "icon-btn");
    b.type = "button";
    b.title = title;
    b.setAttribute("aria-label", title);
    b.onclick = fn;
    return b;
  }
  function select(parent, title, choices, value, fn) {
    const s = el(parent, "select", null, "settings-select");
    s.title = title;
    s.setAttribute("aria-label", title);
    for (const [k, v] of Object.entries(choices)) s.add(new Option(v, k));
    s.value = value;
    s.onchange = () => fn(s.value);
    return s;
  }
  function setting(parent, id, label, choices, value, fn) {
    el(
      parent,
      "label",
      label,
      parent.classList.contains("modal-field") ? "" : "settings-label",
    ).htmlFor = id;
    const control = select(parent, label, choices, value, fn);
    control.id = id;
    return control;
  }
  function comparisonPicker() {
    comparisonControls.replaceChildren();
    setting(
      comparisonControls,
      "mxCompare",
      "Compare with",
      {
        off: "No comparison",
        period: "Previous period",
        day: "One day earlier",
        week: "One week earlier",
        custom: "Custom offset",
      },
      compareMode,
      (value) => {
        compareMode = value;
        comparisonPicker();
        range(start, end, relative, false);
      },
    );
    if (compareMode !== "custom") return;
    el(comparisonControls, "label", "Offset", "settings-label").htmlFor =
      "mxDays";
    const days = el(comparisonControls, "input", null, "settings-input");
    Object.assign(days, {
      id: "mxDays",
      type: "number",
      min: 1,
      step: 1,
      required: true,
      value: customDays,
    });
    days.setAttribute("aria-describedby", "mxDaysUnit");
    bindNumberStepper(days);
    el(comparisonControls, "span", "days earlier", "settings-unit").id =
      "mxDaysUnit";
    days.onchange = () => {
      days.max = Math.floor(start / day);
      if (!days.reportValidity()) return;
      customDays = days.valueAsNumber;
      range(start, end, relative, false);
    };
  }
  function icon(parent, title, path, fn) {
    const b = button(parent, "", fn, title);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", "16");
    svg.setAttribute("height", "16");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.7");
    svg.setAttribute("fill", "none");
    const p = document.createElementNS(svg.namespaceURI, "path");
    p.setAttribute("d", path);
    svg.append(p);
    b.append(svg);
    return b;
  }
  function save() {
    localStorage.setItem(storageKey, JSON.stringify(graphs));
    expanded = -1;
    editor.hidden = true;
    draw();
  }
  function edit(index) {
    const graph =
      index < 0
        ? { title: "", keys: [], group: "none", style: "line", stats: {} }
        : structuredClone(graphs[index]);
    editor.replaceChildren();
    editor.hidden = false;
    const header = el(editor, "div", null, "modal-section");
    el(
      el(header, "div", null, "modal-heading"),
      "h3",
      index < 0 ? "Add graph" : "Edit graph",
    );
    const name = el(header, "div", null, "modal-field");
    el(name, "label", "Graph title").htmlFor = "mxTitle";
    const title = el(name, "input", null, "auth-card-input");
    title.id = "mxTitle";
    title.placeholder = "Graph title";
    title.value = graph.title;
    title.maxLength = 100;
    setting(
      el(header, "div", null, "modal-field"),
      "mxStyle",
      "Chart type",
      styles,
      graph.style,
      (value) => {
        graph.style = value;
        validate();
      },
    );
    setting(
      el(header, "div", null, "modal-field"),
      "mxGroup",
      "Group by",
      groups,
      graph.group,
      (value) => {
        graph.group = value;
        validate();
      },
    );
    const formula = graph.formula || {
      left: "total",
      op: "none",
      right: "requests",
    };
    const calculation = el(header, "div", null, "modal-fields");
    function formulaPicker() {
      calculation.replaceChildren();
      setting(
        el(calculation, "div", null, "modal-field"),
        "mxOp",
        "Calculation",
        operators,
        formula.op,
        (op) => {
          formula.op = op;
          formulaPicker();
          validate();
        },
      );
      if (formula.op === "none") return;
      const choices = Object.fromEntries(
        Object.entries(catalog).map(([k, m]) => [k, m.label]),
      );
      for (const field of binary.includes(formula.op)
        ? ["left", "right"]
        : ["left"]) {
        setting(
          el(calculation, "div", null, "modal-field"),
          `mx${field}`,
          field === "left" ? "A" : "B",
          choices,
          formula[field],
          (value) => {
            formula[field] = value;
            validate();
          },
        );
      }
    }
    formulaPicker();
    const metrics = el(editor, "div", null, "modal-section");
    const filter = el(metrics, "div", null, "modal-field");
    el(filter, "label", "Search metrics").htmlFor = "mxSearch";
    const search = el(filter, "input", null, "auth-card-input");
    search.id = "mxSearch";
    search.type = "search";
    search.placeholder = "Search metrics";
    const list = el(metrics, "div", null, "mx-catalog");
    const note = el(metrics, "span");
    const foot = el(editor, "div", null, "modal-actions");
    const submit = button(foot, "Save graph", () => {
      graph.title =
        title.value.trim() ||
        [
          ...graph.keys.map((k) => catalog[k].label),
          ...(graph.formula ? [formulaName(graph.formula)] : []),
        ].join(", ");
      if (index < 0) graphs.unshift(graph);
      else graphs[index] = graph;
      save();
    });
    submit.classList.add("mx-primary");
    const cancel = button(foot, "Cancel", () => (editor.hidden = true));
    cancel.classList.add("cancel");
    if (index >= 0) {
      const duplicate = button(foot, "Duplicate", () => {
        graphs.splice(index + 1, 0, {
          ...graph,
          title: `${graph.title} (copy)`,
        });
        save();
      });
      duplicate.dataset.validated = "true";
      for (const [label, delta] of [
        ["Move earlier", -1],
        ["Move later", 1],
      ]) {
        button(foot, label, () => {
          graphs.splice(index, 1);
          graphs.splice(index + delta, 0, graph);
          save();
        }).disabled = !graphs[index + delta];
      }
      const remove = button(foot, "Remove", () => {
        graphs.splice(index, 1);
        save();
      });
      remove.classList.add("danger");
      foot.prepend(remove);
    }
    foot.append(cancel, submit);
    function validate() {
      if (formula.op === "none") delete graph.formula;
      else graph.formula = formula;
      const units = new Set(graph.keys.map((k) => catalog[k].unit));
      if (graph.formula) units.add(calculatedUnit(formula));
      const quota = metricKeys(graph).some(
        (k) => catalog[k].category === "Quota",
      );
      const problem =
        !graph.keys.length && !graph.formula
          ? "Choose at least one metric."
          : ["add", "subtract"].includes(formula.op) &&
              catalog[formula.left].unit !== catalog[formula.right].unit
            ? "Addition and subtraction require the same unit."
            : graph.formula && graph.style === "stack"
              ? "Use lines, bars, or area for calculations."
              : units.size > 2
                ? "Choose up to two units."
                : quota && graph.group !== "account"
                  ? "Group quota by account."
                  : graph.style === "stack" &&
                      (units.size > 1 ||
                        graph.keys.some(
                          (k) => (graph.stats[k] || catalog[k].stat) !== "sum",
                        ))
                    ? "Stacked bars require sums in one unit."
                    : "";
      submit.disabled = !!problem;
      for (const b of foot.querySelectorAll("[data-validated]"))
        b.disabled = !!problem;
      note.textContent =
        problem ||
        `${graph.formula ? formulaName(formula) : graph.keys.length + " selected"} · ${[...units].join(" / ")}`;
    }
    function fill() {
      list.replaceChildren();
      for (const [key, m] of Object.entries(catalog)) {
        if (
          !`${m.category} ${m.label}`
            .toLowerCase()
            .includes(search.value.trim().toLowerCase())
        )
          continue;
        const row = el(list, "div", null, "mx-row"),
          label = el(row, "label"),
          check = el(label, "input", null, "ui-checkbox");
        check.type = "checkbox";
        check.checked = graph.keys.includes(key);
        el(label, "span", `${m.category} / ${m.label}`);
        const locked = ["unique", "ratio", "last", "perPoint"].includes(m.stat);
        const agg = select(
          row,
          `${m.label} aggregation`,
          locked
            ? { [m.stat]: stats[m.stat] }
            : Object.fromEntries(Object.entries(stats).slice(0, 7)),
          graph.stats[key] || m.stat,
          (value) => {
            graph.stats[key] = value;
            validate();
          },
        );
        agg.disabled = !check.checked || locked;
        check.onchange = () => {
          if (check.checked) graph.keys.push(key);
          else graph.keys = graph.keys.filter((k) => k !== key);
          agg.disabled = !check.checked || locked;
          validate();
        };
      }
    }
    search.oninput = fill;
    fill();
    validate();
    editor.scrollIntoView({ block: "nearest" });
    search.focus();
  }
  function summarize(values, stat) {
    if (!values?.length) return null;
    if (stat === "ratio" || stat === "perPoint") {
      let hit = 0,
        total = 0;
      for (const [n, d] of values) {
        hit += n;
        total += d;
      }
      return total ? ((stat === "ratio" ? 100 : 1) * hit) / total : null;
    }
    if (stat === "unique") return new Set(values).size;
    if (stat === "last") return values.at(-1);
    if (stat === "sum" || stat === "avg")
      return (
        values.reduce((sum, n) => sum + n, 0) /
        (stat === "avg" ? values.length : 1)
      );
    values.sort((a, b) => a - b);
    if (stat === "min") return values[0];
    if (stat === "max") return values.at(-1);
    return values[Math.ceil(values.length * (stat === "p50" ? 0.5 : 0.95)) - 1];
  }
  function formulaName({ op, left, right }) {
    const a = catalog[left].label,
      b = catalog[right].label;
    return binary.includes(op)
      ? `${a} ${{ add: "+", subtract: "−", multiply: "×", divide: "÷" }[op]} ${b}`
      : `${operators[op]}: ${a}`;
  }
  function metricKeys(graph) {
    const f = graph.formula;
    return [
      ...new Set([
        ...graph.keys,
        ...(f ? [f.left] : []),
        ...(f && binary.includes(f.op) ? [f.right] : []),
      ]),
    ];
  }
  function calculate(op, a, b) {
    if (a == null || b == null) return null;
    if (op === "divide") return b === 0 ? null : a / b;
    if (op === "multiply") return a * b;
    if (op === "add") return a + b;
    return (a - b) * (op === "rate" ? hour / step : 1);
  }
  function series(graph, data, rows, shift) {
    const keys = metricKeys(graph);
    const result = new Map();
    for (const [ts, i, v] of rows) {
      const d = data.dimensions[i],
        group = graph.group;
      const bucket = Math.floor((ts + shift - offset) / step);
      for (const k of keys) {
        const m = catalog[k],
          stat = graph.stats[k] || m.stat;
        let value = v[k];
        if (stat === "ratio" && v.input > 0)
          value = [k === "hit" ? v.cached : v.fresh, v.input];
        if (
          stat === "unique" &&
          d.chat &&
          (v.requests || v.sent || v.calls || v.received)
        )
          value = k === "chats" ? d.chat : d.account;
        if (value == null) continue;
        const key = JSON.stringify([k, d[group]]);
        if (!result.has(key)) {
          const name =
            group === "none"
              ? m.label
              : `${graph.keys.length > 1 || graph.formula ? m.label + " · " : ""}${dimensionName(d, group)}`;
          result.set(key, {
            name,
            id: key,
            group: d[group],
            groupLabel: dimensionName(d, group),
            unit: m.unit,
            stat,
            buckets: new Map(),
            key: k,
          });
        }
        const buckets = result.get(key).buckets;
        if (!buckets.has(bucket)) buckets.set(bucket, []);
        buckets.get(bucket).push(value);
      }
    }
    for (const s of result.values()) {
      if (s.stat === "perPoint")
        s.coverage = [...s.buckets.values()]
          .flat()
          .reduce((total, pair) => total + pair[1], 0);
      s.summary = summarize([...s.buckets.values()].flat(), s.stat);
      s.points = Array.from({ length: count }, (_, i) =>
        summarize(s.buckets.get(i), s.stat),
      );
    }
    const all = [...result.values()].filter((s) => graph.keys.includes(s.key));
    if (graph.formula) {
      const f = graph.formula;
      for (const a of result.values()) {
        if (a.key !== f.left) continue;
        const paired = binary.includes(f.op);
        const b = result.get(JSON.stringify([f.right, a.group]));
        const points = a.points.map((v, i) =>
          calculate(f.op, v, paired ? b?.points[i] : a.points[i - 1]),
        );
        if (!points.some((n) => n != null)) continue;
        const summary = paired
          ? calculate(f.op, a.summary, b.summary)
          : points.findLast((n) => n != null);
        all.push({
          key: "formula",
          id: JSON.stringify(["formula", a.group]),
          name:
            formulaName(f) +
            (graph.group === "none" ? "" : ` · ${a.groupLabel}`),
          points,
          summary,
          unit: calculatedUnit(f),
          stat: paired ? "calculation" : "last",
        });
      }
    }
    all.sort(
      (a, b) =>
        graph.keys.indexOf(a.key) - graph.keys.indexOf(b.key) ||
        b.summary - a.summary,
    );
    return all;
  }
  function overlay(graph, priorRows) {
    const all = series(graph, snapshot, visible, 0);
    const current = new Map(all.map((s) => [s.id, s]));
    all.forEach(
      (s, i) => (s.color = colors[i] || `hsl(${(i * 137.5) % 360} 70% 68%)`),
    );
    if (comparison) {
      const prior = series(graph, comparison.data, priorRows, comparison.shift);
      for (const s of prior) {
        const present = current.get(s.id);
        if (present) present.prior = s.summary;
        s.color = present?.color || colors[all.length % colors.length];
        s.earlier = true;
        s.name = `Earlier · ${s.name}`;
        all.push(s);
      }
    }
    return all;
  }
  function dimensionName(d, key) {
    if (key === "chat" && d.chat) return `${d.name || "Chat"} (chat:${d.chat})`;
    if (key === "account") return d.label || d.account || "Unknown";
    return d[key] || (key === "group" ? "Ungrouped" : "Unknown");
  }
  function renderChart(chart) {
    const { plot, all, graph } = chart;
    const w = plot.clientWidth,
      h = plot.clientHeight;
    if (!w || !h) return;
    const units = [...new Set(all.map((s) => s.unit))];
    const left = 57,
      right = w - (units.length > 1 ? 57 : 12),
      top = 12,
      bottom = h - 28;
    const stacks = [Array(count).fill(0), Array(count).fill(0)];
    const max = {},
      min = {};
    for (const s of all) {
      max[s.unit] ??= s.unit === "%" ? 100 : 0;
      min[s.unit] ??= 0;
      s.points.forEach((n, i) => {
        if (n != null) {
          min[s.unit] = Math.min(min[s.unit], n);
          max[s.unit] = Math.max(
            max[s.unit],
            graph.style === "stack" ? (stacks[s.earlier ? 1 : 0][i] += n) : n,
          );
        }
      });
    }
    const x = (ts) => left + ((ts - start) / (end - start)) * (right - left);
    const edge = (i) => x(Math.max(start, Math.min(end, offset + i * step)));
    const middle = (i) => (edge(i) + edge(i + 1)) / 2;
    for (const unit of units) if (max[unit] === min[unit]) max[unit] = 1;
    const y = (n, unit) =>
      bottom - ((bottom - top) * (n - min[unit])) / (max[unit] - min[unit]);
    Object.assign(chart, { left, right, middle });
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", w);
    svg.setAttribute("height", h);
    function shape(tag, attrs, text) {
      const e = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
      if (text != null) e.textContent = text;
      svg.append(e);
    }
    for (let i = 0; i <= 4; i++) {
      const height = top + ((bottom - top) * i) / 4;
      shape("path", { d: `M${left} ${height}H${right}`, stroke: "#263f59" });
      units.forEach((unit, j) =>
        shape(
          "text",
          {
            x: j ? right + 5 : left - 5,
            y: height + 4,
            "text-anchor": j ? "start" : "end",
          },
          format(max[unit] - ((max[unit] - min[unit]) * i) / 4, unit),
        ),
      );
    }
    const ticks = Math.max(
      1,
      Math.floor((right - left) / (end - start > day ? 104 : 70)),
    );
    for (let i = 0; i <= ticks; i++) {
      const ts = start + ((end - start) * i) / ticks;
      const label =
        end - start >= 2 * day
          ? new Date(ts).toLocaleDateString("en-GB", {
              day: "numeric",
              month: "short",
            })
          : formatTime(ts, false);
      shape(
        "text",
        {
          x: x(ts),
          y: h - 7,
          "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle",
        },
        label,
      );
    }
    stacks.forEach((stack) => stack.fill(0));
    all.forEach((s, j) => {
      let path = "",
        area = "",
        first,
        last;
      function finish() {
        if (!path) return;
        if (graph.style === "area")
          area += `${path}L${last} ${y(0, s.unit)}H${first}Z`;
        shape("path", {
          d: path,
          stroke: s.color,
          "stroke-dasharray": s.earlier ? "5 4" : "none",
          "stroke-width": 2,
          "stroke-linecap": "round",
          fill: "none",
        });
        path = "";
      }
      s.points.forEach((n, i) => {
        if (n == null) {
          if (graph.style === "line" || graph.style === "area") finish();
          return;
        }
        if (graph.style === "bar" || graph.style === "stack") {
          const stack = graph.style === "stack";
          const period = s.earlier ? 1 : 0;
          const wide =
            ((edge(i + 1) - edge(i)) * 0.86) /
            (stack ? (comparison ? 2 : 1) : all.length);
          const base = stack ? stacks[period][i] : 0;
          const x0 =
            edge(i) +
            (edge(i + 1) - edge(i)) * 0.07 +
            (stack ? period : j) * wide;
          path += `M${x0} ${y(base, s.unit)}V${y(base + n, s.unit)}h${wide}V${y(base, s.unit)}Z`;
          if (stack) stacks[period][i] += n;
        } else {
          last = middle(i);
          if (s.points[i - 1] == null && s.points[i + 1] == null) {
            shape("circle", {
              cx: last,
              cy: y(n, s.unit),
              r: s.earlier ? 4 : 3,
              fill: s.earlier ? "none" : s.color,
              stroke: s.color,
            });
            return;
          }
          if (!path) first = last;
          path += `${path ? "L" : "M"}${last} ${y(n, s.unit)}`;
        }
      });
      if (graph.style === "bar" || graph.style === "stack") {
        if (path)
          shape("path", {
            d: path,
            fill: s.color,
            opacity: s.earlier ? 0.45 : 1,
          });
      } else {
        finish();
        if (area) shape("path", { d: area, fill: s.color, opacity: 0.17 });
      }
    });
    plot.querySelector("svg")?.remove();
    plot.prepend(svg);
  }
  const observer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      const chart = charts.find((c) => c.plot === entry.target);
      if (chart) renderChart(chart);
    }
  });
  function hideHover() {
    tooltip.hidden = true;
    for (const c of charts) c.cursor.hidden = true;
  }
  function interactions(chart) {
    const { plot, all } = chart;
    const brush = el(plot, "div", null, "mx-brush");
    brush.hidden = true;
    let anchor = null;
    const position = (e) =>
      Math.max(
        chart.left,
        Math.min(chart.right, e.clientX - plot.getBoundingClientRect().left),
      );
    const at = (x) =>
      start + ((end - start) * (x - chart.left)) / (chart.right - chart.left);
    plot.onpointerdown = (e) => {
      if (e.button !== 0) return;
      anchor = position(e);
      plot.setPointerCapture(e.pointerId);
    };
    plot.onpointermove = (e) => {
      const pos = position(e),
        i = Math.max(
          0,
          Math.min(count - 1, Math.floor((at(pos) - offset) / step)),
        );
      if (anchor != null) {
        brush.hidden = false;
        brush.style.left = Math.min(pos, anchor) + "px";
        brush.style.width = Math.abs(pos - anchor) + "px";
      }
      for (const c of charts) {
        c.cursor.hidden = false;
        c.cursor.style.left = c.middle(i) + "px";
      }
      tooltip.replaceChildren();
      el(
        tooltip,
        "strong",
        `${formatTime(Math.max(start, offset + i * step))} to ${formatTime(Math.min(end, offset + (i + 1) * step), step >= day)}`,
      );
      if (comparison)
        el(
          tooltip,
          "div",
          `Earlier: ${formatTime(Math.max(start, offset + i * step) - comparison.shift)}`,
        );
      for (const s of all)
        if (s.points[i] != null) {
          const line = el(
            tooltip,
            "div",
            `${s.name}: ${format(s.points[i], s.unit, true)}`,
          );
          line.style.color = s.color;
        }
      if (!all.some((s) => s.points[i] != null))
        el(tooltip, "div", "No samples");
      tooltip.hidden = false;
      tooltip.style.left =
        Math.max(
          4,
          Math.min(innerWidth - tooltip.offsetWidth - 6, e.clientX + 14),
        ) + "px";
      tooltip.style.top =
        Math.max(
          4,
          Math.min(innerHeight - tooltip.offsetHeight - 6, e.clientY + 14),
        ) + "px";
    };
    plot.onpointerleave = hideHover;
    plot.onpointercancel = () => {
      anchor = null;
      brush.hidden = true;
      hideHover();
    };
    plot.onpointerup = (e) => {
      const pos = position(e),
        from = anchor;
      anchor = null;
      brush.hidden = true;
      if (from == null || Math.abs(pos - from) < 6) {
        plot.onpointermove(e);
        return;
      }
      range(
        Math.floor(at(Math.min(pos, from))),
        Math.ceil(at(Math.max(pos, from))),
      );
    };
  }
  function draw() {
    const activeFilters = Object.values(selection).filter(Boolean).length;
    filterSummary.textContent = activeFilters
      ? `Filters (${activeFilters}) & comparison`
      : "Filters & comparison";
    if (!snapshot) return;
    hideHover();
    observer.disconnect();
    grid.replaceChildren();
    charts = [];
    const matches = (data) => {
      const include = data.dimensions.map((d) =>
        Object.entries(selection).every(([key, v]) => !v || d[key] === v),
      );
      return data.samples.filter(([, i]) => include[i]);
    };
    visible = matches(snapshot);
    const priorRows = comparison ? matches(comparison.data) : [];
    const span = end - start;
    const auto =
      [
        minute,
        5 * minute,
        15 * minute,
        30 * minute,
        hour,
        3 * hour,
        6 * hour,
        day,
        7 * day,
        30 * day,
      ].find((n) => span / n <= 100) || Math.ceil(span / day / 100) * day;
    step = resolution || auto;
    if (span / step > 2000) {
      el(
        grid,
        "p",
        "More than 2,000 intervals. Choose Auto or a coarser resolution.",
      );
      return;
    }
    const shift = new Date(start).getTimezoneOffset() * minute;
    offset = Math.floor((start - shift) / step) * step + shift;
    count = Math.ceil((end - offset) / step);
    info.textContent = `${formatTime(start)} to ${formatTime(end)} · ${step >= day ? step / day + "d" : step >= hour ? step / hour + "h" : step / minute + "m"} intervals`;
    if (comparison)
      info.textContent += ` · Earlier: ${formatTime(start - comparison.shift)} to ${formatTime(end - comparison.shift)}`;
    if (!graphs.length) el(grid, "p", "Add a graph or restore the presets.");
    graphs.forEach((graph, index) => {
      if (expanded !== -1 && expanded !== index) return;
      const card = el(
        grid,
        "section",
        null,
        "mx-card" + (expanded === index ? " mx-wide" : ""),
      );
      const header = el(card, "div", null, "mx-row");
      el(header, "strong", graph.title);
      icon(header, "Edit graph", "M4 20l4-1L20 7l-3-3L5 16zM14 7l3 3", () =>
        edit(index),
      );
      icon(
        header,
        expanded === index ? "Collapse graph" : "Expand graph",
        expanded === index
          ? "M9 3v6H3m18 0h-6V3M3 15h6v6m6 0v-6h6"
          : "M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6",
        () => {
          expanded = expanded === index ? -1 : index;
          draw();
          grid.scrollIntoView({ block: "nearest" });
        },
      );
      const efficiency = metricKeys(graph).some(
        (key) => catalog[key].stat === "perPoint",
      );
      const all = overlay(graph, priorRows);
      const plot = el(card, "div", null, "mx-plot");
      if (!all.length) {
        el(
          plot,
          "span",
          efficiency
            ? selection.model || selection.chat || selection.group
              ? "Quota is account-wide. Clear the model, chat, and group filters."
              : "Need two weekly quota increases with recorded tokens in the same cycle."
            : "No samples for this range and filters",
        );
        return;
      }
      const cursor = el(plot, "div", null, "mx-cursor");
      cursor.hidden = true;
      const chart = { graph, plot, all, cursor };
      charts.push(chart);
      interactions(chart);
      observer.observe(plot);
      const legend = el(card, "div", null, "mx-legend");
      const units = [...new Set(all.map((s) => s.unit))];
      for (const s of all) {
        const item = el(legend, "span");
        const mark = el(item, "i");
        mark.style.background = s.color;
        if (s.earlier) mark.style.opacity = 0.45;
        el(item, "span", s.name);
        el(item, "b", format(s.summary, s.unit));
        if (s.coverage) el(item, "small", `across ${format(s.coverage, "pp")}`);
        if (comparison && !s.earlier) {
          const delta = s.summary - s.prior;
          el(
            item,
            "small",
            s.prior == null || s.summary == null
              ? "No match"
              : `${delta > 0 ? "+" : ""}${format(delta, s.unit === "%" ? "pp" : s.unit)}`,
          );
        }
        if (units.length > 1)
          el(item, "small", units[0] === s.unit ? "L" : "R");
        item.title = `${stats[s.stat]} · ${format(s.summary, s.unit, true)}${["%", "ms", "bytes", "pp"].includes(s.unit) ? "" : ` ${s.unit}`}${s.coverage ? ` · ${s.coverage} weekly points` : ""}`;
      }
      if (comparison && !all.some((s) => s.earlier))
        el(card, "small", "No earlier data for this comparison.");
      if (comparison && !all.some((s) => !s.earlier))
        el(card, "small", "No current data for this comparison.");
      if (efficiency)
        el(
          card,
          "small",
          "Recorded tokens per percentage point between weekly quota increases, plotted at the later reading. Totals are weighted by points consumed. Resets and incomplete intervals are excluded.",
        );
      if (graph.keys.some((k) => ["predicted", "observed"].includes(k)))
        el(
          card,
          "small",
          "First request of each turn with a saved prediction and an observed cache read.",
        );
      if (graph.keys.includes("hit"))
        el(
          card,
          "small",
          "Cached input divided by total input across requests in each interval.",
        );
    });
  }
  function timeline() {
    controls.replaceChildren();
    const presets = el(controls, "div", null, "mx-periods");
    const nav = el(controls, "div", null, "mx-row mx-navigation");
    for (const [name, span] of Object.entries({
      "1h": hour,
      "6h": 6 * hour,
      "12h": 12 * hour,
      "24h": day,
      "7d": 7 * day,
      "30d": 30 * day,
    })) {
      const b = button(presets, name, () => {
        const now = Date.now();
        range(now - span, now, span);
      });
      b.className = "sa-tab";
      b.classList.toggle("active", span === relative);
      b.setAttribute("aria-pressed", span === relative);
    }
    icon(nav, "Previous period", "M15 5l-7 7 7 7", () =>
      range(start - (end - start), start),
    );
    icon(nav, "Next period", "M9 5l7 7-7 7", () =>
      range(end, end + end - start),
    ).disabled = end >= Date.now() - 1000;
    button(nav, "Now", () => {
      const now = Date.now();
      range(now - (end - start), now, end - start);
    });
    button(nav, "Custom", () => {
      controls.replaceChildren();
      const form = el(controls, "form", null, "mx-row");
      const inputs = [start, end].map((ts, i) => {
        const input = el(form, "input", null, "auth-card-input");
        input.type = "datetime-local";
        input.required = true;
        input.setAttribute("aria-label", i ? "End" : "Start");
        input.value = new Date(ts - new Date(ts).getTimezoneOffset() * minute)
          .toISOString()
          .slice(0, 16);
        return input;
      });
      el(form, "button", "Apply", "ui-action").type = "submit";
      button(form, "Cancel", timeline).classList.add("cancel");
      form.onsubmit = (e) => {
        e.preventDefault();
        range(...inputs.map((i) => new Date(i.value).getTime()));
      };
    });
    if (previous.length)
      button(nav, "Back", () => {
        const args = previous.pop();
        range(...args, false);
      });
    icon(nav, "Refresh", "M20 4v6h-6M20 10a8 8 0 1 0 0 5", open);
  }
  function populate() {
    filters.replaceChildren();
    for (const key of ["account", "provider", "model", "group", "chat"]) {
      const options = new Map();
      for (const d of [
        ...snapshot.dimensions,
        ...(comparison?.data.dimensions || []),
      ])
        if (d[key]) options.set(d[key], dimensionName(d, key));
      if (selection[key] && !options.has(selection[key]))
        options.set(selection[key], selection[key]);
      const choices = Object.fromEntries(
        [...options].sort((a, b) => a[1].localeCompare(b[1])),
      );
      select(
        filters,
        groups[key],
        { "": `All ${groups[key].toLowerCase()}s`, ...choices },
        selection[key] || "",
        (v) => {
          selection[key] = v;
          draw();
        },
      );
    }
    select(
      filters,
      "Resolution",
      {
        0: "Auto",
        60000: "1 min",
        300000: "5 min",
        900000: "15 min",
        3600000: "1 hour",
        21600000: "6 hours",
        86400000: "1 day",
        604800000: "7 days",
      },
      resolution,
      (v) => {
        resolution = Number(v);
        draw();
      },
    );
    button(filters, "Clear filters", () => {
      selection = {};
      populate();
      draw();
    });
    button(filters, "Restore presets", () => {
      graphs.push(
        ...structuredClone(
          presets.filter(
            (p) => !graphs.some((g) => JSON.stringify(g) === JSON.stringify(p)),
          ),
        ),
      );
      save();
    });
  }
  async function range(a, b, span = 0, remember = true) {
    const shift = {
      off: 0,
      day,
      week: 7 * day,
      period: b - a,
      custom: customDays * day,
    }[compareMode];
    if (
      !Number.isSafeInteger(a) ||
      !Number.isSafeInteger(b) ||
      a < shift ||
      a >= b
    ) {
      status.textContent = "Choose an end after the start.";
      return;
    }
    const id = ++revision;
    hideHover();
    status.textContent = "Loading metrics…";
    const responses = await Promise.all(
      (shift ? [0, shift] : [0]).map((delta) =>
        fetch(`/api/metrics?start=${a - delta}&end=${b - delta}`, {
          headers: { "X-API-Key": window.FERNANDO_API_KEY },
        }),
      ),
    ).catch((error) => {
      if (id === revision)
        status.textContent = `Metrics unavailable: ${error.message}`;
      throw error;
    });
    if (id !== revision) return;
    const failed = responses.find((r) => !r.ok);
    if (failed) {
      status.textContent = `Metrics unavailable (HTTP ${failed.status})`;
      return;
    }
    const [data, earlier] = await Promise.all(responses.map((r) => r.json()));
    if (id !== revision) return;
    if (remember && snapshot) previous.push([start, end, relative]);
    start = a;
    end = b;
    relative = span;
    snapshot = data;
    comparison = shift ? { data: earlier, shift } : null;
    for (const source of earlier ? [data, earlier] : [data])
      for (const d of source.dimensions)
        d.provider = d.model?.includes("/")
          ? d.model.split("/")[0]
          : d.provider;
    status.textContent = data.updated
      ? `${Date.now() - data.updated > 180000 ? "Index delayed · " : ""}Indexed ${formatTime(data.updated)} · Drag across a graph to zoom`
      : "Building history index. Refresh to check progress.";
    timeline();
    comparisonPicker();
    populate();
    draw();
  }
  function open() {
    if (!root) {
      root = document.getElementById("settingsTabMetrics");
      const toolbar = el(root, "div", null, "mx-row mx-controls");
      controls = el(toolbar, "div", null, "mx-timeline");
      button(toolbar, "+ Add graph", () => edit(-1)).classList.add(
        "mx-primary",
      );
      const options = el(toolbar, "details", null, "mx-options");
      filterSummary = el(
        options,
        "summary",
        "Filters & comparison",
        "ui-summary",
      );
      const mobile = matchMedia("(max-width: 700px)");
      const layout = () => {
        options.open = !mobile.matches;
        filterSummary.hidden = !mobile.matches;
      };
      mobile.addEventListener("change", layout);
      layout();
      filters = el(options, "div", null, "mx-row mx-filters");
      comparisonControls = el(options, "div", null, "mx-row mx-calculations");
      const meta = el(root, "div", null, "mx-row mx-meta");
      info = el(meta, "span");
      status = el(meta, "span");
      status.setAttribute("role", "status");
      editor = el(root, "div", null, "mx-editor modal-sections");
      editor.hidden = true;
      grid = el(root, "div", null, "mx-grid");
      tooltip = el(root, "div", null, "mx-tip");
      tooltip.hidden = true;
    }
    const now = Date.now();
    return relative
      ? range(now - relative, now, relative, false)
      : range(start, end, 0, false);
  }
  return { open };
})();
