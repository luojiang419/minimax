export function referenceEntries(items) {
  let pictures = 0, videos = 0, audios = 0;
  return items.map(item => {
    const type = item.audio ? "Audio" : item.video ? "Video" : "Picture";
    const number = type === "Audio" ? ++audios : type === "Video" ? ++videos : ++pictures;
    return { ...item, number, label: `${type === "Audio" ? "A" : type === "Video" ? "V" : "P"}${number}`, tag: `<${type} ${number}>` };
  });
}

export function assetManifest(mode, items, frames = {}) {
  if (mode === "references") return referenceEntries(items).map(item => ({
    id:item.id, kind:item.audio ? "Audio" : item.video ? "Video" : "Picture",
    number:item.number, tag:item.tag, name:item.file.name,
  }));
  const entries = [];
  for (const role of ["first_frame", "last_frame"]) {
    const item = frames[role];
    if (item) entries.push({id:item.id, kind:"Picture", number:entries.length + 1,
      tag:`<Picture ${entries.length + 1}>`, name:item.file.name, role});
  }
  return entries;
}

export function normalizeUserReferences(input, manifest) {
  const bindings = new Map();
  const byTag = new Map(manifest.map(item => [item.tag, item]));
  const resolve = (kind, number) => {
    const tag = `<${kind} ${number}>`;
    const item = byTag.get(tag);
    if (!item) throw new Error(`${tag} 没有对应的已上传素材，请检查编号或重新选择素材。`);
    bindings.set(item.id, {assetId:item.id, tag, kind, name:item.name});
    return tag;
  };
  let text = String(input).replace(/<image(\d+)>/gi, '<Picture $1>').replace(/<(Picture|Video|Audio)\s+(\d+)>/gi,
    (_, kind, number) => resolve(kind[0].toUpperCase() + kind.slice(1).toLowerCase(), Number(number)));
  text = text.replace(/(?:参考)?(图片|图|视频|音频)\s*([1-9]\d*)/g, (_, word, number) =>
    resolve(word === "图片" || word === "图" ? "Picture" : word === "视频" ? "Video" : "Audio", Number(number)));
  return {text, bindings:[...bindings.values()]};
}

export function remapReferences(text, previous, current) {
  const oldTags = new Map(previous.map(item => [item.tag, item]));
  const newIds = new Map(current.map(item => [item.id, item]));
  const remap = (tag, render, fallback = tag) => {
    const old = oldTags.get(tag);
    if (!old) return fallback;
    const next = newIds.get(old.id);
    if (!next) return `[已移除素材：${old.file.name}]`;
    return render(next);
  };
  // 两次替换都只按旧清单查 ID；交换编号时不能把已经更新的标签再次替换。
  const markers = [];
  const staged = text.replace(/<(Picture|Video|Audio) (\d+)>|(?:参考)?(图片|图|视频|音频)\s*([1-9]\d*)|<image(\d+)>/g,
    (matched, kind, number, word, aliasNumber, imageNumber) => {
      const type = kind || (word === '图片' || word === '图' ? 'Picture' : word === '视频' ? 'Video' : 'Audio');
      const tag = `<${imageNumber ? 'Picture' : type} ${imageNumber || (kind ? number : aliasNumber)}>`;
      const replacement = remap(tag, next => imageNumber ? `<image${next.number}>` : kind ? next.tag : matched.replace(/\d+$/, String(next.number)), matched);
      const marker = `\u0000REF${markers.length}\u0000`;
      markers.push(replacement);
      return marker;
    });
  return staged.replace(/\u0000REF(\d+)\u0000/g, (_, index) => markers[Number(index)]);
}

export function validateReferences(text, mode, items, frames = {}) {
  if (text.includes("[已移除素材：")) throw new Error("提示词包含已移除素材，请删除失效引用或重新选择素材。");
  const tags = [...text.matchAll(/<(Picture|Video|Audio) (\d+)>/g)];
  const entries = assetManifest(mode, items, frames);
  for (const [, kind, number] of tags) {
    const tag = `<${kind} ${number}>`;
    if (!entries.some(item => item.tag === tag)) throw new Error(`${mode === "references" ? "引用" : "首尾帧引用"} ${tag} 没有对应素材，请重新选择。`);
  }
}

