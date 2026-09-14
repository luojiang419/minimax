export const pageCount = (total, size) => Math.max(1, Math.ceil(total / size));
export const lastOffset = (total, size) => (pageCount(total, size) - 1) * size;

// 新请求取消旧请求；即使旧服务器仍返回，也不能覆盖当前页。
export class LatestRequest {
  generation = 0;
  controller = null;
  begin() {
    this.controller?.abort();
    this.controller = new AbortController();
    const generation = ++this.generation;
    return { signal: this.controller.signal, current: () => generation === this.generation };
  }
  cancel() { this.controller?.abort(); ++this.generation; }
}

export function createPoller(run, delay, visible = () => !document.hidden) {
  let timer;
  let running = false;
  let pending = false;
  const tick = async () => {
    clearTimeout(timer);
    if (running) { pending = true; return; }
    if (!visible()) return;
    running = true;
    try { await run(); } catch { /* 页面保留上次成功数据，各请求负责显示错误。 */ }
    finally {
      running = false;
      if (visible()) timer = setTimeout(tick, pending ? 0 : delay());
      pending = false;
    }
  };
  return { wake: tick, pause: () => { clearTimeout(timer); pending = false; } };
}

export class ThumbnailLoader {
  observed = new Set();
  queue = [];
  active = 0;
  constructor(limit = 4) {
    this.limit = limit;
    this.observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        this.observer.unobserve(entry.target);
        this.observed.delete(entry.target);
        this.queue.push(entry.target);
      }
      this.pump();
    }, { rootMargin: "100px" });
  }
  observe(image) { this.observed.add(image); this.observer.observe(image); }
  release(container) {
    for (const image of this.observed) {
      if (!container.contains(image)) continue;
      this.observer.unobserve(image);
      this.observed.delete(image);
    }
    this.queue = this.queue.filter((image) => !container.contains(image));
  }
  pump() {
    while (this.active < this.limit && this.queue.length) {
      const image = this.queue.shift();
      if (!image.isConnected) continue;
      this.active++;
      let finished = false;
      const finish = () => {
        if (finished) return;
        finished = true;
        clearTimeout(timeout);
        this.active--;
        this.pump();
      };
      const fail = () => {
        const fallback = document.createElement("span");
        fallback.className = "thumbnail-fallback";
        fallback.textContent = "▶ 点击查看";
        image.replaceWith(fallback);
        image.removeAttribute("src");
        finish();
      };
      const timeout = setTimeout(fail, 15000);
      image.onload = () => { image.classList.add("is-loaded"); finish(); };
      image.onerror = fail;
      image.src = image.dataset.src;
    }
  }
}
