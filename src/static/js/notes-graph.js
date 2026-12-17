(function () {
  function isPanelOpen() {
    var panel = document.querySelector(".sb-panel");
    if (!panel) return false;
    return panel.offsetWidth > 10;
  }

  function updateIndicator() {
    var btn = document.getElementById("f-graph-btn");
    if (!btn) return;
    if (isPanelOpen()) {
      btn.classList.add("f-active");
    } else {
      btn.classList.remove("f-active");
    }
  }

  function addBtn() {
    var actions = document.querySelector(".sb-actions");
    if (!actions || document.getElementById("f-graph-btn")) return;
    var btn = document.createElement("button");
    btn.id = "f-graph-btn";
    btn.type = "button";
    btn.innerHTML =
      '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="5" cy="6" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="12" cy="18" r="2"/><circle cx="19" cy="18" r="2"/><line x1="6.7" y1="7.5" x2="10.5" y2="16.5"/><line x1="17.3" y1="7.5" x2="13.5" y2="16.5"/><line x1="14" y1="18" x2="17" y2="18"/><line x1="19" y1="8" x2="19" y2="16"/></svg>';
    btn.title = "Toggle Graph View";
    btn.onclick = function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (window.client) {
        client
          .runCommandByName("Atlas: Toggle Graph View")
          .catch(function (err) {
            console.error("Atlas toggle failed", err);
          });
      }
      setTimeout(updateIndicator, 300);
      setTimeout(updateIndicator, 600);
    };
    actions.prepend(btn);
    updateIndicator();
  }
  setInterval(addBtn, 1000);
  setInterval(updateIndicator, 1000);
  var sbMain = document.getElementById("sb-main");
  if (sbMain) {
    new MutationObserver(updateIndicator).observe(sbMain, {
      childList: true,
      attributes: true,
      subtree: true,
    });
  } else {
    var mo = new MutationObserver(function () {
      var el = document.getElementById("sb-main");
      if (el) {
        mo.disconnect();
        new MutationObserver(updateIndicator).observe(el, {
          childList: true,
          attributes: true,
          subtree: true,
        });
      }
    });
    mo.observe(document.documentElement, {
      childList: true,
      subtree: true,
    });
  }
})();