export function referenceName(item) {
  if (item.displayName) return item.displayName;
  return item.role === 'first_frame' ? '首帧' : item.role === 'last_frame' ? '尾帧'
    : `${item.audio ? '音频' : item.video ? '视频' : '图片'}${item.number || item.tag?.match(/\d+/)?.[0] || ''}`;
}

// textarea 保留为提交/草稿的协议层，所有用户操作在可视化编辑器中完成。
// 只解析已上传素材的标签；普通文字和粘贴 HTML 从不作为可执行内容插入。
class ReferenceEditor {
  constructor(input, entries) {
    this.input = input;
    this.entries = entries;
    this.accepted = input.value;
    this.editor = document.createElement('div');
    this.editor.className = 'reference-editor';
    this.editor.id = `${input.id || 'creation-prompt'}-editor`;
    this.editor.contentEditable = String(!input.readOnly && !input.disabled);
    if (input.readOnly) this.editor.tabIndex = 0;
    this.editor.setAttribute('role', 'textbox');
    this.editor.setAttribute('aria-multiline', 'true');
    this.editor.setAttribute('aria-readonly', String(input.readOnly));
    this.editor.setAttribute('aria-label', input.getAttribute('aria-label') || '创作需求');
    this.editor.dataset.placeholder = input.placeholder;
    this.editor.spellcheck = false;
    input.after(this.editor);
    if (input.id) rootLabels(input.id, this.editor.id);
    input.hidden = true;
    if (input.required) { input.required = false; this.editor.setAttribute('aria-required', 'true'); }
    input.classList.add('reference-protocol');
    const descriptor = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');
    this.read = () => descriptor.get.call(input);
    this.write = value => descriptor.set.call(input, value);
    Object.defineProperty(input, 'value', {configurable:true, get:this.read, set:value => {
      this.write(value); this.accepted = this.read(); this.render();
    }});
    input.focus = options => this.editor.focus(options);
    input.setSelectionRange = (start, end = start) => this.select(start, end);
    input.select = () => this.select(0, this.read().length);
    input.scrollIntoView = options => this.editor.scrollIntoView(options);
    input.setRangeText = (text, start, end) => this.insert(text, start, end);
    input.referenceEditor = this;
    input.addEventListener('input', () => { if (!this.syncing) this.render(); });
    this.editor.addEventListener('input', () => this.sync());
    this.editor.addEventListener('blur', () => { this.saveSelection(); this.render(); });
    this.editor.addEventListener('compositionstart', () => { this.composing = true; });
    this.editor.addEventListener('compositionend', () => { this.composing = false; this.sync(); });
    for (const event of ['keyup', 'mouseup']) this.editor.addEventListener(event, () => this.saveSelection());
    this.editor.addEventListener('paste', event => {
      event.preventDefault();
      this.insert(event.clipboardData.getData('text/plain').replace(/\r\n?/g, '\n'));
    });
    this.editor.addEventListener('drop', event => event.preventDefault());
    this.editor.addEventListener('copy', event => this.copy(event));
    this.editor.addEventListener('cut', event => {
      if (this.copy(event)) this.insert('');
    });
    this.editor.addEventListener('keydown', event => {
      if (event.isComposing || !['Backspace', 'Delete'].includes(event.key)) return;
      const selection = getSelection();
      if (!selection.rangeCount || !selection.isCollapsed) return;
      const range = selection.getRangeAt(0), backwards = event.key === 'Backspace';
      let node = range.startContainer, offset = range.startOffset;
      if (node.nodeType === 3) {
        if (backwards ? offset !== 0 : offset !== node.length) return;
        node = backwards ? node.previousSibling : node.nextSibling;
      } else node = node.childNodes[offset + (backwards ? -1 : 0)];
      if (!node?.classList?.contains('reference-token')) return;
      event.preventDefault();
      range.selectNode(node); selection.removeAllRanges(); selection.addRange(range);
      document.execCommand('delete');
      this.sync();
    });
    // 与 textarea 同步禁用状态，旧模式/清空/历史回填均继续走原有接口。
    new MutationObserver(() => {
      const editable = String(!input.disabled && !input.readOnly);
      if (this.editor.contentEditable !== editable) this.editor.contentEditable = editable;
      this.editor.setAttribute('aria-disabled', String(input.disabled));
      this.editor.setAttribute('aria-readonly', String(input.readOnly));
    }).observe(input, {attributes:true, attributeFilter:['disabled','readonly']});
    this.render();
  }
  text(root = this.editor) {
    const walk = node => {
      if (node.nodeType === 3) return node.textContent;
      if (node.dataset?.referenceTag) {
        if (!node.dataset.assetId) return node.dataset.referenceTag;
        const item = this.entries().find(item => item.id === node.dataset.assetId);
        return item ? (node.dataset.referenceBinding === item.tag ? node.dataset.referenceTag : item.tag)
          : `[已移除素材：${node.dataset.referenceName}]`;
      }
      if (node.nodeName === 'BR') return '\n';
      if (node.childNodes.length === 1 && node.firstChild.nodeName === 'BR') return '';
      let result = '';
      for (const child of node.childNodes) {
        const block = ['DIV','P','LI'].includes(child.nodeName);
        if (block && child.previousSibling) result += '\n';
        result += walk(child);
      }
      return result;
    };
    return walk(root).replace(/\u00a0/g, ' ');
  }
  saveSelection() {
    const selection = getSelection();
    if (!selection.rangeCount) return;
    const range = selection.getRangeAt(0);
    if (!this.editor.contains(range.commonAncestorContainer)) return;
    const prefix = document.createRange(); prefix.selectNodeContents(this.editor);
    prefix.setEnd(range.startContainer, range.startOffset);
    const start = this.text(prefix.cloneContents()).length;
    prefix.setEnd(range.endContainer, range.endOffset);
    this.input.selectionStart = start;
    this.input.selectionEnd = this.text(prefix.cloneContents()).length;
  }
  select(start, end = start) {
    const point = target => {
      let remaining = Math.max(0, target), found;
      const walk = node => {
        for (const child of node.childNodes) {
          if (['DIV','P','LI'].includes(child.nodeName) && child.previousSibling) {
            if (remaining === 0) { found = [node, [...node.childNodes].indexOf(child)]; return; }
            remaining--;
          }
          const length = this.text(child).length;
          if (remaining <= length) {
            if (child.nodeType === 3) found = [child, remaining];
            else if (child.dataset?.referenceTag || child.nodeName === 'BR')
              found = [node, [...node.childNodes].indexOf(child) + (remaining ? 1 : 0)];
            else walk(child);
            return;
          }
          remaining -= length;
        }
        found ||= [node, node.childNodes.length];
      };
      walk(this.editor); return found;
    };
    const range = document.createRange();
    range.setStart(...point(start)); range.setEnd(...point(end));
    const selection = getSelection(); selection.removeAllRanges(); selection.addRange(range);
    this.saveSelection();
  }
  fragment(text) {
    const fragment = document.createDocumentFragment();
    const entries = new Map(this.entries().map(item => [item.tag, item]));
    const pattern = /<(Picture|Video|Audio)\s+(\d+)>|(?:参考)?(图片|图|视频|音频)\s*([1-9]\d*)|<image(\d+)>|\[已移除素材：[^\]]*\]/gi;
    let position = 0;
    for (const match of text.matchAll(pattern)) {
      fragment.append(document.createTextNode(text.slice(position, match.index)));
      const type = match[1] ? match[1][0].toUpperCase() + match[1].slice(1).toLowerCase()
        : match[3] === '视频' ? 'Video' : match[3] === '音频' ? 'Audio' : 'Picture';
      const tag = `<${type} ${Number(match[2] || match[4] || match[5])}>`;
      const item = entries.get(tag);
      if (!item && !match[0].startsWith('[已移除素材：')) fragment.append(document.createTextNode(match[0]));
      else {
        const token = document.createElement('span');
        token.className = `reference-token${item ? '' : ' is-missing'}`;
        token.contentEditable = 'false';
        token.dataset.referenceTag = match[0];
        token.dataset.referenceBinding = item?.tag || '';
        token.dataset.assetId = item?.id || '';
        token.dataset.referenceName = item?.file.name || '';
        token.tabIndex = 0;
        token.setAttribute('role', 'button');
        token.title = item ? `${referenceName(item)}，点击预览` : match[0];
        if (item?.url || item?.previewUrl) {
          const video = item.video && !item.url;
          const media = document.createElement(video ? 'video' : 'img');
          media.src = item.url || item.previewUrl; media.alt = ''; media.draggable = false;
          if (video) { media.muted = true; media.preload = 'metadata'; media.playsInline = true; }
          token.append(media);
        }
        const label = document.createElement('span');
        label.textContent = item ? referenceName(item) : match[0];
        token.append(label); fragment.append(token);
      }
      position = match.index + match[0].length;
    }
    fragment.append(document.createTextNode(text.slice(position)));
    return fragment;
  }
  render() {
    const content = document.createElement('div'); content.append(this.fragment(this.read()));
    if (content.innerHTML === this.editor.innerHTML) return;
    const focused = document.activeElement === this.editor;
    if (focused) this.saveSelection();
    const start = this.input.selectionStart, end = this.input.selectionEnd;
    this.editor.replaceChildren(...content.childNodes);
    if (focused) this.select(start, end);
  }
  sync() {
    const text = this.text(), limit = this.input.maxLength;
    if (!this.composing && limit > 0 && text.length > limit) {
      this.write(this.accepted); this.render();
    } else { this.write(text); if (!this.composing) this.accepted = text; }
    this.saveSelection();
    this.syncing = true;
    this.input.dispatchEvent(new Event('input', {bubbles:true}));
    this.syncing = false;
  }
  insert(text, start = this.input.selectionStart, end = this.input.selectionEnd) {
    if (this.input.readOnly || this.input.disabled) return;
    this.editor.focus(); this.select(start, end);
    const limit = this.input.maxLength > 0 ? this.input.maxLength : Infinity;
    if (this.read().length - (end - start) + text.length > limit) return;
    const container = document.createElement('div'); container.append(this.fragment(text));
    // 浏览器原生编辑命令保留撤销栈，整张引用卡片作为一次编辑插入。
    document.execCommand('insertHTML', false, container.innerHTML);
    this.sync();
    this.select(start + this.text(container).length);
  }
  copy(event) {
    this.saveSelection();
    const {selectionStart:start, selectionEnd:end} = this.input;
    if (start === end) return false;
    event.preventDefault(); event.clipboardData.setData('text/plain', this.read().slice(start, end));
    return true;
  }
}

