import {LocalEditSidebar} from './local-edit-sidebar.js?v=editor-panels';

const $ = id => document.getElementById('localEdit' + id);
const LIMIT = 8;
const REFERENCE_LIMITS = {'minimax-image':14, 'qwen-image-2.1':1, zimage:0};
const COLORS = ['#48ceb5','#ffb658','#83a8ff','#ee86a3','#b5d761','#a896fb','#f38962','#69cede'];
const SELECTION_MOTION = {duration:280, easing:'cubic-bezier(.22, 1, .36, 1)'};
const FOCUS_MOTION = {...SELECTION_MOTION, duration:580};
const EDITOR_GAP = 13;
const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const byIndex = (list, index) => list[index] ?? list.at(-1);
const isBox = tool => tool === 'rect' || tool === 'ellipse';
const RESIZE_EDGES = {
  nw:'左上角', n:'上边', ne:'右上角', e:'右边', se:'右下角', s:'下边', sw:'左下角', w:'左边',
};

function focusProgress(progress) {
  // 先从时间反解贝塞尔曲线的 x，再计算同一点的 y。
  let low = 0, high = 1;
  for (let i = 0; i < 16; i++) {
    const t = (low + high) / 2, rest = 1 - t;
    const x = 3 * rest * rest * t * .22 + 3 * rest * t * t * .36 + t ** 3;
    if (x < progress) low = t;
    else high = t;
  }
  return 1 - (1 - (low + high) / 2) ** 3;
}

function resizeBounds(bounds, edge, dx, dy, width, height) {
  const minWidth = Math.min(4, bounds.right - bounds.left);
  const minHeight = Math.min(4, bounds.bottom - bounds.top);
  return {
    left:edge.includes('w') ? clamp(bounds.left+dx, 0, bounds.right-minWidth) : bounds.left,
    right:edge.includes('e') ? clamp(bounds.right+dx, bounds.left+minWidth, width) : bounds.right,
    top:edge.includes('n') ? clamp(bounds.top+dy, 0, bounds.bottom-minHeight) : bounds.top,
    bottom:edge.includes('s') ? clamp(bounds.bottom+dy, bounds.top+minHeight, height) : bounds.bottom,
  };
}

function moveBounds(bounds, dx, dy, width, height) {
  const x = clamp(dx, -bounds.left, width - bounds.right);
  const y = clamp(dy, -bounds.top, height - bounds.bottom);
  return {left:bounds.left+x, top:bounds.top+y, right:bounds.right+x, bottom:bounds.bottom+y};
}

function resizeOperations(operations, before, after, width, height) {
  if (Object.keys(before).every(key => before[key] === after[key])) return operations;
  const sx = (after.right-after.left) / (before.right-before.left);
  const sy = (after.bottom-after.top) / (before.bottom-before.top);
  const tx = after.left-before.left*sx;
  const ty = after.top-before.top*sy;
  return operations.map(operation => {
    const [x,y,left,top] = operation.transform || [1,1,0,0];
    // 画笔可能伸出原图，移动后保留最初被图像边界裁掉的部分。
    const clip = operation.clip || [-left/x, -top/y, width/x, height/y];
    return {...operation, clip, transform:[x*sx,y*sy,left*sx+tx,top*sy+ty]};
  });
}

function draw(context, operations, scale = 1) {
  context.save();
  context.scale(scale, scale);
  context.fillStyle = context.strokeStyle = '#fff';
  context.lineCap = context.lineJoin = 'round';
  for (const operation of operations) {
    const {tool, points, size, transform, clip} = operation;
    const [start] = points;
    const end = points.at(-1);
    context.save();
    if (transform) context.transform(transform[0], 0, 0, transform[1], transform[2], transform[3]);
    if (clip) {
      context.beginPath();
      context.rect(...clip);
      context.clip();
    }
    context.globalCompositeOperation = tool === 'erase' ? 'destination-out' : 'source-over';
    if (isBox(tool) || tool === 'lasso') {
      context.beginPath();
      if (tool === 'rect') context.rect(start.x, start.y, end.x - start.x, end.y - start.y);
      else if (tool === 'ellipse') {
        context.ellipse((start.x + end.x)/2, (start.y + end.y)/2,
          Math.abs(end.x - start.x)/2, Math.abs(end.y - start.y)/2, 0, 0, Math.PI*2);
      } else {
        context.moveTo(start.x, start.y);
        for (const point of points.slice(1)) context.lineTo(point.x, point.y);
        context.closePath();
      }
      context.fill();
      context.restore();
      continue;
    }
    context.beginPath();
    context.arc(start.x, start.y, size / 2, 0, Math.PI * 2);
    context.fill();
    context.lineWidth = size;
    context.beginPath();
    context.moveTo(start.x, start.y);
    for (const point of points.slice(1)) context.lineTo(point.x, point.y);
    context.stroke();
    context.restore();
  }
  context.restore();
}

function maskBounds(context, width, height, scale) {
  const pixels = context.getImageData(0, 0, width, height).data;
  let left = width, top = height, right = -1, bottom = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (!pixels[(y * width + x) * 4 + 3]) continue;
      left = Math.min(left, x);
      right = Math.max(right, x);
      top = Math.min(top, y);
      bottom = y;
    }
  }
  return right < 0 ? null : {left:left/scale, top:top/scale, right:(right+1)/scale, bottom:(bottom+1)/scale};
}

async function maskData(region, width, height) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d', {willReadFrequently:true});
  draw(context, region.ops);
  const pixels = context.getImageData(0, 0, width, height).data;
  if (!pixels.some((value, index) => (index & 3) === 3 && value > 0)) {
    canvas.width = canvas.height = 1;
    return '';
  }
  context.globalCompositeOperation = 'destination-over';
  context.fillStyle = '#000';
  context.fillRect(0, 0, width, height);
  const url = canvas.toDataURL('image/png');
  canvas.width = canvas.height = 1;
  return url;
}

