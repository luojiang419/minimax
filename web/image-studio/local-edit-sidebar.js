const $ = id => document.getElementById('localEdit' + id);
const TITLES = {Regions:'修改点', Layers:'图层', Versions:'生成版本'};

function button(text, action, {label = text, disabled = false, pressed} = {}) {
  const element = document.createElement('button');
  element.type = 'button';
  element.textContent = text;
  element.ariaLabel = label;
  element.title = label;
  element.disabled = disabled;
  if (pressed !== undefined) element.ariaPressed = String(pressed);
  element.onclick = action;
  return element;
}

export class LocalEditSidebar {
  constructor(editor, {fetchVersions, composite, cancelJob}) {
    Object.assign(this, {editor, fetchVersions, composite, cancelJob});
    this.tabs = [...$('Sidebar').querySelectorAll('[data-edit-pane]')];
    this.pane = 'Regions';
    this.pinned = true;
    this.versions = [];
    this.draftLayouts = new Map();
    this.loadRevision = 0;
    this.jobs = [];
    this.tabs.forEach((tab, index) => {
      tab.onclick = () => this.showPane(this.pane === tab.dataset.editPane ? null : tab.dataset.editPane);
      tab.onkeydown = event => {
        const directions = {ArrowLeft:-1,ArrowUp:-1,ArrowRight:1,ArrowDown:1};
        if (!(event.key in directions)) return;
        event.preventDefault();
        this.tabs.at((index + directions[event.key]) % this.tabs.length).focus();
      };
    });
    $('Pin').onclick = () => {
      this.pinned = !this.pinned;
      $('Pin').ariaPressed = String(this.pinned);
      $('Pin').textContent = this.pinned ? '已固定' : '固定';
    };
    $('Collapse').onclick = () => {
      const tab = this.tabs.find(item => item.dataset.editPane === this.pane);
      this.showPane(null);
      tab?.focus();
    };
    $('RefreshVersions').onclick = () => this.loadVersions();
    $('ReturnDraft').onclick = () => editor.reviewVersion(null);
    $('LayerVisibility').onclick = () => {
      const entries = this.layers();
      const enabled = !entries.some(entry => entry.enabled !== false);
      const result = editor.currentResult();
      if (result) {
        entries.forEach(entry => {entry.enabled = enabled;});
        this.previewComposition();
      } else if (!editor.locked()) {
        editor.remember();
        entries.forEach(entry => {entry.enabled = enabled;});
        editor.render();
      }
    };
    $('ResetLayers').onclick = () => {
      this.draftLayouts.delete(editor.currentResult()?.id);
      this.clearPreview();
      editor.showImage();
      this.render();
    };
    $('ExportLayers').onclick = () => this.exportImage();
    $('SaveLayers').onclick = () => this.saveComposition();
  }

  reset() {
    this.loadRevision++;
    this.versions = [];
    this.rootId = null;
    this.error = '';
    this.loading = this.saving = false;
    this.versionSignature = '';
    this.jobSignature = '';
    this.draftLayouts.clear();
    this.clearPreview();
    this.showPane('Regions');
  }

  showPane(pane) {
    this.pane = pane;
    $('SidebarBody').hidden = !pane;
    $('Sidebar').parentElement.classList.toggle('is-sidebar-collapsed', !pane);
    for (const tab of this.tabs) {
      const selected = tab.dataset.editPane === pane;
      tab.ariaPressed = String(selected);
      $(`Pane${tab.dataset.editPane}`).hidden = !selected;
    }
    if (!pane) return;
    $('SidebarTitle').textContent = TITLES[pane];
    this.render();
    if (pane === 'Versions') this.loadVersions();
  }

  async loadVersions() {
    const source = this.editor.source;
    if (!source || this.loading) return;
    const request = ++this.loadRevision;
    this.loading = true;
    this.error = '';
    this.render();
    try {
      const response = await this.fetchVersions(source);
      if (request !== this.loadRevision) return;
      this.rootId = response.root_image_id || source.id;
      this.versions = response.versions || [];
    } catch (error) {
      if (request === this.loadRevision) this.error = error.message;
    } finally {
      if (request === this.loadRevision) {
        this.loading = false;
        this.render();
      }
    }
  }

  rememberVersion(item) {
    this.versions = [item, ...this.versions.filter(row => row.id !== item.id)];
  }

