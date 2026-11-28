/* ?text-demo=1：在正式 Atlas DOM 与真实文档上演示可编辑文本，不伪造生成图层。 */
(() => {
  'use strict';
  const q = s => document.querySelector(s), host = window.atlasLocalHost;
  if (!host || !window.createAtlasTextRenderer || !q('#atlasToolRail')) return;
  const area = q('#canvasArea'), art = q('#artboard'), image = q('#artboard > img'), rail = q('#atlasToolRail');
  const fonts = new Map(), renderer = createAtlasTextRenderer(fonts), output = renderer.canvas;
  output.id = 'atlasTextCanvas'; output.hidden = true; art.append(output);
  const regions = document.createElement('div'); regions.id = 'atlasTextRegions'; art.append(regions);
  const toolButton = document.createElement('button'); toolButton.type = 'button'; toolButton.id = 'atlasTextTool'; toolButton.title = '文本 (T)'; toolButton.setAttribute('aria-label', '文本'); toolButton.setAttribute('aria-pressed', 'false');
  toolButton.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6V3h16v3M12 3v18M8 21h8"/></svg><kbd>T</kbd>';
  rail.querySelector('[data-tool=region]').after(toolButton);
  const badge = document.createElement('span'); badge.id = 'atlasTextDemoBadge'; badge.textContent = '文本工具演示 · 本机保存'; q('.canvas-toolbar .title').append(badge);
  const panel = document.createElement('section'); panel.id = 'atlasTextPanel'; panel.hidden = true; panel.setAttribute('aria-label', '文本编辑');
  panel.className='atlas-region-editor';
  panel.innerHTML = `<header><b>文本 · 编辑</b><span id="atlasTextSaveStatus">本机保存</span><button id="atlasTextClose" aria-label="关闭文本编辑">收起</button></header>
    <textarea id="atlasTextContent" aria-label="文字内容" placeholder="输入文字，支持换行…" spellcheck="false"></textarea>
    <div class="atlas-local-actions atlas-text-options"><select id="atlasTextFont" aria-label="字体"></select><button id="atlasTextStyle" class="atlas-local-button" aria-expanded="false" aria-controls="atlasTextParameters">文本样式</button></div>
    <div class="atlas-local-submit"><button id="atlasTextDone" class="atlas-local-button atlas-local-primary">完成编辑</button><button id="atlasTextSave" class="atlas-local-button">保存文字</button></div>
    <div id="atlasTextParameters" hidden>
      <div class="atlas-text-grid"><label>字号 / px<input id="atlasTextSize" type="number" min="4" max="1200"></label><label>行距 / 倍<input id="atlasTextLineHeight" type="number" min="0.7" max="3" step="0.05"></label></div>
      <div class="atlas-text-format"><input id="atlasTextColor" type="color" aria-label="文字颜色"><button id="atlasTextBold" class="atlas-local-button" aria-label="文本加粗">B</button><button class="atlas-local-button" data-text-align="left" aria-label="文本左对齐">左</button><button class="atlas-local-button" data-text-align="center" aria-label="文本居中">中</button><button class="atlas-local-button" data-text-align="right" aria-label="文本右对齐">右</button></div>
      <label class="atlas-text-fit"><input id="atlasTextFit" type="checkbox">自动适配文本框<output id="atlasTextActualSize"></output></label>
      <div class="atlas-text-extra-actions"><button id="atlasTextImportFont" class="atlas-local-button">导入字体</button><button id="atlasTextNew" class="atlas-local-button">＋ 新建文本</button><button id="atlasTextUndo" class="atlas-local-button" title="撤销文本修改">↶</button><button id="atlasTextRedo" class="atlas-local-button" title="重做文本修改">↷</button></div>
    </div>`;
  document.body.append(panel);
  for (const type of ['pointerdown', 'click', 'wheel']) panel.addEventListener(type, e => e.stopPropagation());
  const fontInput = document.createElement('input'); fontInput.type = 'file'; fontInput.accept = '.ttf,.otf,.woff,.woff2'; fontInput.hidden = true; panel.append(fontInput);
  const textList = document.createElement('div'); textList.id = 'atlasTextLayerList';
  let docId = '', documentInfo = null, base = null, layers = [], selected = '', drawing = false, gesture = null, history = [], index = -1;
  let editorManual=false,parameterLayer='';
  let epoch = 0, saveTimer = 0, dirtyInput = false, frame = 0, databasePromise = null, storageChain = Promise.resolve(), switching = false, textHistoryActive = false;
  const own = () => layers.find(l => l.id === selected), clone = x => structuredClone(x);
  const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
  const notify = message => host.notify(message);
  function database() {
    return databasePromise ||= new Promise((resolve, reject) => { const request = indexedDB.open('atlas-text-real-page-demo', 1); request.onupgradeneeded = () => request.result.createObjectStore('documents'); request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error); });
  }
  async function store(id, value) {
    const db = await database(); return new Promise((resolve, reject) => {
      const tx = db.transaction('documents', value === undefined ? 'readonly' : 'readwrite'), s = tx.objectStore('documents'), request = value === undefined ? s.get(id) : s.put(value, id);
      tx.oncomplete = () => resolve(request.result); tx.onerror = tx.onabort = () => reject(tx.error || Error('本机保存失败'));
    });
  }
  function snapshot() { return JSON.stringify({ layers, selected }); }
  function save() {
    clearTimeout(saveTimer); if (!docId || switching) return storageChain;
    const id = docId, value = { version: 2, layers: clone(layers), selected, fonts: [...fonts.values()].filter(f => f.data).map(({ id, label, data }) => ({ id, label, data })) };
    const task = storageChain.catch(() => {}).then(() => store(id, value)); storageChain = task;
    task.then(() => { if (docId === id) q('#atlasTextSaveStatus').textContent = '已保存'; }, () => { if (docId === id) { q('#atlasTextSaveStatus').textContent = '保存失败'; notify('文本本机保存失败，请先导出 PNG 保留画面'); } }); return task;
  }
  function scheduleSave() { q('#atlasTextSaveStatus').textContent = '保存中…'; clearTimeout(saveTimer); saveTimer = setTimeout(save, 300); }
  function commit() {
    const next = snapshot(); if (next !== history[index]) { history = history.slice(0, index + 1); history.push(next); if (history.length > 100) history.shift(); index = history.length - 1; }
    dirtyInput = false; textHistoryActive = true; scheduleSave(); updateUndo();
  }
  function flushInput() { if (dirtyInput) commit(); }
  function updateUndo() {
    q('#atlasTextUndo').disabled = index <= 0; q('#atlasTextRedo').disabled = index >= history.length - 1;
    if (textHistoryActive) for (const [id, disabled] of [['undoBtn', index <= 0], ['atlasLayerUndo', index <= 0], ['redoBtn', index >= history.length - 1], ['atlasLayerRedo', index >= history.length - 1]]) q('#' + id).disabled = disabled;
    if (textHistoryActive) q('#undoCount').textContent = '文本';
  }
  function releaseHistory() {
    textHistoryActive=false;window.atlasHistory?.activate(docId);
    const local=window.atlasLocalEditor?.getState();q('#atlasLayerUndo').disabled=!local?.can_undo;q('#atlasLayerRedo').disabled=!local?.can_redo;
  }
  function undo(delta) {
    flushInput(); const next = index + delta; if (next < 0 || next >= history.length) return;
    index = next; ({ layers, selected } = JSON.parse(history[index])); panel.hidden = !own(); textHistoryActive = true; scheduleSave(); refresh(); positionPanel();
  }
  function constrain(l) {
    l.w = clamp(Math.round(l.w), 16, documentInfo.width); l.h = clamp(Math.round(l.h), 16, documentInfo.height);
    l.x = clamp(Math.round(l.x), 0, documentInfo.width - l.w); l.y = clamp(Math.round(l.y), 0, documentInfo.height - l.h);
  }
  function point(e) { const r = art.getBoundingClientRect(); return { x: clamp((e.clientX - r.left) / r.width * documentInfo.width, 0, documentInfo.width), y: clamp((e.clientY - r.top) / r.height * documentInfo.height, 0, documentInfo.height) }; }
  function textLayer(value) {
    const keys=['id','x','y','w','h','text','font','size','color','align','bold','lineHeight','autoFit','visible'];
    const result=Object.fromEntries(keys.map(key=>[key,value[key]]));
    result.kind='text';
    // 已放弃的自动案例默认收起，保留文字参数；旧数据原样归档，避免丢失用户编辑。
    if(value.caseId)result.visible=false;
    return result;
  }
  function newLayer(rect) {
    return { id: 'TEXT_' + crypto.randomUUID(), kind:'text', x: rect.x, y: rect.y, w: rect.w, h: rect.h, text: '输入文字', font: fonts.has('yahei')?'yahei':fonts.keys().next().value, size:32, color:'#252525', align:'left', bold:false, lineHeight:1.2, autoFit:false, visible:true };
  }
  function drawRegions(draft) {
    regions.replaceChildren(); regions.hidden = area.classList.contains('atlas-version-mode');
    for (const l of [...layers.filter(l => l.visible), ...(draft ? [draft] : [])]) {
      const el = document.createElement('div'); el.className = 'atlas-text-region' + (l.id === selected || !l.id ? ' selected' : ''); el.dataset.textId = l.id || '';
      Object.assign(el.style, { left: l.x / documentInfo.width * 100 + '%', top: l.y / documentInfo.height * 100 + '%', width: l.w / documentInfo.width * 100 + '%', height: l.h / documentInfo.height * 100 + '%' });
      if (l.id === selected || !l.id) { const label = document.createElement('span'); label.className = 'atlas-text-label'; label.textContent = `T ${Math.round(l.w)} × ${Math.round(l.h)} · 文本`; el.append(label); if (l.id) for (const corner of ['nw', 'ne', 'sw', 'se']) { const handle = document.createElement('i'); handle.dataset.corner = corner; el.append(handle); } }
      regions.append(el);
    }
  }
  function paint() {
    if (!base || !documentInfo) return;
    const nativePreview = q('#atlasLayerPreview'), previewReady = window.AtlasLayers?.snapshot().preview?.ready;
    const input = previewReady && nativePreview && !nativePreview.hidden ? nativePreview : image.complete && image.naturalWidth ? image : base;
    const sizes = renderer.paint(input, layers); output.hidden = !layers.some(l => l.visible) || area.classList.contains('atlas-version-mode');
    if (own()) q('#atlasTextActualSize').textContent = (sizes[selected] || own().size) + ' px'; drawRegions();
  }
  function repaint() { cancelAnimationFrame(frame); frame = requestAnimationFrame(paint); }
  function ensureRows() {
    const list = q('#atlasLayers'); if (textList.parentElement !== list) list.prepend(textList);
    const count = q('#atlasLayerCount'), total = list.querySelectorAll('article:not(.atlas-text-layer)').length + layers.length;
    if (count.textContent !== String(total)) count.textContent = total;
  }
  function renderRows() {
    textList.replaceChildren();
    for (const l of [...layers].reverse()) {
      const row = document.createElement('article'); row.className = 'atlas-edit-layer atlas-text-layer' + (l.id === selected ? ' selected' : ''); row.dataset.id = l.id; row.tabIndex = 0; row.setAttribute('aria-label', '文本图层 ' + l.text.replace(/\n/g, ' '));
      const line = document.createElement('div'); line.className = 'layer-row';
      const eye = document.createElement('button'); eye.className = 'eye'; eye.setAttribute('aria-label', l.visible ? '隐藏文本图层' : '显示文本图层'); eye.textContent = l.visible ? '◉' : '○'; eye.onclick = e => { e.stopPropagation(); flushInput(); l.visible = !l.visible; commit(); refresh(); };
      const thumb = document.createElement('span'); thumb.className = 'atlas-text-type'; thumb.textContent = 'T';
      const copy = document.createElement('div'); copy.className = 'layer-copy'; const title = document.createElement('b'); title.textContent = l.text.replace(/\n/g, ' ') || '空文本'; const detail = document.createElement('small'); detail.textContent = `${fonts.get(l.font)?.label || '字体缺失'} · ${l.size}px · 可编辑`; copy.append(title, detail);
      const remove = document.createElement('button'); remove.className = 'layer-delete'; remove.setAttribute('aria-label', '删除文本图层'); remove.textContent = '×'; remove.onclick = e => { e.stopPropagation(); flushInput(); layers = layers.filter(x => x.id !== l.id); if (selected === l.id) selected = ''; panel.hidden = !own(); commit(); refresh(); };
      line.append(eye, thumb, copy, remove); row.append(line);
      if (l.id === selected) { const actions = document.createElement('div'); actions.className = 'layer-edit'; for (const [label, delta] of [['↑', 1], ['↓', -1]]) { const b = document.createElement('button'); b.textContent = label; b.setAttribute('aria-label', delta === 1 ? '文本图层上移' : '文本图层下移'); const i = layers.indexOf(l); b.disabled = i + delta < 0 || i + delta >= layers.length; b.onclick = e => { e.stopPropagation(); flushInput(); [layers[i], layers[i + delta]] = [layers[i + delta], layers[i]]; commit(); refresh(); }; actions.append(b); } const edit = document.createElement('button'); edit.textContent = '编辑文字'; edit.onclick = e => { e.stopPropagation(); selectText(l.id); }; actions.append(edit); row.append(actions); }
      row.addEventListener('click', e => { if (!e.target.closest('button')) selectText(l.id); }); row.addEventListener('keydown', e => { if (e.target === row && ['Enter', ' '].includes(e.key)) { e.preventDefault(); selectText(l.id); } }); textList.append(row);
    }
    ensureRows();
  }
  new MutationObserver(ensureRows).observe(q('#atlasLayers'), { childList: true });
  new MutationObserver(ensureRows).observe(q('#atlasLayerCount'), { childList: true });
  function properties() {
    const l = own(); if (!l) return;
    q('#atlasTextContent').value = l.text; q('#atlasTextFont').value = l.font; q('#atlasTextSize').value = l.size; q('#atlasTextLineHeight').value = l.lineHeight;
    q('#atlasTextColor').value = l.color; q('#atlasTextFit').checked = l.autoFit;
    q('#atlasTextBold').setAttribute('aria-pressed', String(l.bold)); panel.querySelectorAll('[data-text-align]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.textAlign === l.align)));
  }
  function refresh() { properties(); renderRows(); paint(); updateUndo(); }
  function positionPanel() {
    if(panel.hidden||editorManual)return;
    const bounds=area.getBoundingClientRect(),board=art.getBoundingClientRect(),l=own();if(!l)return;
    const width=Math.max(180,Math.min(320,bounds.width-96));panel.style.width=width+'px';
    panel.style.maxHeight=Math.max(150,Math.min(360,bounds.height-76,innerHeight-100))+'px';
    const height=panel.getBoundingClientRect().height;
    const center=board.left+(l.x+l.w/2)/documentInfo.width*board.width,bottom=board.top+(l.y+l.h)/documentInfo.height*board.height;
    panel.style.left=Math.max(bounds.left+12,Math.min(bounds.right-width-68,center-width/2))+'px';
    panel.style.top=Math.max(8,Math.min(innerHeight-height-12,Math.max(bounds.top+12,Math.min(bounds.bottom-height-58,bottom+16))))+'px';
  }
  function setParameters(open){q('#atlasTextParameters').hidden=!open;q('#atlasTextStyle').setAttribute('aria-expanded',String(open));positionPanel();}
  q('#atlasTextStyle').onclick=()=>setParameters(q('#atlasTextParameters').hidden);
  q('#atlasTextSave').onclick=async()=>{flushInput();try{await save();notify('文字已保存，可继续编辑');}catch{notify('文字保存失败，请重试');}};
  new ResizeObserver(positionPanel).observe(panel);
  new ResizeObserver(positionPanel).observe(area);
  new MutationObserver(()=>requestAnimationFrame(positionPanel)).observe(q('#canvasViewport'),{attributes:true,attributeFilter:['style']});
  async function enable() {
    if (!documentInfo || switching) { notify('设计图正在加载，请稍候'); return; }
    await window.AtlasLayers?.maskTools.use('select'); window.atlasLocalEditor?.close(); window.AtlasWorkspace?.stopMotion();
    if (state.cutMode) setCutMode(false); if (state.panMode) q('#panModeBtn').click();
    state.clean = false; art.classList.remove('clean'); q('#cleanBtn').classList.remove('active');
    drawing = true; selected = ''; textHistoryActive = true; panel.hidden = true; area.classList.add('atlas-text-drawing'); area.classList.remove('atlas-text-editing'); toolButton.setAttribute('aria-pressed', 'true'); toolButton.classList.add('active'); refresh();
    notify('文本工具：点击画布添加文字，或拖出文本框');
  }
  function disable() { flushInput(); drawing = false; gesture = null; area.classList.remove('atlas-text-drawing', 'atlas-text-editing'); toolButton.classList.remove('active'); toolButton.setAttribute('aria-pressed', 'false'); panel.hidden = true; selected = ''; paint(); renderRows(); }
  function selectText(id) {
    if(parameterLayer!==id){editorManual=false;parameterLayer=id;setParameters(false);}
    flushInput(); selected = id; drawing = false; textHistoryActive = true; area.classList.remove('atlas-text-drawing'); area.classList.add('atlas-text-editing');
    toolButton.setAttribute('aria-pressed', 'true'); toolButton.classList.add('active'); window.atlasLocalEditor?.close(); panel.hidden = false;
    refresh(); positionPanel(); window.AtlasWorkspace?.show('layers');
  }
  toolButton.onclick = () => enable().catch(e => notify(e.message));
  rail.addEventListener('click', e => { if (e.target.closest('button') !== toolButton && e.target.closest('button')) { disable(); releaseHistory(); } }, true);
  q('#atlasTextClose').onclick = q('#atlasTextDone').onclick = () => { flushInput(); panel.hidden = true; disable(); notify('文本图层已保留，点击图层可随时编辑'); };
  q('#atlasTextNew').onclick = () => enable().catch(e => notify(e.message)); q('#atlasTextUndo').onclick = () => undo(-1); q('#atlasTextRedo').onclick = () => undo(1);
  function change(fn) { flushInput(); const l = own(); if (!l) return; fn(l); commit(); refresh(); }
  q('#atlasTextBold').onclick = () => change(l => { l.bold = !l.bold; }); panel.querySelectorAll('[data-text-align]').forEach(b => { b.onclick = () => change(l => { l.align = b.dataset.textAlign; }); });
  const fields = { atlasTextContent: ['text', x => x.slice(0, 5000)], atlasTextFont: ['font', String], atlasTextSize: ['size', x => clamp(Number(x) || 4, 4, 1200)], atlasTextLineHeight: ['lineHeight', x => clamp(Number(x) || 1.2, .7, 3)], atlasTextColor: ['color', String], atlasTextFit: ['autoFit', Boolean] };
  for (const [id, [key, convert]] of Object.entries(fields)) {
    const el = q('#' + id); el.addEventListener('input', () => { const l = own(); if (!l) return; l[key] = convert(el.type === 'checkbox' ? el.checked : el.value); dirtyInput = true; paint(); renderRows(); scheduleSave(); });
    el.addEventListener('change', () => { flushInput(); if (id !== 'atlasTextContent') properties(); }); el.addEventListener('blur', flushInput);
  }
  function permitted(e) { return !e.isComposing && !e.repeat && !q('dialog[open],.modal.show') && !area.classList.contains('atlas-version-mode'); }
  window.addEventListener('keydown', e => {
    if (!permitted(e) || e.target.closest('textarea,input,select,[contenteditable=true]')) return;
    if (!e.ctrlKey && !e.metaKey && !e.altKey && e.key.toLowerCase() === 't') { e.preventDefault(); e.stopImmediatePropagation(); void enable().catch(error => notify(error.message)); }
    if (textHistoryActive && (e.ctrlKey || e.metaKey) && ['z', 'y'].includes(e.key.toLowerCase())) { e.preventDefault(); e.stopImmediatePropagation(); undo(e.shiftKey || e.key.toLowerCase() === 'y' ? 1 : -1); }
    if (own() && e.key === 'Delete') { e.preventDefault(); e.stopImmediatePropagation(); q('#atlasTextLayerList article.selected .layer-delete')?.click(); }
    if ((drawing || !panel.hidden) && e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); disable(); }
  }, true);
  for (const [id, delta] of [['undoBtn', -1], ['atlasLayerUndo', -1], ['redoBtn', 1], ['atlasLayerRedo', 1]]) q('#' + id).addEventListener('click', e => { if (textHistoryActive) { e.preventDefault(); e.stopImmediatePropagation(); undo(delta); } }, true);
  // 文本交互先于标定/蒙版/聚焦监听处理；中键、空格、Ctrl 平移继续交给原画布。
  window.addEventListener('pointerdown', e => {
    if (e.target.closest('#atlasTextPanel')) return;
    if (e.target.closest('.hotspot,.slot-card,#atlasLocalPanel')) { disable(); releaseHistory(); return; }
    if (!area.contains(e.target) || e.target.closest('button,input,select,textarea,#atlasSharedSidebar,.view-controls,.cutbar') || e.button !== 0 || e.ctrlKey || e.metaKey || state.spaceDown || state.panMode || area.classList.contains('atlas-version-mode') || !documentInfo || switching) return;
    const region = e.target.closest('.atlas-text-region'); if (!drawing && !region) return;
    const p = point(e), r = art.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) return;
    e.preventDefault(); e.stopImmediatePropagation(); flushInput(); window.AtlasWorkspace?.stopMotion();
    if (drawing) gesture = { kind: 'draw', start: p, end: p, pointer: e.pointerId };
    else { selectText(region.dataset.textId); gesture = { kind: e.target.dataset.corner ? 'resize' : 'move', corner: e.target.dataset.corner, start: p, before: clone(own()), id: selected, pointer: e.pointerId }; }
    area.setPointerCapture(e.pointerId);
  }, true);
  window.addEventListener('pointermove', e => {
    if (!gesture || e.pointerId !== gesture.pointer) return; e.preventDefault(); e.stopImmediatePropagation();
    const p = point(e), g = gesture;
    if (g.kind === 'draw') { g.end = p; drawRegions({ x: Math.min(p.x, g.start.x), y: Math.min(p.y, g.start.y), w: Math.abs(p.x - g.start.x), h: Math.abs(p.y - g.start.y) }); return; }
    const l = own(), b = g.before, dx = p.x - g.start.x, dy = p.y - g.start.y;
    if (g.kind === 'move') { l.x = b.x + dx; l.y = b.y + dy; }
    else {
      const x = g.corner.includes('w') ? clamp(b.x + dx, 0, b.x + b.w - 16) : b.x, y = g.corner.includes('n') ? clamp(b.y + dy, 0, b.y + b.h - 16) : b.y;
      const right = g.corner.includes('e') ? clamp(b.x + b.w + dx, b.x + 16, documentInfo.width) : b.x + b.w, bottom = g.corner.includes('s') ? clamp(b.y + b.h + dy, b.y + 16, documentInfo.height) : b.y + b.h;
      Object.assign(l, { x, y, w: right - x, h: bottom - y });
    }
    constrain(l); paint();
  }, true);
  function endGesture(cancel) {
    if (!gesture) return; const g = gesture; gesture = null; if (area.hasPointerCapture(g.pointer)) area.releasePointerCapture(g.pointer);
    if (cancel) { if (g.before) Object.assign(own(), g.before); paint(); return; }
    if (g.kind === 'draw') {
      let rect = { x: Math.round(Math.min(g.start.x, g.end.x)), y: Math.round(Math.min(g.start.y, g.end.y)), w: Math.round(Math.abs(g.end.x - g.start.x)), h: Math.round(Math.abs(g.end.y - g.start.y)) };
      const scale=art.getBoundingClientRect().width/documentInfo.width;
      if(Math.hypot(g.end.x-g.start.x,g.end.y-g.start.y)*scale<4)rect={x:Math.round(g.start.x),y:Math.round(g.start.y),w:Math.min(280,documentInfo.width),h:Math.min(90,documentInfo.height)};
      if (rect.w < 16 || rect.h < 16) { paint(); notify('请拖出至少 16 × 16 像素的文本框'); return; }
      const l = newLayer(rect); constrain(l); layers.push(l); selected = l.id; commit(); selectText(l.id); q('#atlasTextContent').focus({ preventScroll: true }); q('#atlasTextContent').select();
    } else { commit(); refresh(); positionPanel(); }
  }
  for (const type of ['pointerup', 'pointercancel']) window.addEventListener(type, e => { if (gesture && e.pointerId === gesture.pointer) { e.preventDefault(); e.stopImmediatePropagation(); endGesture(type === 'pointercancel'); } }, true);
  window.addEventListener('blur', () => endGesture(true));
  // 编辑器可拖动，沿用当前局部编辑器的浮动布局。
  panel.querySelector('header').addEventListener('pointerdown', e => {
    if (e.button || e.target.closest('button')) return; e.preventDefault();editorManual=true;
    const header = e.currentTarget, r = panel.getBoundingClientRect(), x = e.clientX, y = e.clientY; header.setPointerCapture(e.pointerId);
    const move = event => { panel.style.left = clamp(r.left + event.clientX - x, 8, innerWidth - r.width - 8) + 'px'; panel.style.top = clamp(r.top + event.clientY - y, 8, innerHeight - r.height - 8) + 'px'; };
    const end = () => { header.removeEventListener('pointermove', move); header.removeEventListener('pointerup', end); header.removeEventListener('pointercancel', end); };
    header.addEventListener('pointermove', move); header.addEventListener('pointerup', end); header.addEventListener('pointercancel', end);
  });
  function fontOptions() { const chosen = q('#atlasTextFont').value; q('#atlasTextFont').replaceChildren(); for (const font of fonts.values()) { const option = document.createElement('option'); option.value = font.id; option.textContent = font.label; q('#atlasTextFont').append(option); } if (fonts.has(chosen)) q('#atlasTextFont').value = chosen; }
  async function loadCustom(record) {
    if (!record || !/^custom-[a-z0-9-]+$/.test(record.id) || !/^data:[a-zA-Z0-9.+/-]*;base64,[A-Za-z0-9+/]*={0,2}$/.test(record.data) || record.data.length > 28 * 1024 * 1024) throw Error('字体文件无效');
    if (fonts.get(record.id)?.data === record.data) return;
    const family = 'AtlasText_' + record.id, face = new FontFace(family, `url("${record.data}")`); await face.load(); document.fonts.add(face); fonts.set(record.id, { ...record, family });
  }
  async function initFonts() {
    for (const [id, label, local] of [['yahei', '微软雅黑', 'Microsoft YaHei'], ['simsun', '宋体', 'SimSun'], ['simhei', '黑体', 'SimHei'], ['kaiti', '楷体', 'KaiTi'], ['fangsong', '仿宋', 'FangSong'], ['deng', '等线', 'DengXian'], ['arial', 'Arial（西文）', 'Arial'], ['georgia', 'Georgia（西文）', 'Georgia']]) {
      try { const family = 'AtlasText_' + id, face = new FontFace(family, `local("${local}")`); await face.load(); document.fonts.add(face); fonts.set(id, { id, label, family }); } catch { /* 不显示未安装的字体。 */ }
    }
    if (!fonts.size) fonts.set('system', { id: 'system', label: '系统字体', family: 'sans-serif' }); fontOptions();
  }
  q('#atlasTextImportFont').onclick = () => fontInput.click(); fontInput.onchange = async () => {
    const file = fontInput.files[0]; fontInput.value = ''; if (!file) return; if (file.size > 20 * 1024 * 1024) { notify('请使用小于20MB的字体'); return; }
    const idAtStart = docId, layerAtStart = selected;
    try { const data = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result); reader.onerror = reject; reader.readAsDataURL(file); }); const id = 'custom-' + crypto.randomUUID(); await loadCustom({ id, label: file.name.replace(/\.[^.]+$/, ''), data }); fontOptions(); if (docId === idAtStart && selected === layerAtStart && own()) change(l => { l.font = id; }); } catch { notify('字体加载失败，请使用有效的 TTF、OTF 或 WOFF 字体'); }
  };
  async function syncDocument() {
    const doc = host.getDocument(); if (!doc || doc.document_id === docId) return;
    flushInput(); if (docId) void save(); const token = ++epoch; switching = true; endGesture(true); disable(); docId = doc.document_id; documentInfo = doc; base = null; layers = []; selected = ''; history = []; index = -1; output.hidden = true; regions.replaceChildren(); renderRows();
    try {
      const original = new Image(); original.crossOrigin = 'use-credentials'; original.src = doc.base_url; await original.decode(); if (epoch !== token) return;
      const saved = await store(docId).catch(() => null); if (epoch !== token) return;
      if (saved) {
        if(saved.version!==2&&!(await store('legacy-replacement:'+doc.document_id)))await store('legacy-replacement:'+doc.document_id,saved);
        for (const font of saved.fonts || []) await loadCustom(font); if (epoch !== token) return;
        fontOptions(); layers = (saved.layers || []).map(textLayer); selected = '';
      }
      base = original; renderer.resize(doc.width, doc.height);if(epoch!==token)return; history = [snapshot()]; index = 0; switching = false; textHistoryActive = false; refresh();if(saved&&saved.version!==2)void save();
    } catch (error) { if (epoch === token) { switching = false; notify('文本演示加载失败：' + error.message); } }
  }
  document.addEventListener('atlas-document-changed', () => { void syncDocument(); });
  document.addEventListener('atlas-local-updated', () => { if (host.getDocument()?.document_id !== docId) void syncDocument(); else { repaint(); updateUndo(); } });
  document.addEventListener('slot-selected', () => { if (!drawing && !gesture) { disable(); releaseHistory(); } });
  image.addEventListener('load', repaint); new MutationObserver(repaint).observe(image, { attributes: true, attributeFilter: ['src'] });
  new MutationObserver(repaint).observe(area, { attributes: true, attributeFilter: ['class'] });
  q('#atlasLayers').addEventListener('input', () => { requestAnimationFrame(repaint); }); q('#atlasLayers').addEventListener('click', () => { requestAnimationFrame(repaint); });
  window.addEventListener('resize', () => { paint(); positionPanel(); });
  // 文本存在时原有导出入口合成实际图像图层和文本，继续使用原尺寸。
  q('#atlasExport').addEventListener('click', async e => {
    if (!layers.length) return; e.preventDefault(); e.stopImmediatePropagation(); flushInput();
    const atStart = docId, button = e.currentTarget; button.disabled = true;
    try {
      await window.AtlasLayers.flush(); await window.atlasLocalEditor.flushAll(); await save(); await document.fonts.ready;
      if (atStart !== docId) throw Error('文档已切换，请在对应文档导出'); await image.decode(); paint();
      const blob = await new Promise(resolve => output.toBlob(resolve, 'image/png')); if (!blob) throw Error('PNG编码失败');
      const url = URL.createObjectURL(blob), a = document.createElement('a'); a.href = url; a.download = (documentInfo.name || 'atlas') + '-添加文本.png'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 10000); notify('已导出原尺寸图片，文本图层继续保留可编辑');
    } catch (error) { notify(error.message); } finally { button.disabled = false; }
  }, true);
  window.addEventListener('beforeunload', () => { flushInput(); void save(); });
  async function init() {
    await initFonts();
    const ready = setInterval(() => { if (host.getDocument() && window.atlasLocalEditor?.getState()) { clearInterval(ready); void syncDocument().then(() => { window.AtlasTextDemo = Object.freeze({ snapshot: () => clone({ documentId: docId, layers, selected, drawing, switching, fonts: [...fonts.values()].map(({ id, label }) => ({ id, label })) }), flush: async () => { flushInput(); await save(); } }); }); } }, 100);
  }
  init().catch(error => notify(error.message));
})();