export class LocalImageEditor {
  constructor({submit, onOpen, onResult, readReference, fetchVersions, composite, cancelJob}) {
    Object.assign(this, {submit, onOpen, onResult, readReference});
    this.dialog = $('Dialog');
    this.stage = $('Stage');
    this.stage.tabIndex = -1;
    this.stage.ariaLabel = '局部编辑画布';
    this.art = $('Art');
    this.image = $('Image');
    this.canvas = $('Mask');
    this.fade = $('Fade');
    this.scratch = document.createElement('canvas');
    this.scratchContext = this.scratch.getContext('2d', {willReadFrequently:true});
    this.outline = document.createElement('canvas');
    this.details = $('Details');
    this.connector = $('Connector');
    this.bounds = new WeakMap();
    this.reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    this.tools = [...this.dialog.querySelectorAll('[data-edit-tool]')];
    this.regions = [];
    this.undo = [];
    this.redo = [];
    this.active = null;
    this.jobId = '';
    this.result = null;
    this.towardResult = false;
    this.width = this.height = 0;
    this.view = {scale:1, x:0, y:0};
    this.viewFrame = 0;
    this.focusedRegion = null;
    this.tool = 'rect';
    this.sidebar = new LocalEditSidebar(this, {fetchVersions,composite,cancelJob});
    this.resizeOutline = document.createElement('div');
    this.resizeOutline.className = 'local-edit-resize-outline';
    this.resizeOutline.ariaHidden = 'true';
    this.handles = Object.entries(RESIZE_EDGES).map(([edge,label]) => {
      const handle = document.createElement('button');
      handle.type = 'button';
      handle.className = 'local-edit-resize-handle';
      handle.dataset.edge = edge;
      handle.title = handle.ariaLabel = '拖动' + label + '调整尺寸';
      handle.onkeydown = event => this.resizeByKey(event, edge);
      return handle;
    });
    $('Handles').append(this.resizeOutline, ...this.handles);
    $('Back').onclick = () => this.close();
    $('Run').onclick = () => this.run();
    $('Compare').onclick = () => {this.towardResult = !this.towardResult; this.showImage();};
    $('Continue').onclick = () => this.open(this.currentResult(), true);
    $('Add').onclick = () => {
      this.addRegion();
      if (['erase','pan','select','zoom'].includes(this.tool)) this.changeTool('rect');
      this.status('在画布上框选或涂抹修改范围');
    };
    $('Delete').onclick = () => this.deleteRegion(this.active);
    $('Delete').title = '移除此修改点（Del）';
    $('Delete').ariaKeyShortcuts = 'Delete';
    $('Fold').onclick = () => this.foldEditor();
    $('Undo').onclick = () => this.restore(this.undo, this.redo);
    $('Redo').onclick = () => this.restore(this.redo, this.undo);
    $('Prompt').oninput = () => {this.active.prompt = $('Prompt').value; this.renderRegions(); this.controls(); this.sidebar.render();};
    $('Feather').onchange = () => {this.active.feather = Number($('Feather').value);};
    $('Model').onchange = () => {this.render(); this.status(this.referenceIssue() || this.hint());};
    $('AddReference').onclick = () => $('Reference').click();
    $('Reference').onchange = () => this.addReferences();
    $('Fit').onclick = () => this.fit(true);
    $('Native').onclick = () => this.zoom(1);
    $('ZoomIn').onclick = () => this.zoom(this.view.scale * 1.25);
    $('ZoomOut').onclick = () => this.zoom(this.view.scale / 1.25);
    $('Brush').oninput = () => {$('BrushSize').textContent = $('Brush').value + ' px';};
    $('ShowMask').onchange = () => {this.drawOverlay(); this.positionEditor();};
    $('ShowNumbers').onchange = () => this.drawOverlay();
    this.tools.forEach(button => {button.onclick = () => this.changeTool(button.dataset.editTool);});
    this.dialog.addEventListener('cancel', event => {
      event.preventDefault();
      if (this.gesture?.transform) {
        const {id} = this.gesture;
        this.endGesture({pointerId:id}, false);
        if (this.stage.hasPointerCapture(id)) this.stage.releasePointerCapture(id);
        return;
      }
      if (!this.details.hidden) this.foldEditor();
      else this.close();
    });
    this.dialog.addEventListener('keydown', event => this.keydown(event));
    this.stage.addEventListener('wheel', event => {
      if (this.details.contains(event.target)) return;
      event.preventDefault();
      this.zoom(this.view.scale * (event.deltaY < 0 ? 1.18 : 1 / 1.18), event);
    }, {passive:false});
    this.stage.addEventListener('pointerdown', event => this.beginGesture(event));
    this.stage.addEventListener('pointermove', event => this.moveGesture(event));
    this.stage.addEventListener('pointerup', event => {
      const transforming = Boolean(this.gesture?.transform);
      this.endGesture(event, true);
      if (!transforming && !this.sidebar.pinned && this.sidebar.pane && event.button === 0
        && !event.target.closest('button, #localEditDetails')) this.sidebar.showPane(null);
    });
    this.stage.addEventListener('pointercancel', event => this.endGesture(event, false));
    this.stage.addEventListener('lostpointercapture', event => this.endGesture(event, false));
    const resizeObserver = new ResizeObserver(entries => {
      if (!this.dialog.open || !this.width) return;
      if (this.focusedRegion) {
        this.focusRegion();
        return;
      }
      if (!entries.some(entry => entry.target === this.stage)) return;
      if (this.fitting) this.fit();
      else this.position();
      if (!this.gesture) this.positionEditor(true);
    });
    resizeObserver.observe(this.stage);
    resizeObserver.observe(this.details);
  }

