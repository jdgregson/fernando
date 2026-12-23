const files = [
  { name: "Documents", size: 0, modified: "11:35" },
  { name: "Notes.md", size: 3, modified: "10:15" },
  { name: "Preview.svg", size: 12, modified: "13:22" },
];
const rows = document.querySelector("#rows");
const grid = document.querySelector("#tileGrid");
const tileButton = document.querySelector("#tileButton");
let sort = "name";
let direction = 1;
let selected = "Notes.md";

function render() {
  const projects = location.hash === "#projects";
  const entries = projects
    ? [{ name: "Demo", size: 0, modified: "13:22" }]
    : [...files];
  document
    .querySelector("#breadcrumbs a[aria-current]")
    ?.removeAttribute("aria-current");
  document
    .querySelector(projects ? "a[href='#projects']" : "a[href='#demo']")
    .setAttribute("aria-current", "page");
  entries.sort(
    (a, b) =>
      direction *
      (sort === "size" ? a.size - b.size : a[sort].localeCompare(b[sort])),
  );
  rows.replaceChildren();
  grid.replaceChildren();
  for (const file of entries) {
    const row = rows.insertRow();
    const tile = document.createElement("button");
    tile.className = "file-tile";
    const name = document.createElement("div");
    name.className = "file-name";
    name.innerHTML = file.size
      ? '<svg class="file-icon"><use href="#file"/></svg>'
      : '<svg class="folder-icon"><use href="#folder"/></svg>';
    const label = document.createElement("span");
    label.className = "entry-name";
    label.textContent = file.name;
    name.append(label);
    row.insertCell().append(name);
    const size = file.size ? `${file.size} KB` : "Folder";
    row.insertCell().textContent = size;
    const time = row.insertCell();
    time.className = "modified";
    time.textContent = file.modified;
    const detail = document.createElement("span");
    detail.className = "tile-detail";
    detail.textContent = size;
    tile.append(name.cloneNode(true), detail);
    grid.append(tile);
    for (const item of [tile, row]) {
      item.classList.toggle("selected", selected === file.name);
      item.onclick = () => {
        if (projects) location.hash = "demo";
        selected = file.name;
        render();
      };
    }
  }
}
for (const button of document.querySelectorAll("[data-sort]")) {
  button.onclick = () => {
    direction = sort === button.dataset.sort ? -direction : 1;
    sort = button.dataset.sort;
    render();
  };
}
tileButton.onclick = () => {
  const tiles = grid.hidden;
  grid.hidden = !tiles;
  document.querySelector("#fileTable").hidden = tiles;
  tileButton.setAttribute("aria-pressed", String(tiles));
  tileButton.title = tiles ? "List mode" : "Tile mode";
  tileButton.setAttribute("aria-label", tileButton.title);
  tileButton
    .querySelector("use")
    .setAttribute("href", tiles ? "#list" : "#tiles");
};
document.querySelector("#refreshButton").onclick = () => {
  selected = "";
  sort = "name";
  direction = 1;
  render();
};
window.onhashchange = render;
render();