  updateJobs(jobs) {
    this.jobs = jobs;
    if (this.pane === 'Versions') this.renderVersions();
  }

  render() {
    if (this.pane === 'Layers') this.renderLayers();
    if (this.pane === 'Versions') this.renderVersions();
  }

  allVersions() {
    const {source, result, review} = this.editor;
    return [...new Map([source, ...this.versions, result, review].filter(Boolean)
      .map(item => [item.id, item])).values()].sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
  }

  baseFor(item) {
    return this.allVersions().find(version => version.id === item.local_edit?.source_image_id)
      || this.editor.source;
  }

  renderVersions() {
    const {editor} = this;
    $('ReturnDraft').hidden = !editor.review;
    $('RefreshVersions').disabled = this.loading;
    const root = this.rootId || editor.source?.local_edit?.root_image_id || editor.source?.id;
    const tasks = this.jobs.filter(job => job.local_edit && ['queued','running','failed','error','canceled'].includes(job.status)
      && (job.id === editor.jobId || [job.local_edit.root_image_id, job.local_edit.source_image_id].includes(root)));
    const running = tasks.filter(job => ['queued','running'].includes(job.status));
    $('VersionStatus').textContent = this.error || (this.loading ? '正在读取生成版本…' :
      (running.length ? `${running.length} 项生成中` : ''));
    const jobSignature = JSON.stringify(tasks.map(job => [job.id,job.status,job.message,job.error,job.cancel_requested]));
    if (jobSignature !== this.jobSignature) {
      this.jobSignature = jobSignature;
      $('VersionJobs').replaceChildren(...tasks.map(job => {
        const row = document.createElement('article');
        const text = document.createElement('span');
        const current = job.local_edit_current;
        text.textContent = (current ? `修改点 ${current} · ` : '') + (job.error || job.message || '等待生成');
        row.append(text);
        if (running.includes(job) && this.cancelJob) {
          row.append(button('取消生成', () => this.cancelJob(job), {disabled:Boolean(job.cancel_requested)}));
        }
        return row;
      }));
    }
    const selected = editor.currentResult() || editor.source;
    const versions = this.allVersions();
    const versionSignature = JSON.stringify([root, selected?.id, editor.busy, editor.saving,
      versions.map(item => [item.id, item.url])]);
    if (versionSignature === this.versionSignature) return;
    this.versionSignature = versionSignature;
    $('VersionList').replaceChildren(...versions.map(item => {
      const title = item.id === root ? '原始底图' : item.local_edit?.kind || '生成版本';
      const control = button('', () => editor.reviewVersion(item), {label:title + ' ' + (item.raw_prompt || item.prompt || '').slice(0, 100),
        pressed:item.id === selected?.id, disabled:editor.busy || editor.saving});
      const thumb = document.createElement('img');
      thumb.src = item.url;
      thumb.alt = '';
      thumb.loading = 'lazy';
      const info = document.createElement('span');
      const name = document.createElement('strong');
      name.textContent = title;
      const description = document.createElement('small');
      description.textContent = item.raw_prompt || item.prompt || (item.width + ' × ' + item.height);
      info.append(name, description);
      control.append(thumb, info);
      return control;
    }));
  }

  layers() {
    const result = this.editor.currentResult();
    if (!result) return this.editor.regions;
    if (!this.draftLayouts.has(result.id)) {
      const regions = result.local_edit?.regions || [];
      const base = regions.map((region, index) => ({
        ...region, index, enabled:true, opacity:region.opacity ?? 100,
      }));
      const order = result.local_edit?.layer_order;
      const saved = order ? order.map(({index,opacity}) => ({...base[index], opacity})) : base;
      if (order) saved.push(...base.filter(entry => !order.some(row => row.index === entry.index))
        .map(entry => ({...entry, enabled:false})));
      this.draftLayouts.set(result.id, saved);
    }
    return this.draftLayouts.get(result.id);
  }