  open(image, newDraft = false) {
    if (!image) return;
    if (newDraft || this.source?.id !== image.id || this.source?.url !== image.url) {
      this.clearRegionFocus();
      this.session = Symbol();
      this.source = image;
      this.result = null;
      this.review = null;
      this.towardResult = false;
      this.jobId = '';
      this.busy = this.saving = this.uploading = false;
      this.regions = [];
      this.active = null;
      this.undo = [];
      this.redo = [];
      this.width = this.height = 0;
      this.gesture = null;
      this.sidebar.reset();
      this.addRegion(false);
      this.changeTool('rect');
      $('ShowMask').checked = true;
      $('ShowNumbers').checked = true;
      this.status(this.hint());
    }
    if (!this.dialog.open) {
      this.dialog.showModal();
      this.onOpen(true);
    }
    this.showImage();
    this.render();
  }

  close() {
    if (!this.dialog.open || this.saving) return;
    this.clearRegionFocus();
    this.gesture = null;
    this.stage.classList.remove('is-moving-region');
    this.dialog.close();
    this.onOpen(false);
  }

  currentResult() { return this.review || this.result; }

  reviewVersion(item) {
    if (this.busy || this.saving) return;
    this.sidebar.clearPreview();
    this.review = item;
    this.towardResult = Boolean(this.currentResult());
    this.showImage();
    this.render();
  }

  showImage() {
    const result = this.currentResult();
    const item = this.towardResult && result ? result : result ? this.sidebar.baseFor(result) : this.source;
    const url = this.towardResult && this.sidebar.preview ? this.sidebar.preview : item.url;
    $('Compare').ariaPressed = String(!this.towardResult);
    $('Compare').textContent = this.towardResult ? '查看原图' : '查看结果';
    $('Compare').hidden = $('Continue').hidden = !result;
    if (this.image.getAttribute('src') !== url || !this.width) {
      const session = this.session;
      this.image.hidden = true;
      this.image.onload = () => {
        if (session !== this.session) return;
        const {naturalWidth:width, naturalHeight:height} = this.image;
        if (width !== this.width || height !== this.height) {
          Object.assign(this, {width,height});
          this.previewRatio = Math.min(1, 1200 / Math.max(width,height));
          this.scratch.width = this.canvas.width = Math.max(1, Math.round(width * this.previewRatio));
          this.scratch.height = this.canvas.height = Math.max(1, Math.round(height * this.previewRatio));
          this.fade.width = this.outline.width = this.canvas.width;
          this.fade.height = this.outline.height = this.canvas.height;
          this.fit();
        }
        this.image.hidden = false;
        $('Size').textContent = width + ' × ' + height;
        this.render();
      };
      this.image.onerror = () => this.status('原图或结果加载失败，请返回工作台重试', true);
      if (this.image.getAttribute('src') === url && this.image.complete && this.image.naturalWidth) this.image.onload();
      else this.image.src = url;
    } else if (this.fitting) this.fit();
    this.drawOverlay();
  }

  hint() {
    return '轻点选区聚焦，拖动选区移动，拖动边角调整尺寸。Del 删除选区，滚轮缩放，中键平移画布。';
  }

  status(text, error = false) {
    $('Status').textContent = text;
    $('Status').dataset.error = String(error);
  }

  changeTool(tool) {
    this.tool = tool;
    this.stage.dataset.tool = tool;
    for (const button of this.tools) button.ariaPressed = String(button.dataset.editTool === tool);
  }

  snapshot() {
    return {regions:this.regions.map(region => ({...region, references:[...region.references]})), index:this.regions.indexOf(this.active)};
  }

  remember() {
    if (this.undo.length >= 40) this.undo.shift();
    this.undo.push(this.snapshot());
    this.redo.length = 0;
  }

  restore(from, to) {
    if (!from.length || this.locked() || this.gesture) return;
    to.push(this.snapshot());
    const snapshot = from.pop();
    this.regions = snapshot.regions;
    this.active = this.regions[snapshot.index];
    this.animateSelection(() => this.render(true));
  }

  addRegion(record = true) {
    if (this.regions.length >= LIMIT) return;
    if (record) this.remember();
    this.active = {prompt:'', feather:2, references:[], ops:[], enabled:true, opacity:100};
    this.regions.push(this.active);
    this.editorOpen = true;
    this.render();
  }

  select(region) {
    if (this.gesture) return;
    this.active = region;
    if (region.enabled === false) {
      this.status('此图层已隐藏，可在图层面板重新显示');
    }
    this.editorOpen = true;
    const focus = !this.currentResult() && region.enabled !== false && Boolean(this.bounds.get(region.ops));
    if (focus) {
      this.focusedRegion = region;
      this.stage.classList.add('is-region-focused');
    }
    this.animateSelection(() => this.render(!focus), focus);
    if (focus) this.focusRegion();
    this.stage.focus({preventScroll:true});
  }

  deleteRegion(region) {
    const index = this.regions.indexOf(region);
    if (index === -1 || this.locked()) return;
    this.remember();
    this.regions.splice(index, 1);
    if (region === this.active) {
      this.active = byIndex(this.regions, index);
      this.editorOpen = Boolean(this.active);
    }
    this.animateSelection(() => this.render(true));
    this.status(this.referenceIssue() || '已移除修改点，可撤销。');
  }

  foldEditor() {
    this.clearRegionFocus();
    this.editorOpen = false;
    this.positionEditor();
    const index = this.regions.indexOf(this.active);
    $('Regions').children[index]?.querySelector('button')?.focus({preventScroll:true});
  }

  motionReduced() {
    return this.reducedMotion.matches || globalThis.WorkbenchMotion?.reduced();
  }

