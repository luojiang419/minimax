(() => {
  'use strict';
  let doc=null, currentJob=null, analysis=null, busy=false, tabsBusy=false;
  let saveChain=Promise.resolve();
  let documentHydration=Promise.resolve(),deletingSlot=false;
  const uploaded=new WeakMap();
  const tabsKey='atlas-ai-document-tabs-v1';
  const canvasHint=$('#canvasArea .view-hint').textContent;
  const generationDialog=document.createElement('dialog');
  generationDialog.id='generationSettingsDialog';
  generationDialog.innerHTML=`<form method="dialog" class="atlas-generation-form"><header><div><small>ATLAS IMAGE GENERATION</small><h2>生成参数</h2></div><button type="button" id="generationSettingsClose" aria-label="关闭生成参数">×</button></header><div class="atlas-generation-fields"><label class="atlas-generation-check"><input id="generationUsePreference" type="checkbox"> 跟随个人偏好中的图片生成设置</label><label>替换模式<select id="generationMode"><option value="precise">精确模式</option><option value="quick">快速模式</option></select></label><label>图片平台<select id="generationProvider"></select></label><label>生成模型<select id="generationModel"></select></label><label>分辨率<select id="generationResolution"><option value="2K">2K</option><option value="4K">4K</option></select></label><label class="atlas-generation-check"><input id="generationAdaptive" type="checkbox"> 自适应分辨率</label><p id="generationResolutionHint"></p><p id="generationSettingsStatus" role="status"></p></div><footer><button type="button" id="generationPrepare">预览并准备提交包</button><button type="button" id="generationSave">保存参数</button></footer></form>`;
  document.body.append(generationDialog);
  const generationStyle=document.createElement('style');generationStyle.textContent=`
    .ai-mode .actions #modeSelect{display:none}
    #generationSettingsDialog{position:fixed;inset:0;margin:auto;width:min(480px,calc(100vw - 28px));max-height:min(90vh,720px);padding:0;border:1px solid var(--sy-line-strong);border-radius:14px;background:var(--sy-panel);color:var(--sy-text);box-shadow:var(--sy-raised-shadow)}
    #generationSettingsDialog::backdrop{background:rgba(0,0,0,.6)}
    .atlas-generation-form header,.atlas-generation-form footer{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:15px 19px;border-bottom:1px solid var(--sy-line)}
    .atlas-generation-form header small{font-size:10px;color:var(--sy-muted);letter-spacing:.1em}.atlas-generation-form h2{margin:3px 0 0;font-size:17px}
    .atlas-generation-form header button{border:0;background:transparent;color:var(--sy-text);font-size:22px;cursor:pointer}
    .atlas-generation-fields{display:grid;gap:12px;padding:19px;overflow:auto;max-height:calc(90vh - 150px)}
    .atlas-generation-fields label{display:grid;gap:6px;font-size:12px;font-weight:700}.atlas-generation-fields select{width:100%;min-height:36px;border:1px solid var(--sy-line-strong);border-radius:7px;padding:0 9px;background:var(--sy-control);color:var(--sy-text)}
    .atlas-generation-fields .atlas-generation-check{display:flex;align-items:center;gap:9px;font-weight:600}.atlas-generation-check input{accent-color:var(--sy-accent)}
    #generationResolutionHint,#generationSettingsStatus{margin:0;font-size:11px;line-height:1.5;color:var(--sy-muted)}
    .atlas-generation-form footer{justify-content:flex-end;border-top:1px solid var(--sy-line);border-bottom:0;flex-wrap:wrap}
    .atlas-generation-form footer button{min-height:34px;padding:0 11px;border:1px solid var(--sy-line-strong);border-radius:7px;background:var(--sy-control);color:var(--sy-text);cursor:pointer}
    #generationSave{background:var(--sy-accent);color:var(--sy-accent-text);border-color:var(--sy-accent)}
  `;document.head.append(generationStyle);
  let generationPreferences={},generationCapabilities={};
  const tabRuntime=new Map();
  let documentTabs=(()=>{try{const saved=JSON.parse(window.minimaxAtlasStorage.getItem(tabsKey)||'[]');return Array.isArray(saved)?saved.filter(item=>/^[a-f0-9]{12}$/.test(item?.id)&&typeof item.name==='string'):[]}catch{return []}})();
  $('#modeSelect').value=window.minimaxAtlasStorage.getItem('atlas-ai-mode')==='quick'?'quick':'precise';
  $('#modeSelect').addEventListener('change',()=>window.minimaxAtlasStorage.setItem('atlas-ai-mode',$('#modeSelect').value));
  const terminal=new Set(['succeeded','partial','failed','unknown','cancelled']);
  const statusNames={prepared:'待生成',running:'生成中',succeeded:'候选已生成',partial:'部分区域失败',failed:'失败',unknown:'状态未知',cancelled:'已取消'};
  const documentBatches=new Map(),monitors=new Map();
  document.body.classList.add('ai-mode');
  const app=$('.app'),reviewModal=$('#modal'),galleryModal=$('#galleryModal');
  app.append(reviewModal,galleryModal);
  window.atlasQueueSlotName=id=>slots.find(slot=>'SLOT_'+slot.id===id)?.name;
  const taskDetails=document.createElement('dialog');taskDetails.id='taskDetails';taskDetails.setAttribute('aria-labelledby','taskDetailsTitle');
  taskDetails.innerHTML='<header><h2 id="taskDetailsTitle">任务详情</h2><button type="button" class="btn" aria-label="关闭任务详情" autofocus>×</button></header><div class="task-details-body"></div>';
  document.body.append(taskDetails);
  const detailRows=[...reviewModal.querySelectorAll('.check')];
  const detailsButton=document.createElement('button');detailsButton.type='button';detailsButton.className='btn';detailsButton.textContent='任务详情';detailsButton.setAttribute('aria-haspopup','dialog');
  detailRows[0].before(detailsButton);taskDetails.querySelector('.task-details-body').append(...detailRows);
  const detailChecks=[...taskDetails.querySelectorAll('.check b')];
  detailsButton.onclick=()=>taskDetails.showModal();taskDetails.querySelector('header button').onclick=()=>taskDetails.close();
  taskDetails.addEventListener('click',event=>{if(event.target===taskDetails){const r=taskDetails.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)taskDetails.close();}});
  window.addEventListener('keydown',event=>{if(event.key==='Escape'&&taskDetails.open){event.preventDefault();event.stopImmediatePropagation();taskDetails.close();}},true);
  const detailsStyle=document.createElement('style');detailsStyle.textContent=`
    #taskDetails{position:fixed;inset:0;margin:auto;width:min(440px,calc(100vw - 32px));max-height:80vh;padding:0;border:1px solid var(--sy-line-strong);border-radius:14px;background:var(--sy-panel);color:var(--sy-text);box-shadow:var(--sy-raised-shadow)}
    #taskDetails::backdrop{background:rgba(0,0,0,.55)}#taskDetails header{display:flex;align-items:center;justify-content:space-between;padding:14px 18px;border-bottom:1px solid var(--sy-line)}#taskDetails h2{margin:0;font-size:15px}#taskDetails header button{height:28px;padding:0 9px}#taskDetails .task-details-body{padding:8px 18px 18px}#taskDetails .check{gap:20px;border-color:var(--sy-line);padding:12px 0;font-size:12px}#taskDetails .check b{color:var(--sy-text);text-align:right;overflow-wrap:anywhere}#taskDetails .check:last-child{border-bottom:0}
  `;document.head.append(detailsStyle);
  $('#exportBtn').title='设置图片平台、模型与分辨率，并可预览提交包';
  const historyStyle=document.createElement('style');historyStyle.textContent=`
    #modal .preview-side>h3,#modal #jobStatus{display:none}
    .review-history{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;max-height:270px;overflow:auto;padding:0 0 18px;margin-bottom:18px;border-bottom:1px solid var(--sy-line)}
    .review-history button{padding:5px;border:1px solid var(--sy-line);border-radius:9px;background:var(--sy-control);color:var(--sy-text);min-width:0}
    .review-history button[aria-pressed="true"]{border-color:var(--sy-accent);box-shadow:0 0 0 1px var(--sy-accent)}
    .review-history img{display:block;width:100%;height:88px;object-fit:contain;border-radius:5px}
    .review-history span{display:block;font-size:11px;padding-top:6px}.review-history p{grid-column:1/-1;font-size:12px;color:var(--sy-muted)}
  `;document.head.append(historyStyle);
  const reviewHistory=document.createElement('div');reviewHistory.className='review-history';reviewHistory.setAttribute('aria-label','同一原图的生成历史');$('.preview-side').prepend(reviewHistory);
  let historyRequest=0;
  async function renderReviewHistory(job,presentation){
    const request=++historyRequest;reviewHistory.innerHTML='<p>正在载入生成历史…</p>';
    try{
      const records=await api('/jobs'+(job.source_image_id?'?source_image_id='+encodeURIComponent(job.source_image_id):''));if(request!==historyRequest)return;
      const source=job.source_image_id||records.find(item=>item.job_id===job.job_id)?.source_image_id;
      const versions=records.filter(item=>source&&item.source_image_id===source&&item.output_url&&!item.trashed_at).sort((a,b)=>a.created_at-b.created_at||a.job_id.localeCompare(b.job_id));
      reviewHistory.replaceChildren();
      if(!versions.length){reviewHistory.innerHTML='<p>这张原图还没有生成结果</p>';return;}
      versions.forEach((version,index)=>{
        const button=document.createElement('button');button.type='button';button.setAttribute('aria-pressed',String(version.job_id===job.job_id));button.title=`第 ${index+1} 次生成 · ${new Date(version.created_at*1000).toLocaleString()}`;
        const thumbnail=document.createElement('img');thumbnail.src=version.output_url;thumbnail.alt=`第 ${index+1} 次生成结果`;
        const label=document.createElement('span');label.textContent=`第 ${index+1} 次`;button.append(thumbnail,label);
        button.onclick=()=>{const mode=$('#compareSurface').classList.contains('swipe')?'swipe':'split';const view={zoom:previewState.zoom,panX:previewState.panX,panY:previewState.panY};showJob(version,presentation);Object.assign(previewState,view);setCompareMode(mode);};reviewHistory.append(button);
      });
    }catch(error){if(request===historyRequest){reviewHistory.replaceChildren();const notice=document.createElement('p');notice.textContent='历史加载失败：'+error.message;reviewHistory.append(notice);}}
  }
  const coordinateStyle=document.createElement('style');coordinateStyle.textContent=`
    body .coord-grid .field input{background:transparent!important;color:var(--sy-text)!important;border:0!important;box-shadow:none;caret-color:var(--sy-text);padding:2px 0;min-width:0}
    body .coord-grid .field label{color:var(--sy-muted)}
    body .coord-grid .field:focus-within{border-color:var(--sy-line-strong)!important;box-shadow:0 0 0 2px color-mix(in srgb,var(--sy-text) 8%,transparent)}
    body .coord-grid .field input::selection{background:color-mix(in srgb,var(--sy-text) 18%,var(--sy-control));color:var(--sy-text)}
  `;document.head.append(coordinateStyle);
  const libraryStyle=document.createElement('style');libraryStyle.textContent=`
    .compare-toolbar,.compare-viewport{background:var(--sy-stage)!important;border-color:var(--sy-line)!important}.compare-mode,.compare-icon,.compare-zoom{background:var(--sy-control)!important;border-color:var(--sy-line-strong)!important;color:var(--sy-text)!important}.compare-mode.active{background:var(--sy-accent)!important;border-color:var(--sy-accent)!important;color:var(--sy-accent-text)!important}.compare-viewport{position:relative}.compare-surface.split,.modal.review-page .compare-surface.split{width:min(94%,1480px);height:clamp(520px,calc(100vh - 184px),1080px);aspect-ratio:auto;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:1px;background:var(--sy-line-strong)}.compare-surface.split .compare-pane{display:grid;place-items:center;background:var(--sy-control)}.compare-surface.split .compare-pane img{width:100%;height:100%;object-fit:contain}.compare-label{position:absolute;z-index:8;top:9px;background:var(--sy-accent);color:var(--sy-accent-text);border-radius:5px;padding:4px 7px;font-size:.62rem;font-weight:800;pointer-events:none}.original-label{left:calc(25% - 24px)}.result-label{left:calc(75% - 31px)}.compare-viewport.swipe-active .result-label{left:calc(var(--compare-split,50%) + 9px);right:auto;transform:translateX(-100%)}.compare-divider{z-index:9;background:var(--sy-accent)!important}.compare-divider i{background:var(--sy-accent)!important}.gallery-tabs{display:flex;align-items:center;gap:7px;margin:0 0 15px}.gallery-tab,.gallery-download,.empty-trash,.work-menu button{border:1px solid var(--sy-line-strong);background:var(--sy-control);color:var(--sy-text);border-radius:6px;font:700 .7rem inherit;padding:7px 10px}.gallery-tab.active{background:var(--sy-accent);border-color:var(--sy-accent);color:var(--sy-accent-text)}.gallery-download{margin-left:auto}.gallery-download:disabled{opacity:.45}.work-card{position:relative}.work-select{position:absolute;z-index:3;left:8px;top:8px;padding:4px;background:var(--sy-panel);border-radius:4px}.work-select input{accent-color:var(--sy-accent)}.work-menu{display:none;position:absolute;inset:0;align-content:end;justify-content:center;gap:6px;padding:10px;background:color-mix(in srgb,var(--sy-panel) 84%,transparent)}.work-card:hover .work-menu,.work-card:focus-within .work-menu{display:flex}.empty-trash{position:fixed;right:28px;bottom:28px;background:var(--sy-accent);border-color:var(--sy-accent);color:var(--sy-accent-text);box-shadow:var(--sy-raised-shadow)}
  `;document.head.append(libraryStyle);
  const cardMenuStyle=document.createElement('style');cardMenuStyle.textContent=`
    .work-menu{position:absolute;z-index:4;top:auto!important;left:auto!important;right:8px;bottom:8px;display:flex;gap:5px;padding:0!important;background:transparent!important;opacity:0;transform:translateY(4px);pointer-events:none;transition:opacity .15s,transform .15s}.work-menu button{width:30px;height:30px;padding:0;border:1px solid var(--sy-line-strong);border-radius:6px;background:var(--sy-control);color:var(--sy-text);font-size:0;box-shadow:0 4px 12px var(--sy-shadow),inset 0 1px 0 color-mix(in srgb,var(--sy-text) 14%,transparent)}.work-menu button:before{font:700 14px/1 system-ui}.work-menu button[data-action="favorite"]:before{content:'☆'}.work-menu button[data-action="download"]:before{content:'↓'}.work-menu button[data-action="trash"]:before{content:'×'}.work-menu button:hover{background:var(--sy-accent);border-color:var(--sy-accent);color:var(--sy-accent-text);box-shadow:0 6px 16px var(--sy-shadow)}.work-card:hover .work-menu,.work-card:focus-within .work-menu{opacity:1;transform:none;pointer-events:auto}.work-meta{background:color-mix(in srgb,var(--sy-panel) 94%,transparent);border-top:1px solid var(--sy-line)}.work-meta b{color:var(--sy-text)!important;font-size:12px!important;font-weight:750!important;text-shadow:0 1px 2px var(--sy-shadow)}.work-meta span,.work-meta .work-status{color:color-mix(in srgb,var(--sy-text) 74%,var(--sy-muted))!important;font-size:11px!important;text-shadow:0 1px 2px var(--sy-shadow)}
  `;document.head.append(cardMenuStyle);
  const splitCompareStyle=document.createElement('style');splitCompareStyle.textContent=`
    .compare-viewport{display:block!important}.compare-surface.split,.modal.review-page .compare-surface.split,.compare-surface.swipe,.modal.review-page .compare-surface.swipe{position:relative!important;width:100%!important;max-width:none!important;height:100%!important;min-height:0!important;aspect-ratio:auto!important}.compare-surface.split{display:grid!important;grid-template-columns:minmax(0,1fr) minmax(0,1fr)!important;gap:0!important;background:transparent!important;transform:none!important}.compare-surface.swipe{display:grid!important;grid-template-columns:1fr!important;grid-template-rows:1fr!important}.compare-surface.split .compare-pane,.compare-surface.swipe .compare-pane{display:grid!important;place-items:center!important;min-width:0;min-height:0;background:var(--sy-control)!important}.compare-surface.swipe .compare-pane{position:relative!important;inset:auto!important;grid-area:1 / 1}.compare-surface.split .result-pane{border-left:1px solid var(--sy-line-strong)}.compare-surface .compare-pane img{width:100%!important;height:100%!important;object-fit:contain!important;user-select:none;-webkit-user-drag:none}.compare-surface.split .compare-pane img{transform:translate3d(var(--compare-pan-x,0px),var(--compare-pan-y,0px),0) scale(var(--compare-zoom,1));transform-origin:center;will-change:transform}.compare-surface .compare-pane>span{display:none!important}.compare-viewport:not(.swipe-active):after{content:'';position:absolute;z-index:7;top:0;bottom:0;left:50%;width:1px;background:var(--sy-line-strong);pointer-events:none}.compare-viewport .compare-label{background:color-mix(in srgb,var(--sy-panel) 62%,transparent);color:var(--sy-text);backdrop-filter:blur(4px)}.compare-viewport:not(.swipe-active) .compare-label{top:0;z-index:9;padding:5px 12px;border-radius:0;font-size:12px;font-weight:650;line-height:1.25}.compare-viewport:not(.swipe-active) .original-label{left:calc(50% - 3px);transform:translateX(-100%)}.compare-viewport:not(.swipe-active) .result-label{left:calc(50% + 3px);transform:none}
  `;document.head.append(splitCompareStyle);
  const compareGeometryStyle=document.createElement('style');compareGeometryStyle.textContent=`
    #modal .preview-wrap{display:flex!important;flex-direction:column;min-width:0;min-height:0;overflow:hidden}
    #modal #compareViewport{flex:1;position:relative;width:100%!important;height:auto!important;min-height:0!important;user-select:none}
    #modal #compareSurface{position:absolute!important;inset:0;width:100%!important;height:100%!important;transform:none!important;grid-template-rows:minmax(0,1fr)!important}
    #modal #compareSurface .compare-pane{position:relative!important;min-width:0;min-height:0;overflow:hidden}
    #modal #compareSurface.swipe .compare-pane{position:absolute!important;inset:0!important;width:100%;height:100%;border:0}
    #modal #compareSurface.swipe .original-pane{z-index:1}
    #modal #compareSurface.swipe .result-pane{z-index:2;clip-path:inset(0 0 0 var(--compare-split,50%))}
    #modal #compareSurface .compare-pane img{position:absolute;inset:0;display:block;min-width:0;min-height:0;width:100%!important;height:100%!important;object-fit:contain!important;transform:translate3d(var(--compare-pan-x,0px),var(--compare-pan-y,0px),0) scale(var(--compare-zoom,1));transform-origin:center;pointer-events:none}
    #modal .compare-viewport.swipe-active .original-label{left:calc(var(--compare-split,50%) - 3px);transform:translateX(-100%)}
    #modal .compare-viewport.swipe-active .result-label{left:calc(var(--compare-split,50%) + 3px);transform:none}
    @media(max-width:820px){#modal #compareViewport{flex:none;height:68vh!important;min-height:320px!important}}
  `;document.head.append(compareGeometryStyle);
  const reviewSidebarStyle=document.createElement('style');reviewSidebarStyle.textContent=`
    .modal.review-page .result-modal-body{grid-template-columns:minmax(0,1fr) 360px!important;gap:0!important}.modal.review-page .preview-side{padding:24px 22px!important;border-left:1px solid var(--sy-line)!important}.modal.review-page .preview-side h3{font-size:15px;margin:0 0 14px}.modal.review-page #jobStatus{margin:0 0 18px;padding:0 0 16px;border-bottom:1px solid var(--sy-line);font-size:13px;line-height:1.75;color:var(--sy-text)}.modal.review-page #jobGroups{display:flex;flex-wrap:wrap;gap:8px;max-height:148px;margin:0 0 16px;padding:0 0 16px;border-bottom:1px solid var(--sy-line);font-size:12px;line-height:1.6}.modal.review-page #jobGroups>div{width:100%}.modal.review-page #jobGroups img{height:74px!important;max-width:96px!important;margin:0!important;border-radius:4px}.modal.review-page .check{min-height:38px;padding:9px 0;font-size:12px;align-items:center}.modal.review-page .check b{max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px}.modal.review-page #jobLinks{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:20px}.modal.review-page #jobLinks .btn{width:100%;min-width:0;height:38px;padding:0 8px;font-size:12px;white-space:nowrap}.modal.review-page #retryFailed{width:100%;height:40px;margin-top:10px}.modal.review-page #modalDone{height:46px!important;margin-top:18px!important;font-size:13px}.modal.review-page #jobLinks .btn:last-child:nth-child(odd){grid-column:span 2}@media(max-width:980px){.modal.review-page .result-modal-body{grid-template-columns:minmax(0,1fr) 300px!important}.modal.review-page .preview-side{padding:18px 16px!important}}
  `;document.head.append(reviewSidebarStyle);
  const compareControlStyle=document.createElement('style');compareControlStyle.textContent=`
    .preview-wrap{position:relative!important;display:block!important}.compare-viewport{width:100%!important;height:100%!important;min-height:0!important}.compare-toolbar{position:absolute!important;z-index:20;left:18px;bottom:18px;height:38px!important;width:auto!important;padding:4px!important;border:1px solid var(--sy-line-strong)!important;border-radius:7px!important;background:color-mix(in srgb,var(--sy-panel) 82%,transparent)!important;box-shadow:0 8px 20px var(--sy-shadow);backdrop-filter:blur(8px)}.compare-toolbar .compare-modes,.compare-toolbar .compare-tools{gap:4px}.compare-toolbar .compare-mode,.compare-toolbar .compare-icon,.compare-toolbar .compare-zoom{height:28px!important}.compare-toolbar[hidden]{display:flex!important}@media(max-width:820px){.compare-toolbar{left:10px;bottom:10px}.compare-toolbar .compare-tools{display:none}}
  `;document.head.append(compareControlStyle);
  let galleryTab='all',galleryJobs=[],gallerySelection=new Set();
  function closeReview(){const inline=document.body.classList.contains('review-mode');reviewModal.classList.remove('show','review-page');document.body.classList.remove('review-mode');if(inline){document.body.classList.add('gallery-mode');galleryModal.classList.add('gallery-page','show');renderGallery();}}
  function openReview(job){showJob(job,'review');}
  document.addEventListener('close-review',closeReview);
  let reviewNavigation=0;
  async function openDocumentReview(){
    if(!doc)return message('请先载入原设计');
    const request=++reviewNavigation,documentId=doc.document_id;
    try{
      const documentInfo=await api('/documents/'+documentId);
      const source=documentInfo.source_image_id;
      if(!source)throw new Error('服务尚未加载审阅分组接口，请重启本地服务');
      const [ordinary,local]=await Promise.all([api('/jobs?source_image_id='+encodeURIComponent(source)),window.atlasLocalEditor?.outputJobs(documentId)||Promise.resolve([])]);
      const records=[...ordinary,...local];
      if(request!==reviewNavigation||doc.document_id!==documentId)return;
      const versions=records.filter(item=>item.output_url&&!item.trashed_at&&['succeeded','partial'].includes(item.status)).sort((a,b)=>b.created_at-a.created_at||b.job_id.localeCompare(a.job_id));
      if(!versions.length){message('当前原图暂无可审阅结果，请完成生成或检查回收站');return;}
      const saved=window.minimaxAtlasStorage.getItem('atlas-review-source:'+source);
      const previous=versions.find(item=>item.job_id===saved);
      const selected=versions[0].local_edit&&versions[0].created_at>(previous?.created_at||0)?versions[0]:previous||versions[0];
      if(selected.local_edit){await window.atlasLocalEditor.showOutput(selected);return;}
      closeGallery();activateReviewView();openReview(selected);
    }catch(error){message('无法打开审阅：'+error.message);}
  }
  document.addEventListener('open-review',openDocumentReview);
  async function api(path,options={}){
    const response=await fetch('/api/image-studio/atlas'+path,{...options,signal:options.signal||AbortSignal.timeout(45000)});
    const data=await response.json();
    if(!response.ok){const error=new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail||data));error.status=response.status;throw error;}
    return data;
  }
  const json=(method,data)=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  function message(text){toast(escapeHtml(text));}
  async function loadGenerationSettings(){
    const [cap,response]=await Promise.all([api('/capabilities'),fetch('/api/image-studio/atlas/preferences',{cache:'no-store'})]);
    if(!response.ok&&response.status!==404)throw new Error('无法读取个人图片生成偏好');
    generationCapabilities=cap;
    if(!generationCapabilities.generation_options)generationCapabilities.generation_options=[{
      id:cap.provider||'shiying',name:cap.provider||'shiying',
      models:[cap.generation_model||'gemini-3-pro-image-preview'],configured:!!cap.configured,
    }];
    generationPreferences=response.status===404
      ?JSON.parse(window.minimaxAtlasStorage.getItem('atlas-generation-settings-v1')||'{}')
      :await response.json();
    return effectiveGenerationSettings();
  }
  function effectiveGenerationSettings(){
    const options=generationCapabilities.generation_options||[];
    const saved=generationPreferences.atlas||{};
    const usePreference=saved.usePreference!==false;
    const preferredId=generationPreferences.defaultImageProvider||'shiying';
    const requestedId=usePreference?preferredId:saved.providerId;
    const provider=options.find(item=>item.id===requestedId&&item.configured)
      ||options.find(item=>item.id==='shiying'&&item.configured)
      ||options.find(item=>item.configured)||options.find(item=>item.id===requestedId)||options[0];
    const profile=generationPreferences.image?.[provider?.id]||{};
    const requestedModel=usePreference?profile.model:saved.model;
    const model=provider?.models.includes(requestedModel)?requestedModel:provider?.models[0]||'';
    const preferredResolution=usePreference?profile.resolution:saved.resolution;
    return {usePreference,mode:saved.mode||$('#modeSelect').value,providerId:provider?.id||'',model,
      resolution:String(preferredResolution||'2K').toUpperCase()==='4K'?'4K':'2K',
      adaptiveResolution:!!saved.adaptiveResolution,preferredUnavailable:usePreference&&preferredId!==provider?.id};
  }
  function generationFormValues(){
    return {usePreference:$('#generationUsePreference').checked,mode:$('#generationMode').value,
      providerId:$('#generationProvider').value,model:$('#generationModel').value,
      resolution:$('#generationResolution').value,adaptiveResolution:$('#generationAdaptive').checked};
  }
  function fillGenerationModels(selected=''){
    const provider=(generationCapabilities.generation_options||[]).find(item=>item.id===$('#generationProvider').value);
    $('#generationModel').replaceChildren(...(provider?.models||[]).map(model=>new Option(model,model)));
    if(provider?.models.includes(selected))$('#generationModel').value=selected;
  }
  function updateGenerationHint(){
    const width=doc?.width||0,height=doc?.height||0,adaptive=$('#generationAdaptive').checked;
    const selected=adaptive?(Math.max(width,height)>2048*1.4?'4K':'2K'):$('#generationResolution').value;
    $('#generationResolution').disabled=adaptive;
    $('#generationResolutionHint').textContent=width&&height
      ?`原图 ${width} × ${height} px → 本次使用 ${selected}。长边不超过 2K 基准的 140%（约 2867px）选 2K，超过选 4K。`
      :`本次使用 ${selected}；添加原图后可查看自适应选档。`;
  }
  function renderGenerationSettings(){
    const settings=effectiveGenerationSettings(),options=generationCapabilities.generation_options||[];
    $('#generationUsePreference').checked=settings.usePreference;
    $('#generationMode').value=settings.mode;
    const providerSelect=$('#generationProvider');
    providerSelect.replaceChildren(...options.map(item=>{const option=new Option(item.name+(item.configured?'':`（${item.unavailable_reason||'未配置密钥'}）`),item.id);option.disabled=item.configured===false;return option;}));
    providerSelect.value=settings.providerId;
    fillGenerationModels(settings.model);
    $('#generationResolution').value=settings.resolution;
    $('#generationAdaptive').checked=settings.adaptiveResolution;
    $('#generationSettingsStatus').textContent=!options.length?'没有配置图片模型。请先在 API 设置中添加图片平台和模型。'
      :settings.preferredUnavailable?'个人偏好的图片平台当前不可用，已选用可用的图片平台。'
      :'画幅比例由原图和槽位决定；模型、分辨率会保存到任务并用于实际生成，请选择支持参考图编辑的图片模型。';
    $('#generationSave').disabled=!options.length;
    $('#generationPrepare').disabled=!options.length||!doc;
    updateGenerationHint();
  }
  async function saveGenerationSettings(){
    const settings=generationFormValues();
    const response=await fetch('/api/image-studio/atlas/preferences',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({atlas:settings})});
    const data=await response.json().catch(()=>({}));
    if(!response.ok&&response.status!==404)throw new Error(data.detail||'保存生成参数失败');
    generationPreferences=response.status===404?{...generationPreferences,atlas:settings}:data;
    if(response.status===404)window.minimaxAtlasStorage.setItem('atlas-generation-settings-v1',JSON.stringify(generationPreferences));
    $('#modeSelect').value=settings.mode;
    window.minimaxAtlasStorage.setItem('atlas-ai-mode',settings.mode);
    generationDialog.close();return settings;
  }
  $('#generationProvider').addEventListener('change',()=>{$('#generationUsePreference').checked=false;fillGenerationModels();});
  $('#generationModel').addEventListener('change',()=>{$('#generationUsePreference').checked=false;});
  $('#generationResolution').addEventListener('change',()=>{$('#generationUsePreference').checked=false;updateGenerationHint();});
  $('#generationAdaptive').addEventListener('change',updateGenerationHint);
  $('#generationUsePreference').addEventListener('change',()=>{if($('#generationUsePreference').checked){generationPreferences.atlas={...generationPreferences.atlas,usePreference:true};renderGenerationSettings();}});
  $('#generationSettingsClose').onclick=()=>generationDialog.close();
  $('#generationSave').onclick=async()=>{try{await saveGenerationSettings();message('生成参数已保存');}catch(error){$('#generationSettingsStatus').textContent=error.message;}};
  $('#generationPrepare').onclick=async()=>{try{await saveGenerationSettings();lock(true);showJob(await prepare(),'dialog');}catch(error){message(error.message);}finally{lock(false);}};
  function documentRunning(id=doc?.document_id){return documentBatches.has(id)||(window.AtlasGenerationQueue?.snapshot()||[]).some(job=>!job.local_edit&&job.document_id===id&&['queued','running'].includes(job.status));}
  function refreshControls(){const running=documentRunning();$('#workspace').inert=false;$('#renderBtn').disabled=busy||tabsBusy||running||!doc;$('#exportBtn').disabled=busy||tabsBusy;$('#templateInput').disabled=busy||tabsBusy;$('#modeSelect').disabled=busy||tabsBusy;$('#scanBtn').disabled=busy||tabsBusy||running||!doc;$('#renderBtn').textContent=busy?'正在处理…':running?'生成中':'立即生成';renderTabs();}
  function lock(on){busy=on;refreshControls();}
  const generationNotice=document.createElement('div');generationNotice.setAttribute('role','status');generationNotice.style.cssText='padding:8px 12px;color:var(--sy-text);font-size:12px;line-height:1.6;grid-column:1/-1';generationNotice.hidden=true;$('.slot-tools').append(generationNotice);
  document.addEventListener('atlas-queue-updated',refreshControls);
  document.addEventListener('atlas-document-changed',()=>{generationNotice.hidden=true;refreshControls();});

  function persistTabs(){try{window.minimaxAtlasStorage.setItem(tabsKey,JSON.stringify(documentTabs))}catch{}document.dispatchEvent(new Event('atlas-tabs-changed'));}
  function rememberTab(data,name){
    const existing=documentTabs.find(item=>item.id===data.document_id);
    if(existing){if(name)existing.name=name;}
    else documentTabs.push({id:data.document_id,name:name||data.name||'设计图'});
    persistTabs();renderTabs();
  }
  function renderTabs(){
    const bar=$('#designTabs');if(!bar)return;bar.replaceChildren();
    const names=new Map();
    for(const item of documentTabs){
      const active=doc?.document_id===item.id;
      const wrapper=document.createElement('div');wrapper.className='design-tab-wrap'+(active?' active':'');
      const button=document.createElement('button');button.type='button';button.className='design-tab'+(doc?.document_id===item.id?' active':'');
      button.setAttribute('role','tab');button.setAttribute('aria-selected',String(doc?.document_id===item.id));
      button.disabled=busy||tabsBusy;button.title=item.name;
      const ordinal=(names.get(item.name)||0)+1;names.set(item.name,ordinal);
      button.textContent=ordinal>1?`${item.name} (${ordinal})`:item.name;
      button.onclick=()=>switchDocument(item.id);
      const close=document.createElement('button');close.type='button';close.className='design-tab-close';close.textContent='×';
      close.setAttribute('aria-label',`关闭原图标签：${item.name}`);close.title='关闭标签（Ctrl+W）';
      close.disabled=busy||tabsBusy;close.onclick=()=>closeDocument(item.id);
      wrapper.append(button,close);bar.append(wrapper);
    }
    const add=document.createElement('button');add.type='button';add.className='design-tab-add';add.textContent='＋';add.title='添加一张或多张图片作为原图，也可将图片拖入画布';add.setAttribute('aria-label','添加设计图');add.disabled=busy||tabsBusy;add.onclick=()=>$('#templateInput').click();bar.append(add);
  }
  function showEmptyDocument(){
    doc=null;window.minimaxAtlasStorage.removeItem('atlas-ai-document');
    state.files={};state.urls={};state.selected=0;slots.length=0;
    $('#artboard').style.display='none';
    $('.canvas-toolbar .title span').textContent='未打开原图';
    $('#canvasArea .view-hint').textContent='点击 ＋ 添加设计图，或拖入原图';
    build();policyToUI();window.atlasHistory?.activate(null);lock(false);document.dispatchEvent(new Event('atlas-document-changed'));
  }
  async function closeDocument(identifier){
    if(busy||tabsBusy)return;
    const index=documentTabs.findIndex(item=>item.id===identifier);if(index<0)return;
    tabsBusy=true;renderTabs();
    try{
      if(doc?.document_id===identifier){
        await persistBeforeNavigation();
        const next=documentTabs[index+1]||documentTabs[index-1];
        if(next){
          const data=await api('/documents/'+next.id);
          const runtime=tabRuntime.get(next.id);
          setDocument(data,false,runtime);
          if(!runtime){await hydrateReferences(data);cacheCurrent();}
        }else showEmptyDocument();
      }
      const runtime=tabRuntime.get(identifier);
      Object.values(runtime?.urls||{}).forEach(URL.revokeObjectURL);
      tabRuntime.delete(identifier);
      documentTabs=documentTabs.filter(item=>item.id!==identifier);
      persistTabs();
    }catch(error){message(`关闭标签失败：${error.message}`);}
    finally{tabsBusy=false;refreshControls();}
  }
  document.addEventListener('keydown',event=>{
    if(event.isComposing||event.altKey||event.shiftKey||!(event.ctrlKey||event.metaKey)||event.key.toLowerCase()!=='w')return;
    if(document.querySelector('.modal.show,#taskDetails[open],#generationSettingsDialog[open]'))return;
    if(!doc||busy||tabsBusy)return;
    event.preventDefault();event.stopImmediatePropagation();closeDocument(doc.document_id);
  },true);
  function cacheCurrent(){if(doc)tabRuntime.set(doc.document_id,{files:state.files,urls:state.urls,selected:state.selected,slots:structuredClone(slots)});}
  async function hydrateReferences(data){
    for(const [sid,rid] of Object.entries(data.reference_bindings||{})){
      if(doc?.document_id!==data.document_id)return;
      const index=slots.findIndex(slot=>'SLOT_'+slot.id===sid);if(index<0)continue;
      if(state.files[index]&&uploaded.get(state.files[index])?.reference_id===rid)continue;
      try{const ref=await api('/references/'+rid);const response=await fetch(ref.url);if(!response.ok)continue;const blob=await response.blob();if(doc?.document_id!==data.document_id)return;const live=slots.findIndex(slot=>'SLOT_'+slot.id===sid);if(live<0)continue;const file=new File([blob],sid+'-reference.png',{type:'image/png'});uploaded.set(file,ref);state.files[live]=file;state.urls[live]=URL.createObjectURL(file);}catch{}
    }
    build();window.atlasHistory?.syncBaseline();
  }
  async function persistBeforeNavigation(){
    await window.AtlasLayers?.flush();
    await window.atlasLocalEditor?.flushAll();
    await persistCurrentTab();
  }
  async function persistCurrentTab(){
    if(!doc)return;
    await documentHydration;
    for(const file of Object.values(state.files)){
      if(uploaded.has(file))continue;
      const body=new FormData();body.append('image',file);
      uploaded.set(file,await api('/references',{method:'POST',body}));
    }
    await save();cacheCurrent();
  }
  let historySaveTimer;
  document.addEventListener('atlas-history-restored',event=>{
    clearTimeout(historySaveTimer);
    const identifier=event.detail.documentId;
    historySaveTimer=setTimeout(async()=>{
      if(doc?.document_id!==identifier)return;
      try{await persistCurrentTab();}catch(error){message(`撤销状态保存失败：${error.message}`);}
    },600);
  });
  async function switchDocument(identifier){
    if(busy||tabsBusy||identifier===doc?.document_id)return;
    tabsBusy=true;renderTabs();
    try{
      await persistBeforeNavigation();
      const next=await api('/documents/'+identifier);
      const runtime=tabRuntime.get(identifier);
      setDocument(next,false,runtime);
      if(!runtime){await hydrateReferences(next);cacheCurrent();}
    }catch(error){
      if(error.status===404){documentTabs=documentTabs.filter(item=>item.id!==identifier);persistTabs();}
      message(`切换设计图失败：${error.message}`);
    }finally{tabsBusy=false;refreshControls();}
  }
  function setDocument(data,clearFiles=true,runtime=null,preserveEditor=false){
    doc=data;canvas.width=doc.width;canvas.height=doc.height;
    window.minimaxAtlasStorage.setItem('atlas-ai-document',doc.document_id);
    $('#artboard').style.display='';
    $('#canvasArea .view-hint').textContent=canvasHint;
    if(clearFiles){Object.values(state.urls).forEach(URL.revokeObjectURL);tabRuntime.delete(doc.document_id);}
    state.files=runtime?.files||{};state.urls=runtime?.urls||{};
    slots.length=0;
    if(runtime?.slots)slots.push(...structuredClone(runtime.slots));
    else doc.slots.forEach(s=>slots.push({id:s.slot_id.slice(5),key:s.slot_id,name:s.name,meta:s.kind,x:s.bbox[0],y:s.bbox[1],w:s.bbox[2],h:s.bbox[3],z:s.z_index,anchor:'保留原位样式',ai:s}));
    state.selected=runtime?.selected??Math.min(state.selected,Math.max(0,slots.length-1));
    $('.canvas-toolbar .title span').textContent=`${doc.width} × ${doc.height} px`;
    $('#artboard').style.aspectRatio=`${doc.width}/${doc.height}`;
    setCompareCanvas(doc.width,doc.height);
    $('#artboard > img').src=doc.base_url;
    build();policyToUI();fitView(false);rememberTab(data);window.atlasHistory?.activate(doc.document_id);
    document.dispatchEvent(new CustomEvent('atlas-document-changed',{detail:{preserveEditor}}));
    $('#canvasNote').textContent=slots.length?'参考图仅绑定内容，生成后查看原位设计效果':'请点击 AI 识别，或手动框选创建槽位';
  }
  function policyToUI(){
    const s=slots[state.selected];
    $('.inspector .inspect-body').inert=!s;
    if(!s){$('#aiProtectionLayer')?.replaceChildren();$('#bigNo').textContent='—';$('#selectedName').textContent='请识别或手动框选';return;}
    const p=s.ai||{};
    $('#styleInput').value=p.style||'保持原位设计效果、背景和构图比例';
    $('#poseSelect').value=p.pose||'reference';$('#backgroundSelect').value=p.background||'template_design';
    $('#protectInput').value=(p.protected_boxes||[]).map(b=>b.join(',')).join('\n');
    let layer=$('#aiProtectionLayer');if(!layer){layer=document.createElement('div');layer.id='aiProtectionLayer';layer.className='ai-protection-layer';$('#artboard').append(layer);}
    layer.replaceChildren();for(const box of p.protected_boxes||[]){const node=document.createElement('div');node.className='protected-region';node.style.cssText=`left:${box[0]/canvas.width*100}%;top:${box[1]/canvas.height*100}%;width:${box[2]/canvas.width*100}%;height:${box[3]/canvas.height*100}%`;layer.append(node);}
    $('#confidenceText').textContent=p.confidence<.8?'请复核':'可编辑';
  }
  function readPolicy(){
    const s=slots[state.selected];if(!s)return;
    const boxes=$('#protectInput').value.trim().split('\n').filter(Boolean).map(line=>{
      const values=line.split(/[,，\s]+/).map(Number);
      if(values.length!==4||values.some(v=>!Number.isInteger(v)))throw new Error('保护区每行需填 x,y,w,h 四个整数');
      return values;
    });
    s.ai={...(s.ai||{}),style:$('#styleInput').value,pose:$('#poseSelect').value,background:$('#backgroundSelect').value,protected_boxes:boxes};
  }
  document.addEventListener('slot-selected',policyToUI);
  $('#styleInput').addEventListener('input',()=>{const s=slots[state.selected];if(s)s.ai={...(s.ai||{}),style:$('#styleInput').value};});
  ['styleInput','poseSelect','backgroundSelect','protectInput'].forEach(id=>$('#'+id).addEventListener('change',()=>{try{readPolicy();window.atlasHistory?.record('修改槽位策略');}catch(e){message(e.message);}}));
  function save(){
    readPolicy();
    const identifier=doc.document_id;
    saveChain=saveChain.catch(()=>{}).then(async()=>{
      if(doc?.document_id!==identifier)throw Error('设计图已切换，请在对应设计图继续操作');
      const payloadSlots=slots.map(s=>({slot_id:'SLOT_'+s.id,name:s.name,kind:s.ai?.kind||s.meta||'scene',bbox:[s.x,s.y,s.w,s.h],z_index:s.z,style:s.ai?.style||'保持原位设计效果',pose:s.ai?.pose||'reference',background:s.ai?.background||'template_design',protected_boxes:s.ai?.protected_boxes||[],confidence:s.ai?.confidence??1}));
      const saved=await api('/documents/'+doc.document_id,json('PUT',{document_id:doc.document_id,name:doc.name,version:doc.version,width:doc.width,height:doc.height,slots:payloadSlots,reviewed:true,reference_bindings:Object.fromEntries(Object.entries(state.files).filter(([i,f])=>slots[Number(i)]&&uploaded.has(f)).map(([i,f])=>["SLOT_"+slots[Number(i)].id,uploaded.get(f).reference_id]))}));
      if(doc?.document_id!==identifier)return saved;
      doc=saved;window.minimaxAtlasStorage.setItem('atlas-ai-document',doc.document_id);
      if(saved.local_revision!==undefined&&window.atlasLocalEditor?.getState()?.revision!==saved.local_revision)await window.atlasLocalEditor?.reload();
      return saved;
    });
    return saveChain;
  }
  async function deleteSlot(i){
    if(!slots[i]||deletingSlot)return;
    const sid='SLOT_'+slots[i].id,identifier=doc.document_id;deletingSlot=true;
    try{await window.atlasLocalEditor.flushAll();await persistCurrentTab();if(doc?.document_id!==identifier)throw Error('设计图已切换');
      saveChain=saveChain.catch(()=>{}).then(async()=>{
        if(doc?.document_id!==identifier)throw Error('设计图已切换');
        const value=await api('/documents/'+identifier+'/local/layers/'+sid+'/delete',json('POST',{expected_revision:window.atlasLocalEditor.getState()?.revision||0,expected_document_version:doc.version}));
        window.atlasLocalEditor.acceptState(identifier,value);message(sid+' 已删除，对应效果已移除；可撤销恢复。');
      });
      await saveChain;
    }catch(error){message('删除标定失败：'+error.message);throw error;}finally{deletingSlot=false;}
  }
  document.addEventListener('slot-delete',e=>deleteSlot(e.detail.index).catch(()=>{}));
  document.addEventListener('keydown',event=>{
    if(event.key!=='Delete'||event.defaultPrevented||event.isComposing||event.keyCode===229||event.repeat||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return;
    if(!doc||deletingSlot||!slots[state.selected]||state.dragStart||state.slotDrag||state.panning||state.draftCut)return;
    if(event.target.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"])')||document.querySelector('.modal.show,dialog[open]'))return;
    if(document.body.matches('.gallery-mode,.review-mode')||$('#canvasArea').classList.contains('atlas-version-mode'))return;
    event.preventDefault();event.stopImmediatePropagation();deleteSlot(state.selected).catch(()=>{});
  },true);

  function acceptLocalDocument(data){
    const retainedSlotFiles=new Map();
    if(data.document_id!==doc?.document_id)return;
    const oldUrls=new Map(slots.map((slot,index)=>['SLOT_'+slot.id,state.urls[index]]));slots.forEach((slot,index)=>{if(state.files[index])retainedSlotFiles.set(data.document_id+':SLOT_'+slot.id,{file:state.files[index]});});
    const files={},urls={},selectedSid=slots[state.selected]?'SLOT_'+slots[state.selected].id:'';
    data.slots.forEach((slot,index)=>{const item=retainedSlotFiles.get(data.document_id+':'+slot.slot_id);if(item&&uploaded.get(item.file)?.reference_id===data.reference_bindings?.[slot.slot_id]){files[index]=item.file;urls[index]=oldUrls.get(slot.slot_id)||URL.createObjectURL(item.file);}});
    const selected=Math.max(0,data.slots.findIndex(slot=>slot.slot_id===selectedSid));
    for(const url of oldUrls.values())if(url&&!Object.values(urls).includes(url))URL.revokeObjectURL(url);setDocument(data,false,{files,urls,selected},true);cacheCurrent();
    documentHydration=hydrateReferences(data).then(cacheCurrent);
  }
  document.addEventListener('atlas-slot-created',async()=>{policyToUI();try{await persistCurrentTab();}catch(error){message(`标定框保存失败：${error.message}`);}});

  async function uploadDesignFiles(files){
    const images=Array.from(files||[]).filter(supportedImage);
    if(!images.length){if(files?.length)message('仅支持 PNG / JPG / WebP 设计图');return;}
    if(busy||tabsBusy){message('当前任务正在处理，请稍后添加设计图');return;}
    tabsBusy=true;lock(true);
    const added=[];let failures=0;
    try{
      await persistBeforeNavigation();
      for(const [index,file] of images.entries()){
        try{
          const body=new FormData();body.append('image',file);
          const result=await api('/documents',{method:'POST',body});
          rememberTab(result,file.name);added.push(result);
          if(images.length>1)message(`已导入 ${index+1} / ${images.length} 张设计图`);
        }catch(error){failures++;message(`${file.name} 上传失败：${error.message}`);}
      }
      if(added.length){setDocument(added[0],false);message(`已添加 ${added.length} 张设计图${failures?`，${failures} 张失败`:''}`);}
    }catch(error){message(`添加设计图失败：${error.message}`);}
    finally{tabsBusy=false;lock(false);}
  }
  $('#templateInput').addEventListener('change',e=>{const files=Array.from(e.target.files);e.target.value='';uploadDesignFiles(files)});
  const designArea=$('#canvasArea');let designDragDepth=0,internalDrag=false;
  function clearDesignDrag(){designDragDepth=0;designArea.classList.remove('design-dragover')}
  document.addEventListener('dragstart',e=>{if(e.target.closest('#artboard img')){e.preventDefault();clearDesignDrag();return;}internalDrag=true;clearDesignDrag()});
  document.addEventListener('dragend',()=>{internalDrag=false;clearDesignDrag()});
  designArea.addEventListener('pointerdown',clearDesignDrag,true);
  designArea.addEventListener('dragenter',e=>{if(internalDrag||!draggedFiles(e))return;e.preventDefault();designDragDepth++;designArea.classList.add('design-dragover')});
  designArea.addEventListener('dragover',e=>{if(internalDrag||!draggedFiles(e))return;e.preventDefault();e.dataTransfer.dropEffect='copy';designArea.classList.add('design-dragover')});
  designArea.addEventListener('dragleave',e=>{if(internalDrag||!draggedFiles(e))return;e.preventDefault();designDragDepth=Math.max(0,designDragDepth-1);if(!designDragDepth)clearDesignDrag()});
  designArea.addEventListener('drop',e=>{if(internalDrag||!draggedFiles(e))return;e.preventDefault();e.stopPropagation();clearDesignDrag();uploadDesignFiles(e.dataTransfer.files)});
  window.addEventListener('dragover',e=>{if(draggedFiles(e))e.preventDefault()});
  window.addEventListener('drop',e=>{if(draggedFiles(e)){e.preventDefault();clearDesignDrag()}internalDrag=false});
  window.addEventListener('blur',clearDesignDrag);
  $('#scanBtn').addEventListener('click',async()=>{
    if(!doc||busy||documentRunning())return;$('#analysisModal h3').textContent='复核识别结果';lock(true);$('#scanBtn').textContent='识别中…';
    try{
      const response=await api('/documents/'+doc.document_id+'/analyze',{method:'POST'});
      for(;;){
        const result=await api('/analyses/'+response.analysis_id);
        if(result.status==='running'){await new Promise(r=>setTimeout(r,2000));continue;}
        if(result.status!=='succeeded')throw new Error(result.error||'识别失败');
        analysis=result.document;
        $('#analysisNotice').textContent=`识别到 ${analysis.slots.length} 个设计单元；采用后会清空当前参考绑定。请检查框选、保护区和样式。`;
        $('#analysisRows').replaceChildren();
        for(const slot of analysis.slots){const row=document.createElement('article');row.textContent=`${slot.slot_id} ${slot.name} · [${slot.bbox.join(', ')}] · 置信度 ${Math.round(slot.confidence*100)}%\n${slot.style}`;$('#analysisRows').append(row);}
        $('#analysisModal').classList.add('show');break;
      }
    }catch(error){message(error.message);}finally{lock(false);$('#scanBtn').textContent='⌁ AI 识别';}
  });
  $('#cancelAnalysis').addEventListener('click',()=>$('#analysisModal').classList.remove('show'));
  $('#applyAnalysis').addEventListener('click',async()=>{
    try{const saved=await api('/documents/'+doc.document_id,json('PUT',{...analysis,reviewed:true,reference_bindings:{}}));setDocument(saved);window.atlasHistory?.record('采用识别槽位');$('#analysisModal').classList.remove('show');message('已采用识别结果，可继续调整框选和样式');}
    catch(error){message(error.message);}
  });

  const previewState={zoom:1,panX:0,panY:0,panning:false,splitDrag:false};
  function ensureCompareOverlay(){const viewport=$('#compareViewport'),divider=$('#compareDivider');$$('#compareSurface .compare-pane > span').forEach(label=>label.remove());if(divider.parentElement!==viewport)viewport.append(divider);if(!viewport.querySelector('.original-label')){const original=document.createElement('span'),result=document.createElement('span');original.className='compare-label original-label';original.textContent='原图';result.className='compare-label result-label';result.textContent='生成结果';viewport.append(original,result);}}
  function setCompareCanvas(width,height){ensureCompareOverlay();$('#compareSurface').style.aspectRatio=`${width}/${height}`;}
  function applyCompare(){const s=$('#compareSurface');s.style.transform='none';s.style.setProperty('--compare-pan-x',`${previewState.panX}px`);s.style.setProperty('--compare-pan-y',`${previewState.panY}px`);s.style.setProperty('--compare-zoom',previewState.zoom);$('#compareZoomReset').textContent=`${Math.round(previewState.zoom*100)}%`;}
  function resetCompare(){previewState.zoom=1;previewState.panX=0;previewState.panY=0;applyCompare();}
  function setCompareMode(mode){const swipe=mode==='swipe';$('#compareSurface').classList.toggle('swipe',swipe);$('#compareSurface').classList.toggle('split',!swipe);$('#compareDivider').hidden=!swipe;$('#compareViewport').classList.toggle('swipe-active',swipe);$$('.compare-mode').forEach(button=>button.classList.toggle('active',button.dataset.compareMode===mode));applyCompare();}
  function showComparison(job){setCompareCanvas(job.canvas?.width||canvas.width,job.canvas?.height||canvas.height);const hasResult=Boolean(job.output_url);$('#compareToolbar').hidden=false;$('#originalPreview').src=job.original_url;$('#resultPreview').src=job.output_url||job.annotated_url;$('#compareViewport .result-label').textContent=hasResult?'生成结果':'标定图';setCompareMode('split');resetCompare();}
  function link(label,href,download=false){const a=document.createElement('a');a.className='btn';a.textContent=label;a.href=href;if(download){const match=href.match(/\/jobs\/([a-f0-9]{12})\/download\/(result|qa|package)$/);a.download=match?`atlas-${match[1]}-${{result:'final.png',qa:'job.json',package:'submission.zip'}[match[2]]}`:'';}else a.target='_blank';$('#jobLinks').append(a);}
  function showJob(job,presentation='dialog'){
    if(job.source_image_id&&job.output_url)window.minimaxAtlasStorage.setItem('atlas-review-source:'+job.source_image_id,job.job_id);
    currentJob=job;window.minimaxAtlasStorage.setItem('atlas-ai-job',job.job_id);
    const inline=presentation==='review';document.body.classList.toggle('review-mode',inline);reviewModal.classList.toggle('review-page',inline);
    $('#modal').classList.add('show');
    $('#modal .modal-head h2').textContent=job.status==='prepared'?'提交包预览 · 编号标定图':'AI 替换候选 · 请审阅内容与样式';
    showComparison(job);
    renderReviewHistory(job,presentation);
    $('#jobStatus').textContent=`${statusNames[job.status]||job.status} · ${job.expected_calls} 组 · ${job.resolution||'2K'}\n${job.status==='prepared'?'已准备定位图与参考映射，尚未调用生成服务。':'不自动付费重试；生成结果仍需视觉审阅，AI 检查也可能误判。'}`;
    const checks=detailChecks;checks[0].textContent=job.job_id;checks[1].textContent=job.mode==='precise'?'精确模式':'快速模式';checks[2].textContent=({running:'AI 审阅中',passed:'AI 初审通过',issues:'发现问题',unavailable:'请人工复核'})[job.visual_review]||'待人工审阅';checks[3].textContent=job.qa?`${job.qa.changed_outside_allowed_region} px`:'—';
    $('#previewCount').textContent=job.groups.reduce((n,g)=>n+g.slot_ids.length,0)+' 个槽位';
    $('#jobGroups').replaceChildren();
    if(job.mode==='quick'&&job.qa){const protection=document.createElement('p');protection.textContent=job.qa.protected_composite?'整页坐标检查通过，未选区域已恢复原图。':'整页坐标未通过检查，当前为未保护的候选，请改用精确模式。';$('#jobGroups').append(protection);}
    if(job.review){const note=document.createElement('p');note.textContent=[job.review.summary,...(job.review.issues||[])].join('；');$('#jobGroups').append(note);}
    job.groups.forEach(group=>{
      const line=document.createElement('div');line.textContent=`${group.slot_ids.join(' / ')}：${statusNames[group.status]||group.status}${group.error?' · '+group.error:''}`;
      if(group.alignment?.needs_visual_check)line.textContent+=` · 上下文偏移 ${group.alignment.max_drift_px} px，请检查边界`;
      if(group.alignment&&!group.alignment.passed)line.textContent+=' · 检测到上下文偏差，请检查版式';
      $('#jobGroups').append(line);
      for(const ref of group.reference_images||[]){const anchor=document.createElement('a');anchor.href=ref.url;anchor.target='_blank';const thumb=document.createElement('img');thumb.src=ref.url;thumb.alt=ref.slot_id+' 参考图';thumb.style.cssText='height:70px;max-width:90px;object-fit:contain;margin:5px';anchor.append(thumb);$('#jobGroups').append(anchor);}
      if(group.candidate_url&&group.status!=='succeeded'){const a=document.createElement('a');a.href=group.candidate_url;a.target='_blank';a.textContent='查看未采用候选';line.append(a);}
    });
    $('#jobLinks').replaceChildren();
    if(job.status!=='running'&&!job.history_archived){const edit=document.createElement('button');edit.className='btn';edit.textContent='复制任务继续编辑';edit.onclick=async()=>{try{const copied=await api('/jobs/'+job.job_id+'/copy-document',{method:'POST'});window.minimaxAtlasStorage.setItem('atlas-ai-document',copied.document_id);window.minimaxAtlasStorage.setItem('atlas-ai-mode',job.mode);window.minimaxAtlasStorage.removeItem('atlas-ai-job');location.reload();}catch(e){message(e.message);}};$('#jobLinks').append(edit);}
    if(job.history_archived)link('查看原图',job.original_url);
    else{link('查看标定图',job.annotated_url);link('下载完整提交包',job.submission_url,true);}
    if(job.output_url){link(job.status==='partial'?'下载部分结果':'下载候选结果',job.result_download_url||job.output_url,true);link('下载任务与 QA',job.qa_download_url||job.manifest_url,true);}
    if(job.output_url&&!job.history_archived&&!['running','passed','issues'].includes(job.visual_review)){const review=document.createElement('button');review.className='btn';review.textContent='AI 检查内容与样式';review.onclick=()=>reviewJob(job.job_id);$('#jobLinks').append(review);}
    if(job.status==='prepared'){
      const run=document.createElement('button');run.className='btn primary';run.textContent=`开始 ${job.expected_calls} 组 ${job.resolution||'2K'} 生成`;run.onclick=()=>runPrepared(job.job_id).catch(e=>message(e.message));$('#jobLinks').append(run);
    }
    $('#retryFailed').hidden=!job.groups.some(g=>['failed','unknown','prepared'].includes(g.status))||['running','prepared'].includes(job.status);
  }
  document.addEventListener('atlas-version-compare',event=>{const item=event.detail.job;showJob({...item,job_id:item.parent_job_id||item.job_id,result_download_url:item.output_url},'dialog');});
  document.addEventListener('atlas-queue-open-job',async event=>{try{const item=event.detail.job;showJob(item.parent_job_id?await api('/jobs/'+item.parent_job_id):item,'dialog');}catch(error){message(error.message);}});
  async function reviewJob(identifier){
    const presentation=document.body.classList.contains('review-mode')?'review':'dialog';
    try{let job=await api('/jobs/'+identifier+'/review',{method:'POST'});showJob(job,presentation);while(job.visual_review==='running'){await new Promise(r=>setTimeout(r,2000));job=await api('/jobs/'+identifier);showJob(job,presentation);}}catch(e){message(e.message);}
  }
  async function prepare(options={}){
    if(!doc)throw new Error('原设计尚未载入');
    await loadGenerationSettings();
    const generation=options.generation||effectiveGenerationSettings();
    if(!generation.providerId)throw new Error('没有可用的图片平台，请先在 API 设置中配置');
    const bindings={};
    for(const [index,file] of Object.entries(state.files)){
      const s=slots[Number(index)];if(!s)continue;
      let ref=uploaded.get(file);
      if(!ref){const body=new FormData();body.append('image',file);ref=await api('/references',{method:'POST',body});uploaded.set(file,ref);}
      bindings['SLOT_'+s.id]=ref.reference_id;
    }
    const localBindings=await window.atlasLocalEditor?.batchBindings()||{};
    for(const [sid,refs] of Object.entries(localBindings))if(refs.length||!bindings[sid])bindings[sid]=refs;
    if(!Object.keys(bindings).length)throw new Error('请先向槽位添加参考图或填写局部修改要求');
    await save();
    const maskIds=await window.atlasLocalEditor?.prepareBatchMasks(bindings)||{};
    return api('/jobs/prepare',json('POST',{document_id:doc.document_id,version:doc.version,
      mode:generation.mode,bindings,mask_ids:maskIds,provider_id:generation.providerId,model:generation.model,
      resolution:generation.resolution,adaptive_resolution:generation.adaptiveResolution,concurrency:options.concurrency||4,auto_apply:true}));
  }
  function activateReviewView(){$('#artboard').classList.add('clean');$('#canvasNote').style.display='none';}
  async function monitor(identifier,presentation='review',ownerId){
    if(monitors.has(identifier))return monitors.get(identifier);
    const first=ownerId?null:await api('/jobs/'+identifier);
    if(monitors.has(identifier))return monitors.get(identifier);
    const batchDocumentId=ownerId||first?.document_id;
    const active=()=>!!batchDocumentId&&doc?.document_id===batchDocumentId;
    const notice=text=>{if(active()){generationNotice.hidden=false;generationNotice.textContent=text;}};
    const promise=(async()=>{
      if(batchDocumentId)documentBatches.set(batchDocumentId,identifier);
      refreshControls();
      document.dispatchEvent(new CustomEvent('atlas-batch-status',{detail:{documentId:batchDocumentId,running:true,phase:'submitted'}}));
      let started=Date.now(),phase='生成中';
      const tick=()=>{const elapsed=Math.max(0,Math.floor((Date.now()-started)/1000));notice(`${phase} · ${Math.floor(elapsed/60)}分${String(elapsed%60).padStart(2,'0')}秒 · 可添加或切换设计图继续编辑`);};
      const stopTick=window.StudioRouteActivity.poll(tick,1000);
      try{
        for(;;){
          const job=await api('/jobs/'+identifier);
          window.AtlasGenerationQueue?.upsert(job);
          started=(job.started_at||job.created_at)*1000||started;
          if(active()&&!tabsBusy&&!busy)await window.atlasLocalEditor?.reload(batchDocumentId);
          if(terminal.has(job.status)){
            if(job.document_id){
              const text=job.status==='cancelled'?'已取消采用后续结果；在途请求可能已计费。':['succeeded','partial'].includes(job.status)?(job.groups.some(g=>g.auto_retained>0)?'生成完成；较早或范围已变化的结果已保留到生成版本，当前画面保持最新操作。':'分组结果已显示，可继续编辑或撤销；历史版本可在生成版本中对比。'):'生成未完成，请到生成版本查看失败组。';
              notice(text);document.dispatchEvent(new CustomEvent('atlas-batch-status',{detail:{documentId:job.document_id,running:false,message:text}}));break;
            }
            if(active()&&['succeeded','partial'].includes(job.status)){activateReviewView();showJob(job,presentation);notice(job.status==='partial'?'部分生成完成，已进入审阅':'生成完成，已进入审阅');}
            else if(active()){const detail=job.groups?.map(g=>g.error).filter(Boolean).join('；')||job.error||statusNames[job.status];notice('生成未完成：'+detail);showJob(job,'dialog');}
            break;
          }
          tick();await new Promise(r=>setTimeout(r,window.StudioRouteActivity.isActive()?2000:15000));
        }
      }catch(error){notice('暂时无法获取进度，请到生成版本查看任务；请勿重复提交。');}
      finally{stopTick();if(documentBatches.get(batchDocumentId)===identifier)documentBatches.delete(batchDocumentId);document.dispatchEvent(new CustomEvent('atlas-batch-status',{detail:{documentId:batchDocumentId,running:false,phase:'finished'}}));refreshControls();}
    })();
    monitors.set(identifier,promise);
    try{await promise;}finally{monitors.delete(identifier);}
  }
  async function runPrepared(identifier,presentation='review',ownerId){
    const documentId=ownerId||(await api('/jobs/'+identifier)).document_id;
    if(documentBatches.has(documentId))return;
    documentBatches.set(documentId,identifier);refreshControls();window.minimaxAtlasStorage.setItem('atlas-ai-job',identifier);
    if(doc?.document_id===documentId){generationNotice.hidden=false;generationNotice.textContent='正在提交生成任务…';}
    try{const running=await api('/jobs/'+identifier+'/run',{method:'POST'});window.AtlasGenerationQueue?.upsert(running);await monitor(identifier,presentation,documentId);}
    catch(e){document.dispatchEvent(new CustomEvent('atlas-batch-status',{detail:{documentId,running:false,phase:'unknown',message:'提交状态待确认，请查看生成版本'}}));if(doc?.document_id===documentId){generationNotice.textContent='提交状态未确认，请到生成版本查看；请勿重复提交。';message(e.message);}}
    finally{if(documentBatches.get(documentId)===identifier)documentBatches.delete(documentId);refreshControls();}
  }
  $('#exportBtn').addEventListener('click',async()=>{try{await loadGenerationSettings();renderGenerationSettings();generationDialog.showModal();}catch(e){message(e.message);}});
  async function runBatch(options={}){
    if(busy||tabsBusy||!doc||documentRunning())return;
    const documentId=doc.document_id;lock(true);generationNotice.hidden=false;generationNotice.textContent='正在准备生成…';
    const publish=detail=>document.dispatchEvent(new CustomEvent('atlas-batch-status',{detail:{documentId,...detail}}));
    let job;
    try{
      await window.AtlasLayers?.flush();
      const bindings=await window.atlasLocalEditor?.batchBindings()||{};
      const slotIds=[...new Set([...Object.keys(bindings),...Object.keys(state.files).map(i=>slots[Number(i)]).filter(Boolean).map(s=>'SLOT_'+s.id)])];
      publish({running:true,phase:'preparing',slotIds,startedAt:Date.now()});
      job=await prepare(options);
    }catch(e){publish({running:false,phase:'failed',message:e.message});generationNotice.textContent='准备失败：'+e.message;message(e.message);throw e;}
    finally{lock(false);}
    await runPrepared(job.job_id,'review',documentId);
  }
  $('#renderBtn').addEventListener('click',()=>runBatch().catch(()=>{}));
  $('#retryFailed').addEventListener('click',async()=>{
    const job=currentJob;if(!job)return;
    const failed=job.groups.filter(g=>['failed','unknown','prepared'].includes(g.status));
    const unknown=failed.some(g=>g.status==='unknown');
    if(unknown&&!window.confirm('此前请求是否完成/扣费未知。请先核对服务端记录；继续重试可能再次扣费。确定重试？'))return;
    try{await api('/jobs/'+job.job_id+'/retry',json('POST',{group_ids:failed.map(g=>g.group_id),acknowledge_uncertain:unknown}));await monitor(job.job_id,'review',job.document_id);}catch(e){message(e.message);}
  });
  const historyButton=document.createElement('button');historyButton.className='btn';historyButton.textContent='作品管理';historyButton.id='historyBtn';$('#renderBtn').after(historyButton);
  function ensureGalleryControls(){if($('#galleryTabs'))return;const tabs=document.createElement('div');tabs.id='galleryTabs';tabs.className='gallery-tabs';tabs.innerHTML='<button class="gallery-tab active" data-tab="all">全部</button><button class="gallery-tab" data-tab="favorite">收藏</button><button class="gallery-tab" data-tab="trash">回收站</button><button class="gallery-download" id="galleryDownload" disabled>下载所选</button>';galleryModal.querySelector('.gallery-body').prepend(tabs);const empty=document.createElement('button');empty.id='emptyTrash';empty.className='empty-trash';empty.textContent='清空回收站';galleryModal.querySelector('.gallery-body').append(empty);tabs.addEventListener('click',e=>{const tab=e.target.dataset.tab;if(!tab)return;galleryTab=tab;gallerySelection.clear();renderGallery();});$('#galleryDownload').onclick=downloadSelected;empty.onclick=emptyTrash;}
  function renderGallery(){ensureGalleryControls();const visible=galleryJobs.filter(job=>galleryTab==='trash'?job.trashed_at:!job.trashed_at&&(galleryTab!=='favorite'||job.favorite));$('#galleryNotice').textContent=visible.length?`共 ${visible.length} 个作品，双击缩略图进入全屏审阅。`:'暂无作品。';$('#galleryGrid').replaceChildren();$$('.gallery-tab').forEach(button=>button.classList.toggle('active',button.dataset.tab===galleryTab));$('#emptyTrash').hidden=galleryTab!=='trash'||!visible.length;for(const job of visible){const card=document.createElement('article');card.className=`work-card ${job.status}`;card.innerHTML=`<label class="work-select"><input type="checkbox" ${gallerySelection.has(job.job_id)?'checked':''} aria-label="选择 ${escapeHtml(job.job_id)}"></label><img class="work-thumb" src="${job.output_url||job.annotated_url}" alt="${escapeHtml(job.job_id)} 缩略图"><div class="work-meta"><b>${escapeHtml(job.job_id)}</b><span>${job.mode==='precise'?'精确模式':'快速模式'} · <em class="work-status">${statusNames[job.status]||job.status}</em></span></div><div class="work-menu"><button data-action="favorite" aria-label="${job.favorite?'取消收藏':'收藏'}">${job.favorite?'取消收藏':'收藏'}</button><button data-action="download" aria-label="下载">下载</button><button data-action="trash" aria-label="${galleryTab==='trash'?'还原':'删除'}">${galleryTab==='trash'?'还原':'删除'}</button></div>`;card.querySelector('input').onchange=e=>{e.target.checked?gallerySelection.add(job.job_id):gallerySelection.delete(job.job_id);updateDownload();};card.ondblclick=e=>{if(e.target.closest('button,input'))return;document.body.classList.remove('gallery-mode');galleryModal.classList.remove('show','gallery-page');showJob(job,'review');if(job.status==='running')monitor(job.job_id,'review');};card.querySelector('.work-menu').onclick=async e=>{const button=e.target.closest('button[data-action]'),action=button?.dataset.action;if(!action)return;e.stopPropagation();if(action==='download')return downloadJob(job);const payload=action==='favorite'?{favorite:!job.favorite}:{trashed:galleryTab!=='trash'};try{await api('/jobs/'+job.job_id+'/library',json('PATCH',payload));await loadGallery();}catch(error){message(error.message);}};$('#galleryGrid').append(card);}updateDownload();}
  function updateDownload(){$('#galleryDownload').disabled=!gallerySelection.size;}
  async function loadGallery(){galleryJobs=await api('/jobs?include_trashed=true&include_archived=true');renderGallery();}
  async function downloadJob(job){const href=job.result_download_url||job.output_url;if(!href)return message('该作品尚无可下载结果');const a=document.createElement('a');a.href=href;a.download=`atlas-${job.job_id}-final.png`;document.body.append(a);a.click();a.remove();}
  async function downloadSelected(){for(const job of galleryJobs.filter(job=>gallerySelection.has(job.job_id)))await downloadJob(job);}
  async function emptyTrash(){try{const result=await api('/jobs/trash',{method:'DELETE'});gallerySelection.clear();await loadGallery();message(`已永久删除 ${result.removed} 个作品`);}catch(error){message(error.message);}}
  historyButton.onclick=async()=>{try{await loadGallery();document.body.classList.add('gallery-mode');galleryModal.classList.add('gallery-page','show');}catch(e){message(e.message);}};
  function closeGallery(){document.body.classList.remove('gallery-mode');galleryModal.classList.remove('show','gallery-page');requestAnimationFrame(syncAnnotationLayer);}
  $('#galleryClose').addEventListener('click',closeGallery);
  window.addEventListener('keydown',event=>{if(event.key==='Escape'&&galleryModal.classList.contains('show')&&!reviewModal.classList.contains('show')){event.preventDefault();event.stopImmediatePropagation();closeGallery();}},true);
  $$('.compare-mode').forEach(button=>button.addEventListener('click',()=>setCompareMode(button.dataset.compareMode)));
  function setCompareZoom(next){previewState.zoom=Math.max(.1,Math.min(8,next));applyCompare();}
  $('#compareZoomOut').addEventListener('click',()=>setCompareZoom(previewState.zoom/1.2));
  $('#compareZoomIn').addEventListener('click',()=>setCompareZoom(previewState.zoom*1.2));
  $('#compareZoomReset').addEventListener('click',resetCompare);$('#compareFit').addEventListener('click',resetCompare);
  const compareViewport=$('#compareViewport'),compareSurface=$('#compareSurface');
  compareViewport.addEventListener('wheel',e=>{e.preventDefault();setCompareZoom(previewState.zoom*(e.deltaY<0?1.12:.893));},{passive:false});
  compareViewport.addEventListener('pointerdown',e=>{if(e.button!==0)return;e.preventDefault();if(e.target.closest('#compareDivider')){previewState.splitDrag=true;}else{previewState.panning=true;previewState.start={x:e.clientX,y:e.clientY,panX:previewState.panX,panY:previewState.panY};compareViewport.classList.add('panning');}compareViewport.setPointerCapture?.(e.pointerId);});
  compareViewport.addEventListener('pointermove',e=>{if(previewState.splitDrag){const r=compareViewport.getBoundingClientRect(),split=Math.max(4,Math.min(96,(e.clientX-r.left)/r.width*100));compareViewport.style.setProperty('--compare-split',`${split}%`);}else if(previewState.panning){previewState.panX=previewState.start.panX+e.clientX-previewState.start.x;previewState.panY=previewState.start.panY+e.clientY-previewState.start.y;applyCompare();}});
  function endComparePointer(e){previewState.panning=false;previewState.splitDrag=false;compareViewport.classList.remove('panning');compareViewport.releasePointerCapture?.(e.pointerId)}
  compareViewport.addEventListener('pointerup',endComparePointer);compareViewport.addEventListener('pointercancel',endComparePointer);
  $('#scanBtn').addEventListener('click',()=>{$('#applyAnalysis').hidden=false;});
  async function init(){
    lock(true);
    try{
      const history=await api('/history/tasks');
      if(history.retention==='none'){documentTabs=[];window.minimaxAtlasStorage.removeItem('atlas-ai-document');persistTabs();}
      const saved=window.minimaxAtlasStorage.getItem('atlas-ai-document');
      const identifiers=[...new Set([saved,...documentTabs.map(item=>item.id)].filter(Boolean))];
      const restored=await Promise.all(identifiers.map(async identifier=>{
        try{return {identifier,data:await api('/documents/'+identifier)};}catch(error){return {identifier,error};}
      }));
      // 旧版自动创建的示例仅关闭标签，服务端文档与生成历史继续保留。
      // 同名的用户图片须同时匹配内置底图像素指纹，才视为此示例。
      const available=restored.map(item=>item.data).filter(data=>data&&!(data.name==='Collage-03'&&data.source_image_id==='c290d057e26c6f7f6e02b50ea3b325df82d95f544f401f7b3a9207a036135040'));
      const unavailable=restored.filter(item=>item.error&&item.error.status!==404);
      documentTabs=documentTabs.filter(item=>available.some(data=>data.document_id===item.id)||unavailable.some(data=>data.identifier===item.id));
      const result=available.find(data=>data.document_id===saved)||available[0];
      if(!result&&unavailable.length)throw unavailable[0].error;
      if(result){
        setDocument(result);
        await hydrateReferences(result);cacheCurrent();
      }else showEmptyDocument();
      persistTabs();renderTabs();
      const cap=await api('/capabilities');generationCapabilities=cap;if(!cap.configured||!cap.generator_available)message('AI 服务未配置完整，可先编辑槽位和设置生成参数');
    }catch(error){message(error.message);}finally{lock(false);}
    // 恢复全部在途任务，任务归属取服务端文档，不能绑定到当前标签。
    try{const jobs=await api('/jobs');for(const job of jobs)if(job.status==='running')void monitor(job.job_id,'review',job.document_id).catch(()=>{});}catch{}
  }
  window.atlasLocalHost={
    getDocument:()=>doc?structuredClone(doc):null,
    getSlots:()=>slots.map(s=>({...s})),
    getDocuments:()=>documentTabs.map(item=>({...item})),
    openDocument:async identifier=>{await switchDocument(identifier);if(doc?.document_id!==identifier)throw Error('无法切换到该结果的原设计，请结束当前操作后重试');},
    openDocuments:async documents=>{
      if(!documents.length)throw Error('请选择要编辑的图片');
      if(busy||tabsBusy)throw Error('当前编辑仍在处理，请稍后重试');
      await persistBeforeNavigation();
      documentTabs=[...new Map(documents.map(data=>[data.document_id,{id:data.document_id,name:data.name||'图片'}])).values()];
      persistTabs();renderTabs();
      await switchDocument(documents[0].document_id);
      if(doc?.document_id!==documents[0].document_id)throw Error('无法载入选中的图片');
    },
    selectedSlotId:()=>slots[state.selected]?'SLOT_'+slots[state.selected].id:'',
    saveDocument:async()=>{if(!doc)throw Error('请先打开设计图');const identifier=doc.document_id;await persistCurrentTab();if(doc?.document_id!==identifier)throw Error('设计图已切换，请在对应设计图继续操作');return structuredClone(doc);},
    acceptDocument:acceptLocalDocument,
    deleteSlot:sid=>deleteSlot(slots.findIndex(s=>'SLOT_'+s.id===sid)),
    generationSettings:()=>loadGenerationSettings(),
    generationOptions:()=>generationCapabilities.generation_options||[],
    notify:message,
    runBatch,
    cancelBatch:async()=>{const id=doc?.document_id,queued=(window.AtlasGenerationQueue?.snapshot()||[]).find(job=>job.document_id===id&&['queued','running'].includes(job.status)),identifier=documentBatches.get(id)||queued?.parent_job_id||queued?.job_id;if(!identifier)return;const job=await api('/jobs/'+identifier+'/cancel',{method:'POST'});window.AtlasGenerationQueue?.upsert(job);},
  };
  window.minimaxAtlasReady=init();
})();
