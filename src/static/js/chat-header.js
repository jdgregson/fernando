function chatColorChannels(color) {
  return [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
}

function mixChatColor(channels, base, weight) {
  return `rgb(${base.map((v, i) => Math.round(v * (1 - weight) + channels[i] * weight)).join(", ")})`;
}

function themeChatHeader(header, color) {
  const channels = chatColorChannels(color);
  header.style.background = mixChatColor(channels, [10, 33, 61], 0.2);
  const border = mixChatColor(channels, [20, 49, 81], 0.4);
  header.style.borderColor = border;
  return border;
}

function observeResponseBorder() {
  const border = document.getElementById("response-border");
  new ResizeObserver(([entry]) => {
    border.style.height = `${entry.borderBoxSize[0].blockSize}px`;
  }).observe(document.getElementById("chat-message"), { box: "border-box" });
}

function themeChatPane(doc, groupColor, isSplit) {
  const root = doc.documentElement;
  root.classList.toggle("group-themed", Boolean(groupColor));
  groupColor ||= "#3465a3";
  if (/^#[0-9a-f]{6}$/i.test(groupColor)) {
    root.style.setProperty("--pinned-message-color", groupColor);
  }
  const header = doc.getElementById("chatHeader");
  const taskBar = doc.getElementById("taskBar");
  if (!header) return;
  header.classList.toggle(
    "project-manager-header",
    !!doc.defaultView.frameElement?.closest(
      '.group-dashboard [data-panel="manager"]',
    ),
  );
  const channels = chatColorChannels(groupColor);
  const linear = (value) => {
    const channel = value / 255;
    return channel <= 0.04045
      ? channel / 12.92
      : ((channel + 0.055) / 1.055) ** 2.4;
  };
  const luminance = channels
    .map(linear)
    .reduce(
      (sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index],
      0,
    );
  let foreground = 255;
  for (; foreground > 0; foreground--) {
    const candidate = linear(foreground);
    if (
      (Math.max(luminance, candidate) + 0.05) /
        (Math.min(luminance, candidate) + 0.05) >=
      4.5
    )
      break;
  }
  root.style.setProperty(
    "--group-btn-foreground",
    `rgb(${foreground}, ${foreground}, ${foreground})`,
  );
  const border = themeChatHeader(header, groupColor);
  root.classList.toggle("split-pane", Boolean(isSplit));
  if (taskBar) taskBar.classList.toggle("with-side-borders", !isSplit);
  root.style.setProperty("--group-border-color", border);
  root.style.setProperty(
    "--group-border-focus",
    mixChatColor(channels, [20, 49, 81], 0.8),
  );
  root.style.setProperty("--group-btn-color", groupColor);
  root.style.setProperty("--group-btn-border", border);
  root.style.setProperty(
    "--group-btn-hover",
    mixChatColor(channels, [10, 33, 61], 0.4),
  );
}