  animateSelection(update, focus = false) {
    const previous = focus || this.details.hidden ? null : this.details.getBoundingClientRect();
    this.canvas.getAnimations().forEach(animation => animation.cancel());
    this.fade.getAnimations().forEach(animation => animation.cancel());
    this.details.getAnimations().forEach(animation => animation.cancel());
    this.connector.getAnimations().forEach(animation => animation.cancel());
    this.fade.hidden = true;
    if (this.motionReduced() || !this.dialog.open) {
      update();
      return;
    }
    const fading = !this.canvas.hidden && this.width > 0;
    if (fading) {
      const context = this.fade.getContext('2d');
      context.clearRect(0, 0, this.fade.width, this.fade.height);
      context.drawImage(this.canvas, 0, 0);
      this.fade.hidden = false;
    }
    update();
    const motion = focus ? FOCUS_MOTION : SELECTION_MOTION;
    if (fading) {
      const animation = this.fade.animate([{opacity:1},{opacity:0}], motion);
      animation.onfinish = () => {this.fade.hidden = true;};
      this.canvas.animate([{opacity:.20},{opacity:1}], motion);
    } else if (!this.canvas.hidden) {
      this.canvas.animate([{opacity:.35},{opacity:1}], motion);
    }
    if (this.details.hidden) return;
    if (!focus) {
      const current = this.details.getBoundingClientRect();
      const x = previous ? previous.left - current.left : 0;
      const y = previous ? previous.top - current.top : -7;
      this.details.animate(
        [{transform:`translate(${x}px,${y}px)`,opacity:previous?1:0},{transform:'translate(0,0)',opacity:1}],
        motion,
      );
    }
    if (!this.connector.hasAttribute('hidden')) {
      this.connector.animate([{opacity:0},{opacity:1}], motion);
    }
  }

  referenceIssue() {
    const limit = REFERENCE_LIMITS[$('Model').value];
    const index = this.regions.findIndex(region =>
      region.enabled !== false && region.opacity > 0 && region.references.length > limit);
    return index < 0 ? '' : `当前模型每个修改点最多支持 ${limit} 张额外参考图，请调整修改点 ${index + 1} 的参考图，或切回 MiniMax Image。`;
  }

  async addReferences() {
    const files = [...$('Reference').files];
    $('Reference').value = '';
    if (!files.length || this.locked()) return;
    const region = this.active;
    const session = this.session;
    const limit = REFERENCE_LIMITS[$('Model').value];
    if (region.references.length + files.length > limit) {
      this.status(`此模型每个修改点最多支持 ${limit} 张额外参考图`, true);
      return;
    }
    this.uploading = true;
    this.controls();
    try {
      const references = [];
      for (const file of files) references.push({name:file.name, url:await this.readReference(file)});
      if (session !== this.session) return;
      this.remember();
      region.references.push(...references);
      this.status(this.hint());
    } catch (error) {
      if (session === this.session) this.status(error.message, true);
    } finally {
      if (session === this.session) {this.uploading = false; this.render(true);}
    }
  }

  locked() { return this.busy || this.saving || this.uploading || Boolean(this.currentResult()); }

  enabledRegions() { return this.regions.filter(region => region.enabled !== false && region.opacity > 0); }

  controls() {
    const locked = this.locked();
    if (locked) $('Handles').hidden = true;
    const visible = this.enabledRegions();
    $('Add').disabled = locked || this.regions.length >= LIMIT;
    $('Undo').disabled = locked || !this.undo.length;
    $('Redo').disabled = locked || !this.redo.length;
    $('Run').disabled = !this.width || locked || !visible.length || Boolean(this.referenceIssue())
      || visible.some(region => !region.ops.length || !region.prompt.trim()
        || this.bounds.get(region.ops) === null);
    $('Back').disabled = Boolean(this.saving);
    $('Model').disabled = locked;
    $('Prompt').disabled = $('Feather').disabled = $('Delete').disabled = locked;
    const limit = REFERENCE_LIMITS[$('Model').value];
    $('AddReference').disabled = locked || !this.active || this.active.references.length >= limit;
    $('AddReference').textContent = limit ? `添加参考图 ${this.active?.references.length || 0}/${limit}` : '当前模型仅使用原图';
    for (const button of this.tools) button.disabled = locked && !['pan','zoom','select'].includes(button.dataset.editTool);
    for (const button of $('References').querySelectorAll('button')) button.disabled = locked;
    for (const button of $('Regions').querySelectorAll('[data-remove-unmarked]')) button.disabled = locked;
  }

  renderRegions() {
    $('Count').textContent = `${this.regions.length}/${LIMIT}`;
    $('Regions').replaceChildren(...this.regions.map((region, index) => {
      const row = document.createElement('div');
      const button = document.createElement('button');
      const number = document.createElement('span');
      const label = document.createElement('span');
      const unmarked = !region.ops.length || this.bounds.get(region.ops) === null;
      row.className = 'local-edit-region-row';
      button.type = 'button';
      button.ariaPressed = String(region === this.active);
      number.textContent = String(index + 1);
      number.className = 'local-edit-region-number';
      label.textContent = unmarked ? '待标定范围' : (region.prompt.trim() || '填写修改要求');
      button.append(number, label);
      button.onclick = () => this.select(region);
      row.append(button);
      if (unmarked) {
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.dataset.removeUnmarked = '';
        remove.ariaLabel = `移除待标定的修改点 ${index + 1}`;
        remove.textContent = '×';
        remove.onclick = () => this.deleteRegion(region);
        row.append(remove);
      }
      return row;
    }));
  }

