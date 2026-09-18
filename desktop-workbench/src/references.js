export function referenceEntries(items) {
  let pictures = 0, videos = 0, audios = 0;
  return items.map(item => {
    const type = item.audio ? "Audio" : item.video ? "Video" : "Picture";
    const number = type === "Audio" ? ++audios : type === "Video" ? ++videos : ++pictures;
    return { ...item, number, label: `${type === "Audio" ? "A" : type === "Video" ? "V" : "P"}${number}`, tag: `<${type} ${number}>` };
  });
}

export function remapReferences(text, previous, current) {
  const oldTags = new Map(previous.map(item => [item.tag, item]));
  const newIds = new Map(current.map(item => [item.id, item]));
  // 单次替换，交换编号时不会把刚更新的引用再次替换。
  return text.replace(/<(Picture|Video|Audio) (\d+)>/g, (tag, kind, number) => {
    const old = oldTags.get(tag) || oldTags.get(kind === "Audio" ? `<Video ${number}>` : tag);
    if (!old) return tag;
    const next = newIds.get(old.id);
    if (!next) return `[已移除素材：${old.file.name}]`;
    return kind === "Audio" ? `<Audio ${next.number}>` : next.tag;
  });
}

export function validateReferences(text, mode, items, frames = {}) {
  if (text.includes("[已移除素材：")) throw new Error("提示词包含已移除素材，请删除失效引用或重新选择素材。");
  const tags = [...text.matchAll(/<(Picture|Video|Audio) (\d+)>/g)];
  if (mode !== "references") {
    const count = Number(Boolean(frames.first_frame)) + Number(Boolean(frames.last_frame));
    if (tags.some(([,kind,number]) => kind !== 'Picture' || Number(number) < 1 || Number(number) > count)) throw new Error("首尾帧引用没有对应图片，请调整提示词或切回多参考素材。");
    return;
  }
  const entries = referenceEntries(items);
  for (const [, kind, number] of tags) {
    const tag = `<${kind} ${number}>`;
    const supported = kind === "Audio"
      ? entries.some(item => item.tag === tag || item.tag === `<Video ${number}>`)
      : entries.some(item => item.tag === tag);
    if (!supported) throw new Error(`引用 ${tag} 没有对应素材，请重新选择。`);
  }
}

export class ReferenceMenu {
  selected = 0;
  composing = false;
  constructor(root, entries) {
    this.input = root.querySelector(".work-prompt");
    this.menu = root.querySelector(".mention-menu");
    this.entries = entries;
    this.menu.id = "asset-reference-menu";
    this.input.setAttribute("aria-controls", this.menu.id);
    this.input.setAttribute("aria-autocomplete", "list");
    this.input.addEventListener("input", () => this.update());
    this.input.addEventListener("click", () => this.update());
    this.input.addEventListener("compositionstart", () => { this.composing = true; this.close(); });
    this.input.addEventListener("compositionend", () => { this.composing = false; this.update(); });
    this.input.addEventListener("keydown", event => {
      if (event.isComposing || this.composing || !this.menu.classList.contains("open")) return;
      if (["ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        if (this.matches.length) this.selected = (this.selected + (event.key === "ArrowDown" ? 1 : -1) + this.matches.length) % this.matches.length;
        this.highlight();
      } else if (event.key === "Enter" && this.matches.length) { event.preventDefault(); this.use(this.matches[this.selected]); }
      else if (event.key === "Escape") { event.preventDefault(); this.close(); }
      else if (["ArrowLeft", "ArrowRight", "Home", "End", "Tab"].includes(event.key)) this.close();
    });
    this.input.addEventListener("blur", () => this.close());
  }
  close() {
    this.query = null;
    this.menu.classList.remove("open");
    this.input.setAttribute("aria-expanded", "false");
    this.input.removeAttribute("aria-activedescendant");
  }
  update() {
    if (this.composing || document.activeElement !== this.input) return this.close();
    const end = this.input.selectionStart;
    const match = this.input.value.slice(0, end).match(/@([^\s@<>]*)$/);
    if (!match || this.input.selectionEnd !== end) return this.close();
    this.start = end - match[0].length;
    this.end = end;
    const query = match[1].toLocaleLowerCase();
    const selectedId = this.query === query ? this.matches?.[this.selected]?.id : null;
    this.query = query;
    this.matches = this.entries().filter(item => `${item.label} ${item.number || ""} ${item.file.name}`.toLocaleLowerCase().includes(query));
    this.selected = Math.max(0, this.matches.findIndex(item => item.id === selectedId));
    const nodes = this.matches.map((item, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.id = `asset-option-${index}`;
      button.setAttribute("role", "option");
      if (item.url) {
        const img = document.createElement("img");
        img.src = item.url;
        img.alt = "";
        button.append(img);
      } else {
        const placeholder = document.createElement("span");
        placeholder.className = "mention-placeholder";
        placeholder.textContent = item.video ? "视频" : "图片";
        button.append(placeholder);
      }
      const text = document.createElement("span");
      text.className = "mention-copy";
      text.textContent = `${item.label} · ${item.file.name}`;
      const tag = document.createElement("small");
      tag.textContent = item.tag;
      text.append(tag);
      button.append(text);
      button.addEventListener("mousedown", event => event.preventDefault());
      button.addEventListener("click", () => this.use(item));
      return button;
    });
    if (!nodes.length) {
      const empty = document.createElement("small");
      empty.textContent = "没有匹配素材，请先添加素材或调整关键词";
      nodes.push(empty);
    }
    this.menu.replaceChildren(...nodes);
    this.menu.classList.add("open");
    this.input.setAttribute("aria-expanded", "true");
    this.highlight();
  }
  highlight() {
    this.menu.querySelectorAll("button").forEach((button, index) => {
      const active = index === this.selected;
      button.setAttribute("aria-selected", String(active));
      if (active) { this.input.setAttribute("aria-activedescendant", button.id); button.scrollIntoView({block:"nearest"}); }
    });
  }
  use(item) {
    this.input.setRangeText(`${item.tag} `, this.start, this.end, "end");
    this.input.dispatchEvent(new Event("input", {bubbles:true}));
    this.close();
    this.input.focus();
  }
}
