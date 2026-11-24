const $ = id => document.getElementById('localEdit' + id);
const LIMIT = 8;
const REFERENCE_LIMITS = {'minimax-image':14, 'qwen-image-2.1':1, zimage:0};
const COLORS = ['#48ceb5','#ffb658','#83a8ff','#ee86a3','#b5d761','#a896fb','#f38962','#69cede'];
const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const byIndex = (list, index) => list[index] ?? list.at(-1);

function draw(context, operations, scale = 1) {
  context.save();
  context.scale(scale, scale);
  context.fillStyle = context.strokeStyle = '#fff';
  context.lineCap = context.lineJoin = 'round';
  for (const operation of operations) {
    const {tool, points, size} = operation;
    const [start] = points;
    const end = points.at(-1);
    context.globalCompositeOperation = tool === 'erase' ? 'destination-out' : 'source-over';
    if (tool === 'rect') {
      context.fillRect(start.x, start.y, end.x - start.x, end.y - start.y);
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
  }
  context.restore();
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
  constructor({submit, onOpen, onResult, readReference}) {
    Object.assign(this, {submit, onOpen, onResult, readReference});
    this.dialog = $('Dialog');
    this.stage = $('Stage');
    this.art = $('Art');
    this.image = $('Image');
    this.canvas = $('Mask');
    this.scratch = document.createElement('canvas');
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
    this.tool = 'rect';
    $('Back').onclick = () => this.close();
    $('Run').onclick = () => this.run();
    $('Compare').onclick = () => {this.towardResult = !this.towardResult; this.showImage();};
    $('Continue').onclick = () => this.open(this.result, true);
    $('Add').onclick = () => {
      this.addRegion();
      if (['erase','pan'].includes(this.tool)) this.changeTool('rect');
      this.status('在画布上框选或涂抹修改范围');
    };
    $('Delete').onclick = () => {
      this.remember();
      const index = this.regions.indexOf(this.active);
      this.regions.splice(index, 1);
      this.active = byIndex(this.regions, index);
      this.render();
    };
    $('Undo').onclick = () => this.restore(this.undo, this.redo);
    $('Redo').onclick = () => this.restore(this.redo, this.undo);
    $('Prompt').oninput = () => {this.active.prompt = $('Prompt').value; this.renderRegions(); this.controls();};
    $('Feather').onchange = () => {this.active.feather = Number($('Feather').value);};
    $('Model').onchange = () => {this.render(); this.status(this.referenceIssue() || this.hint());};
    $('AddReference').onclick = () => $('Reference').click();
    $('Reference').onchange = () => this.addReferences();
    $('Fit').onclick = () => this.fit();
    $('Native').onclick = () => this.zoom(1);
    $('ZoomIn').onclick = () => this.zoom(this.view.scale * 1.25);
    $('ZoomOut').onclick = () => this.zoom(this.view.scale / 1.25);
    $('Brush').oninput = () => {$('BrushSize').textContent = $('Brush').value + ' px';};
    $('ShowMask').onchange = () => this.drawOverlay();
    this.tools.forEach(button => {button.onclick = () => this.changeTool(button.dataset.editTool);});
    this.dialog.addEventListener('cancel', event => {event.preventDefault(); this.close();});
    this.dialog.addEventListener('keydown', event => this.keydown(event));
    this.stage.addEventListener('wheel', event => {
      event.preventDefault();
      this.zoom(this.view.scale * (event.deltaY < 0 ? 1.18 : 1 / 1.18), event);
    }, {passive:false});
    this.stage.addEventListener('pointerdown', event => this.beginGesture(event));
    this.stage.addEventListener('pointermove', event => this.moveGesture(event));
    this.stage.addEventListener('pointerup', event => this.endGesture(event, true));
    this.stage.addEventListener('pointercancel', event => this.endGesture(event, false));
    this.stage.addEventListener('lostpointercapture', event => this.endGesture(event, false));
    new ResizeObserver(() => {
      if (!this.dialog.open || !this.width) return;
      if (this.fitting) this.fit();
      else this.position();
    }).observe(this.stage);
  }

  open(image, newDraft = false) {
    if (!image) return;
    if (newDraft || this.source?.id !== image.id || this.source?.url !== image.url) {
      this.session = Symbol();
      this.source = image;
      this.result = null;
      this.towardResult = false;
      this.jobId = '';
      this.busy = this.saving = this.uploading = false;
      this.regions = [];
      this.active = null;
      this.undo = [];
      this.redo = [];
      this.width = this.height = 0;
      this.gesture = null;
      this.addRegion(false);
      this.changeTool('rect');
      $('ShowMask').checked = true;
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
    this.gesture = null;
    this.dialog.close();
    this.onOpen(false);
  }

  showImage() {
    const item = this.towardResult ? this.result : this.source;
    $('Compare').ariaPressed = String(!this.towardResult);
    $('Compare').textContent = this.towardResult ? '查看原图' : '查看结果';
    $('Compare').hidden = $('Continue').hidden = !this.result;
    if (this.image.getAttribute('src') !== item.url || !this.width) {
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
          this.fit();
        }
        this.image.hidden = false;
        $('Size').textContent = width + ' × ' + height;
        this.render();
      };
      this.image.onerror = () => this.status('原图或结果加载失败，请返回工作台重试', true);
      if (this.image.getAttribute('src') === item.url && this.image.complete && this.image.naturalWidth) this.image.onload();
      else this.image.src = item.url;
    } else if (this.fitting) this.fit();
    this.drawOverlay();
  }

  hint() {
    return '框选或涂抹修改范围，逐区填写要求。滚轮缩放，中键拖动平移。';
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
    return {regions:this.regions.map(region => ({...region, ops:[...region.ops], references:[...region.references]})), index:this.regions.indexOf(this.active)};
  }

  remember() {
    if (this.undo.length >= 40) this.undo.shift();
    this.undo.push(this.snapshot());
    this.redo.length = 0;
  }

  restore(from, to) {
    if (!from.length || this.locked()) return;
    to.push(this.snapshot());
    const snapshot = from.pop();
    this.regions = snapshot.regions;
    this.active = this.regions[snapshot.index];
    this.render();
  }

  addRegion(record = true) {
    if (this.regions.length >= LIMIT) return;
    if (record) this.remember();
    this.active = {prompt:'', feather:2, references:[], ops:[]};
    this.regions.push(this.active);
    this.render();
  }

  select(region) {
    this.active = region;
    this.render();
  }

  referenceIssue() {
    const limit = REFERENCE_LIMITS[$('Model').value];
    const index = this.regions.findIndex(region => region.references.length > limit);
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
      if (session === this.session) {this.uploading = false; this.render();}
    }
  }

  locked() { return this.busy || this.saving || this.uploading || Boolean(this.result); }

  controls() {
    const locked = this.locked();
    $('Add').disabled = locked || this.regions.length >= LIMIT;
    $('Undo').disabled = locked || !this.undo.length;
    $('Redo').disabled = locked || !this.redo.length;
    $('Run').disabled = !this.width || locked || !this.regions.length || Boolean(this.referenceIssue())
      || this.regions.some(region => !region.ops.length || !region.prompt.trim());
    $('Back').disabled = Boolean(this.saving);
    $('Model').disabled = locked;
    $('Prompt').disabled = $('Feather').disabled = $('Delete').disabled = locked;
    const limit = REFERENCE_LIMITS[$('Model').value];
    $('AddReference').disabled = locked || !this.active || this.active.references.length >= limit;
    $('AddReference').textContent = limit ? `添加参考图 ${this.active?.references.length || 0}/${limit}` : '当前模型仅使用原图';
    for (const button of this.tools) button.disabled = locked && button.dataset.editTool !== 'pan';
    for (const button of $('References').querySelectorAll('button')) button.disabled = locked;
  }

  renderRegions() {
    $('Count').textContent = `${this.regions.length}/${LIMIT}`;
    $('Regions').replaceChildren(...this.regions.map((region, index) => {
      const button = document.createElement('button');
      const number = document.createElement('span');
      const label = document.createElement('span');
      button.type = 'button';
      button.ariaPressed = String(region === this.active);
      number.textContent = String(index + 1);
      number.className = 'local-edit-region-number';
      label.textContent = region.prompt.trim() || (region.ops.length ? '填写修改要求' : '待标定范围');
      button.append(number, label);
      button.onclick = () => this.select(region);
      return button;
    }));
  }

  render() {
    this.renderRegions();
    $('Details').hidden = !this.active || Boolean(this.result);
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
    this.drawOverlay();
  }

  fit() {
    if (!this.width) return;
    this.fitting = true;
    const width = Math.max(1, this.stage.clientWidth - 28);
    const height = Math.max(1, this.stage.clientHeight - 28);
    this.view = {scale:Math.min(1, width / this.width, height / this.height), x:0, y:0};
    this.position();
  }

  position() {
    const {scale,x,y} = this.view;
    const width = this.width * scale, height = this.height * scale;
    Object.assign(this.art.style, {
      width:width + 'px', height:height + 'px',
      transform:`translate(${x - width/2}px, ${y - height/2}px)`,
    });
    $('Scale').textContent = Math.round(scale * 100) + '%';
  }

  zoom(scale, event) {
    if (!this.width || this.gesture) return;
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
    const show = this.width && !this.result && $('ShowMask').checked;
    this.canvas.hidden = layer.hidden = !show;
    if (!show) return;
    const context = this.canvas.getContext('2d');
    const scratch = this.scratch.getContext('2d');
    const {width,height} = this.canvas;
    context.clearRect(0, 0, width, height);
    this.regions.forEach((region, index) => {
      const operation = this.gesture?.operation;
      const ops = region === this.active && operation ? [...region.ops, operation] : region.ops;
      if (!ops.length) return;
      scratch.clearRect(0, 0, width, height);
      draw(scratch, ops, this.previewRatio);
      scratch.save();
      scratch.globalCompositeOperation = 'source-in';
      scratch.fillStyle = COLORS[index];
      scratch.fillRect(0, 0, width, height);
      scratch.restore();
      context.globalAlpha = region === this.active ? .52 : .31;
      context.drawImage(this.scratch, 0, 0);
    });
    if (this.gesture?.operation) return;
    const markers = this.regions.flatMap((region, index) => {
      if (!region.ops.length) return [];
      const {points} = region.ops[0];
      const [first] = points;
      const last = points.at(-1);
      const button = document.createElement('button');
      button.type = 'button';
      button.ariaPressed = String(region === this.active);
      button.ariaLabel = '选择修改点 ' + (index + 1);
      button.textContent = String(index + 1);
      button.style.left = (first.x + last.x) / (2 * this.width) * 100 + '%';
      button.style.top = (first.y + last.y) / (2 * this.height) * 100 + '%';
      button.onclick = () => this.select(region);
      return [button];
    });
    layer.replaceChildren(...markers);
  }

  point(event) {
    const box = this.art.getBoundingClientRect();
    return {x:clamp((event.clientX - box.left) / this.view.scale, 0, this.width),
      y:clamp((event.clientY - box.top) / this.view.scale, 0, this.height)};
  }

  beginGesture(event) {
    if (!this.width || this.gesture || event.target.closest('button') || ![0,1].includes(event.button)) return;
    const pan = this.tool === 'pan' || event.button === 1 || event.ctrlKey;
    if (pan) this.gesture = {id:event.pointerId, x:event.clientX - this.view.x, y:event.clientY - this.view.y};
    else {
      if (this.locked() || !this.art.contains(event.target)) return;
      if (!this.active) this.addRegion(false);
      if (this.tool === 'erase' && !this.active.ops.length) return;
      $('ShowMask').checked = true;
      this.gesture = {id:event.pointerId, operation:{tool:this.tool, points:[this.point(event)], size:Number($('Brush').value)}};
    }
    event.preventDefault();
    this.stage.setPointerCapture(event.pointerId);
    this.drawOverlay();
  }

  moveGesture(event) {
    if (this.gesture?.id !== event.pointerId) return;
    const {operation,x,y} = this.gesture;
    if (!operation) {
      this.fitting = false;
      Object.assign(this.view, {x:event.clientX - x, y:event.clientY - y});
      this.position();
      return;
    }
    const next = this.point(event);
    if (operation.tool === 'rect') operation.points[1] = next;
    else {
      const last = operation.points.at(-1);
      if (Math.hypot(next.x-last.x, next.y-last.y) >= 1) operation.points.push(next);
    }
    this.drawOverlay();
  }

  endGesture(event, commit) {
    if (this.gesture?.id !== event.pointerId) return;
    if (commit && this.gesture.operation) this.moveGesture(event);
    const {operation} = this.gesture;
    this.gesture = null;
    if (operation && commit) {
      const [first] = operation.points;
      const last = operation.points.at(-1);
      if (operation.tool !== 'rect' || (Math.abs(first.x - last.x) >= 2 && Math.abs(first.y - last.y) >= 2)) {
        this.remember();
        this.active.ops.push(operation);
        this.status(this.referenceIssue() || '填写当前修改点的要求，或继续添加修改点');
      }
    }
    this.render();
  }

  keydown(event) {
    event.stopPropagation();
    if (event.target.closest('textarea,input,select')) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      if (event.shiftKey) $('Redo').click();
      else $('Undo').click();
    }
  }

  async run() {
    if ($('Run').disabled) return;
    this.saving = true;
    this.controls();
    this.status('正在保存选区和参考图…');
    try {
      const regions = [];
      for (const [index, region] of this.regions.entries()) {
        const mask = await maskData(region, this.width, this.height);
        if (!mask) {
          this.select(region);
          throw Error(`修改点 ${index + 1} 的选区为空，请重新标定`);
        }
        regions.push({prompt:region.prompt.trim(), mask, feather:region.feather, references:region.references.map(ref => ref.url)});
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
    if (!this.jobId || this.result) return;
    const job = jobs.find(row => row.id === this.jobId);
    if (!job) {
      if (this.busy) this.status('等待任务记录同步，可返回工作台查看。');
      return;
    }
    if (job.status === 'completed' && job.images.length) {
      this.busy = false;
      this.result = job.images.at(-1);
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
  }
}
