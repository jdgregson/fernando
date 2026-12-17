const colors = {
  rage: ["#ff2614", "#ff6500", "#ffbd24", "#ff4033", "#bd1010"],
  happy: ["#ff568f", "#55eaff", "#ffe36d", "#a684ff", "#64ffb9"],
};
const particles = [];
let ctx;
let scheduled = false;
let beams = [];
let lastEmission = -Infinity;

function progress(edges, rage, start) {
  beams = rage ? edges : [];
  if (start - lastEmission < (rage ? 32 : 55)) return;
  lastEmission = start;
  for (const { x, y } of edges) {
    const palette = rage ? colors.rage : colors.happy;
    particles.push({
      x,
      y,
      start,
      falling: true,
      rage,
      color: palette[Math.floor(Math.random() * palette.length)],
      dx: (Math.random() - 0.5) * (rage ? 76 : 54),
      dy: rage ? -Math.random() * 80 : Math.random() * 30,
      duration: rage ? 240 : 650,
      angle: Math.random() * 6,
    });
  }
}

self.onmessage = ({ data }) => {
  if (data.surface) {
    ctx = data.surface.getContext("2d");
    return;
  }
  const { x, y, mood, width, height, time } = data;
  const start = time - performance.timeOrigin;
  if (data.edges?.length !== 0 && performance.now() - start > 150) return;
  if (ctx.canvas.width !== width) ctx.canvas.width = width;
  if (ctx.canvas.height !== height) ctx.canvas.height = height;
  const rage = mood === "rage";
  const palette = colors[mood];
  if (data.edges) progress(data.edges, rage, start);
  else if (data.finish && !rage) {
    const bar = data.finish === "bar";
    for (let i = 0; i < (bar ? 60 : 51); i++) {
      particles.push({
        x,
        y,
        start,
        falling: true,
        rage,
        color: palette[i % palette.length],
        dx: (Math.random() - 0.65) * (bar ? 520 : 380),
        dy: -70 - Math.random() * 310,
        duration: 510 + Math.random() * 330,
        angle: Math.random() * 6,
        confetti: true,
      });
    }
  } else {
    const strike = rage && data.finish === "tool";
    if (strike)
      particles.push({
        x,
        y,
        start,
        strike,
        duration: 340,
        barHeight: data.barHeight,
      });
    emit(x, y, start + (strike ? 102 : 0), rage, palette);
  }
  if (particles.length > 240) particles.splice(0, particles.length - 240);
  if (!scheduled) requestAnimationFrame(draw);
  scheduled = true;
};

function emit(x, y, start, rage, palette) {
  for (let i = 0; i < (rage ? 20 : 10); i++) {
    const laser = !rage && i < 3;
    const angle = Math.random() * Math.PI * 2;
    const speed = rage
      ? 60 + Math.random() * 135
      : laser
        ? 220
        : 25 + Math.random() * 60;
    particles.push({
      x,
      y,
      start,
      rage,
      laser,
      angle,
      color: palette[i % palette.length],
      dx: Math.cos(angle) * speed,
      dy: Math.sin(angle) * speed - (rage ? 50 : laser ? 0 : 55),
      size: rage ? 3 + Math.floor(Math.random() * 6) : laser ? 54 : 5,
      duration: rage ? 300 + Math.random() * 220 : laser ? 155 : 430,
    });
  }
}

function draw() {
  const now = performance.now();
  ctx.resetTransform();
  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  ctx.globalAlpha = 1;
  for (const { x, y, barHeight } of beams)
    beam(x, y, barHeight, ctx.canvas.width - x, now);
  drawParticles(now);
}

function beam(x, y, barHeight, width, now) {
  const radius = Math.min(5, barHeight * 0.3);
  const extent = barHeight / 2 + 1;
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

function drawParticles(now) {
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
    if (p.falling) {
      const sway = p.rage ? 0 : Math.sin(t * 9 + p.angle) * 7;
      ctx.setTransform(
        1,
        0,
        0,
        1,
        p.x + t * p.dx + sway,
        p.y + t * p.dy + t * t * (p.confetti ? 440 : p.rage ? 60 : 115),
      );
      ctx.globalAlpha = 1 - t * t;
      ctx.fillStyle = p.color;
      if (!p.rage) ctx.rotate(p.angle + 8 * t);
      ctx.fillRect(
        -1,
        -1,
        p.confetti ? 10 : p.rage ? 3 : 7,
        p.confetti ? 5 : 3,
      );
      continue;
    }
    const tail = Math.max(
      0,
      (t - (p.rage ? 0.34 : 0.5)) / (p.rage ? 0.66 : 0.5),
    );
    const travel = p.rage
      ? Math.min(t / 0.34, 1) * 0.7 + tail * 0.3
      : Math.min(t * 2, 1) + tail * 0.5;
    const x = p.x + p.dx * travel;
    const y =
      p.y +
      p.dy * (p.rage || p.laser ? travel : Math.min(t * 2, 1)) +
      tail * (p.rage ? 90 : p.laser ? 0 : 75);
    ctx.globalAlpha = 1 - tail;
    ctx.fillStyle = p.color;
    ctx.setTransform(1, 0, 0, 1, x, y);
    if (p.rage) {
      const size = p.size * (1 - 0.7 * tail);
      ctx.fillRect(0, 0, size, size);
    } else {
      ctx.rotate(p.angle + (p.laser ? 0 : 5 * tail));
      const width = p.size * (p.laser ? Math.min(1, t * 2) : 1);
      ctx.fillRect(0, 0, width, 2);
      ctx.globalAlpha *= 0.2;
      ctx.fillRect(-1, -2, width + 2, 6);
    }
  }
  particles.length = live;
  scheduled = live > 0;
  if (scheduled) requestAnimationFrame(draw);
}
