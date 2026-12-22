(() => {
  const key = "fernando.chatMood";
  const selector = document.getElementById("chatMood");
  let mood = localStorage.getItem(key) ?? "";
  if (mood && !["happy", "rage", "love"].includes(mood)) {
    mood = mood === "power" ? "happy" : "";
    localStorage.setItem(key, mood);
  }
  if (selector) {
    selector.value = mood;
    selector.onchange = () => localStorage.setItem(key, selector.value);
    window.addEventListener("storage", (event) => {
      if (event.key === key) selector.value = event.newValue ?? "";
    });
    return;
  }

  document.documentElement.dataset.mood = mood;
  const input = document.getElementById("chat-message");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const host = document.createElement("div");
  host.style.display = "contents";
  host.setAttribute("aria-hidden", "true");
  const effects = host.attachShadow({ mode: "closed" });
  document.body.append(host);
  const mirror = document.createElement("div");
  mirror.style.cssText =
    "position:fixed;visibility:hidden;contain:layout style paint;white-space:pre-wrap;overflow-wrap:break-word;box-sizing:border-box";
  const prefix = document.createTextNode("");
  const marker = document.createElement("span");
  mirror.append(prefix, marker);
  const shakeTargets = document.querySelectorAll(
    "#chatHeader, #taskBar, .messages-viewport, #chat-composer",
  );
  let shakes = [];
  let canvas, worker, pendingInput;
  let lastReply = -Infinity;
  let lastInput = -Infinity;
  let intensity = 1;
  const bars = new Set();
  let barFrame;
  let awaitingFrame = false;
  let burstId = 0;

  function stop() {
    cancelAnimationFrame(barFrame);
    barFrame = null;
    bars.clear();
    worker?.terminate();
    worker = null;
    awaitingFrame = false;
    canvas?.remove();
    mirror.remove();
    prefix.data = marker.textContent = "";
    shakes.forEach((animation) => animation.cancel());
    cancelAnimationFrame(pendingInput);
    pendingInput = null;
  }
  window.addEventListener("storage", (event) => {
    if (event.key !== key) return;
    mood = event.newValue ?? "";
    document.documentElement.dataset.mood = mood;
    if (!mood) stop();
    else resumeBars();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else resumeBars();
  });

  function start() {
    canvas = document.createElement("canvas");
    canvas.style.cssText =
      "position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:9999";
    canvas.setAttribute("aria-hidden", "true");
    const surface = canvas.transferControlToOffscreen();
    worker = new Worker("/static/js/chat-particles.js");
    worker.onmessage = ({ data }) => {
      if (data.barFrame) awaitingFrame = false;
      if (data.idle === burstId && !awaitingFrame && !bars.size)
        canvas.hidden = true;
    };
    worker.postMessage({ surface }, [surface]);
    effects.append(canvas);
  }

  function trackBar(bar) {
    if (!mood || reduced.matches || document.hidden) return;
    bars.add(bar);
    if (!barFrame) barFrame = requestAnimationFrame(drawBars);
  }
  function resumeBars() {
    if (mood)
      document
        .querySelectorAll(".tc-bar-running,.pw-bar-running")
        .forEach(trackBar);
  }
  document.addEventListener("animationstart", (event) => {
    if (["tc-fill", "pw-progress"].includes(event.animationName))
      trackBar(event.target);
  });
  document.addEventListener("transitionrun", (event) => {
    if (
      event.propertyName === "width" &&
      event.target.matches(".tc-bar,.pw-bar") &&
      event.target.style.width !== "0%"
    )
      trackBar(event.target);
  });
  function drawBars() {
    barFrame = null;
    if (awaitingFrame) {
      barFrame = requestAnimationFrame(drawBars);
      return;
    }
    const edges = [];
    const viewport = document
      .getElementById("messages")
      .getBoundingClientRect();
    for (const bar of bars) {
      if (
        !bar.isConnected ||
        !bar.getAnimations().some((a) => a.playState === "running")
      ) {
        bars.delete(bar);
        continue;
      }
      const rect = bar.getBoundingClientRect();
      const y = rect.top + rect.height / 2;
      if (
        rect.height &&
        y >= viewport.top &&
        y <= viewport.bottom &&
        rect.right > 0 &&
        rect.right < innerWidth
      ) {
        edges.push({
          x: rect.right,
          y,
          barHeight: Math.max(
            2,
            rect.height -
              2 * parseFloat(getComputedStyle(bar).borderTopRightRadius),
          ),
        });
      }
    }
    if (edges.length && !worker) start();
    if (worker) {
      canvas.hidden = false;
      awaitingFrame = true;
      worker.postMessage({
        edges,
        mood,
        width: innerWidth,
        height: innerHeight,
        time: performance.timeOrigin + performance.now(),
      });
    }
    if (bars.size) barFrame = requestAnimationFrame(drawBars);
  }

  function burst(x, y, strength = 1, finish, barHeight) {
    if (
      !mood ||
      document.hidden ||
      x < 0 ||
      x > innerWidth ||
      y < 0 ||
      y > innerHeight
    )
      return;
    if (!worker) start();
    canvas.hidden = false;
    const boosted = !reduced.matches && Math.random() < 0.05;
    worker.postMessage({
      burstId: ++burstId,
      boosted,
      x,
      y,
      mood,
      finish,
      barHeight,
      width: innerWidth,
      height: innerHeight,
      time: performance.timeOrigin + performance.now(),
    });
    if (boosted) {
      shakes.forEach((animation) => animation.cancel());
      strength *= 2;
    }
    if (
      !reduced.matches &&
      !shakes.some((animation) => animation.playState === "running")
    ) {
      const radii = mood === "rage" ? [12.5, 10.5, 7, 3.5] : [2.8, 3.1, 1.4];
      const motion = [];
      let angle = Math.random() * 2 * Math.PI;
      for (const radius of radii) {
        const distance = radius * (0.85 + Math.random() * 0.3);
        motion.push([Math.cos(angle) * distance, Math.sin(angle) * distance]);
        angle += Math.PI + (Math.random() - 0.5) * 1.4;
      }
      motion.push([0, 0]);
      const frames = motion.map(([dx, dy]) => ({
        translate: `${dx * strength}px ${dy * strength}px`,
      }));
      shakes = Array.from(shakeTargets, (target) =>
        target.animate(frames, 105),
      );
    }
  }

  function typing() {
    pendingInput = null;
    const box = input.getBoundingClientRect();
    if (!box.width) return;
    const style = getComputedStyle(input);
    const width = input.clientWidth;
    const left = box.left + input.clientLeft - input.scrollLeft;
    const top = box.top + input.clientTop - input.scrollTop;
    for (const prop of [
      "font",
      "lineHeight",
      "letterSpacing",
      "padding",
      "tabSize",
      "direction",
    ]) {
      mirror.style[prop] = style[prop];
    }
    mirror.style.width = width + "px";
    const pos = input.selectionEnd;
    const value = input.value;
    prefix.data = value.slice(0, pos);
    marker.textContent = value.slice(pos, pos + 256) + "\u200b";
    if (!mirror.isConnected) effects.append(mirror);
    const rect = marker.getClientRects()[0];
    const origin = mirror.getBoundingClientRect();
    if (rect)
      burst(
        left + rect.left - origin.left,
        top + rect.top - origin.top + rect.height / 2,
        intensity,
      );
  }
  input.addEventListener("input", () => {
    if (!mood || document.hidden) return;
    const now = performance.now();
    intensity = now - lastInput < 130 ? Math.min(1.5, intensity + 0.1) : 1;
    lastInput = now;
    if (!pendingInput) pendingInput = requestAnimationFrame(typing);
  });

  function output(rect) {
    if (rect?.width && rect.bottom <= input.getBoundingClientRect().top)
      burst(rect.right, rect.top + rect.height / 2);
  }
  window.chatToolFinish = (target, bar) => {
    if (!mood || document.hidden || reduced.matches) return;
    function fire() {
      if (!target.isConnected || reduced.matches) return;
      const rect = target.getBoundingClientRect();
      const viewport = document
        .getElementById("messages")
        .getBoundingClientRect();
      const y = rect.top + rect.height / 2;
      if (rect.width && y >= viewport.top && y <= viewport.bottom) {
        burst(rect.right, y, 1, bar ? "bar" : "tool", rect.height);
      }
    }
    requestAnimationFrame(() => {
      const fill =
        bar &&
        target.getAnimations().find((a) => a.transitionProperty === "width");
      if (fill) fill.addEventListener("finish", fire, { once: true });
      else fire();
    });
  };
  window.chatPower = (content) => {
    if (!mood || document.hidden || performance.now() - lastReply < 80) return;
    lastReply = performance.now();
    requestAnimationFrame(() => {
      const range = document.createRange();
      range.selectNodeContents(content);
      const rects = range.getClientRects();
      output(rects[rects.length - 1]);
    });
  };
})();
