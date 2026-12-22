const heart = new Path2D("M0 5 C-10 -2 -3 -7 0 -3 C3 -7 10 -2 0 5Z");
const styles = {
  happy: {
    colors: ["#ff568f", "#55eaff", "#ffe36d", "#a684ff", "#64ffb9"],
    draw: () => ctx.fillRect(-1, -1, 10, 5),
  },
  rage: {
    colors: ["#ff2614", "#ff6500", "#ffbd24", "#ff4033", "#bd1010"],
    draw: () => ctx.fillRect(0, 0, 5, 5),
  },
  love: {
    colors: ["#ff285c", "#ff72ab", "#ff4050", "#ffb2ce", "#ed3489"],
    draw: () => ctx.fill(heart),
  },
};
const particles = [];
let ctx;
let scheduled = false;
let beams = [];
let lastEmission = -Infinity;
let burstId = 0;

const rightBias = { chat: 0.65, tool: 0.35 };

function emit(x, y, start, style, count, rightShare, spread = 380) {
  const { colors, draw } = style;
  const offset = count === 1 ? Math.floor(Math.random() * colors.length) : 0;
  for (let i = 0; i < count; i++) {
    particles.push({
      x,
      y,
      start,
      draw,
      color: colors[(offset + i) % colors.length],
      scale: 0.65 + Math.random() * 0.7,
      opacity: 0.55 + Math.random() * 0.45,
      dx: (Math.random() - (1 - rightShare)) * spread,
      dy: -70 - Math.random() * 310,
      duration: 510 + Math.random() * 330,
      angle: Math.random() * 6,
    });
  }
}

self.onmessage = ({ data }) => {
  if (data.surface) {
    ctx = data.surface.getContext("2d");
    return;
  }
  const { x, y, mood, width, height, time, edges, finish } = data;
  const start = time - performance.timeOrigin;
  if (edges) self.postMessage({ barFrame: true });
  else burstId = data.burstId;
  if (edges?.length !== 0 && performance.now() - start > 150) {
    if (!scheduled) self.postMessage({ idle: burstId });
    return;
  }
  if (ctx.canvas.width !== width) ctx.canvas.width = width;
  if (ctx.canvas.height !== height) ctx.canvas.height = height;
  const rage = mood === "rage";
  const style = styles[mood];
  if (edges) {
    beams = rage ? edges : [];
    if (edges.length && start - lastEmission >= 55) {
      lastEmission = start;
      for (const edge of edges)
        emit(edge.x, edge.y, start, style, 1, rightBias.tool);
    }
  } else {
    const strike = rage && finish === "tool";
    if (strike)
      particles.push({
        x,
        y,
        start,
        strike,
        duration: 340,
        barHeight: data.barHeight,
      });
    const bar = finish === "bar";
    const count = bar ? 60 : finish ? 51 : 10;
    emit(
      x,
      y,
      start + (strike ? 102 : 0),
      style,
      Math.round(count * (0.8 + Math.random() * 0.4) * (data.boosted ? 2 : 1)),
      finish ? rightBias.tool : rightBias.chat,
      bar ? 520 : 380,
    );
  }
  if (particles.length > 240) particles.splice(0, particles.length - 240);
  if (!scheduled) requestAnimationFrame(draw);
  scheduled = true;
};

function beam(x, y, barHeight, width, now) {
  const radius = Math.min(5, barHeight * 0.3);
  const extent = Math.max(1, barHeight / 2);
  const pulse =
    0.85 *
    (0.96 + 0.025 * Math.sin(now * 0.005) + 0.015 * Math.sin(now * 0.013));
  const light = ctx.createLinearGradient(0, y - extent, 0, y + extent);
  for (const side of [-1, 1]) {
    for (const fraction of [0, 0.12, 0.25, 0.5, 0.75, 1]) {
      const distance = radius + fraction * (extent - radius);
      const glow = pulse * (1 - fraction) ** 2.15;
      const core = 1 / (1 + Math.exp((distance - radius) / 0.48));
      light.addColorStop(
        0.5 + (side * 0.5 * distance) / extent,
        `rgba(255,0,0,${glow + core * (1 - glow)})`,
      );
    }
    light.addColorStop(0.5 + (side * 0.4 * radius) / extent, "#f00");
  }
  ctx.fillStyle = light;
  ctx.fillRect(x, y - extent, width, extent * 2);
  const edge = ctx.createLinearGradient(x - 1.5, 0, x, 0);
  edge.addColorStop(0, "#ff000000");
  edge.addColorStop(1, `rgba(255,0,0,${pulse})`);
  ctx.fillStyle = edge;
  ctx.fillRect(x - 1.5, y - extent, 1.5, extent * 2);
}

function draw() {
  const now = performance.now();
  ctx.resetTransform();
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  ctx.globalAlpha = 1;
  for (const { x, y, barHeight } of beams)
    beam(x, y, barHeight, ctx.canvas.width - x, now);
  let live = 0;
  for (const p of particles) {
    const t = (now - p.start) / p.duration;
    if (t >= 1) continue;
    particles[live++] = p;
    if (t < 0) continue;
    if (p.strike) {
      const tip = p.x * Math.min(1, t / 0.3);
      ctx.setTransform(-1, 0, 0, 1, tip, 0);
      ctx.globalAlpha = Math.min(1, (1 - t) * 2);
      beam(0, p.y, p.barHeight, tip, now);
      continue;
    }
    const sway = Math.sin(t * 9 + p.angle) * 7;
    ctx.setTransform(
      p.scale,
      0,
      0,
      p.scale,
      p.x + t * p.dx + sway,
      p.y + t * p.dy + t * t * 440,
    );
    ctx.globalAlpha = p.opacity * (1 - t * t);
    ctx.fillStyle = p.color;
    ctx.rotate(p.angle + 8 * t);
    p.draw();
  }
  particles.length = live;
  scheduled = live > 0;
  if (scheduled) requestAnimationFrame(draw);
  else if (!beams.length) self.postMessage({ idle: burstId });
}