  render(reveal = false) {
    this.drawOverlay();
    if (this.focusedRegion && (this.focusedRegion !== this.active || this.active.enabled === false
      || !this.bounds.get(this.active.ops) || this.currentResult())) this.clearRegionFocus();
    this.renderRegions();
    if (this.active) {
      const region = this.active;
      $('PromptLabel').textContent = '修改点 ' + (this.regions.indexOf(region) + 1) + ' 的修改要求';
      if ($('Prompt').value !== region.prompt) $('Prompt').value = region.prompt;
      $('Feather').value = region.feather;
      $('References').replaceChildren(...region.references.map((reference, index) => {
        const card = document.createElement('div');
        const image = document.createElement('img');
        const number = document.createElement('span');
        const remove = document.createElement('button');
        card.className = 'local-edit-reference';
        card.title = reference.name;
        image.src = reference.url;
        image.alt = reference.name;
        number.textContent = String(index + 1);
        remove.type = 'button';
        remove.ariaLabel = '移除参考图 ' + (index + 1);
        remove.textContent = '×';
        remove.onclick = () => {this.remember(); region.references.splice(index, 1); this.render(); this.status(this.referenceIssue() || this.hint());};
        card.append(image,number,remove);
        return card;
      }));
    }
    this.controls();
    this.positionEditor(reveal && !this.focusedRegion);
    this.sidebar.render();
  }

  fit(animate = false) {
    if (!this.width || this.gesture) return;
    const wasFocused = Boolean(this.focusedRegion);
    this.clearRegionFocus();
    this.fitting = true;
    const width = Math.max(1, this.stage.clientWidth - 28);
    const height = Math.max(1, this.stage.clientHeight - 28);
    const target = {scale:Math.min(1, width / this.width, height / this.height), x:0, y:0};
    this.applyView(target, animate && wasFocused);
  }

  clearRegionFocus() {
    cancelAnimationFrame(this.viewFrame);
    this.viewFrame = 0;
    this.focusedRegion = null;
    this.stage.classList.remove('is-region-focused');
  }

  focusRegion() {
    const bounds = this.bounds.get(this.focusedRegion.ops);
    const {clientWidth:width, clientHeight:height} = this.stage;
    const reserve = this.details.offsetHeight + EDITOR_GAP;
    const regionWidth = bounds.right - bounds.left, regionHeight = bounds.bottom - bounds.top;
    // 与重构视界一样，水平居中，纵向一起容纳选区和下方的编辑框。
    const paddingX = Math.min(32, width * .08);
    const paddingY = Math.min(32, height * .06);
    const scale = Math.min(8, (width - 2 * paddingX) / regionWidth,
      Math.max(1, height - 2 * paddingY - reserve) / regionHeight) * .92;
    this.fitting = false;
    this.applyView({scale,
      x: (this.width - bounds.left - bounds.right) * scale / 2,
      y: (this.height - bounds.top - bounds.bottom) * scale / 2 - reserve / 2,
    }, true);
  }

  applyView(target, animate) {
    cancelAnimationFrame(this.viewFrame);
    this.viewFrame = 0;
    const from = this.view;
    if (!animate || this.motionReduced() || Object.keys(target).every(key => Math.abs(target[key] - from[key]) < .001)) {
      this.view = target;
      this.position();
      return;
    }
    const start = performance.now();
    const tick = now => {
      const progress = (now - start) / FOCUS_MOTION.duration;
      if (progress >= 1 || this.motionReduced()) {
        this.viewFrame = 0;
        this.view = target;
      } else {
        const t = focusProgress(Math.max(0, progress));
        this.view = {
          scale:from.scale + (target.scale - from.scale) * t,
          x:from.x + (target.x - from.x) * t,
          y:from.y + (target.y - from.y) * t,
        };
        this.viewFrame = requestAnimationFrame(tick);
      }
      this.position();
    };
    this.viewFrame = requestAnimationFrame(tick);
  }

  position() {
    const {scale,x,y} = this.view;
    const width = this.width * scale, height = this.height * scale;
    Object.assign(this.art.style, {
      width:width + 'px', height:height + 'px',
      transform:`translate(${x - width/2}px, ${y - height/2}px)`,
    });
    $('Scale').textContent = Math.round(scale * 100) + '%';
    this.positionActiveMarker();
    this.positionEditor();
  }

  positionEditor(reveal = false) {
    const bounds = this.bounds.get(this.active?.ops);
    const manipulating = Boolean(this.gesture?.operation || this.gesture?.transform?.started);
    this.details.hidden = !bounds || this.active.enabled === false || !this.editorOpen || Boolean(this.currentResult());
    this.details.classList.toggle('is-drawing', manipulating);
    this.connector.setAttribute('hidden', '');
    if (this.details.hidden || manipulating) return;
    const {scale,x,y} = this.view;
    const {clientWidth:width,clientHeight:height} = this.stage;
    const margin = 10, gap = EDITOR_GAP;
    const panelWidth = this.details.offsetWidth;
    const panelHeight = this.details.offsetHeight;
    const mid = width/2 + x + ((bounds.left + bounds.right)/2 - this.width/2)*scale;
    const top = height/2 + y + (bounds.top - this.height/2)*scale;
    const bottom = height/2 + y + (bounds.bottom - this.height/2)*scale;
    if (reveal) {
      const maxBottom = height - panelHeight - gap - margin;
      const dx = clamp(mid, margin, width-margin) - mid;
      const dy = maxBottom > margin ? clamp(bottom, margin, maxBottom) - bottom : 0;
      if (dx || dy) {
        this.fitting = false;
        this.view.x += dx;
        this.view.y += dy;
        this.position();
        return;
      }
    }
    const above = bottom+gap+panelHeight > height-margin && top-gap-panelHeight >= margin;
    const left = clamp(mid-panelWidth/2, margin, width-panelWidth-margin);
    const panelTop = clamp(above ? top-gap-panelHeight : bottom+gap, margin, height-panelHeight-margin);
    const color = COLORS[this.regions.indexOf(this.active)];
    this.details.style.setProperty('--local-selection', color);
    this.details.style.left = left+'px';
    this.details.style.top = panelTop+'px';
    const from = clamp(mid, margin, width-margin);
    const to = clamp(mid, left+20, left+panelWidth-20);
    const start = clamp(above ? top : bottom, margin, height-margin);
    const end = above ? panelTop+panelHeight : panelTop;
    const curve = (start+end)/2;
    this.connector.style.setProperty('--local-selection', color);
    this.connector.querySelector('path').setAttribute('d', `M ${from} ${start} C ${from} ${curve}, ${to} ${curve}, ${to} ${end}`);
    this.connector.toggleAttribute('hidden', above ? end >= start : end <= start);
  }

