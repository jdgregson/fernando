const pipeline = location.search === "?steps";
const steps = [
  ["Check syntax", "node --check app.js", "Syntax OK", 2],
  ["Run unit tests", "npm test", "24 tests passed", 4],
  ["Build assets", "npm run build", "Assets built", 3],
  ["Verify output", "ls dist", "app.js  index.html", 2],
];
const header = document.querySelector(".tool-call-header");
const statusLabel = header.querySelector(".tool-status");
const duration = header.querySelector(".tool-duration");
const [input, output] = document.querySelectorAll(".tc-raw");
const widget = document.querySelector(".pipeline-widget");
const cancel = widget.querySelector("button");
const replay = document.querySelector("#replay");
const rows = [];

function disclosure(title, arrow, body, prefix) {
  title.onclick = () => {
    const open = arrow.classList.toggle("open");
    title.setAttribute("aria-expanded", String(open));
    if (prefix === "pw") body.hidden = !open;
    else body.classList.toggle("open", open);
  };
  const tabs = body.querySelectorAll(`.${prefix}-tab`);
  const panels = body.querySelectorAll(`.${prefix}-panel`);
  tabs.forEach((tab, index) => {
    tab.onclick = () => {
      tabs.forEach((item, i) => {
        item.classList.toggle("active", i === index);
        panels[i].classList.toggle("active", i === index);
      });
    };
  });
}

document.onkeydown = (event) => {
  if (
    event.target.matches('[role="button"]') &&
    ["Enter", " "].includes(event.key)
  ) {
    event.preventDefault();
    event.target.click();
  }
};
disclosure(
  header,
  header.querySelector(".arrow"),
  document.querySelector(".tool-call-body"),
  "tc",
);
header.querySelector(".tool-name").textContent = pipeline
  ? "run_steps"
  : "run_command";
input.textContent = pipeline
  ? steps.map(([, command]) => command).join("\n")
  : "npm test\nTimeout: 6s";
widget.hidden = !pipeline;
if (pipeline) {
  for (const [label, command, , timeout] of steps) {
    const row = document
      .querySelector("#step")
      .content.firstElementChild.cloneNode(true);
    row.querySelector(".pw-label").textContent = label;
    row.querySelector(".pw-panel").textContent = command;
    row.style.setProperty("--pw-timeout", `${timeout}s`);
    disclosure(
      row.querySelector(".pw-step-header"),
      row.querySelector(".pw-arrow"),
      row.querySelector(".pw-detail"),
      "pw",
    );
    widget.insertBefore(row, cancel);
    rows.push(row);
  }
}

function setStep(index, status) {
  const row = rows[index];
  row.className = `pw-step ${status}`;
  row.dataset.status = status;
  row
    .querySelector(".pw-icon")
    .replaceChildren(document.getElementById(status).content.cloneNode(true));
  const done = status === "succeeded";
  const bar = row.querySelector(".pw-bar");
  bar.classList.toggle("pw-bar-running", status === "running");
  bar.style.width = done ? "100%" : "0%";
  row.querySelector(".pw-duration").textContent = done
    ? `${steps[index][3]}s`
    : "";
  row.querySelector(".pw-panel:last-child").textContent = done
    ? steps[index][2]
    : "(no output)";
  row
    .querySelector(".pw-step-header")
    .setAttribute("aria-label", `${steps[index][0]}: ${status}`);
}

function setStatus(status, result) {
  statusLabel.className = `tool-status ${status}`;
  statusLabel.textContent = status;
  output.textContent = result;
  cancel.hidden = status !== "in_progress";
}

function play() {
  setStatus("in_progress", "(no output)");
  if (pipeline) {
    rows.forEach((row, i) => setStep(i, "pending"));
    setStep(0, "running");
    for (const animation of widget
      .querySelector(".pw-bar-running")
      .getAnimations())
      animation.currentTime = 0;
  } else {
    duration.hidden = true;
    header.querySelector(".tc-bar")?.remove();
    const bar = document.createElement("span");
    bar.className = "tc-bar tc-bar-running";
    bar.style.setProperty("--tc-timeout", "6s");
    bar.onanimationend = () => {
      bar.className = "tc-bar";
      bar.style.width = "calc(100% - 10px)";
      duration.textContent = "6.0s";
      duration.hidden = false;
      setStatus("completed", "24 tests passed");
    };
    header.append(bar);
  }
}

widget.onanimationend = (event) => {
  if (event.animationName !== "pw-progress") return;
  const row = event.target.closest(".pw-step.running");
  if (!row) return;
  const index = rows.indexOf(row);
  setStep(index, "succeeded");
  if (index + 1 < rows.length) setStep(index + 1, "running");
  else setStatus("completed", "4 steps succeeded");
};
cancel.onclick = () => {
  rows.forEach((row, index) => {
    if (row.matches(".running, .pending")) setStep(index, "cancelled");
  });
  setStatus("cancelled", "Cancelled");
  replay.focus({ preventScroll: true });
};
replay.onclick = play;
const observer = new IntersectionObserver(([entry]) => {
  if (!entry.isIntersecting) return;
  observer.disconnect();
  play();
});
observer.observe(header);
