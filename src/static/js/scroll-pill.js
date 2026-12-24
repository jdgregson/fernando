(function () {
  const pillMap = new WeakMap();

  function attachScrollPill(el) {
    if (pillMap.has(el)) return;
    if (
      !el.offsetParent &&
      el !== document.body &&
      el !== document.documentElement
    )
      return;
    const parent = el.parentElement;
    if (!parent) return;
    if (getComputedStyle(parent).position === "static")
      parent.style.position = "relative";
    const pill = document.createElement("div");
    pill.className = "scroll-pill";
    pill.style.display = "none";
    parent.appendChild(pill);
    let timer = null;
    let hovered = false;
    let dragging = false;
    let dragStartY, dragStartScroll, lastDragY;

    function update() {
      if (
        !el.getClientRects().length ||
        el.scrollHeight <= el.clientHeight + 1
      ) {
        pill.style.display = "none";
        pill.classList.remove("visible");
        clearTimeout(timer);
        return;
      }
      pill.style.display = "";
      const ratio = el.clientHeight / el.scrollHeight;
      const pillHeight = Math.max(24, ratio * el.clientHeight);
      const scrollRatio = el.scrollTop / (el.scrollHeight - el.clientHeight);
      const pillTop =
        el.offsetTop + scrollRatio * (el.clientHeight - pillHeight);
      pill.style.height = pillHeight + "px";
      pill.style.top = pillTop + "px";
    }

    function showOnScroll() {
      update();
      if (pill.style.display === "none") return;
      pill.classList.add("visible");
      clearTimeout(timer);
      if (!hovered && !dragging)
        timer = setTimeout(() => pill.classList.remove("visible"), 1000);
    }

    el.addEventListener("scroll", showOnScroll);
    pill.addEventListener("mouseenter", () => {
      if (!window.matchMedia("(hover: hover)").matches) return;
      hovered = true;
      clearTimeout(timer);
      pill.classList.add("visible");
    });
    pill.addEventListener("mouseleave", () => {
      hovered = false;
      if (!dragging)
        timer = setTimeout(() => pill.classList.remove("visible"), 600);
    });
    function startDrag(startY) {
      dragging = true;
      pill.classList.add("dragging");
      dragStartY = lastDragY = startY;
      dragStartScroll = el.scrollTop;
      el.dispatchEvent(
        new CustomEvent("scroll-pill-drag", { detail: { active: true } }),
      );
    }
    el.addEventListener("history-prepended", () => {
      if (!dragging) return;
      dragStartY = lastDragY;
      dragStartScroll = el.scrollTop;
    });
    function moveDrag(currentY) {
      lastDragY = currentY;
      const dy = currentY - dragStartY;
      const scrollRange = el.scrollHeight - el.clientHeight;
      const trackRange = el.clientHeight - pill.offsetHeight;
      const top = Math.max(
        0,
        Math.min(
          scrollRange,
          dragStartScroll + (dy / trackRange) * scrollRange,
        ),
      );
      el.dispatchEvent(
        new CustomEvent("scroll-pill-input", { detail: { top } }),
      );
      el.scrollTop = top;
    }
    function endDrag() {
      dragging = false;
      pill.classList.remove("dragging");
      el.dispatchEvent(
        new CustomEvent("scroll-pill-drag", { detail: { active: false } }),
      );
      if (!hovered)
        timer = setTimeout(() => pill.classList.remove("visible"), 600);
    }
    pill.addEventListener("mousedown", (e) => {
      e.preventDefault();
      startDrag(e.clientY);
      const onMove = (ev) => moveDrag(ev.clientY);
      const onUp = () => {
        endDrag();
        document.removeEventListener("mousemove", onMove);
        document.removeEventListener("mouseup", onUp);
      };
      document.addEventListener("mousemove", onMove);
      document.addEventListener("mouseup", onUp);
    });
    pill.addEventListener(
      "touchstart",
      (e) => {
        e.preventDefault();
        startDrag(e.touches[0].clientY);
        pill.classList.add("visible");
        const onMove = (ev) => {
          ev.preventDefault();
          moveDrag(ev.touches[0].clientY);
        };
        const onEnd = () => {
          endDrag();
          pill.removeEventListener("touchmove", onMove);
          pill.removeEventListener("touchend", onEnd);
          pill.removeEventListener("touchcancel", onEnd);
        };
        pill.addEventListener("touchmove", onMove, { passive: false });
        pill.addEventListener("touchend", onEnd);
        pill.addEventListener("touchcancel", onEnd);
      },
      { passive: false },
    );
    pillMap.set(el, pill);
    const resizeObserver = new ResizeObserver(update);
    resizeObserver.observe(el);
    resizeObserver.observe(parent);
    new MutationObserver(update).observe(el, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    update();
  }

  function scanScrollables(elements) {
    elements.forEach((el) => {
      if (
        pillMap.has(el) ||
        !el.isConnected ||
        el.tagName === "TEXTAREA" ||
        el.tagName === "INPUT" ||
        el.closest(".textarea-wrap")
      )
        return;
      const style = getComputedStyle(el);
      if (
        (style.overflowY === "auto" || style.overflowY === "scroll") &&
        el.scrollHeight > el.clientHeight + 1
      ) {
        attachScrollPill(el);
      }
    });
  }

  scanScrollables(document.querySelectorAll("*"));
  new MutationObserver((records) => {
    const candidates = new Set();
    const ancestors = new Set();
    for (const { target, addedNodes } of records) {
      for (let el = target; el && !ancestors.has(el); el = el.parentElement) {
        ancestors.add(el);
        candidates.add(el);
      }
      for (const node of addedNodes) {
        if (node.nodeType !== Node.ELEMENT_NODE || !node.isConnected) continue;
        if (candidates.has(node) && !ancestors.has(node)) continue;
        candidates.add(node);
        node.querySelectorAll("*").forEach((el) => candidates.add(el));
      }
    }
    scanScrollables(candidates);
  }).observe(document.body, {
    childList: true,
    subtree: true,
  });
  window._attachScrollPill = attachScrollPill;
})();
