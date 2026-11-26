(() => {
  'use strict';

  const area = document.querySelector('#canvasArea');
  if (!area) return;
  const style = document.createElement('style');
  style.textContent = `
    .atlas-queue-dock{position:absolute;z-index:13;right:14px;top:50%;width:38px;height:76px;transform:translateY(-50%);overflow:visible}
    .atlas-queue-dock.open{width:216px;height:min(394px,calc(100% - 28px))}
    .atlas-queue-handle{position:absolute;right:0;top:50%;width:38px;height:76px;transform:translateY(-50%);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;border:1px solid var(--sy-line-strong);border-radius:19px;background:color-mix(in srgb,var(--sy-control) 96%,transparent);color:var(--sy-text);box-shadow:0 8px 24px var(--sy-shadow);cursor:pointer;font:750 12px/1 system-ui}
    .atlas-queue-handle:hover,.atlas-queue-handle:focus-visible{outline:2px solid var(--sy-accent);outline-offset:2px}
    .atlas-queue-handle .atlas-queue-symbol{font-size:17px;line-height:1}
    .atlas-queue-dock.has-running .atlas-queue-handle .atlas-queue-symbol{width:16px;height:16px;border:2px solid color-mix(in srgb,var(--sy-text) 24%,transparent);border-top-color:var(--sy-text);border-radius:50%;font-size:0;animation:atlas-queue-spin .9s linear infinite}
    .atlas-queue-dock.open .atlas-queue-handle{opacity:0;pointer-events:none}
    .atlas-queue-panel{position:absolute;right:0;top:50%;width:216px;max-height:100%;transform:translate(8px,-50%) scale(.97);transform-origin:right center;display:flex;flex-direction:column;overflow:hidden;border:1px solid var(--sy-line-strong);border-radius:13px;background:color-mix(in srgb,var(--sy-panel) 97%,transparent);color:var(--sy-text);box-shadow:0 18px 44px var(--sy-shadow);opacity:0;visibility:hidden;pointer-events:none;transition:opacity .18s,transform .2s,visibility .2s}
    .atlas-queue-dock.open .atlas-queue-panel{transform:translate(0,-50%) scale(1);opacity:1;visibility:visible;pointer-events:auto}
    .atlas-queue-head{display:flex;align-items:center;gap:7px;padding:9px 10px;border-bottom:1px solid var(--sy-line)}
    .atlas-queue-head b{margin-right:auto;font-size:12px}.atlas-queue-count{min-width:20px;height:20px;display:grid;place-items:center;border-radius:50%;background:var(--sy-control);font:700 10px/1 system-ui}
    .atlas-queue-pin{width:27px;height:27px;padding:5px;border:1px solid transparent;border-radius:6px;background:transparent;color:var(--sy-muted);cursor:pointer}
    .atlas-queue-pin svg{width:15px;height:15px;display:block}.atlas-queue-pin:hover,.atlas-queue-pin:focus-visible{border-color:var(--sy-line-strong);background:var(--sy-control);color:var(--sy-text);outline:0}.atlas-queue-pin[aria-pressed="true"]{background:var(--sy-accent);color:var(--sy-accent-text)}.atlas-queue-pin[aria-pressed="true"] svg{transform:rotate(-35deg)}
    .atlas-queue-list{min-height:0;overflow:auto;display:grid;align-content:start;gap:5px;padding:8px}.atlas-queue-empty{padding:18px 5px;text-align:center;color:var(--sy-muted);font-size:11px;line-height:1.5}
    .atlas-queue-job{width:100%;min-width:0;display:grid;grid-template-columns:42px minmax(0,1fr);gap:8px;align-items:center;padding:6px;border:1px solid transparent;border-radius:9px;background:transparent;color:var(--sy-text);text-align:left;cursor:pointer}
    .atlas-queue-job:hover,.atlas-queue-job:focus-visible,.atlas-queue-job.selected{border-color:var(--sy-line-strong);background:var(--sy-control);outline:0}
    .atlas-queue-thumb{position:relative;width:42px;height:50px;display:grid;place-items:center;overflow:hidden;border-radius:6px;background:var(--sy-control)}.atlas-queue-thumb img{width:100%;height:100%;object-fit:cover}.atlas-queue-thumb .atlas-queue-spinner{position:absolute;width:20px;height:20px;border:2px solid color-mix(in srgb,var(--sy-text) 22%,transparent);border-top-color:var(--sy-text);border-radius:50%;animation:atlas-queue-spin .9s linear infinite}.atlas-queue-thumb .atlas-queue-done{position:absolute;right:3px;bottom:3px;width:15px;height:15px;display:grid;place-items:center;border-radius:50%;background:var(--sy-accent);color:var(--sy-accent-text);font:900 10px/1 system-ui}
    .atlas-queue-job-copy{min-width:0}.atlas-queue-job-copy b,.atlas-queue-job-copy small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.atlas-queue-job-copy b{font-size:11px}.atlas-queue-job-copy small{margin-top:4px;color:var(--sy-muted);font-size:10px}.atlas-queue-time{font-variant-numeric:tabular-nums;color:var(--sy-text)}
    .atlas-queue-footer{display:flex;align-items:center;justify-content:space-between;gap:6px;padding:0 10px 9px;color:var(--sy-muted);font-size:10px}.atlas-queue-error{padding:0 10px 9px;color:var(--sy-muted);font-size:10px}
    .atlas-queue-action{flex-shrink:0;padding:5px 7px;border:1px solid var(--sy-line-strong);border-radius:6px;background:var(--sy-control);color:var(--sy-text);cursor:pointer;font:inherit;font-size:10px;white-space:nowrap}.atlas-queue-action:disabled{opacity:.45;cursor:default}.atlas-queue-action:focus-visible{outline:2px solid var(--sy-accent);outline-offset:1px}
    .atlas-queue-row{display:flex;align-items:center;min-width:0;gap:2px}.atlas-queue-row .atlas-queue-job{flex:1;width:0}.atlas-queue-delete{width:26px;height:28px;padding:5px;background:transparent;border-color:transparent}.atlas-queue-delete:hover{border-color:var(--sy-line-strong);background:var(--sy-control)}.atlas-queue-delete svg{display:block;width:14px;height:14px}
    .atlas-queue-preview{position:absolute;z-index:12;inset:14px 52px 14px 14px;display:none;place-items:center;padding:14px;border:1px solid var(--sy-line-strong);border-radius:12px;background:color-mix(in srgb,var(--sy-stage) 88%,transparent);backdrop-filter:blur(7px)}.atlas-queue-preview.show{display:grid}
    .atlas-queue-preview-card{width:min(100%,390px);max-height:100%;display:flex;flex-direction:column;overflow:hidden;border:1px solid var(--sy-line-strong);border-radius:12px;background:var(--sy-panel);box-shadow:0 18px 44px var(--sy-shadow)}
    .atlas-queue-preview-image{position:relative;min-height:150px;max-height:min(52vh,460px);display:grid;place-items:center;overflow:hidden;background:var(--sy-control)}.atlas-queue-preview-image img{display:block;max-width:100%;max-height:min(52vh,460px);object-fit:contain}.atlas-queue-preview-image [hidden]{display:none!important}.atlas-queue-preview-image .atlas-queue-spinner{position:absolute;width:40px;height:40px;border:3px solid color-mix(in srgb,var(--sy-text) 22%,transparent);border-top-color:var(--sy-text);border-radius:50%;animation:atlas-queue-spin .9s linear infinite}.atlas-queue-preview-meta{display:flex;align-items:center;gap:8px;padding:11px}.atlas-queue-preview-copy{min-width:0;flex:1}.atlas-queue-preview-copy b,.atlas-queue-preview-copy small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.atlas-queue-preview-copy b{font-size:12px}.atlas-queue-preview-copy small{font-size:11px;color:var(--sy-muted)}.atlas-queue-preview-meta button{border:1px solid var(--sy-line-strong);border-radius:6px;background:var(--sy-control);color:var(--sy-text);cursor:pointer}.atlas-queue-details{height:29px;padding:0 8px;font-size:11px}.atlas-queue-close{width:29px;height:29px;font-size:17px}
    @keyframes atlas-queue-spin{to{transform:rotate(360deg)}}
    @media(max-width:820px){.atlas-queue-dock{right:10px}.atlas-queue-preview{inset:10px 46px 10px 10px}.atlas-queue-dock.open{width:190px}.atlas-queue-panel{width:190px}}
    @media(prefers-reduced-motion:reduce){.atlas-queue-panel,.atlas-queue-handle{transition:none}.atlas-queue-spinner,.atlas-queue-dock.has-running .atlas-queue-symbol{animation-duration:2s}}
  `;
  document.head.append(style);

  const dock = document.createElement('div');
  dock.className = 'atlas-queue-dock';
  dock.id = 'atlasQueueDock';
  dock.setAttribute('aria-label', '生成版本停靠区');
  dock.innerHTML = '<div class="atlas-queue-panel"><div class="atlas-queue-head"><b>生成版本</b><button class="atlas-queue-pin" type="button" aria-label="固定展开" aria-pressed="false" title="固定展开"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 3h6l-1 6 4 4v2H6v-2l4-4-1-6Z M12 15v6"/></svg></button><span class="atlas-queue-count">0</span></div><div class="atlas-queue-list"></div><div class="atlas-queue-footer">点击任务快速查看</div><div class="atlas-queue-error" hidden></div></div><button class="atlas-queue-handle" type="button" aria-label="展开生成版本" aria-expanded="false"><span class="atlas-queue-symbol" aria-hidden="true">▣</span><span class="atlas-queue-handle-count">0</span></button>';
  const preview = document.createElement('div');
  preview.className = 'atlas-queue-preview';
  preview.id = 'atlasQueuePreview';
  preview.innerHTML = '<div class="atlas-queue-preview-card"><div class="atlas-queue-preview-image"><img alt="任务预览"><i class="atlas-queue-spinner" hidden></i></div><div class="atlas-queue-preview-meta"><div class="atlas-queue-preview-copy"><b></b><small></small></div><button class="atlas-queue-details" type="button">任务详情</button><button class="atlas-queue-close" type="button" aria-label="关闭快速预览">×</button></div></div>';
  area.append(preview, dock);
  const compareButton=document.createElement('button');compareButton.type='button';compareButton.className='atlas-queue-action atlas-queue-compare';compareButton.textContent='对比';compareButton.setAttribute('aria-label','对比生成版本与原图');compareButton.disabled=true;dock.querySelector('.atlas-queue-head b').after(compareButton);
  function compareTarget(){const valid=job=>job&&!!job.output_url&&!job.preparing&&['succeeded','partial'].includes(job.status)&&!hiddenIds.has(job.job_id);if(selectedId)return valid(lookup(selectedId))?lookup(selectedId):null;const doc=window.atlasLocalHost?.getDocument();return visibleJobs().find(job=>valid(job)&&(!doc?.document_id||(job.local_document_id||job.document_id)===doc.document_id||!!doc.source_image_id&&job.source_image_id===doc.source_image_id));}
  compareButton.onclick=()=>{const job=compareTarget();if(job)document.dispatchEvent(new CustomEvent(job.local_edit?'atlas-local-open-result':'atlas-version-compare',{detail:{job}}));};
  const clearButton = document.createElement('button');
  clearButton.type = 'button'; clearButton.className = 'atlas-queue-action atlas-queue-clear'; clearButton.textContent = '清空版本';
  dock.querySelector('.atlas-queue-head b').after(clearButton);
  const footer = dock.querySelector('.atlas-queue-footer');
  footer.innerHTML = '<span role="status">点击任务快速查看</span><button class="atlas-queue-action atlas-queue-undo" type="button" hidden>撤回删除</button>';
  const undoButton = footer.querySelector('button'), operationNote = footer.querySelector('span');
  for (const overlay of [dock, preview]) {
    overlay.addEventListener('pointerdown', event => event.stopPropagation());
    overlay.addEventListener('wheel', event => event.stopPropagation());
  }

  const handle = dock.querySelector('.atlas-queue-handle');
  const pin = dock.querySelector('.atlas-queue-pin');
  const list = dock.querySelector('.atlas-queue-list');
  const count = dock.querySelector('.atlas-queue-count');
  const handleCount = dock.querySelector('.atlas-queue-handle-count');
  const previewImage = preview.querySelector('img');
  const previewSpinner = preview.querySelector('.atlas-queue-spinner');
  const previewTitle = preview.querySelector('.atlas-queue-preview-copy b');
  const previewStatus = preview.querySelector('.atlas-queue-preview-copy small');
  const errorNote = dock.querySelector('.atlas-queue-error');
  const jobs = new Map();
  const localJobs = new Map();
  let selectedId = null;
  let pinned = false;
  let closeTimer = null;
  let fetching = false;
  let lastSignature = '';
  let library = {hidden:[],can_undo:false,undo_count:0}, libraryReady = false, mutating = false, libraryEpoch = 0;
  let hiddenIds = new Set();
  const currentDocumentId=()=>window.atlasLocalHost?.getDocument()?.document_id||'';
  const belongsToCurrent=(job,id=currentDocumentId())=>!!id&&(job.document_id||job.local_document_id)===id;

  function acceptLibrary(value) { library=value; hiddenIds=new Set(value.hidden); libraryReady=true; }
  async function editLibrary(action, versionIds=[]) {
    if (mutating || !libraryReady) return;
    const documentId=currentDocumentId();
    if(!documentId)return;
    mutating=true; libraryEpoch++; render();
    const epoch=libraryEpoch;
    try {
      const response=await fetch('/api/image-studio/atlas/versions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,version_ids:versionIds,document_id:documentId}),signal:AbortSignal.timeout(12000)});
      const value=await response.json();
      if(!response.ok)throw Error(value.detail||'版本操作失败');
      if(epoch!==libraryEpoch||documentId!==currentDocumentId())return;
      acceptLibrary(value); errorNote.hidden=true;
      operationNote.textContent=action==='undo'?'已撤回删除':action==='clear'?'已清空版本，可撤回':'已删除版本，可撤回';
    } catch(error) { errorNote.textContent=error.message+'，请刷新后核对并重试'; errorNote.hidden=false; }
    finally { mutating=false; render(); }
  }

  function isRunning(job) { return ['queued','running'].includes(job.status); }
  function isFinished(job) { return job.status === 'succeeded' || job.status === 'partial'; }
  function elapsed(job) {
    const start = Number(job.started_at || job.created_at) * 1000;
    const seconds = Number.isFinite(start) && start > 0 ? Math.max(0, Math.floor((Date.now() - start) / 1000)) : 0;
    return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
  }
  function title(job) {
    if (job.local_edit) return job.title || '局部编辑';
    const ids = [...new Set((job.groups || []).flatMap(group => group.slot_ids || []))];
    const names = ids.slice(0, 2).map(id => window.atlasQueueSlotName?.(id) || id);
    return names.length ? `${names.join('、')}${ids.length > 2 ? ' 等' : ''}` : `生成任务 ${String(job.job_id).slice(0, 8)}`;
  }
  function status(job) {
    if (isRunning(job)) return `${job.phase === 'mask' ? '识别修改范围' : job.phase === 'submission' ? '提交生图请求' : '生成中'} ${elapsed(job)}`;
    if (job.local_edit && ['failed','unknown'].includes(job.status)) {
      if (job.failure_stage === 'submission') return '提交状态待确认';
      if (job.preparing || job.failure_stage === 'preparation') return '尚未提交生图';
      if (job.failure_stage === 'alignment') return '图片已返回，可查看结果';
      if (job.failure_stage === 'provider') return job.status === 'unknown' ? '接口状态待确认' : '图片接口失败';
    }
    if (job.local_edit && job.status === 'succeeded') return job.applied ? '已显示' : job.stale ? '历史版本 · 范围已变化' : job.auto_apply ? '已保留到版本历史' : '历史版本';
    return ({succeeded:'已生成', partial:'部分完成', failed:'生成失败', unknown:'状态待确认'})[job.status] || '待处理';
  }
  function visibleJobs() {
    const documentId=currentDocumentId();
    return [...jobs.values(), ...localJobs.values()].filter(job => belongsToCurrent(job,documentId) && !job.trashed_at && job.status !== 'prepared' && !hiddenIds.has(job.job_id))
      .sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));
  }
  function signature() {
    return JSON.stringify([libraryReady,library.can_undo,library.undo_count,visibleJobs().map(job => [job.job_id, job.status, job.output_url, job.original_url, job.annotated_url, job.trashed_at, job.created_at, job.applied, job.stale, job.error, job.phase, job.failure_stage, (job.groups || []).map(group => group.slot_ids)])]);
  }
  function lookup(id) { return localJobs.get(id) || jobs.get(id); }
  function renderPreview() {
    const job = lookup(selectedId);
    if (!job || !belongsToCurrent(job) || job.trashed_at || job.status === 'prepared' || hiddenIds.has(job.job_id)) { preview.classList.remove('show'); selectedId = null; return; }
    previewTitle.textContent = title(job);
    previewStatus.textContent = status(job);
    if (job.error || job.warning) previewStatus.textContent += ' · ' + (job.error || job.warning);
    preview.querySelector('.atlas-queue-details').hidden = !!job.preparing;
    preview.querySelector('.atlas-queue-details').textContent = job.local_edit ? '查看局部结果' : '任务详情';
    const src = job.output_url || job.original_url || job.annotated_url || '';
    if (previewImage.getAttribute('src') !== src) previewImage.src = src;
    previewImage.hidden = !src;
    previewSpinner.hidden = !isRunning(job);
    preview.classList.add('show');
  }
  const publish=()=>document.dispatchEvent(new Event('atlas-queue-updated'));
  function render() {
    if(!window.StudioRouteActivity.isActive()) return;
    const visible = visibleJobs();
    clearButton.disabled=mutating||!libraryReady||!visible.some(job=>!job.preparing);
    undoButton.hidden=!library.can_undo; undoButton.disabled=mutating||!libraryReady;
    undoButton.title=`撤回上次删除的 ${library.undo_count} 个版本`;
    lastSignature = signature();
    count.textContent = handleCount.textContent = String(visible.length);
    const runningCount = visible.filter(isRunning).length;
    dock.classList.toggle('has-running', runningCount > 0);
    handle.setAttribute('aria-label', `展开生成版本：${visible.length} 个任务，${runningCount} 个生成中`);
    list.replaceChildren();
    if (!visible.length) {
      const empty = document.createElement('div');
      empty.className = 'atlas-queue-empty';
      empty.textContent = '暂无生成任务\n开始生成后可在这里查看进度';
      list.append(empty);
    }
    for (const job of visible) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'atlas-queue-job' + (job.job_id === selectedId ? ' selected' : '');
      button.dataset.jobId = job.job_id;
      const thumb = document.createElement('span'); thumb.className = 'atlas-queue-thumb';
      const thumbUrl = job.output_url || job.original_url || job.annotated_url;
      if (thumbUrl) { const image = document.createElement('img'); image.src = thumbUrl; image.alt = ''; thumb.append(image); }
      if (isRunning(job)) { const spinner = document.createElement('i'); spinner.className = 'atlas-queue-spinner'; spinner.setAttribute('aria-hidden', 'true'); thumb.append(spinner); }
      else if (isFinished(job)) { const mark = document.createElement('i'); mark.className = 'atlas-queue-done'; mark.textContent = '✓'; mark.setAttribute('aria-hidden', 'true'); thumb.append(mark); }
      const copy = document.createElement('span'); copy.className = 'atlas-queue-job-copy';
      const name = document.createElement('b'); name.textContent = title(job);
      const state = document.createElement('small'); state.textContent = status(job);
      if (isRunning(job)) state.classList.add('atlas-queue-time');
      copy.append(name, state); button.append(thumb, copy);
      button.addEventListener('click', () => { selectedId = job.job_id; render(); renderPreview(); });
      const row=document.createElement('div'); row.className='atlas-queue-row';
      const remove=document.createElement('button'); remove.type='button'; remove.className='atlas-queue-action atlas-queue-delete';
      remove.title=job.preparing?'正在准备生成':'删除版本'; remove.setAttribute('aria-label','删除版本：'+title(job)); remove.disabled=mutating||!libraryReady||!!job.preparing;
      remove.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7"/></svg>';
      remove.addEventListener('click',event=>{event.stopPropagation();editLibrary('delete',[job.job_id]);});
      row.append(button,remove); list.append(row);
    }
    if (selectedId) renderPreview();
    compareButton.disabled=!compareTarget();
    publish();
  }
  function updateTimes() {
    if(!window.StudioRouteActivity.isActive()) return;
    for (const button of list.querySelectorAll('.atlas-queue-job')) {
      const job = lookup(button.dataset.jobId);
      if (job && isRunning(job)) button.querySelector('small').textContent = status(job);
    }
    if (selectedId && lookup(selectedId) && isRunning(lookup(selectedId))) previewStatus.textContent = status(lookup(selectedId));
  }
  function storeJob(job) {
    if (!job?.job_id) return;
    if(job.document_id&&job.slot_snapshots&&job.groups?.length){
      jobs.delete(job.job_id);
      for(const [index,group] of job.groups.entries())jobs.set(job.job_id+'--'+group.group_id,{
        ...job,job_id:job.job_id+'--'+group.group_id,parent_job_id:job.job_id,
        groups:[group],status:group.status==='prepared'&&job.status==='running'?'queued':group.status,
        output_url:group.output_url,created_at:job.created_at+index/100000,error:group.error,
      });
    }else jobs.set(job.job_id, job);
  }
  function upsert(job) {
    storeJob(job);
    if (signature() !== lastSignature) render();
    else updateTimes();
  }
  async function refresh() {
    if (fetching) return;
    fetching = true;
    const epoch=libraryEpoch;
    const documentId=currentDocumentId();
    try {
      const [response, local, libraryResponse] = await Promise.all([
        fetch('/api/image-studio/atlas/jobs', {signal: AbortSignal.timeout(12000)}),
        window.atlasLocalEditor?.queueJobs() || Promise.resolve(null),
        documentId ? fetch('/api/image-studio/atlas/versions?document_id='+encodeURIComponent(documentId), {signal: AbortSignal.timeout(12000)}) : null,
      ]);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      if (libraryResponse && !libraryResponse.ok) throw new Error(`版本列表 HTTP ${libraryResponse.status}`);
      const savedLibrary=libraryResponse?await libraryResponse.json():{hidden:[],can_undo:false,undo_count:0};
      if(documentId&&documentId===currentDocumentId()&&epoch===libraryEpoch&&!mutating)acceptLibrary(savedLibrary);
      const records = await response.json();
      if (!Array.isArray(records)) throw new Error('任务列表格式无效');
      jobs.clear();
      for (const job of records) storeJob(job);
      if (local) { localJobs.clear(); for (const job of local) localJobs.set(job.job_id, job); }
      errorNote.hidden = true;
      if (signature() !== lastSignature) render();else publish();
    } catch (error) {
      errorNote.textContent = '列表暂时无法更新';
      errorNote.hidden = false;
    } finally { fetching = false; if(documentId!==currentDocumentId())void refresh(); }
  }
  function open() { clearTimeout(closeTimer); dock.classList.add('open'); handle.setAttribute('aria-expanded', 'true'); }
  function close() {
    clearTimeout(closeTimer);
    if (pinned) return;
    closeTimer = setTimeout(() => {
      if (pinned || dock.matches(':hover')) return;
      dock.classList.remove('open'); handle.setAttribute('aria-expanded', 'false');
    }, 180);
  }
  function setPinned(value) {
    pinned = value; pin.setAttribute('aria-pressed', String(value));
    pin.setAttribute('aria-label', value ? '取消固定' : '固定展开'); pin.title = pin.getAttribute('aria-label');
    if (value) open(); else if (!dock.matches(':hover')) { dock.classList.remove('open'); handle.setAttribute('aria-expanded', 'false'); }
  }
  dock.addEventListener('pointerenter', open);
  dock.addEventListener('pointerleave', close);
  dock.addEventListener('focusin', open);
  dock.addEventListener('focusout', event => { if (!dock.contains(event.relatedTarget)) close(); });
  handle.addEventListener('click', () => dock.classList.contains('open') && !pinned ? close() : open());
  pin.addEventListener('click', () => setPinned(!pinned));
  clearButton.addEventListener('click',()=>editLibrary('clear'));
  undoButton.addEventListener('click',()=>editLibrary('undo'));
  preview.querySelector('.atlas-queue-close').addEventListener('click', () => { preview.classList.remove('show'); selectedId = null; render(); });
  preview.querySelector('.atlas-queue-details').addEventListener('click', () => {
    const job = lookup(selectedId);
    if (job) { preview.classList.remove('show'); document.dispatchEvent(new CustomEvent(job.local_edit ? 'atlas-local-open-result' : 'atlas-queue-open-job', {detail:{job}})); }
  });
  document.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    if (document.querySelector('.modal.show,#taskDetails[open]')) return;
    if (preview.classList.contains('show')) {
      event.preventDefault(); event.stopImmediatePropagation(); preview.classList.remove('show'); selectedId = null; render();
    } else if (dock.classList.contains('open') && !pinned) {
      event.preventDefault(); event.stopImmediatePropagation();
      dock.classList.remove('open'); handle.setAttribute('aria-expanded', 'false');
    }
  }, true);
  window.AtlasGenerationQueue = {refresh, upsert,
    snapshot:()=>structuredClone([...jobs.values(),...localJobs.values()]),
    setLocal(records) { localJobs.clear(); for (const job of records) localJobs.set(job.job_id, job); if (signature() !== lastSignature) render(); },
    show(id) { if (!lookup(id)) return; selectedId = id; open(); render(); renderPreview(); },
  };
  render();
  document.addEventListener('atlas-document-changed',()=>{libraryEpoch++;libraryReady=false;library={hidden:[],can_undo:false,undo_count:0};hiddenIds.clear();selectedId=null;preview.classList.remove('show');render();void refresh();});
  const stopRefresh = window.StudioRouteActivity.poll(refresh, () => [...jobs.values(), ...localJobs.values()].some(isRunning) ? 5000 : 60000);
  const stopTimes = window.StudioRouteActivity.poll(updateTimes, 1000);
  window.addEventListener('pagehide', () => { stopRefresh(); stopTimes(); }, {once:true});
})();
