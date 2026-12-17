(function () {
  var lastContent = "",
    timer = null;

  function check() {
    if (!window.client) return;
    var ed = client.editorView;
    if (!ed) return;
    var c = ed.state.sliceDoc(0, 2000);
    if (lastContent && c !== lastContent) {
      clearTimeout(timer);
      timer = setTimeout(function () {
        client.clientSystem
          .localSyscall("system.invokeFunction", ["index.refreshWidgets"])
          .catch(function () {});
      }, 500);
    }
    lastContent = c;
  }
  setInterval(check, 1000);
})();
