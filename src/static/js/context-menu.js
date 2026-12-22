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
  const arrow = document.createElement("span");
  arrow.className = "submenu-arrow";
  arrow.textContent = "▸";
  trigger.appendChild(arrow);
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
