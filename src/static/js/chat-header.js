function themeChatHeader(header, color) {
  const channels = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
  const mix = (base, weight) =>
    `rgb(${base.map((v, i) => Math.round(v * (1 - weight) + channels[i] * weight)).join(", ")})`;
  header.style.background = mix([10, 33, 61], 0.2);
  const border = mix([20, 49, 81], 0.4);
  header.style.borderColor = border;
  return border;
}
