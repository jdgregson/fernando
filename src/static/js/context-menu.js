const menuIcons = {
  title: '<path d="M4 7V4h16v3M12 4v16M8 20h8"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M3 16v5h18v-5"/>',
  switch: '<path d="M3 7h18l-4-4M21 17H3l4 4"/>',
  edit: '<path d="M12 20h9M16 4a2.83 2.83 0 0 1 4 4L8 20l-5 1 1-5Z"/>',
  fork: '<circle cx="12" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><circle cx="18" cy="6" r="3"/><path d="M18 9a9 9 0 01-9 9"/><path d="M6 9a9 9 0 009 9"/>',
  expand: '<path d="m6 9 6-6 6 6M6 15l6 6 6-6"/>',
  collapse: '<path d="m6 4 6 6 6-6M6 20l6-6 6 6"/>',
  wake: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
  sleep: '<path d="M21 13A9 9 0 1 1 11 3a8 8 0 0 0 10 10Z"/>',
  close: '<path d="m5 5 14 14M19 5 5 19"/>',
  archive:
    '<rect x="2" y="3" width="20" height="5" rx="1"/><path d="M4 8v13h16V8M10 12h4"/>',
  search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
  add: '<path d="M12 4v16M4 12h16"/>',
  templates:
    '<rect x="6" y="3" width="15" height="16" rx="2"/><path d="M3 7v13a1 1 0 0 0 1 1h12M10 8h7m-7 4h5"/>',
  delete: '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>',
};

function createContextAction(text, icon, tag = "button") {
  const item = document.createElement(tag);
  if (tag === "button") item.type = "button";
  item.className = "context-menu-item";
  item.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icon}</svg>`;
  const label = document.createElement("span");
  label.textContent = text;
  item.appendChild(label);
  return item;
}

let activeSubmenu = null;
let submenuRequest = 0;

function closeActiveSubmenu() {
  submenuRequest++;
  if (activeSubmenu) {
    activeSubmenu.remove();
    activeSubmenu = null;
  }
}

function mountSubmenu(submenu) {
  document.body.appendChild(submenu);
  activeSubmenu = submenu;

  const rect = submenu.getBoundingClientRect();
  if (rect.right > window.innerWidth)
    submenu.style.left = window.innerWidth - rect.width - 10 + "px";
  if (rect.bottom > window.innerHeight)
    submenu.style.top = window.innerHeight - rect.height - 10 + "px";
}

function markSubmenu(trigger) {
  trigger.insertAdjacentHTML(
    "beforeend",
    '<svg class="submenu-arrow" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 2 6 6-6 6"/></svg>',
  );
}

let contextMenuCleanup = null;

function dismissContextMenus() {
  if (contextMenuCleanup) {
    contextMenuCleanup();
    contextMenuCleanup = null;
  }
  closeActiveSubmenu();
  document.querySelectorAll(".group-context-menu").forEach((m) => m.remove());
}

function trackContextMenu(
  menu,
  trigger = null,
  showSubmenu = null,
  dismiss = dismissContextMenus,
) {
  const controller = new AbortController();
  const options = { signal: controller.signal };
  let dismissTimer = null;
  let openTimer = null;
  let submenuTimer = null;
  let requested = false;
  const cancelOpen = () => {
    clearTimeout(openTimer);
    openTimer = null;
  };
  const scheduleDismiss = () => {
    cancelOpen();
    if (dismissTimer === null) dismissTimer = setTimeout(dismiss, 250);
  };
  const openSubmenu = () => {
    cancelOpen();
    requested = true;
    clearTimeout(submenuTimer);
    submenuTimer = null;
    const rect = trigger.getBoundingClientRect();
    showSubmenu(rect.right, rect.top);
  };
  document.addEventListener(
    "pointermove",
    (e) => {
      if (e.pointerType === "touch") return;
      const inSubmenu = activeSubmenu && activeSubmenu.contains(e.target);
      if (menu.contains(e.target) || inSubmenu) {
        clearTimeout(dismissTimer);
        dismissTimer = null;
      } else {
        scheduleDismiss();
      }
      if (trigger && (trigger.contains(e.target) || inSubmenu)) {
        clearTimeout(submenuTimer);
        submenuTimer = null;
        if (!requested && openTimer === null && trigger.contains(e.target)) {
          openTimer = setTimeout(openSubmenu, 200);
        }
      } else {
        cancelOpen();
        if (submenuTimer === null)
          submenuTimer = setTimeout(() => {
            closeActiveSubmenu();
            requested = false;
            submenuTimer = null;
          }, 250);
      }
    },
    options,
  );
  document.addEventListener(
    "pointerout",
    (e) => {
      if (
        e.pointerType !== "touch" &&
        (!e.relatedTarget || e.relatedTarget.tagName === "IFRAME")
      )
        scheduleDismiss();
    },
    options,
  );
  document.addEventListener(
    "pointerdown",
    (e) => {
      if (
        !menu.contains(e.target) &&
        !(activeSubmenu && activeSubmenu.contains(e.target))
      )
        dismiss();
    },
    options,
  );
  document.addEventListener(
    "keydown",
    (e) => {
      if (e.key === "Escape") dismiss();
    },
    options,
  );
  window.addEventListener("resize", dismiss, options);
  menu.addEventListener(
    "click",
    (e) => {
      if (trigger && trigger.contains(e.target)) openSubmenu();
      else if (dismiss === dismissContextMenus) dismiss();
    },
    options,
  );
  const cleanup = () => {
    controller.abort();
    clearTimeout(dismissTimer);
    clearTimeout(submenuTimer);
    cancelOpen();
  };
  if (dismiss === dismissContextMenus) contextMenuCleanup = cleanup;
  return cleanup;
}

function appendChatIdRow(menu, sessionKey) {
  const chatId = sessionKey.slice(5);
  const idRow = document.createElement("div");
  idRow.className = "context-menu-item context-menu-id-row";
  idRow.style.cssText =
    "display:flex;align-items:center;gap:8px;font-family:monospace;font-size:12px;cursor:default;";

  const idText = document.createElement("span");
  idText.textContent = chatId;
  idText.style.color = "#7aa2f7";

  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = "context-menu-copy-btn";
  copyBtn.style.cssText =
    "background:none;border:none;padding:2px;cursor:pointer;display:flex;align-items:center;color:#666;";
  copyBtn.innerHTML =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>';
  copyBtn.title = "Copy chat ID";
  copyBtn.onclick = async (e) => {
    e.stopPropagation();
    await navigator.clipboard.writeText(sessionKey);
    copyBtn.innerHTML =
      '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#4ade80" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
    setTimeout(() => {
      copyBtn.innerHTML =
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>';
    }, 1500);
  };

  idRow.appendChild(copyBtn);
  idRow.appendChild(idText);
  menu.appendChild(idRow);
}
