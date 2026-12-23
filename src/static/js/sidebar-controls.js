function bindSidebarButton(control, label) {
  control.tabIndex = 0;
  control.setAttribute("role", "button");
  if (label) control.setAttribute("aria-label", label);
  control.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    if (!event.repeat) control.click();
  });
}

function setSidebarGroupExpanded(group, expanded) {
  const chevron = group.querySelector(".group-chevron");
  chevron.classList.toggle("expanded", expanded);
  chevron.setAttribute("aria-expanded", String(expanded));
  group.querySelector(".group-body").classList.toggle("expanded", expanded);
}