  renderLayers() {
    const {editor} = this;
    const result = editor.currentResult();
    const entries = this.layers();
    const editable = result ? entries.length > 0 && entries.every(entry => entry.box) : !editor.locked();
    const disabled = !editable || this.saving;
    $('ResetLayers').hidden = !result;
    $('ResetLayers').disabled = disabled;
    $('SaveLayers').disabled = !result || disabled || !this.preview;
    $('ExportLayers').disabled = !result || this.saving;
    $('LayerVisibility').disabled = !entries.length || disabled;
    $('LayerVisibility').textContent = entries.some(entry => entry.enabled !== false) ? '全部隐藏' : '全部显示';
    $('LayerList').replaceChildren(...entries.map((entry, index) => {
      const shown = entry.enabled !== false;
      const number = result ? entry.index + 1 : index + 1;
      const row = document.createElement('article');
      row.className = 'local-edit-layer';
      row.append(
        button(shown ? '◉' : '○', () => this.changeLayer(() => {entry.enabled = !shown;}), {
          label:(shown ? '隐藏图层 ' : '显示图层 ') + number, pressed:shown, disabled,
        }),
        button(`${number}　${entry.prompt || '待填写修改要求'}`, () => editor.select(entry), {
          label:'选择图层 ' + number, pressed:!result && entry === editor.active, disabled:Boolean(result),
        }),
        button('↑', () => this.moveLayer(index, -1), {label:'上移图层 ' + number, disabled:disabled || index === 0}),
        button('↓', () => this.moveLayer(index, 1), {label:'下移图层 ' + number, disabled:disabled || index === entries.length - 1}),
      );
      const label = document.createElement('label');
      label.textContent = '透明度';
      const input = document.createElement('input');
      input.type = 'range';
      input.min = '0';
      input.max = '100';
      input.value = entry.opacity ?? 100;
      input.ariaLabel = '图层 ' + number + ' 透明度';
      input.disabled = disabled;
      const value = document.createElement('output');
      value.textContent = input.value + '%';
      input.oninput = () => {value.textContent = input.value + '%';};
      input.onchange = () => this.changeLayer(() => {entry.opacity = Number(input.value);});
      label.append(input,value);
      row.append(label);
      return row;
    }));
  }

  changeLayer(change) {
    const {editor} = this;
    if (this.saving || (!editor.currentResult() && editor.locked())) return;
    if (!editor.currentResult()) editor.remember();
    change();
    if (editor.currentResult()) this.previewComposition();
    else editor.render();
  }

  moveLayer(index, step) {
    const rows = this.layers();
    const target = index + step;
    if (target < 0 || target >= rows.length) return;
    this.changeLayer(() => {[rows[index],rows[target]] = [rows[target],rows[index]];});
  }

  configuration() {
    return this.layers().filter(layer => layer.enabled !== false)
      .map(({index,opacity}) => ({index,opacity:opacity ?? 100}));
  }

  clearPreview() {
    this.previewController?.abort();
    this.previewController = null;
    if (this.preview) URL.revokeObjectURL(this.preview);
    this.preview = '';
  }

  async previewComposition() {
    const result = this.editor.currentResult();
    if (!result) return;
    this.clearPreview();
    const controller = this.previewController = new AbortController();
    this.renderLayers();
    try {
      const blob = await this.composite(result, this.configuration(), false, controller.signal);
      if (controller.signal.aborted) return;
      this.preview = URL.createObjectURL(blob);
      this.editor.towardResult = true;
      this.editor.showImage();
    } catch (error) {
      if (!controller.signal.aborted) this.editor.status(error.message, true);
    } finally {
      if (!controller.signal.aborted) this.render();
    }
  }

  async saveComposition() {
    const result = this.editor.currentResult();
    if (!result || !this.preview || this.saving) return;
    const session = this.editor.session;
    this.saving = true;
    this.render();
    try {
      const saved = await this.composite(result, this.configuration(), true);
      if (session !== this.editor.session) return;
      this.rememberVersion(saved);
      this.editor.reviewVersion(saved);
      this.editor.status('图层合成已保存为版本，并加入作品管理');
    } catch (error) {
      if (session === this.editor.session) this.editor.status(error.message, true);
    } finally {
      if (session === this.editor.session) {this.saving = false; this.render();}
    }
  }

  async exportImage() {
    const result = this.editor.currentResult();
    if (!result) return;
    try {
      const response = await fetch(this.preview || result.url);
      if (!response.ok) throw Error('无法读取当前版本图像');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = `local-edit-${result.id}.png`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (error) {
      this.editor.status(error.message, true);
    }
  }
}