  zoom(scale, event) {
    if (!this.width || this.gesture) return;
    this.clearRegionFocus();
    scale = clamp(scale, .02, 8);
    const box = this.stage.getBoundingClientRect();
    const x = event ? event.clientX - box.left - box.width / 2 : 0;
    const y = event ? event.clientY - box.top - box.height / 2 : 0;
    this.fitting = false;
    this.view = {scale, x:x + (this.view.x - x) * scale / this.view.scale, y:y + (this.view.y - y) * scale / this.view.scale};
    this.position();
  }

  drawOverlay() {
    const layer = $('Labels');
    const show = this.width && !this.currentResult();
    this.canvas.hidden = !show || !$('ShowMask').checked;
    layer.hidden = !show || !$('ShowNumbers').checked;
    $('Handles').hidden = true;
    if (!show) {
      this.fade.hidden = true;
      return;
    }
    const context = this.canvas.getContext('2d');
    const scratch = this.scratchContext;
    const {width,height} = this.canvas;
    const transform = this.gesture?.transform;
    context.clearRect(0, 0, width, height);
    const order = this.active ? [this.active,...this.regions.filter(region => region !== this.active)] : this.regions;
    for (const region of order) {
      const active = region === this.active;
      const operation = active ? this.gesture?.operation : null;
      const preview = transform?.region === region ? transform : null;
      const ops = preview?.operations || (operation ? [...region.ops, operation] : region.ops);
      if (!ops.length) continue;
      scratch.clearRect(0, 0, width, height);
      draw(scratch, ops, this.previewRatio);
      if (!preview && !operation && !this.bounds.has(ops)) this.bounds.set(ops, maskBounds(scratch, width, height, this.previewRatio));
      if (region.enabled === false) continue;
      const drawing = operation && (!isBox(operation.tool) || operation.points.length > 1);
      if (active && (drawing || this.bounds.get(region.ops))) {
        context.fillStyle = 'rgba(8, 12, 15, .49)';
        context.fillRect(0, 0, width, height);
        context.globalCompositeOperation = 'destination-out';
        context.drawImage(this.scratch, 0, 0);
        context.globalCompositeOperation = 'source-over';
      }
      const color = COLORS[this.regions.indexOf(region)];
      if (active && !operation) this.drawContour(context, color, width, height);
      scratch.save();
      scratch.globalCompositeOperation = 'source-in';
      scratch.fillStyle = color;
      scratch.fillRect(0, 0, width, height);
      scratch.restore();
      context.globalAlpha = active ? .11 : .25;
      context.drawImage(this.scratch, 0, 0);
      context.globalAlpha = 1;
    }
    if (this.gesture?.operation) return;
    const markers = this.regions.flatMap((region, index) => {
      const bounds = transform?.region === region ? transform.target : this.bounds.get(region.ops);
      if (!bounds || region.enabled === false) return [];
      const button = document.createElement('button');
      button.type = 'button';
      button.ariaPressed = String(region === this.active);
      button.ariaLabel = '选择修改点 ' + (index + 1);
      button.textContent = String(index + 1);
      button.style.left = (bounds.left / this.width * 100) + '%';
      button.style.top = (bounds.top / this.height * 100) + '%';
      button.style.setProperty('--local-selection', COLORS[index]);
      button.onclick = () => this.select(region);
      if (!this.locked()) {
        button.title = '轻点聚焦 · 拖动移动';
        button.onpointerdown = event => {
          if (event.button === 0 && !event.ctrlKey && !this.gesture) this.beginTransform(event, region);
        };
      }
      return [button];
    });
    layer.replaceChildren(...markers);
    this.drawHandles();
    this.positionActiveMarker();
  }

  positionActiveMarker() {
    const marker = $('Labels').querySelector('[aria-pressed="true"]');
    if (!marker || $('Handles').hidden) return;
    const transform = this.gesture?.transform;
    const bounds = transform?.started ? transform.target : this.bounds.get(this.active?.ops);
    if (!bounds) return;
    const {left, right, top, bottom} = bounds;
    const {scale, x} = this.view;
    const compact = (right-left)*scale < 64 || (bottom-top)*scale < 64;
    const stageWidth = this.stage.clientWidth;
    const roomOnRight = stageWidth/2 - x - (right-this.width/2)*scale;
    // 小选区把编号移到手柄旁边，避免编号与缩放手柄争抢同一个触点。
    const markerX = compact && roomOnRight >= 42 ? right : left;
    const markerY = compact ? (top+bottom)/2 : top;
    marker.style.left = markerX/this.width*100 + '%';
    marker.style.top = markerY/this.height*100 + '%';
    marker.style.transform = compact ? (markerX === right ? 'translate(14px, -50%)' : 'translate(calc(-100% - 14px), -50%)')
      : 'translate(14px, 14px)';
  }

