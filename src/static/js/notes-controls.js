function notebookControlRoot(host) {
  const root = host.attachShadow({ mode: "open" });
  const stylesheet = document.createElement("link");
  stylesheet.rel = "stylesheet";
  stylesheet.href = "/static/css/ui.css";
  root.append(stylesheet);
  return root;
}

function notebookToolbarButton(actions, id, label) {
  const host = document.createElement("span");
  host.id = id;
  host.className = "notebook-control";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-btn";
  button.title = label;
  button.setAttribute("aria-label", label);
  notebookControlRoot(host).append(button);
  actions.prepend(host);
  return button;
}
