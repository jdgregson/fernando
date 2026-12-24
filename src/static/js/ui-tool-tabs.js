function setupToolTabs(body, prefix) {
  const tabs = body.querySelectorAll(`.${prefix}-tab`);
  const panels = body.querySelectorAll(`.${prefix}-panel`);
  const toggle = body.querySelector(".tc-json-toggle");
  let selected = 0;
  const raw = [...panels].map(() => false);
  function render() {
    tabs.forEach((tab, i) => {
      tab.classList.toggle("active", selected === i);
      panels[i].classList.toggle("active", selected === i);
    });
    if (toggle) {
      toggle.classList.toggle("active", raw[selected]);
      toggle.setAttribute("aria-pressed", String(raw[selected]));
    }
  }
  tabs.forEach((tab, i) => {
    tab.onclick = () => {
      selected = i;
      render();
    };
  });
  if (!toggle) return;
  const views = [...panels].map((panel) => {
    const content = document.createElement("div");
    content.append(...panel.childNodes);
    const json = document.createElement("div");
    json.className = "tc-raw";
    json.hidden = true;
    panel.append(content, json);
    return { content, json };
  });
  toggle.onclick = () => {
    raw[selected] = !raw[selected];
    const { content, json } = views[selected];
    content.hidden = raw[selected];
    json.hidden = !raw[selected];
    render();
  };
  render();
  return (i, data) => {
    views[i].json.textContent = JSON.stringify(data, null, 2);
  };
}
