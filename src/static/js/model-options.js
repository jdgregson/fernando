function modelOptions(models) {
  const option = (model) => new Option(model.name, model.id);
  if (!models.length || models[0].explicit_caching === undefined)
    return models.map(option);
  const groups = [];
  for (const supported of [true, false]) {
    const items = models.filter(
      (model) => model.explicit_caching === supported,
    );
    if (!items.length) continue;
    const group = document.createElement("optgroup");
    group.label = supported
      ? "Explicit prompt caching"
      : "No explicit prompt caching";
    group.append(...items.map(option));
    groups.push(group);
  }
  return groups;
}
