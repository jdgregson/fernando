setInterval(function () {
  var name = "Jupyter";
  var jpath = decodeURIComponent(window.location.pathname);
  var nb = window.Jupyter && Jupyter.notebook;
  if (nb && nb.notebook_name) name = nb.notebook_name.replace(".ipynb", "");
  else if (jpath.indexOf("/tree/") !== -1) {
    name = decodeURIComponent(jpath.split("/tree/")[1] || "").replace(
      /\/+$/,
      "",
    );
    if (!name) name = "Jupyter";
  } else if (jpath.indexOf("/edit/") !== -1) {
    name = decodeURIComponent(jpath.split("/edit/")[1] || "").replace(
      /\/+$/,
      "",
    );
  } else if (
    document.title &&
    document.title !== "Home" &&
    document.title !== "Jupyter Notebook"
  )
    name = document.title;
  FernandoPane.navigate({
    name: name,
    path: jpath,
  });
}, 1000);