  drawHandles() {
    const transform = this.gesture?.transform;
    const bounds = transform && transform.region === this.active ? transform.target : this.bounds.get(this.active?.ops);
    if (!bounds || this.active.enabled === false || this.locked() || !$('ShowMask').checked) return;
    const {left,right,top,bottom} = bounds;
    const color = COLORS[this.regions.indexOf(this.active)];
    const x = value => value/this.width*100 + '%';
    const y = value => value/this.height*100 + '%';
    $('Handles').hidden = false;
    $('Handles').style.setProperty('--local-selection',color);
    Object.assign(this.resizeOutline.style, {left:x(left),top:y(top),width:x(right-left),height:y(bottom-top)});
    for (const handle of this.handles) {
      const edge = handle.dataset.edge;
      handle.style.left = x(edge.includes('w') ? left : edge.includes('e') ? right : (left+right)/2);
      handle.style.top = y(edge.includes('n') ? top : edge.includes('s') ? bottom : (top+bottom)/2);
    }
  }

  resizeByKey(event, edge) {
    const bounds = this.bounds.get(this.active?.ops);
    const offsets = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
    const direction = offsets[event.key];
    if (!bounds || !direction || this.locked() || this.gesture) return;
    event.preventDefault();
    event.stopPropagation();
    const step = event.shiftKey ? 10 : 1;
    const target = resizeBounds(bounds, edge, direction[0]*step, direction[1]*step, this.width, this.height);
    this.commitResize(resizeOperations(this.active.ops, bounds, target, this.width, this.height));
  }

  commitResize(operations, moving = false) {
    if (operations === this.active.ops) return false;
    this.remember();
    this.active.ops = operations;
    this.editorOpen = true;
    this.status(this.referenceIssue() || (moving ? '已移动选区' : '已调整选区尺寸'));
    this.render(!moving);
    return true;
  }

  drawContour(context, color, width, height) {
    const outline = this.outline.getContext('2d');
    outline.clearRect(0, 0, width, height);
    outline.save();
    for (const [x,y] of [[-1,-1],[0,-1],[1,-1],[-1,0],[1,0],[-1,1],[0,1],[1,1]]) {
      outline.drawImage(this.scratch, x*2, y*2);
    }
    outline.globalCompositeOperation = 'destination-out';
    outline.drawImage(this.scratch, 0, 0);
    outline.globalCompositeOperation = 'source-in';
    outline.fillStyle = color;
    outline.fillRect(0, 0, width, height);
    outline.restore();
    context.drawImage(this.outline, 0, 0);
  }

  regionAt(point) {
    const {x,y} = point;
    const {width,height} = this.scratch;
    const context = this.scratchContext;
    for (const region of [...this.regions].reverse()) {
      if (region.enabled === false) continue;
      const bounds = this.bounds.get(region.ops);
      if (!bounds || x < bounds.left || x >= bounds.right || y < bounds.top || y >= bounds.bottom) continue;
      context.clearRect(0, 0, width, height);
      draw(context, region.ops, this.previewRatio);
      if (context.getImageData(Math.floor(x*this.previewRatio), Math.floor(y*this.previewRatio), 1, 1).data[3]) return region;
    }
    return null;
  }

  point(event) {
    const box = this.art.getBoundingClientRect();
    return {x:clamp((event.clientX - box.left) / this.view.scale, 0, this.width),
      y:clamp((event.clientY - box.top) / this.view.scale, 0, this.height)};
  }

  beginGesture(event) {
    if (!this.width || this.gesture || ![0,1].includes(event.button)) return;
    const handle = event.target.closest('.local-edit-resize-handle');
    if (handle && event.button === 0 && !event.ctrlKey && !this.locked()) {
      this.beginTransform(event, this.active, handle.dataset.edge);
      return;
    }
    if (!handle && event.target.closest('button, #localEditDetails')) return;
    if (this.tool === 'zoom' && event.button === 0 && !event.ctrlKey) {
      event.preventDefault();
      this.zoom(this.view.scale * (event.altKey ? .8 : 1.25), event);
      return;
    }
    const pan = this.tool === 'pan' || event.button === 1 || event.ctrlKey;
    if (pan) {
      this.clearRegionFocus();
      this.fitting = false;
      this.gesture = {id:event.pointerId, x:event.clientX - this.view.x, y:event.clientY - this.view.y};
    }
    else {
      if (this.locked() || !this.art.contains(event.target)) return;
      const first = this.point(event);
      const canMove = this.tool === 'select' || (this.bounds.get(this.active?.ops) && $('ShowMask').checked
        && (isBox(this.tool) || this.tool === 'lasso'));
      const selected = canMove ? this.regionAt(first) : null;
      if (selected) {this.beginTransform(event, selected); return;}
      if (this.tool === 'select') return;
      this.clearRegionFocus();
      if (!this.active) this.addRegion(false);
      if (this.tool === 'erase' && !this.active.ops.length) return;
      $('ShowMask').checked = true;
      this.gesture = {id:event.pointerId, operation:{tool:this.tool, points:[first], size:Number($('Brush').value)}};
    }
    event.preventDefault();
    this.stage.setPointerCapture(event.pointerId);
    this.drawOverlay();
    this.positionEditor();
  }

  beginTransform(event, region, edge) {
    if (this.locked() || this.gesture) return;
    const before = this.bounds.get(region?.ops);
    if (!before) return;
    this.clearRegionFocus();
    this.fitting = false;
    this.gesture = {id:event.pointerId, transform:{region, edge, before, target:before, operations:region.ops,
      x:event.clientX, y:event.clientY, started:Boolean(edge)}};
    event.preventDefault();
    this.stage.focus({preventScroll:true});
    this.stage.setPointerCapture(event.pointerId);
    this.positionEditor();
  }

