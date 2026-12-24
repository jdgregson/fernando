const messages = document.querySelector(".messages");
CopyControls.observe(messages);
const reply = messages.querySelector(".assistant");
const actions = reply.querySelector(".msg-actions-button");
const contextMenu = document.querySelector(".msg-context-menu");
const pin = contextMenu.querySelector("button");
const pins = new ChatPins({
  messages,
  navigation: document.querySelector(".pin-navigation"),
  save(key, enabled, done) {
    pins.receive(enabled ? [key] : []);
    pin.textContent = enabled ? "Unpin message" : "Pin message";
    done();
  },
  pauseFollowing() {},
  bottom() {
    messages.scrollTop = messages.scrollHeight;
  },
});
pins.register(reply, "assistant", 1);
pin.onclick = () => pins.toggle(reply);
function setActions(open) {
  contextMenu.hidden = !open;
  actions.setAttribute("aria-expanded", String(open));
  contextMenu.style.top = actions.getBoundingClientRect().bottom + "px";
  contextMenu.style.right = "12px";
}
const tool = document.querySelector(".tool-call-header");
tool.onclick = () => {
  const expanded = document
    .querySelector(".tool-call-body")
    .classList.toggle("open");
  tool.querySelector(".arrow").classList.toggle("open", expanded);
  tool.setAttribute("aria-expanded", String(expanded));
};
const tabs = document.querySelectorAll(".tc-tab");
const panels = document.querySelectorAll(".tc-panel");
tabs.forEach((tab, index) => {
  tab.onclick = () =>
    tabs.forEach((item, i) => {
      item.classList.toggle("active", index === i);
      panels[i].classList.toggle("active", index === i);
    });
});
const attach = document.querySelector("#attachBtn");
const menu = document.querySelector(".plus-menu");
const statusLabel = document.querySelector(".status-text");
function setMenu(open) {
  menu.classList.toggle("open", open);
  attach.setAttribute("aria-expanded", String(open));
}
document.onclick = (event) => {
  setActions(actions.contains(event.target) && contextMenu.hidden);
  const option = event.target.closest(".plus-menu-item");
  if (option) statusLabel.textContent = `Selected: ${option.textContent}`;
  setMenu(attach.contains(event.target) && !menu.classList.contains("open"));
};
document.onkeydown = (event) => {
  if (event.key === "Escape") {
    setMenu(false);
    setActions(false);
  }
  if (
    event.target.matches('[role="button"]') &&
    ["Enter", " "].includes(event.key)
  ) {
    event.preventDefault();
    event.target.click();
  }
};
const field = document.querySelector("textarea");
observeResponseBorder();
const send = document.querySelector("#sendBtn");
const queue = document.querySelector("#queueSendBtn");
let running = false;
function update() {
  const empty = !field.value.trim();
  queue.disabled = !running || empty;
  queue.classList.toggle("visible", !queue.disabled);
}
field.oninput = update;
send.onclick = () => {
  if (!running && !field.value.trim()) return;
  running = !running;
  field.classList.toggle("chat-responding", running);
  if (running) {
    const message = document.createElement("div");
    message.className = "msg user";
    message.textContent = field.value;
    messages.append(message);
    messages.scrollTop = messages.scrollHeight;
    field.value = "";
    send.innerHTML = '<span class="stop-label">Stop</span>';
  } else send.textContent = "Send";
  statusLabel.textContent = running ? "Working" : "Ready";
  document.querySelector(".status").className = running
    ? "status working"
    : "status ready";
  update();
};
queue.onclick = () => {
  const text = field.value;
  const row = document
    .querySelector("#sample-queue")
    .content.firstElementChild.cloneNode(true);
  const preview = row.querySelector(".queued-agent-preview");
  preview.textContent = "Queued · You: " + text;
  preview.onclick = () => {
    statusLabel.textContent = text;
  };
  row.querySelector(".queued-agent-edit").onclick = () => {
    field.value = text;
    row.remove();
    field.focus();
    update();
  };
  row.querySelector(".queued-agent-remove").onclick = () => row.remove();
  document.querySelector(".queued-messages").append(row);
  field.value = "";
  statusLabel.textContent = "Message queued";
  update();
};
document.querySelector("form").onsubmit = (event) => event.preventDefault();
