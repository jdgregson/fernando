const response = new URLSearchParams(location.hash.slice(1));
history.replaceState(null, "", location.pathname);
const state = response.get("state");
if (/^[\w-]{43}$/.test(state)) {
  const channel = new BroadcastChannel("ms365-" + state);
  const code = response.get("code");
  if (code && !response.has("error")) {
    const timeout = setTimeout(() => channel.close(), 60000);
    channel.onmessage = ({ data }) => {
      if (data !== "complete") return;
      clearTimeout(timeout);
      channel.close();
      window.close();
    };
  }
  channel.postMessage({ code });
  if (!channel.onmessage) channel.close();
}
