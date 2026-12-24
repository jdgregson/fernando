class ChatImages {
  constructor(root, onLoad) {
    this.root = root;
    this.onLoad = onLoad;
    this.pending = new Set();
    this.sources = new WeakMap();
    this.paused = true;
    this.frame = null;
    this.observer = null;
    this.resize = new ResizeObserver(() => {
      if (root.clientHeight !== this.height) this.schedule();
    });
    this.resize.observe(root);
  }

  set(image, source, dimensions) {
    image.removeAttribute("src");
    image.removeAttribute("srcset");
    image.decoding = "async";
    const { width, height } = dimensions || {};
    const sized =
      Number.isSafeInteger(width) &&
      Number.isSafeInteger(height) &&
      width > 0 &&
      height > 0;
    if (sized) {
      image.style.aspectRatio = `${width} / ${height}`;
      image.style.display = "block";
    }
    image.classList.add("chat-image-pending");
    this.sources.set(image, source);
    this.pending.add(image);
    const finish = (event) => {
      image.removeEventListener("load", finish);
      image.removeEventListener("error", finish);
      if (!this.root.contains(image)) return;
      if (sized && event.type === "load") {
        image.classList.remove("chat-image-pending");
        return;
      }
      const rect = image.getBoundingClientRect();
      const above =
        rect.height > 0 && rect.bottom <= this.root.getBoundingClientRect().top;
      const remaining = above && this.root.scrollHeight - this.root.scrollTop;
      if (event.type === "error") image.alt = "Image unavailable";
      image.classList.remove("chat-image-pending");
      if (above) {
        const top = this.root.scrollHeight - remaining;
        if (this.root.scrollTop !== top) this.root.scrollTop = top;
      }
      this.onLoad();
    };
    image.addEventListener("load", finish);
    image.addEventListener("error", finish);
    this.schedule();
  }

  load(image) {
    if (!this.pending.delete(image)) return;
    this.observer.unobserve(image);
    image.src = this.sources.get(image);
    this.sources.delete(image);
  }

  pause() {
    this.paused = true;
    this.observer?.disconnect();
    this.observer = null;
    cancelAnimationFrame(this.frame);
    this.frame = null;
  }

  resume() {
    this.paused = false;
    this.schedule();
  }

  schedule() {
    if (this.paused || this.frame !== null) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      const height = this.root.clientHeight;
      if (!this.observer || height !== this.height) {
        this.observer?.disconnect();
        this.height = height;
        this.observer = new IntersectionObserver(
          (entries, observer) => {
            if (observer !== this.observer) return;
            for (const entry of entries) {
              if (entry.isIntersecting) this.load(entry.target);
            }
          },
          { root: this.root, rootMargin: `${2 * height}px 0px` },
        );
      }
      for (const image of this.pending) {
        if (!this.root.contains(image)) {
          this.pending.delete(image);
          this.observer.unobserve(image);
        } else {
          this.observer.observe(image);
        }
      }
    });
  }
}

window.ChatImages = ChatImages;
