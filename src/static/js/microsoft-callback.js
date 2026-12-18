const response = new URLSearchParams(location.hash.slice(1));
history.replaceState(null, "", location.pathname);
const state = response.get("state");
if (/^[\w-]{43}$/.test(state)) {
  const channel = new BroadcastChannel("ms365-" + state);
  channel.postMessage({ code: response.get("code") });
  channel.close();
}
