(function () {
  const nbName = decodeURIComponent(window.location.pathname.split("/")[2]);
  var lastPage = "",
    bc = null;

  function ensureStyles() {
    if (document.getElementById("f-styles")) return;
    var s = document.createElement("style");
    s.id = "f-styles";
    s.textContent =
      '#sb-main .sb-panel{flex:1 1 50%!important;min-width:0!important}#sb-main #sb-editor{flex:1 1 50%!important;min-width:0!important}#sb-main .cm-editor .sb-header-inside{text-indent:0!important}.cm-editor .cm-content{font-size:14px!important}.sb-top{font-size:13px!important}.sb-top .sb-mini-editor .cm-content{font-size:13px!important}#f-bc{font-size:13px!important}#sb-root #sb-top .main .inner{max-width:100%}#sb-root #sb-main .cm-editor .cm-content{padding:20px 20px}@media (max-width:600px){#sb-root #sb-main .sb-panel{flex:0 0 100%!important;min-width:100%!important}#sb-root #sb-top .main .inner .wrapper{padding:0 10px}#sb-root #sb-main .cm-editor .cm-content{padding:10px 10px!important}}.panel[style="flex: 1 1 0%;"]{display:none}';
    document.head.appendChild(s);
  }

  function nav(path) {
    if (window.client && client.navigate) {
      client.navigate(
        {
          path: path + ".md",
        },
        false,
        false,
      );
    }
  }

  function update() {
    ensureStyles();
    var el = document.querySelector("#sb-top .sb-mini-editor");
    if (!el) return;
    if (document.querySelector(".sb-modal-box[open]")) {
      if (bc) bc.style.display = "none";
      lastPage = "";
      el.style.display = "";
      return;
    }
    var val = (el.querySelector(".cm-line") || {}).textContent || "";
    if (!val || val === lastPage) return;
    lastPage = val;
    window.FernandoPane.navigate({
      name: nbName,
      path: val,
    });
    if (!bc) {
      bc = document.createElement("div");
      bc.id = "f-bc";
      bc.className = "notebook-control";
      const path = document.createElement("nav");
      path.className = "notebook-path";
      path.setAttribute("aria-label", "Notebook breadcrumbs");
      notebookControlRoot(bc).append(path);
      el.parentNode.insertBefore(bc, el);
    }
    el.style.display = "none";
    bc.style.display = "flex";
    const path = bc.shadowRoot.querySelector("nav");
    path.replaceChildren();
    const parts = val === "index" ? [] : val.split("/");
    for (const [index, label] of [nbName, ...parts].entries()) {
      if (index) path.append("/");
      const current = index === parts.length;
      const link = document.createElement(current ? "span" : "a");
      link.className = "breadcrumb-link";
      link.textContent = label;
      if (current) link.setAttribute("aria-current", "page");
      else {
        const target = index ? parts.slice(0, index).join("/") : "index";
        link.href = "#";
        link.onclick = (event) => {
          event.preventDefault();
          nav(target);
        };
      }
      path.append(link);
    }
  }
  setInterval(update, 300);
})();
