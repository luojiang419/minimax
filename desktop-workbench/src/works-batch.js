// 作品多选与批量操作。GPU 任务提交到服务端队列，离开页面不影响执行。
export function bindWorksBatch({root, api, context, reload}) {
  const $ = selector => root.querySelector(selector);
  const selected = new Map();
  let selecting = false, visible = [], scope = '', anchor = -1, busy = false, timer, receipt;
  let selectionMode = 'add', region = null, pointer = null, paint = 0, suppressClick = false;
  const grid = $('.works-grid');
  const page = $('[data-page="works"]');
  const marquee = document.createElement('div');
  marquee.className = 'works-marquee';
  marquee.hidden = true;
  marquee.setAttribute('aria-hidden', 'true');
  marquee.innerHTML = '<span></span>';
  root.append(marquee);
  const toolbar = $('.works-toolbar .filters');
  const controls = document.createElement('div');
  controls.className = 'works-batch-controls';
  controls.innerHTML = `<button type="button" class="secondary works-multiselect" aria-pressed="false">多选</button>
    <button type="button" class="secondary works-upscale-selected" disabled>批量超分</button>
    <button type="button" class="secondary works-upscale-all">全部超分</button>
    <button type="button" class="secondary works-download-selected" hidden disabled>下载所选</button>
    <button type="button" class="secondary works-download-all" hidden>全部下载</button>`;
  toolbar.append(controls);
  const selectionBar = document.createElement('div');
  selectionBar.className = 'works-selection-bar';
  selectionBar.hidden = true;
  selectionBar.innerHTML = `<span class="works-selection-count" role="status" aria-live="polite"></span>
    <button type="button" class="secondary works-select-page">选择本页视频</button>
    <button type="button" class="secondary works-selection-clear">清空选择</button>
    <div class="works-selection-modes" role="group" aria-label="区域框选模式"><button type="button" class="secondary" data-selection-mode="add" aria-pressed="true">加选</button><button type="button" class="secondary" data-selection-mode="remove" aria-pressed="false">减选</button></div>
    <small>按住 Shift 移动或拖动鼠标框选范围；切换减选可移除范围内视频，翻页保留选择。</small>`;
  $('.works-hint').after(selectionBar);
  const progress = document.createElement('p');
  progress.className = 'subtitle works-batch-progress';
  progress.setAttribute('role', 'status');
  progress.setAttribute('aria-live', 'polite');
  progress.hidden = true;
  selectionBar.after(progress);
  const dialog = document.createElement('dialog');
  dialog.className = 'works-upscale-dialog';
  dialog.setAttribute('aria-labelledby', 'works-upscale-title');
  dialog.innerHTML = `<form method="dialog"><h3 id="works-upscale-title">全部超分</h3>
    <p>处理当前搜索和分类下所有页的原视频，保留原片。任务将依次执行。</p>
    <label><input type="radio" name="upscale-mode" value="skip" checked> <span><strong>跳过已超分</strong><small>已有任一引擎超分成片的视频将跳过。</small></span></label>
    <label><input type="radio" name="upscale-mode" value="all"> <span><strong>全部超分</strong><small>用当前超分设置重新处理，成功后替换同引擎成片。</small></span></label>
    <p class="works-upscale-scope"></p><div class="works-dialog-actions"><button class="secondary" value="cancel">取消</button><button class="primary" value="confirm">开始超分</button></div></form>`;
  root.append(dialog);
  const isVideo = work => work.media_type !== 'image';
  const isVariant = work => work.isUpscaleVariant || /-2x\.mp4$/i.test(work.filename || '');
  const original = work => isVideo(work) && !isVariant(work) && /\.mp4$/i.test(work.filename || '');
  const key = work => work.filename;
  const storageKey = () => `minimax-works-batch:${context().base}`;
  const message = text => { progress.hidden = false; progress.textContent = text; };

  function sync() {
    const ctx = context();
    controls.hidden = Boolean(window.MinimaxCloudPortal);
    $('.works-multiselect').setAttribute('aria-pressed', String(selecting));
    $('.works-multiselect').textContent = selecting ? '完成选择' : '多选';
    selectionBar.hidden = !selecting;
    $('.works-grid').classList.toggle('is-multiselect', selecting);
    $('.works-selection-count').textContent = `已选择 ${selected.size} 个视频`;
    selectionBar.querySelectorAll('[data-selection-mode]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.selectionMode === selectionMode)));
    $('.works-upscale-selected').disabled = busy || Boolean(receipt) || ![...selected.values()].some(original);
    $('.works-upscale-selected').textContent = selected.size ? `批量超分（${[...selected.values()].filter(original).length}）` : '批量超分';
    $('.works-upscale-all').disabled = busy || Boolean(receipt) || ['image', 'upscaled'].includes(ctx.type);
    $('.works-download-selected').hidden = !selecting;
    $('.works-download-selected').disabled = busy || !selected.size;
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
    if (!isVideo(work)) return;
    if (checked) selected.set(key(work), work); else selected.delete(key(work));
  }

  function choose(work, event) {
    if (!selecting && !event.shiftKey) return false;
    selecting = true;
    const index = visible.indexOf(work);
    if (event.shiftKey && anchor >= 0) {
      visible.slice(Math.min(anchor, index), Math.max(anchor, index) + 1).forEach(item => toggle(item, selectionMode === 'add'));
    } else toggle(work, !selected.has(key(work)));
    anchor = index;
    sync();
    return true;
  }

  function decorate(card, work) {
    if (!isVideo(work)) return;
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'work-select';
    checkbox.setAttribute('aria-label', `选择 ${work.filename}`);
    checkbox.hidden = !selecting;
    checkbox.checked = selected.has(key(work));
    checkbox.addEventListener('click', event => { event.stopPropagation(); choose(work, event); });
    card.prepend(checkbox);
    if (isVariant(work)) {
      const badge = document.createElement('span');
      badge.className = 'work-upscale-badge';
      badge.textContent = '2× 超分';
      card.querySelector('.work-image').append(badge);
    }
    card.addEventListener('dragstart', event => { if (selecting || event.shiftKey) event.preventDefault(); });
    card.addEventListener('keydown', event => {
      if (event.target === card && event.code === 'Space') { event.preventDefault(); event.stopPropagation(); choose(work, event); }
    });
  }

  // 锚点保存在网格内容坐标中：滚动时矩形仍覆盖原来的范围，空隙也可以起选。
  function inGrid(point) {
    if (!point || busy || !page.classList.contains('active') || dialog.open) return false;
    const bounds = grid.getBoundingClientRect(), viewport = page.getBoundingClientRect();
    return point.x >= bounds.left && point.x <= bounds.right && point.y >= Math.max(bounds.top, viewport.top)
      && point.y <= Math.min(bounds.bottom, viewport.bottom);
  }

  function beginRegion(point, dragging = false) {
    if (!inGrid(point)) return;
    finishRegion();
    selecting = true;
    sync();
    const bounds = grid.getBoundingClientRect();
    region = {x:point.x - bounds.left, y:point.y - bounds.top, point, start:point,
      before:new Map(selected), mode:selectionMode, dragging, moved:false};
    marquee.dataset.mode = selectionMode;
    marquee.querySelector('span').textContent = selectionMode === 'remove' ? '− 减选' : '+ 加选';
  }

  function drawRegion() {
    if (!region) return;
    const bounds = grid.getBoundingClientRect(), viewport = page.getBoundingClientRect();
    const end = region.point;
    if (Math.hypot(end.x - region.start.x, end.y - region.start.y) > 4) region.moved = true;
    if (!region.moved) return;
    const startX = bounds.left + region.x, startY = bounds.top + region.y;
    const left = Math.max(bounds.left, Math.min(startX, end.x));
    const right = Math.min(bounds.right, Math.max(startX, end.x));
    const top = Math.min(startY, end.y), bottom = Math.max(startY, end.y);
    selected.clear();
    for (const [id, work] of region.before) selected.set(id, work);
    for (const card of grid.querySelectorAll('.work-card')) {
      const box = card.getBoundingClientRect();
      if (box.right > left && box.left < right && box.bottom > top && box.top < bottom) {
        const work = visible.find(item => item.id === card.dataset.workId);
        if (work) toggle(work, region.mode === 'add');
      }
    }
    const clippedTop = Math.max(top, bounds.top, viewport.top), clippedBottom = Math.min(bottom, bounds.bottom, viewport.bottom);
    marquee.hidden = right <= left || clippedBottom <= clippedTop;
    Object.assign(marquee.style, {left:`${left}px`, top:`${clippedTop}px`, width:`${Math.max(0, right-left)}px`, height:`${Math.max(0, clippedBottom-clippedTop)}px`});
    sync();
  }

  function queueRegionPaint() {
    if (paint) return;
    paint = requestAnimationFrame(() => {
      paint = 0;
      if (!region) return;
      const viewport = page.getBoundingClientRect();
      const delta = region.point.y < viewport.top + 36 ? -14 : region.point.y > viewport.bottom - 36 ? 14 : 0;
      const previous = page.scrollTop;
      if (delta) page.scrollTop += delta;
      drawRegion();
      if (page.scrollTop !== previous) queueRegionPaint();
    });
  }

  function finishRegion(cancel = false) {
    if (!region) return;
    if (cancel) { selected.clear(); for (const [id, work] of region.before) selected.set(id, work); }
    else drawRegion();
    region = null;
    cancelAnimationFrame(paint); paint = 0;
    marquee.hidden = true;
    sync();
  }

  document.addEventListener('pointermove', event => {
    pointer = {x:event.clientX, y:event.clientY};
    if (!event.shiftKey) { finishRegion(); return; }
    if (!region) beginRegion(pointer, Boolean(event.buttons & 1));
    if (region) { region.point = pointer; queueRegionPaint(); }
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Shift' && !event.repeat && !event.target.closest('input:not([type="checkbox"]),textarea,[contenteditable="true"]')) beginRegion(pointer);
    if (event.key === 'Escape' && region) { event.preventDefault(); finishRegion(true); }
  });
  document.addEventListener('keyup', event => { if (event.key === 'Shift') finishRegion(); });
  grid.addEventListener('pointerdown', event => {
    if (!event.shiftKey || event.button !== 0) return;
    beginRegion({x:event.clientX,y:event.clientY}, true);
    if (region) event.preventDefault();
  });
  document.addEventListener('pointerup', () => {
    if (!region?.dragging) return;
    suppressClick = region.moved;
    finishRegion();
    setTimeout(() => { suppressClick = false; }, 0);
  });
  grid.addEventListener('click', event => {
    if (suppressClick) { event.preventDefault(); event.stopImmediatePropagation(); }
  }, true);
  page.addEventListener('scroll', () => { if (region) queueRegionPaint(); }, {passive:true});
  window.addEventListener('blur', () => finishRegion());
  selectionBar.querySelectorAll('[data-selection-mode]').forEach(button => button.onclick = () => {
    finishRegion(); selectionMode = button.dataset.selectionMode; sync();
  });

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
    const payload = all ? {query:ctx.query, media_type:ctx.type} : {filenames:[...selected.values()].filter(original).map(key)};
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
    message('正在打包视频，请稍候…');
    try {
      const ctx = context();
      const payload = all ? {query:ctx.query, media_type:'upscaled'} : {filenames:[...selected.values()].map(key)};
      const data = await api('/api/works/download-batches', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
      const link = document.createElement('a'); link.href = `${ctx.base}${data.url}`; link.download = all ? '超分视频.zip' : '所选视频.zip';
      document.body.append(link); link.click(); link.remove();
      message(`已准备 ${data.total} 个视频，正在打包下载。`);
    } catch (error) { message(`批量下载失败：${error.message || error}`); }
    finally { busy = false; sync(); }
  }

  $('.works-multiselect').onclick = () => { finishRegion(); selecting = !selecting; if (!selecting) selected.clear(); sync(); };
  $('.works-selection-clear').onclick = () => { finishRegion(); selected.clear(); anchor = -1; sync(); };
  $('.works-select-page').onclick = () => { visible.forEach(work => toggle(work, true)); sync(); };
  $('.works-upscale-selected').onclick = () => start(false);
  $('.works-upscale-all').onclick = () => {
    $('.works-upscale-scope').textContent = context().query ? `搜索范围：${context().query}` : '范围：全部原视频（所有页）';
    dialog.returnValue = ''; dialog.showModal();
  };
  dialog.addEventListener('close', () => { if (dialog.returnValue === 'confirm') start(true, dialog.querySelector('input:checked').value); });
  $('.works-download-selected').onclick = () => download(false);
  $('.works-download-all').onclick = () => download(true);
  return {
    choose, decorate,
    update(items) {
      finishRegion();
      const ctx = context();
      const nextScope = JSON.stringify([ctx.base, ctx.type, ctx.query]);
      if (scope !== nextScope) { selected.clear(); anchor = -1; scope = nextScope; }
      if (visible.map(key).join('\n') !== items.map(key).join('\n')) anchor = -1;
      visible = items;
      for (const work of items) if (selected.has(key(work))) selected.set(key(work), work);
      sync();
      if (!receipt) {
        try { receipt = JSON.parse(localStorage.getItem(storageKey())); } catch { /* 旧存储可忽略。 */ }
        if (receipt) { clearTimeout(timer); poll(); }
      }
    },
  };
}
