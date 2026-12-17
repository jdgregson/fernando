var _ak = sessionStorage.getItem("_jAk") || "";

function _jRw(u) {
  if (typeof u !== "string") return u;
  if (u.startsWith("/api/")) return "/jupyter" + u;
  if (u.startsWith("/nbclassic/")) return "/jupyter/" + u.slice(11);
  if (u.startsWith("/nbextensions/")) return "/jupyter" + u;
  if (u.startsWith("/kernelspecs/")) return "/jupyter" + u;
  if (u.startsWith("/custom/")) return "/jupyter" + u;
  if (u.startsWith("/files/")) return "/jupyter" + u;
  return u;
}
var _xo = XMLHttpRequest.prototype.open;
XMLHttpRequest.prototype.open = function (m, u) {
  arguments[1] = _jRw(u);
  return _xo.apply(this, arguments);
};
var _ft = window.fetch;
window.fetch = function (u, o) {
  if (typeof u === "string") u = _jRw(u);
  return _ft.call(this, u, o);
};
var _WS = window.WebSocket;
window.WebSocket = function (u, p) {
  if (typeof u === "string") {
    u = u.replace("/nbclassic/", "/jupyter-ws/nbclassic/");
    if (u.includes("/api/")) u = u.replace("/api/", "/jupyter-ws/api/");
    u += (u.includes("?") ? "&" : "?") + "api_key=" + _ak;
  }
  return p !== undefined ? new _WS(u, p) : new _WS(u);
};
window.WebSocket.prototype = _WS.prototype;
window.WebSocket.CONNECTING = _WS.CONNECTING;
window.WebSocket.OPEN = _WS.OPEN;
window.WebSocket.CLOSING = _WS.CLOSING;
window.WebSocket.CLOSED = _WS.CLOSED;
var _wo = window.open;
window.open = function (u, t, f) {
  var _p = {
    closed: false,
    close: function () {},
  };
  Object.defineProperty(_p, "location", {
    set: function (v) {
      v = _jRw(v);
      window.location.href = v;
    },
    get: function () {
      return window.location;
    },
  });
  if (u && typeof u === "string" && u !== "#" && u !== "about:blank") {
    _jRw(u);
    window.location.href = _jRw(u);
  }
  return _p;
};
document.addEventListener(
  "click",
  function (e) {
    var a = e.target.closest("a");
    if (a && a.target === "_blank") a.target = "_self";
  },
  true,
);
