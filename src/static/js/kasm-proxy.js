(() => {
  const key = JSON.parse(document.getElementById("kasm-key").textContent);
  const Socket = window.WebSocket;
  window.WebSocket = function (url, protocols) {
    if (typeof url === "string" && url.includes("websockify")) {
      url = url.replace("/kasm/websockify", "/websockify");
      url +=
        (url.includes("?") ? "&" : "?") + "api_key=" + encodeURIComponent(key);
    }
    return protocols === undefined
      ? new Socket(url)
      : new Socket(url, protocols);
  };
  window.WebSocket.prototype = Socket.prototype;
  Object.setPrototypeOf(window.WebSocket, Socket);
})();
