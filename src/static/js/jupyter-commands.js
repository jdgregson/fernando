(() => {
  function configureAutosave(notebook) {
    const notifications = window.Jupyter.notification_area.widget("notebook");
    const show = notifications.set_message.bind(notifications);
    const saved = window.require("base/js/i18n").msg._("Notebook saved");
    notifications.set_message = (message, ...options) => {
      if (message !== saved) return show(message, ...options);
    };
    notebook.events.on("autosave_enabled.Notebook", (_, interval) => {
      if (interval !== 10000) notebook.set_autosave_interval(10000);
    });
    notebook.set_autosave_interval(10000);
    window.onbeforeunload = null;
  }

  function notebookReady() {
    return new Promise((resolve) => {
      function attach() {
        const notebook = window.Jupyter?.notebook;
        if (notebook?._fully_loaded) return resolve(notebook);
        window.require(["base/js/events"], (events) => {
          const current = window.Jupyter?.notebook;
          if (current?._fully_loaded) resolve(current);
          else
            events.one("notebook_loaded.Notebook", () =>
              resolve(window.Jupyter.notebook),
            );
        });
      }
      if (document.readyState === "loading")
        document.addEventListener("DOMContentLoaded", attach, { once: true });
      else attach();
    });
  }

  function executeAndSave(notebook, cell) {
    function finished(_, data) {
      if (data.cell !== cell) return;
      notebook.events.off("finished_execute.CodeCell", finished);
      notebook.save_notebook();
    }
    notebook.events.on("finished_execute.CodeCell", finished);
    notebook.execute_cell();
  }

  function runAll(notebook) {
    const pending = new Set(
      notebook.get_cells().filter((cell) => cell.cell_type === "code"),
    );
    function finished(_, data) {
      if (!pending.delete(data.cell) || pending.size) return;
      notebook.events.off("finished_execute.CodeCell", finished);
      notebook.save_notebook();
    }
    if (pending.size) notebook.events.on("finished_execute.CodeCell", finished);
    notebook.execute_all_cells();
  }

  function insertCode(notebook, position) {
    if (position === "top") {
      notebook.select(0);
      return notebook.insert_cell_above("code");
    }
    const index =
      position !== undefined &&
      position !== "bottom" &&
      !Number.isNaN(Number(position))
        ? Number(position)
        : notebook.ncells() - 1;
    notebook.select(index);
    return notebook.insert_cell_below("code");
  }

  function run(notebook, command) {
    switch (command.action) {
      case "insert":
      case "insert_and_run": {
        const execute = command.action === "insert_and_run";
        const cell = execute
          ? insertCode(notebook, command.position)
          : notebook.insert_cell_below(command.cell_type || "code");
        cell.set_text(command.source);
        notebook.select(notebook.find_cell_index(cell));
        if (execute) executeAndSave(notebook, cell);
        break;
      }
      case "edit_cell":
        notebook.select(command.index || 0);
        notebook.get_selected_cell()?.set_text(command.source);
        break;
      case "run_cell":
      case "run_selected":
        if (command.action === "run_cell") notebook.select(command.index || 0);
        executeAndSave(notebook, notebook.get_selected_cell());
        break;
      case "run_all":
        runAll(notebook);
        break;
      case "get_cells": {
        const cells = notebook.get_cells().map((cell, index) => ({
          index,
          type: cell.cell_type,
          source: cell.get_text(),
          outputs: cell.output_area ? cell.output_area.outputs : [],
        }));
        window.parent.postMessage(
          { type: "jupyter-resp", id: command.id, cells },
          "*",
        );
        break;
      }
    }
  }

  if (!window.location.pathname.includes("/notebooks/")) return;
  const ready = notebookReady();
  ready.then(configureAutosave);
  window.addEventListener("message", (event) => {
    if (!event.source || event.source !== window.parent) return;
    if (event.data?.type === "jupyter-cmd")
      ready.then((notebook) => run(notebook, event.data));
  });
})();
