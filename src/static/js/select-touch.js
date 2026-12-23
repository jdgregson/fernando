(() => {
  let pressed;
  function release(event) {
    if (pressed && event.pointerId === pressed.pointerId) {
      pressed.option.removeAttribute("data-pressed");
      pressed = null;
    }
  }
  document.addEventListener(
    "pointerdown",
    (event) => {
      if (!event.isPrimary || event.pointerType !== "touch") return;
      const option = event.target.closest(
        "select:not([multiple], [size]) option:enabled",
      );
      if (!option) return;
      pressed = { option, pointerId: event.pointerId };
      option.setAttribute("data-pressed", "");
    },
    true,
  );
  document.addEventListener("pointerup", release, true);
  document.addEventListener("pointercancel", release, true);
})();