  moveGesture(event) {
    if (this.gesture?.id !== event.pointerId) return;
    const {operation,transform,x,y} = this.gesture;
    if (transform) {
      const dx = event.clientX - transform.x, dy = event.clientY - transform.y;
      if (!transform.started) {
        if (Math.hypot(dx, dy) < 4) return;
        transform.started = true;
        this.active = transform.region;
        this.stage.classList.add('is-moving-region');
        this.positionEditor();
      }
      const {region, edge, before} = transform;
      const {scale} = this.view;
      transform.target = edge ? resizeBounds(before, edge, dx/scale, dy/scale, this.width, this.height)
        : moveBounds(before, dx/scale, dy/scale, this.width, this.height);
      transform.operations = resizeOperations(region.ops, before, transform.target, this.width, this.height);
      this.drawOverlay();
      return;
    }
    if (!operation) {
      this.fitting = false;
      Object.assign(this.view, {x:event.clientX - x, y:event.clientY - y});
      this.position();
      return;
    }
    const next = this.point(event);
    if (isBox(operation.tool)) operation.points[1] = next;
    else {
      const last = operation.points.at(-1);
      if (Math.hypot(next.x-last.x, next.y-last.y) >= 1) operation.points.push(next);
    }
    this.drawOverlay();
  }

  endGesture(event, commit) {
    if (this.gesture?.id !== event.pointerId) return;
    if (commit && (this.gesture.operation || this.gesture.transform)) this.moveGesture(event);
    const {operation,transform} = this.gesture;
    this.gesture = null;
    if (transform) {
      this.stage.classList.remove('is-moving-region');
      if (commit && !transform.started) {this.select(transform.region); return;}
      if (commit && this.commitResize(transform.operations, !transform.edge)) return;
    }
    if (operation && commit) {
      const [first] = operation.points;
      const last = operation.points.at(-1);
      if (operation.points.every(point => Math.hypot(point.x-first.x, point.y-first.y)*this.view.scale < 4)) {
        const region = this.regionAt(first);
        if (region && (region !== this.active || isBox(operation.tool) || operation.tool === 'lasso')) {
          this.select(region);
          return;
        }
      }
      const valid = isBox(operation.tool) ? Math.abs(first.x-last.x) >= 2 && Math.abs(first.y-last.y) >= 2
        : operation.tool === 'lasso' ? operation.points.length >= 3 : true;
      if (valid) {
        this.remember();
        this.active.ops = [...this.active.ops, operation];
        this.editorOpen = true;
        this.status(this.referenceIssue() || '填写当前修改点的要求，或继续添加修改点');
        this.animateSelection(() => this.render(true));
        if ((isBox(operation.tool) || operation.tool === 'lasso') && event.pointerType !== 'touch') $('Prompt').focus({preventScroll:true});
        return;
      }
      const selected = this.regionAt(first);
      if (selected) {this.select(selected); return;}
    }
    this.render();
  }

  keydown(event) {
    event.stopPropagation();
    if (event.target.isContentEditable || event.target.closest('textarea,input,select')) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      if (event.shiftKey) $('Redo').click();
      else $('Undo').click();
      return;
    }
    if (!event.ctrlKey && !event.metaKey && !event.altKey) {
      if (event.key === 'Delete' && !event.shiftKey) {
        if (!event.repeat && !this.gesture && !this.locked() && this.bounds.get(this.active?.ops)) {
          event.preventDefault();
          this.deleteRegion(this.active);
          this.stage.focus({preventScroll:true});
        }
        return;
      }
      const shortcut = this.tools.find(button => button.getAttribute('aria-keyshortcuts') === event.key.toUpperCase());
      if (shortcut && !shortcut.disabled) {event.preventDefault(); shortcut.click();}
      else if (event.key.toLowerCase() === 'f') {event.preventDefault(); this.fit(true);}
    }
  }

  async run() {
    if ($('Run').disabled) return;
    this.saving = true;
    this.controls();
    this.status('正在保存选区和参考图…');
    try {
      const regions = [];
      for (const region of this.enabledRegions()) {
        const mask = await maskData(region, this.width, this.height);
        if (!mask) {
          this.select(region);
          throw Error(`修改点 ${this.regions.indexOf(region) + 1} 的选区为空，请重新标定`);
        }
        regions.push({prompt:region.prompt.trim(), mask, feather:region.feather, opacity:region.opacity, references:region.references.map(ref => ref.url)});
      }
      const bytes = regions.reduce((total, region) =>
        total + region.mask.length + region.references.reduce((sum, ref) => sum + ref.length, 0), 0);
      if (bytes > 64*1024*1024) throw Error('选区和参考图合计超过容量限制，请减少参考图。');
      this.jobId = await this.submit(this.source, {source_image_id:this.source.id, model:$('Model').value, regions});
      this.busy = true;
      this.status('任务已加入队列，可返回工作台查看进度。');
    } catch (error) {
      this.status(error.message, true);
    } finally {
      this.saving = false;
      this.controls();
    }
  }

  rekey(localId, jobId) {
    if (this.jobId === localId) this.jobId = jobId;
  }

  updateJobs(jobs) {
    this.sidebar.updateJobs(jobs);
    if (!this.jobId || this.result) return;
    const job = jobs.find(row => row.id === this.jobId);
    if (!job) {
      if (this.busy) this.status('等待任务记录同步，可返回工作台查看。');
      return;
    }
    if (job.status === 'completed' && job.images.length) {
      this.busy = false;
      this.result = job.images.at(-1);
      this.sidebar.rememberVersion(this.result);
      this.towardResult = true;
      this.status('修改已完成，图片已保存到作品管理');
      if (this.dialog.open) {
        this.showImage();
        this.onResult(this.result);
      }
      this.render();
      return;
    }
    const failed = ['error','failed','canceled','completed'].includes(job.status);
    this.busy = !failed || (job.status === 'error' && job.phase === 'submitting');
    const current = job.local_edit_current;
    const total = job.local_edit?.regions?.length || this.regions.length;
    this.status((current && !failed ? `修改点 ${current}/${total} · ` : '') + (job.error || job.message || '等待生成'), failed);
    this.controls();
    this.sidebar.render();
  }
}
