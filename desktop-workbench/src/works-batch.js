// 作品多选与批量操作。GPU 任务提交到服务端队列，离开页面不影响执行。
import {bindWorkRatings} from './works-ratings.js';
import {bindWorkInspector} from './works-inspector.js';
import {isUpscaleVideo, upscaleVideoLabel} from './upscale-records.js';
export function bindWorksBatch({root, api, context, reload, downloadSingle, deleteSingle, currentWork, playerWork, filterChanged, cacheRatings}) {
  const $ = selector => root.querySelector(selector);
  const selected = new Map();
  let selecting = false, visible = [], scope = '', anchor = -1, busy = false, timer, receipt;
  let anchorChecked = true, range = null, pointer = null, paint = 0, suppressClick = false, dragging = false, rangeCancelled = false;
  const grid = $('.works-grid');
  const page = $('[data-page="works"]');
  const toolbar = $('.works-toolbar .filters');
  const browseControls = document.createElement('div');
  browseControls.className = 'works-browse-controls';
  browseControls.setAttribute('role', 'group');
  browseControls.setAttribute('aria-label', '作品筛选与搜索');
  browseControls.append($('.works-type-filter'), $('.works-search-field'));
  const viewControls = document.createElement('div');
  viewControls.className = 'works-view-controls';
  viewControls.setAttribute('role', 'group');
  viewControls.setAttribute('aria-label', '作品显示设置');
  viewControls.append($('.works-order'), $('.works-page-size').closest('label'), $('.refresh-works'));
  toolbar.append(browseControls, viewControls);
  $('.works-search').placeholder = '搜索作品';
  $('.works-search').title = '搜索文件名、提示词或任务 ID';
  const searchIcon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  searchIcon.setAttribute('viewBox', '0 0 24 24');
  searchIcon.setAttribute('aria-hidden', 'true');
  searchIcon.classList.add('works-search-icon');
  searchIcon.innerHTML = '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/>';
  $('.works-search-field').prepend(searchIcon);
  const refreshIcon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  refreshIcon.setAttribute('viewBox', '0 0 24 24');
  refreshIcon.setAttribute('aria-hidden', 'true');
  refreshIcon.classList.add('works-refresh-icon');
  refreshIcon.innerHTML = '<path d="M19.5 7.5A8 8 0 1 0 20 15M20 3v5h-5"/>';
  $('.refresh-works').prepend(refreshIcon);
  const controls = document.createElement('div');
  controls.className = 'works-batch-controls';
  controls.innerHTML = `<button type="button" class="secondary works-multiselect" aria-pressed="false" title="Ctrl+点击加减选作品，Shift连续选择">多选</button>
    <button type="button" class="secondary works-upscale-selected" disabled>批量超分</button>
    <button type="button" class="secondary works-upscale-all">全部超分</button>
    <span class="works-selection-actions" hidden><button type="button" class="secondary works-download-selected" disabled>下载所选</button>
    <button type="button" class="secondary works-delete-selected" disabled>删除所选</button>
    <button type="button" class="secondary works-select-page">选择本页</button>
    <button type="button" class="secondary works-selection-clear">清空选择</button></span>
    <button type="button" class="secondary works-download-all" hidden>全部下载</button>`;
  toolbar.append(controls);
  const selectionBar = document.createElement('div');
  selectionBar.className = 'works-selection-bar';
  selectionBar.hidden = true;
  selectionBar.innerHTML = '<span class="works-selection-count" role="status" aria-live="polite"></span>';
  const summary = document.createElement('div');
  summary.className = 'works-summary';
  const summaryInfo = document.createElement('div');
  summaryInfo.className = 'works-summary-info';
  const status = $('.works-status'), pagination = $('.works-pagination');
  status.before(summary);
  summaryInfo.append(selectionBar, status, $('.works-page-info'));
  summary.append(summaryInfo, pagination);
  const progress = document.createElement('p');
  progress.className = 'subtitle works-batch-progress';
  progress.setAttribute('role', 'status');
  progress.setAttribute('aria-live', 'polite');
  progress.hidden = true;
  summary.after(progress);
  const layout = $('.works-layout');
  const inspectorLayout = new ResizeObserver(() => {
    if (!page.classList.contains('active') || !page.clientHeight) return;
    // 记录作品区在滚动内容中的自然位置，固定面板避开可换行的工具栏。
    const top = layout.getBoundingClientRect().top - page.getBoundingClientRect().top + page.scrollTop;
    const bottom = parseFloat(getComputedStyle(page).paddingBottom) || 0;
    page.style.setProperty('--works-inspector-top', `${top}px`);
    page.style.setProperty('--works-inspector-height', `${Math.max(0, page.clientHeight - top - bottom)}px`);
  });
  inspectorLayout.observe(page);
  inspectorLayout.observe($('.works-toolbar'));
  const dialog = document.createElement('dialog');
  dialog.className = 'works-upscale-dialog';
  dialog.setAttribute('aria-labelledby', 'works-upscale-title');
  dialog.innerHTML = `<form method="dialog"><h3 id="works-upscale-title">全部超分</h3>
    <p>处理当前筛选结果中所有页的原视频，保留原片。任务将依次执行。</p>
    <label><input type="radio" name="upscale-mode" value="skip" checked> <span><strong>跳过已超分</strong><small>已有任一引擎超分成片的视频将跳过。</small></span></label>
    <label><input type="radio" name="upscale-mode" value="all"> <span><strong>全部超分</strong><small>用当前超分设置重新处理，成功后替换同引擎成片。</small></span></label>
    <p class="works-upscale-scope"></p><div class="works-dialog-actions"><button class="secondary" value="cancel">取消</button><button class="primary" value="confirm">开始超分</button></div></form>`;
  root.append(dialog);
  const isVideo = work => work.media_type !== 'image';
  const isVariant = work => work.isUpscaleVariant || isUpscaleVideo(work.filename);
  const original = work => work.media_type !== 'whitebox' && isVideo(work) && !isVariant(work) && /\.mp4$/i.test(work.filename || '');
  const key = work => work.media_type === 'whitebox' ? work.id : work.filename;
  const storageKey = () => `minimax-works-batch:${context().base}`;
  const message = text => { progress.hidden = false; progress.textContent = text; };

  function sync() {
    const ctx = context();
    controls.hidden = false;
    $('.works-multiselect').setAttribute('aria-pressed', String(selecting));
    $('.works-multiselect').textContent = selecting ? '完成选择' : '多选';
    selectionBar.hidden = !selecting;
    $('.works-grid').classList.toggle('is-multiselect', selecting);
    $('.works-selection-count').textContent = `已选择 ${selected.size} 个作品`;
    $('.works-upscale-selected').disabled = busy || Boolean(receipt) || ![...selected.values()].some(original);
    $('.works-upscale-selected').textContent = selected.size ? `批量超分（${[...selected.values()].filter(original).length}）` : '批量超分';
    $('.works-upscale-all').disabled = busy || Boolean(receipt) || ['image', 'upscaled', 'whitebox'].includes(ctx.type);
    $('.works-upscale-all').hidden = $('.works-upscale-selected').hidden = ctx.type === 'whitebox';
    $('.works-rating-filter').hidden = ctx.type === 'whitebox';
    $('.works-selection-actions').hidden = !selecting;
    $('.works-download-selected').disabled = busy || !selected.size;
    $('.works-delete-selected').disabled = busy || !selected.size;
    $('.works-download-all').hidden = ctx.type !== 'upscaled';
    $('.works-download-all').disabled = busy || !ctx.total;
    for (const card of $('.works-grid').querySelectorAll('.work-card')) {
      const work = visible.find(item => item.id === card.dataset.workId);
      const checked = Boolean(work && selected.has(key(work)));
      card.classList.toggle('batch-selected', checked);
      const checkbox = card.querySelector('.work-select');
      if (checkbox) { checkbox.hidden = !selecting; checkbox.checked = checked; }
    }
  }

  function toggle(work, checked) {
    if (checked) selected.set(key(work), work); else selected.delete(key(work));
  }

  function choose(work, event) {
    if (!selecting && !event.shiftKey && !event.ctrlKey) {
      anchor = visible.indexOf(work);
      anchorChecked = true;
      return false;
    }
    finishRange();
    selecting = true;
    anchor = visible.indexOf(work);
    anchorChecked = !selected.has(key(work));
    rangeCancelled = false;
    toggle(work, anchorChecked);
    sync();
    if (event.shiftKey) beginRange();
    return true;
  }

  function decorate(card, work) {
    ratings.decorate(card, work);
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'work-select';
    checkbox.setAttribute('aria-label', `选择 ${work.filename}`);
    checkbox.hidden = !selecting;
    checkbox.checked = selected.has(key(work));
    checkbox.addEventListener('click', event => { event.stopPropagation(); choose(work, event); });
    card.prepend(checkbox);
    if (isVariant(work) || work.has_upscaled) {
      const badge = document.createElement('span');
      badge.className = 'work-upscale-badge';
      badge.textContent = isVariant(work) ? upscaleVideoLabel(work.filename) : '已有超分';
      card.querySelector('.work-image').append(badge);
    }
    card.addEventListener('dragstart', event => { if (selecting || event.shiftKey) event.preventDefault(); });
    card.addEventListener('keydown', event => {
      if (event.target === card && event.code === 'Space') { event.preventDefault(); event.stopPropagation(); choose(work, event); }
    });
  }

  // 起点的一次点击决定本轮加/减选；端点只决定列表区间，不做空间矩形相交。
  function inGrid(point) {
    if (!point || busy || !page.classList.contains('active') || dialog.open) return false;
    const bounds = grid.getBoundingClientRect(), viewport = page.getBoundingClientRect();
    return point.x >= bounds.left && point.x <= bounds.right && point.y >= Math.max(bounds.top, viewport.top)
      && point.y <= Math.min(bounds.bottom, viewport.bottom);
  }

  function beginRange() {
    if (range || rangeCancelled || anchor < 0 || !visible[anchor] || busy || !page.classList.contains('active') || dialog.open) return;
    if (!selecting) { selecting = true; toggle(visible[anchor], anchorChecked); sync(); }
    range = {start:anchor, end:anchor, checked:anchorChecked, before:new Map(selected), moved:false};
  }

  function drawRange() {
    if (!range?.moved || !inGrid(pointer)) return;
    let nearest = -1, distance = Infinity;
    // 空隙按最近作品卡片定位终点，快速跨行跳到终点同样会补齐中间所有项。
    for (const card of grid.querySelectorAll('.work-card')) {
      const index = visible.findIndex(item => item.id === card.dataset.workId);
      if (index < 0) continue;
      const box = card.getBoundingClientRect();
      const dx = Math.max(box.left - pointer.x, 0, pointer.x - box.right);
      const dy = Math.max(box.top - pointer.y, 0, pointer.y - box.bottom);
      const candidate = dx * dx + dy * dy;
      if (candidate < distance) { distance = candidate; nearest = index; }
    }
    if (nearest < 0) return;
    range.end = nearest;
    selected.clear();
    for (const [id, work] of range.before) selected.set(id, work);
    visible.slice(Math.min(range.start, nearest), Math.max(range.start, nearest) + 1).forEach(work => toggle(work, range.checked));
    sync();
  }

  function queueRangePaint() {
    if (paint) return;
    paint = requestAnimationFrame(() => {
      paint = 0;
      if (!range || !inGrid(pointer)) return;
      const viewport = page.getBoundingClientRect();
      const delta = pointer.y < viewport.top + 36 ? -14 : pointer.y > viewport.bottom - 36 ? 14 : 0;
      const previous = page.scrollTop;
      if (delta) page.scrollTop += delta;
      drawRange();
      if (page.scrollTop !== previous) queueRangePaint();
    });
  }

  function finishRange(cancel = false) {
    if (!range) return;
    if (cancel) { selected.clear(); for (const [id, work] of range.before) selected.set(id, work); }
    else drawRange();
    range = null;
    cancelAnimationFrame(paint); paint = 0;
    sync();
  }

  document.addEventListener('pointermove', event => {
    pointer = {x:event.clientX, y:event.clientY};
    if (!event.shiftKey) { finishRange(); return; }
    beginRange();
    if (range) { range.moved = true; queueRangePaint(); }
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Shift' && !event.repeat && !event.target.closest('input:not([type="checkbox"]),textarea,[contenteditable="true"]')) beginRange();
    if (event.key === 'Escape' && page.classList.contains('active') && !root.querySelector('dialog[open],.modal-layer.open') && (selecting || range || selected.size)) {
      event.preventDefault();
      finishRange(true);
      selected.clear(); anchor = -1; rangeCancelled = true; selecting = false;
      sync();
    }
  }, true);
  document.addEventListener('keyup', event => { if (event.key === 'Shift') { finishRange(); rangeCancelled = false; } });
  grid.addEventListener('pointerdown', event => {
    if (!(event.shiftKey || event.ctrlKey) || event.button !== 0 || busy) return;
    const card = event.target.closest('.work-card');
    if (!card || (event.target.closest('button,a,input') && !event.target.matches('.work-select'))) return;
    const work = visible.find(item => item.id === card.dataset.workId);
    if (!work) return;
    pointer = {x:event.clientX,y:event.clientY};
    event.preventDefault();
    choose(work, event);
    dragging = true;
  });
  document.addEventListener('pointerup', () => {
    if (!dragging) return;
    dragging = false;
    suppressClick = true;
    finishRange();
    setTimeout(() => { suppressClick = false; }, 0);
  });
  grid.addEventListener('click', event => {
    if (suppressClick) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);
  page.addEventListener('scroll', () => { if (range) queueRangePaint(); }, {passive:true});
  window.addEventListener('blur', () => { finishRange(); pointer = null; });

  async function poll() {
    if (!receipt || receipt.base !== context().base) return;
    try {
      const data = await api(`/api/upscale-batches/${encodeURIComponent(receipt.id)}`);
      message(`批量超分：共 ${data.total} 个 · 已完成 ${data.done} · 跳过 ${data.skipped} · 失败 ${data.failed} · 等待/处理中 ${data.running}`);
      if (data.status === 'running') timer = setTimeout(poll, 3000);
      else {
        localStorage.removeItem(storageKey()); receipt = null;
        const failures = data.items.filter(item => item.status === 'failed');
        if (failures.length) progress.textContent += `。${failures.map(item => `${item.filename}：${item.error}`).join('；')}`;
        await reload();
      }
    } catch (error) {
      message(`批量超分状态查询失败：${error.message || error}`);
      if (error.status === 404) { localStorage.removeItem(storageKey()); receipt = null; }
      else timer = setTimeout(poll, 6000);
    } finally { sync(); }
  }

  async function start(all, mode = 'skip') {
    if (busy || receipt) { if (receipt) message('已有批量超分正在执行，请等待完成后再提交。'); return; }
    busy = true; sync();
    const ctx = context();
    const payload = all ? {query:ctx.query, media_type:ctx.type, ...ratings.params()} : {filenames:[...selected.values()].filter(original).map(key)};
    try {
      const data = await api('/api/upscale-batches', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...payload, mode})});
      receipt = {id:data.batch_id, base:ctx.base};
      localStorage.setItem(storageKey(), JSON.stringify(receipt));
      await poll();
    } catch (error) { message(`批量超分提交失败：${error.message || error}`); }
    finally { busy = false; sync(); }
  }

  async function download(all) {
    if (busy) return;
    busy = true; sync();
    message('正在准备下载，请稍候…');
    try {
      const ctx = context();
      const works = [...selected.values()];
      if(window.MinimaxCloudPortal||ctx.type==='whitebox'){
        for(const work of works)await downloadSingle(work);
        message(`已准备 ${works.length} 个作品，正在下载。`);return;
      }
      const images = all ? [] : works.filter(work => !isVideo(work));
      for (const work of images) await downloadSingle(work);
      const videos = works.filter(isVideo);
      let total = images.length;
      if (all || videos.length) {
        const payload = all ? {query:ctx.query, media_type:'upscaled', ...ratings.params()} : {filenames:videos.map(key)};
        const data = await api('/api/works/download-batches', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
        const link = document.createElement('a'); link.href = `${ctx.base}${data.url}`; link.download = all ? '超分视频.zip' : '所选视频.zip';
        document.body.append(link); link.click(); link.remove();
        total += data.total;
      }
      message(`已准备 ${total} 个作品，正在下载。`);
    } catch (error) { message(`批量下载失败：${error.message || error}`); }
    finally { busy = false; sync(); }
  }

  async function deleteSelected() {
    const works = [...selected.values()];
    if (busy || !works.length || !window.confirm(`确定删除选中的 ${works.length} 个作品吗？`)) return;
    busy = true; sync();
    let deleted = 0;
    const failures = [];
    try {
      for (const work of works) {
        try {
          await deleteSingle(work);
          selected.delete(key(work));
          deleted++;
        } catch (error) {
          failures.push(`${work.filename || work.id}：${error.message || error}`);
        }
      }
      message(`已删除 ${deleted} 个作品${failures.length ? `，失败 ${failures.length} 个。${failures.join('；')}` : ''}`);
      await reload();
    } catch (error) { message(`已删除 ${deleted} 个作品，列表刷新失败：${error.message || error}`); }
    finally { busy = false; sync(); }
  }

  $('.works-multiselect').onclick = () => { finishRange(); selecting = !selecting; if (!selecting) { selected.clear(); anchor = -1; } sync(); };
  $('.works-selection-clear').onclick = () => { finishRange(); selected.clear(); anchor = -1; sync(); };
  $('.works-select-page').onclick = () => { finishRange(); visible.forEach(work => toggle(work, true)); anchor = -1; sync(); };
  $('.works-upscale-selected').onclick = () => start(false);
  $('.works-upscale-all').onclick = () => {
    $('.works-upscale-scope').textContent = context().query ? `搜索范围：${context().query}` : '范围：全部原视频（所有页）';
    if (ratings.scopeLabel()) $('.works-upscale-scope').textContent += ` · 星级：${ratings.scopeLabel()}`;
    dialog.returnValue = ''; dialog.showModal();
  };
  dialog.addEventListener('close', () => { if (dialog.returnValue === 'confirm') start(true, dialog.querySelector('input:checked').value); });
  $('.works-download-selected').onclick = () => download(false);
  $('.works-delete-selected').onclick = deleteSelected;
  $('.works-download-all').onclick = () => download(true);
  const ratings = bindWorkRatings({root, api, currentWork, playerWork, reload, filterChanged, cacheRatings,
    selectedWorks: () => [...selected.values()],
    rated: (names, rating) => {
      const filter = ratings.params().rating;
      if (filter !== undefined && !(filter === -1 ? rating > 0 : rating === filter)) names.forEach(name => selected.delete(name));
      sync();
    },
  });
  bindWorkInspector({root, currentWork, changed:ratings.refresh});
  return {
    choose, decorate,
    params: () => context().type === 'whitebox' ? {} : ratings.params(),
    playerChanged: ratings.playerChanged,
    update(items) {
      finishRange();
      const ctx = context();
      const nextScope = JSON.stringify([ctx.base, ctx.type, ctx.query, ratings.scope()]);
      if (scope !== nextScope) { selected.clear(); anchor = -1; scope = nextScope; }
      if (visible.map(key).join('\n') !== items.map(key).join('\n')) anchor = -1;
      visible = items;
      ratings.update(items);
      for (const work of items) if (selected.has(key(work))) selected.set(key(work), work);
      sync();
      if (!receipt) {
        try { receipt = JSON.parse(localStorage.getItem(storageKey())); } catch { /* 旧存储可忽略。 */ }
        if (receipt) { clearTimeout(timer); poll(); }
      }
    },
  };
}
