(() => {
  const registration = Object.assign(new EventTarget(), {
    active: null,
    installing: null,
    waiting: null,
  });
  const ready = Promise.resolve(registration);
  const serviceWorker = Object.assign(new EventTarget(), {
    controller: null,
    register: () => ready,
    ready,
  });
  Object.defineProperty(navigator, "serviceWorker", { value: serviceWorker });
})();
