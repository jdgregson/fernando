const numberSteppers = new WeakMap();

function bindNumberStepper(field) {
  if (numberSteppers.has(field)) {
    numberSteppers.get(field)();
    return;
  }
  const wrapper = document.createElement("div");
  wrapper.className = "number-stepper";
  const title = field
    .closest(".modal-measures")
    ?.parentElement?.querySelector(".modal-field-title");
  const label = field.labels[0].textContent.trim();
  const name = title ? `${title.textContent} ${label}` : label;
  if (title) field.setAttribute("aria-label", name);
  field.inputMode =
    field.step && !Number.isInteger(Number(field.step)) ? "decimal" : "numeric";
  field.before(wrapper);
  wrapper.append(field);
  function button(direction, action, path) {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "step-control";
    control.dataset.step = direction;
    control.setAttribute("aria-label", `${action} ${name}`);
    control.setAttribute("aria-controls", field.id);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("viewBox", "0 0 16 16");
    const line = document.createElementNS(svg.namespaceURI, "path");
    line.setAttribute("d", path);
    svg.append(line);
    control.append(svg);
    wrapper.append(control);
    control.addEventListener("click", step);
    return control;
  }
  const down = button("down", "Decrease", "m3 6 5 5 5-5");
  const up = button("up", "Increase", "m3 10 5-5 5 5");
  function update() {
    const value = field.valueAsNumber;
    down.disabled = up.disabled = field.disabled || field.readOnly;
    down.setAttribute(
      "aria-disabled",
      String(field.min !== "" && value <= Number(field.min)),
    );
    up.setAttribute(
      "aria-disabled",
      String(field.max !== "" && value >= Number(field.max)),
    );
  }
  function step({ currentTarget }) {
    if (currentTarget.getAttribute("aria-disabled") === "true") return;
    const previous = field.value;
    if (currentTarget === up) field.stepUp();
    else field.stepDown();
    if (field.value === previous) return;
    field.dispatchEvent(new Event("input", { bubbles: true }));
    field.dispatchEvent(new Event("change", { bubbles: true }));
  }
  numberSteppers.set(field, update);
  field.addEventListener("input", update);
  field.addEventListener("change", update);
  new MutationObserver(update).observe(field, {
    attributes: true,
    attributeFilter: ["min", "max", "disabled", "readonly"],
  });
  update();
}
