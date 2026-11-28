import {studioFetch,studioUrl} from './service.mjs';
export const MAX_REFERENCE_IMAGES = 12;
const imageTag = /[@＠]图([0-9]+)/g;

export function storedImages(value,{allowInline=false}={}) {
  if (!Array.isArray(value)) return [];
  const seen = new Set();
  return value.filter(image => {
    if (!Number.isSafeInteger(image?.number) || image.number < 1 || seen.has(image.number)) return false;
    if (typeof image.url !== 'string') return false;
    const link = image.url.length <= 4096 && /^(?:\/(?!\/)|https?:\/\/)/i.test(image.url);
    if (!link && !(allowInline && image.canvas && /^data:image\//i.test(image.url))) return false;
    seen.add(image.number);
    return true;
  }).slice(0, MAX_REFERENCE_IMAGES * 2).map(image => ({
    kind:'image', number:image.number, url:image.url,
    name:String(image.name || '参考图').slice(0, 180),
    preview_url:typeof image.preview_url === 'string' && /^\/(?!\/)/.test(image.preview_url) ? image.preview_url.slice(0, 4096) : '',
    ...(image.canvas ? {canvas:true} : {}),
  }));
}

export const referenceTag = image => '@图' + image.number;

export function resolveReferenceImages(instruction, images) {
  const numbers = [...new Set(Array.from(instruction.matchAll(imageTag), match => Number(match[1])))];
  const byNumber = new Map(images.map(image => [image.number, image]));
  const missing = numbers.filter(number => !byNumber.has(number));
  if (missing.length) throw new Error('找不到参考图 ' + missing.map(number => '@图' + number).join('、') + '，请从当前参考图中重新选择。');
  const chosen = numbers.length ? numbers.map(number => byNumber.get(number)) : images;
  if (chosen.length > MAX_REFERENCE_IMAGES) throw new Error(`每轮最多参考 ${MAX_REFERENCE_IMAGES} 张图，请用 @ 选择本轮要用的图片。`);
  return chosen;
}

export function mountAssistantReferences({composer,input,task,locked,onChange,onUploadState,status}) {
  composer.querySelector('.ai-input').insertAdjacentHTML('beforebegin', `
    <div class="assistant-references">
      <div class="assistant-reference-strip" aria-label="参考图"></div>
      <div class="assistant-reference-tools">
        <button type="button" data-reference-add>＋ 参考图</button>
        <button type="button" data-reference-mention aria-label="引用参考图" aria-expanded="false" aria-controls="assistant-image-options">@ 引用</button>
        <input id="assistant-reference-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif,.png,.jpg,.jpeg,.webp,.gif" multiple hidden>
      </div>
      <div id="assistant-image-options" class="assistant-image-options" role="listbox" aria-label="选择要引用的参考图" hidden></div>
    </div>`);
  const panel = composer.querySelector('.assistant-references');
  const strip = panel.querySelector('.assistant-reference-strip');
  const picker = panel.querySelector('#assistant-reference-file');
  const add = panel.querySelector('[data-reference-add]');
  const mention = panel.querySelector('[data-reference-mention]');
  const options = panel.querySelector('#assistant-image-options');
  composer.querySelector('.ai-input').insertBefore(panel.querySelector('.assistant-reference-tools'),composer.querySelector('[data-action=run-ai]'));
  let upload = null, query = null, matches = [], active = 0;
  const images = () => task()?.images || [];

  function imageContent(image) {
    const thumb = document.createElement('img');
    thumb.alt = '';
    thumb.src = studioUrl(image.preview_url || image.url);
    const label = document.createElement('span');
    label.textContent = referenceTag(image);
    return [thumb,label];
  }

  function close() {
    query = null;
    options.hidden = true;
    mention.setAttribute('aria-expanded','false');
    input.removeAttribute('aria-activedescendant');
  }

  function render() {
    const disabled = locked() || !!upload;
    add.disabled = disabled || images().filter(image => !image.canvas).length >= MAX_REFERENCE_IMAGES;
    mention.disabled = disabled || !images().length;
    strip.hidden = !images().length;
    strip.replaceChildren(...images().map(image => {
      const tile = document.createElement('div');
      tile.className = 'assistant-reference';
      const tag = referenceTag(image);
      const insert = document.createElement('button');
      insert.type = 'button';
      insert.title = image.name + (image.canvas ? '（画布连接）' : '');
      insert.setAttribute('aria-label', '引用 ' + tag + ' ' + image.name);
      insert.disabled = disabled;
      insert.append(...imageContent(image));
      tile.append(insert);
      insert.addEventListener('click', () => insertTag(image));
      if (!image.canvas) {
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'assistant-reference-remove';
        remove.setAttribute('aria-label','移除 ' + tag);
        remove.textContent = '×';
        remove.disabled = disabled;
        remove.addEventListener('click', () => {
          task().images = images().filter(item => item.number !== image.number);
          onChange();
          render();
        });
        tile.append(remove);
      }
      return tile;
    }));
    close();
  }

  function currentQuery() {
    const end = input.selectionStart;
    if (end !== input.selectionEnd) return null;
    const match = input.value.slice(0,end).match(/[@＠](?:图?[0-9]*)$/);
    if (!match) return null;
    const tail = input.value.slice(end).match(/^\d*/)[0];
    return {start:end-match[0].length,end:end+tail.length,text:match[0].slice(1)};
  }

  function insertTag(image) {
    const {start,end} = query || currentQuery() || {start:input.selectionStart,end:input.selectionEnd};
    const tag = referenceTag(image) + ' ';
    if (input.value.length - (end - start) + tag.length > input.maxLength) {
      status('指令已达到长度上限，请缩短后再引用图片。',true);
      return;
    }
    input.setRangeText(tag,start,end,'end');
    input.focus();
    input.dispatchEvent(new Event('input',{bubbles:true}));
    close();
  }

  function highlight(index) {
    active = (index + matches.length) % matches.length;
    const rows = [...options.querySelectorAll('[role=option]')];
    rows.forEach((row,i) => row.setAttribute('aria-selected',String(i === active)));
    input.setAttribute('aria-activedescendant',rows[active].id);
    return rows[active];
  }

  function open(range) {
    close();
    if (locked() || upload || !range) return;
    matches = images().filter(image => referenceTag(image).slice(1).startsWith(range.text) || String(image.number).startsWith(range.text));
    if (!matches.length) return;
    query = range;
    options.replaceChildren(...matches.map((image,index) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.id = 'assistant-image-option-' + index;
      row.tabIndex = -1;
      row.setAttribute('role','option');
      const name = document.createElement('span');
      name.className = 'assistant-image-name';
      name.textContent = image.name;
      row.append(...imageContent(image),name);
      row.addEventListener('pointerdown',event => event.preventDefault());
      row.addEventListener('click',() => insertTag(image));
      return row;
    }));
    options.hidden = false;
    mention.setAttribute('aria-expanded','true');
    highlight(0);
    options.scrollTop = 0;
  }

  async function attach(files) {
    if (!files.length || locked() || upload) return;
    const current = task();
    if (!current) return;
    if (files.length + images().filter(image => !image.canvas).length > MAX_REFERENCE_IMAGES) {
      status(`每个对话最多添加 ${MAX_REFERENCE_IMAGES} 张图片，请移除图片后重试。`,true);
      return;
    }
    const invalid = files.find(file => !/\.(png|jpe?g|webp|gif)$/i.test(file.name) &&
      !/^image\/(png|jpeg|webp|gif)$/i.test(file.type));
    if (invalid) {
      status('请选择 PNG、JPG、WEBP 或 GIF 图片。',true);
      return;
    }
    const tooLarge = files.find(file => !file.size || file.size > 50 * 1024 * 1024);
    if (tooLarge) {
      status(tooLarge.name + ' 需要是一张不超过 50 MB 的非空图片。',true);
      return;
    }
    const controller = new AbortController();
    upload = controller;
    onUploadState();
    status('正在添加参考图…');
    render();
    const body = new FormData();
    for (const file of files) body.append('files',file,file.name);
    try {
      const response = await studioFetch('/api/ai-set/assistant/images',{method:'POST',body,signal:controller.signal});
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '参考图上传失败。');
      const received = result.files || [];
      const candidates = received.filter(file => file.kind === 'image')
        .map((file,index) => ({...file,number:current.nextImageNumber + index}));
      const attachments = storedImages(candidates);
      if (attachments.length !== files.length) throw new Error('有图片未成功添加，请检查文件后重试。');
      current.images.push(...attachments);
      current.nextImageNumber += attachments.length;
      onChange();
      status(`已添加 ${attachments.length} 张参考图，可以输入 @ 选择图片。`);
    } catch (error) {
      if (error.name !== 'AbortError') status(error.message,true);
    } finally {
      upload = null;
      onUploadState();
      render();
    }
  }

  add.addEventListener('click',() => picker.click());
  picker.addEventListener('change',event => {
    event.stopPropagation();
    const files = [...picker.files];
    picker.value = '';
    void attach(files);
  });
  mention.addEventListener('click',() => {
    input.focus();
    open(currentQuery() || {start:input.selectionStart,end:input.selectionEnd,text:''});
  });
  composer.addEventListener('paste',event => {
    const files = [...(event.clipboardData?.files || [])].filter(file => file.type.startsWith('image/'));
    if (!files.length) return;
    event.preventDefault();
    void attach(files);
  });
  input.addEventListener('input',event => { if (!event.isComposing) open(currentQuery()); });
  input.addEventListener('compositionend',() => open(currentQuery()));
  input.addEventListener('click',close);
  input.addEventListener('blur',event => { if (!panel.contains(event.relatedTarget)) close(); });
  panel.addEventListener('focusout',event => {
    if (event.relatedTarget !== input && !panel.contains(event.relatedTarget)) close();
  });
  input.setAttribute('aria-controls','assistant-image-options');
  input.setAttribute('aria-autocomplete','list');
  return {
    render,
    uploading:() => !!upload,
    dispose:() => upload?.abort(),
    keydown(event) {
      if (options.hidden || event.isComposing || event.keyCode === 229) return false;
      if (event.key === 'Escape') close();
      else if (event.key === 'Enter' && !event.shiftKey) insertTag(matches[active]);
      else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        highlight(active + (event.key === 'ArrowDown' ? 1 : -1)).scrollIntoView({block:'nearest'});
      } else {
        if (['ArrowLeft','ArrowRight','Home','End','Tab'].includes(event.key)) close();
        return false;
      }
      event.preventDefault();
      return true;
    },
  };
}
