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
    var parts = val.split("/");
    if (!bc) {
      bc = document.createElement("div");
      bc.id = "f-bc";
      bc.style.cssText =
        "display:none;align-items:center;gap:0;height:100%;padding:0 4px;font:14px/1 ui-sans-serif,system-ui,sans-serif";
      el.parentNode.insertBefore(bc, el);
    }
    if (parts.length <= 1) {
      el.style.display = "none";
      bc.style.display = "flex";
      bc.innerHTML = "";
      if (val === "index") {
        var lbl = document.createElement("span");
        lbl.textContent = nbName;
        lbl.style.cssText = "color:#d4d4d4";
        bc.appendChild(lbl);
      } else {
        var home = document.createElement("a");
        home.textContent = nbName;
        home.href = "#";
        home.style.cssText =
          "color:#5a9fd4;text-decoration:none;cursor:pointer";
        home.onclick = function (e) {
          e.preventDefault();
          nav("index");
        };
        bc.appendChild(home);
        var sep = document.createElement("span");
        sep.textContent = " / ";
        sep.style.cssText = "color:#6a7a8a;margin:0 2px";
        bc.appendChild(sep);
        var lbl = document.createElement("span");
        lbl.textContent = val;
        lbl.style.cssText = "color:#d4d4d4";
        bc.appendChild(lbl);
      }
      return;
    }
    el.style.display = "none";
    bc.style.display = "flex";
    bc.innerHTML = "";
    var home = document.createElement("a");
    home.textContent = nbName;
    home.href = "#";
    home.style.cssText = "color:#5a9fd4;text-decoration:none;cursor:pointer";
    home.onclick = function (e) {
      e.preventDefault();
      nav("index");
    };
    bc.appendChild(home);
    var hsep = document.createElement("span");
    hsep.textContent = " / ";
    hsep.style.cssText = "color:#6a7a8a;margin:0 2px";
    bc.appendChild(hsep);
    for (var i = 0; i < parts.length; i++) {
      if (i > 0) {
        var sep = document.createElement("span");
        sep.textContent = " / ";
        sep.style.cssText = "color:#6a7a8a;margin:0 2px";
        bc.appendChild(sep);
      }
      var a = document.createElement("a");
      a.textContent = parts[i];
      a.href = "#";
      if (i < parts.length - 1) {
        a.style.cssText = "color:#5a9fd4;text-decoration:none;cursor:pointer";
        (function (p) {
          a.onclick = function (e) {
            e.preventDefault();
            nav(p);
          };
        })(parts.slice(0, i + 1).join("/"));
      } else {
        a.style.cssText = "color:#d4d4d4;text-decoration:none;cursor:default";
        a.onclick = function (e) {
          e.preventDefault();
        };
      }
      bc.appendChild(a);
    }
  }
  setInterval(update, 300);
})();