function rootLabels(previous, current) {
  for (const label of document.getElementsByTagName('label')) if (label.htmlFor === previous) label.htmlFor = current;
}

export function enhanceReferenceInput(input, entries = () => []) {
  if (input.referenceMenu) return input.referenceMenu;
  const wrap = document.createElement('div'); wrap.className = 'reference-input-wrap';
  input.before(wrap); wrap.append(input);
  const menu = document.createElement('div'); menu.className = 'mention-menu';
  menu.setAttribute('role', 'listbox'); menu.setAttribute('aria-label', '引用素材'); wrap.append(menu);
  return new ReferenceMenu(wrap, entries, input);
}

export class ReferenceMenu {
  selected = 0;
  composing = false;
  constructor(root, entries, input = root.querySelector(".work-prompt")) {
    this.input = input;
    this.menu = root.querySelector(".mention-menu");
    this.entries = entries;
    this.rich = this.input.ownerDocument?.createRange ? new ReferenceEditor(this.input, entries) : null;
    this.surface = this.rich?.editor || this.input;
    this.input.referenceMenu = this;
    this.menu.id ||= `${this.surface.id || 'asset'}-reference-menu`;
    this.surface.setAttribute("aria-controls", this.menu.id);
    this.surface.setAttribute("aria-autocomplete", "list");
    this.input.addEventListener("input", () => this.update());
    this.surface.addEventListener("click", () => { this.rich?.saveSelection(); this.update(); });
    this.surface.addEventListener("compositionstart", () => { this.composing = true; this.close(); });
    this.surface.addEventListener("compositionend", () => { this.composing = false; this.update(); });
    this.surface.addEventListener("keydown", event => {
      if (event.isComposing || this.composing || !this.menu.classList.contains("open")) return;
      if (["ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        if (this.matches.length) this.selected = (this.selected + (event.key === "ArrowDown" ? 1 : -1) + this.matches.length) % this.matches.length;
        this.highlight();
      } else if (event.key === "Enter" && this.matches.length) { event.preventDefault(); this.use(this.matches[this.selected]); }
      else if (event.key === "Escape") { event.preventDefault(); this.close(); }
      else if (["ArrowLeft", "ArrowRight", "Home", "End", "Tab"].includes(event.key)) this.close();
    });
    this.surface.addEventListener("blur", () => this.close());
    if (this.rich) this.bindPreview(root);
  }
  close() {
    this.query = null;
    this.menu.classList.remove("open");
    this.surface.setAttribute("aria-expanded", "false");
    this.surface.removeAttribute("aria-activedescendant");
  }
  update() {
    if (this.composing || this.input.readOnly || document.activeElement !== this.surface) return this.close();
    const end = this.input.selectionStart;
    const match = this.input.value.slice(0, end).match(/@([^\s@<>]*)$/);
    if (!match || this.input.selectionEnd !== end) return this.close();
    this.start = end - match[0].length;
    this.end = end;
    const query = match[1].toLocaleLowerCase();
    const selectedId = this.query === query ? this.matches?.[this.selected]?.id : null;
    this.query = query;
    this.matches = this.entries().filter(item => `${referenceName(item)} ${item.label} ${item.number || ""} ${item.file.name}`.toLocaleLowerCase().includes(query));
    this.selected = Math.max(0, this.matches.findIndex(item => item.id === selectedId));
    const nodes = this.matches.map((item, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.id = `${this.menu.id}-option-${index}`;
      button.setAttribute("role", "option");
      if (item.url || item.previewUrl) {
        const video = item.video && !item.url;
        const img = document.createElement(video ? 'video' : 'img');
        img.src = item.url || item.previewUrl;
        if (video) { img.muted = true; img.preload = 'metadata'; img.playsInline = true; }
        img.alt = "";
        button.append(img);
      } else {
        const placeholder = document.createElement("span");
        placeholder.className = "mention-placeholder";
        placeholder.textContent = item.audio ? "音频" : item.video ? "视频" : "图片";
        button.append(placeholder);
      }
      const text = document.createElement("span");
      text.className = "mention-copy";
      text.textContent = referenceName(item);
      const tag = document.createElement("small");
      tag.textContent = '点击插入素材';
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
    this.menu.hidden = false;
    this.menu.classList.add("open");
    this.surface.setAttribute("aria-expanded", "true");
    this.highlight();
  }
  highlight() {
    this.menu.querySelectorAll("button").forEach((button, index) => {
      const active = index === this.selected;
      button.setAttribute("aria-selected", String(active));
      if (active) { this.surface.setAttribute("aria-activedescendant", button.id); button.scrollIntoView({block:"nearest"}); }
    });
  }
  use(item, direct = false) {
    if (direct) { this.start = this.input.selectionStart; this.end = this.input.selectionEnd; }
    this.input.setRangeText(`${item.tag} `, this.start, this.end, "end");
    if (!this.rich) this.input.dispatchEvent(new Event("input", {bubbles:true}));
    this.close();
    this.input.focus();
  }
  refresh() { this.rich?.render(); this.closePreview?.(); this.update(); }
  bindPreview(root) {
    const preview = document.createElement('div');
    preview.className = 'reference-preview'; preview.hidden = true;
    preview.setAttribute('role', 'dialog'); preview.setAttribute('aria-label', '素材预览');
    root.append(preview);
    let objectUrl, fadeTimer, closeTimer, activeToken;
    const close = () => {
      clearTimeout(fadeTimer); clearTimeout(closeTimer);
      preview.classList.remove('is-closing'); activeToken = null;
      preview.hidden = true; preview.replaceChildren();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      objectUrl = null;
    };
    this.closePreview = close;
    const keep = () => {
      clearTimeout(fadeTimer); clearTimeout(closeTimer);
      preview.classList.remove('is-closing');
    };
    const fade = () => {
      keep();
      if (preview.hidden) return;
      // 留出从引用卡片移入预览的时间，渐隐结束后释放媒体和临时 URL。
      fadeTimer = setTimeout(() => {
        preview.classList.add('is-closing');
        closeTimer = setTimeout(close, 180);
      }, 120);
    };
    const show = token => {
      const item = this.entries().find(entry => entry.id === token.dataset.assetId);
      if (!item) return;
      if (activeToken === token && !preview.hidden) { keep(); return; }
      close();
      activeToken = token;
      const name = document.createElement('strong'); name.textContent = referenceName(item);
      const dismiss = document.createElement('button'); dismiss.type = 'button'; dismiss.textContent = '关闭'; dismiss.onclick = close;
      preview.append(name, dismiss);
      if ((item.video || item.audio) && !item.previewUrl && item.file instanceof Blob)
        objectUrl = URL.createObjectURL(item.file);
      const url = objectUrl || item.previewUrl || item.url;
      if (url) {
        const media = document.createElement((item.previewUrl || objectUrl) && item.video ? 'video' : item.audio ? 'audio' : 'img');
        media.src = url;
        if (media.tagName !== 'IMG') media.controls = true;
        else media.alt = item.file.name;
        preview.append(media);
      }
      preview.hidden = false;
      const rect = token.getBoundingClientRect(), width = Math.min(200, innerWidth - 16);
      preview.style.width = `${width}px`;
      preview.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - width - 8))}px`;
      const height = preview.getBoundingClientRect().height;
      const top = rect.bottom + height + 14 <= innerHeight ? rect.bottom + 6 : rect.top - height - 6;
      preview.style.top = `${Math.max(8, Math.min(top, innerHeight - height - 8))}px`;
    };
    this.surface.addEventListener('mouseover', event => {
      const token = event.target.closest('.reference-token'); if (token && !token.contains(event.relatedTarget)) show(token);
    });
    this.surface.addEventListener('mouseout', event => {
      const token = event.target.closest('.reference-token');
      if (token && !token.contains(event.relatedTarget) && !preview.contains(event.relatedTarget)) fade();
    });
    preview.addEventListener('mouseenter', keep);
    preview.addEventListener('mouseleave', fade);
    this.surface.addEventListener('focusout', event => {
      if (event.target.closest('.reference-token') && !preview.contains(event.relatedTarget)) fade();
    });
    this.surface.addEventListener('click', event => {
      const token = event.target.closest('.reference-token'); if (token) show(token); else close();
    });
    this.surface.addEventListener('keydown', event => {
      if (event.key === 'Escape') close();
      const token = event.target.closest('.reference-token');
      if (token && ['Enter',' '].includes(event.key)) { event.preventDefault(); show(token); }
    });
    document.addEventListener('pointerdown', event => {
      if (!preview.contains(event.target) && !event.target.closest('.reference-token')) close();
    });
    preview.addEventListener('keydown', event => { if (event.key === 'Escape') close(); });
    window.addEventListener('resize', close);
    document.addEventListener('scroll', close, true);
  }
}
