/* 图层拖动在浏览器实时预览，最终像素与修订由正式文档接口保存。 */
(()=>{
  'use strict';
  const host=window.atlasLocalHost,editor=window.atlasLocalEditor;if(!host||!editor)return;
  const q=s=>document.querySelector(s),escape=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const area=q('#canvasArea'),art=q('#artboard');
  const preview=window.createAtlasLayerPreview?.(art);
  const dock=document.createElement('div');dock.id='atlasLayersDock';dock.className='atlas-layers-dock';
  dock.innerHTML=`<button class="atlas-layers-handle" id="atlasLayersHandle" aria-label="图层" aria-expanded="false"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5"/></svg><small>图层</small><b id="atlasLayerCount">0</b></button><section class="atlas-layers-panel" aria-label="图层面板"><header><b>图层</b></header><div class="atlas-edit-controls"><button id="atlasGenerate" class="atlas-primary">立即生成</button><button id="atlasCancel" hidden>取消生成</button><p id="atlasLayerNotice" role="status"></p></div><div class="atlas-layer-actions"><button id="atlasLayerUndo" title="撤销上次修改">撤销</button><button id="atlasLayerRedo" title="重做上次修改">重做</button><button id="atlasHideAll">全部隐藏</button></div><div class="atlas-edit-mask-tools"><button id="atlasMaskToggle">预览蒙版</button><button id="atlasEllipse">椭圆</button><button id="atlasRectangle">矩形</button><button id="atlasBrush" aria-pressed="false">画笔减选</button><button id="atlasImportMask">导入蒙版</button><button id="atlasImportResult">导入结果</button></div><div class="atlas-layer-list" id="atlasLayers"></div><div class="atlas-layer-base"><b>▧ 原始底图 · 锁定</b><span id="atlasPixelQA">蒙版外 0 px</span></div><div class="atlas-layer-foot"><button id="atlasShowComposite">查看全部效果</button><button id="atlasExport">导出 PNG</button></div></section>`;
  area.append(dock);
  for(const type of ['pointerdown','wheel'])dock.addEventListener(type,e=>e.stopPropagation());
  const upload=document.createElement('input');upload.type='file';upload.accept='image/png,image/jpeg,image/webp';upload.hidden=true;dock.append(upload);
  let documentId='',local=null,configs=[],selected='',chain=Promise.resolve(),pending=0,pendingDocument='',batchRunning=false,importKind='',importSlot='',importDocument='';
  const note=message=>{q('#atlasLayerNotice').textContent=message;};
  const fail=error=>{note(error.message);host.notify(error.message);};
  const config=sid=>configs.find(c=>c.slot_id===sid);
  const preparations=new Map();
  const completed=c=>layerCopy(c).result;
  const duration=start=>{const seconds=Math.max(0,Math.floor((Date.now()-start)/1000));return Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');};
  function progress(sid){
    const jobs=window.AtlasGenerationQueue?.snapshot()||[];
    const job=jobs.filter(j=>(j.document_id||j.local_document_id)===documentId&&(j.slot_ids||j.groups?.flatMap(g=>g.slot_ids||[])||[]).includes(sid)).sort((a,b)=>b.created_at-a.created_at)[0];
    const prep=preparations.get(documentId);
    if(prep?.slotIds.includes(sid)&&(!job||job.created_at*1000<prep.startedAt)){
      if(prep.status!=='running'&&prep.revisions[sid]!==local?.drafts?.[sid]?.revision)return null;
      return {status:prep.status||'running',start:prep.startedAt};
    }
    const candidate=(local?.candidates||[]).find(c=>c.slot_id===sid);
    if(job&&(!candidate||job.created_at>=candidate.created_at||candidate.batch_job_id===(job.parent_job_id||job.job_id)))return {status:job.status,start:(job.started_at||job.created_at)*1000,error:job.error};
    return candidate?{status:candidate.status,start:candidate.created_at*1000,error:candidate.error}:null;
  }
  function currentMask(){const c=config(selected),slot=host.getSlots().find(s=>'SLOT_'+s.id===selected);return c&&slot?{id:documentId,sid:selected,doc:host.getDocument(),slot,slots:host.getSlots(),config:c,result:completed(c)}:null;}
  const masks=window.createAtlasMaskEditor({current:currentMask,fail,persist:persistMask,wait:()=>chain,change:async patch=>{const c=config(selected);if(!c)return;Object.assign(c,patch);render();await saveConfig({[selected]:patch});},mark:editing=>{q('#atlasLayers').querySelectorAll('[data-action=mask]').forEach(b=>b.classList.toggle('editing',editing&&b.closest('article').dataset.id===selected));}});
  let sliderDrag=false,sliderDirty=false,sliderSlot='',selectionAction=Promise.resolve();
  const latest=sid=>(local?.candidates||[]).find(c=>c.slot_id===sid&&c.status==='succeeded'&&!c.stale);
  const eyeIcon=visible=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>${visible?'':'<path d="m3 3 18 18"/>'}</svg>`;
  function layerCopy(c){
    const candidate=latest(c.slot_id),active=local?.active?.[c.slot_id];
    // 草稿更新只使候选不能再次应用，当前正在显示的完成图层仍可修蒙版。
    const result=(local?.candidates||[]).find(item=>item.id===active&&item.status==='succeeded')||candidate;
    const prompt=String(result?.draft?.prompt||'').replace(/\s+/g,' ').trim();
    const draft=local?.drafts?.[c.slot_id],draftPrompt=String(draft?.prompt||'').replace(/\s+/g,' ').trim();
    const task=progress(c.slot_id),running=task&&['queued','running'].includes(task.status);
    const waiting=!!(draftPrompt||draft?.references?.length)&&!candidate;
    // 旧分组结果只保存过槽位名，不把该占位名称继续当作操作描述。
    const operation=running?(draftPrompt||'生成中'):waiting?'待生成 · '+(draftPrompt||'按参考图替换'):result?.manual?'导入结果':result?.batch_job_id
      ?'分组生成'+(prompt&&!prompt.startsWith('分组生成 · ')?' · '+prompt:'')
      :result?'局部编辑'+(prompt?' · '+prompt:''):'等待编辑';
    const chars=Array.from(operation),brief=chars.length>36?chars.slice(0,36).join('')+'…':operation;
    const failure=task&&['failed','unknown','cancelled'].includes(task.status);
    const status=running?(task.status==='queued'?'排队中':'生成中'):failure?({failed:'生成失败',unknown:'状态待确认',cancelled:'已取消'}[task.status]):waiting?(active?'已显示 · 修改待生成':'修改已保存 · 待生成'):candidate&&candidate.id!==active?(active?'已显示 · 新版本已保存':'版本已保存'):active?'已显示':'待编辑';
    return {result,operation,brief,running,task,status:c.visible?status:'已隐藏 · '+status.replace('已显示','结果已更新')};
  }
  async function api(id,path,method='GET',body){
    const options={method,signal:AbortSignal.timeout(45000)};
    if(body instanceof FormData)options.body=body;else if(body!==undefined){options.headers={'Content-Type':'application/json'};options.body=JSON.stringify(body);}
    const response=await fetch('/api/image-studio/atlas/documents/'+id+'/local'+path,options),data=await response.json();
    if(!response.ok){const error=Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));error.status=response.status;throw error;}return data;
  }
  function sync(){
    const id=host.getDocument()?.document_id;if(!id){documentId='';local=null;configs=[];selected='';preview?.reset();render();masks.sync(null);return;}
    if(id!==documentId){documentId=id;configs=[];sliderDrag=false;sliderDirty=false;preview?.reset();}
    local=editor.getState()||{};
    selected=host.selectedSlotId();
    batchRunning=(window.AtlasGenerationQueue?.snapshot()||[]).some(j=>(j.document_id||j.local_document_id)===id&&['queued','running'].includes(j.status));
    if(!sliderDrag&&!sliderDirty&&(!pending||pendingDocument!==id)){configs=host.getSlots().map((s,i)=>({slot_id:'SLOT_'+s.id,visible:true,opacity:100,mask_kind:'candidate',mask_id:null,...local.layers?.['SLOT_'+s.id],order:local.layers?.['SLOT_'+s.id]?.order??i})).sort((a,b)=>a.order-b.order);}
    render();preview?.update(host.getDocument(),local,configs);masks.sync(currentMask());
  }
  function enqueue(task,id=documentId){
    const result=chain.catch(()=>{}).then(async()=>{if(host.getDocument()?.document_id!==id)throw Error('设计图已切换，请在对应设计图继续操作');await host.saveDocument();if(host.getDocument()?.document_id!==id)throw Error('设计图已切换，请在对应设计图继续操作');return task(id);});
    chain=result;result.catch(fail);return result;
  }
  function accept(id,value){editor.acceptState(id,value);if(id===documentId)local=value;}
  function saveConfig(overrides={}){
    const id=documentId,defaults={visible:true,opacity:100,mask_kind:'candidate',mask_id:null,mask_enabled:true};
    // 只记录本次改动字段；排队中的蒙版保存或生成完成不能被旧快照覆盖。
    const changes=configs.map(c=>{const before={...defaults,...local?.layers?.[c.slot_id]},patch={};for(const [key,value] of Object.entries(defaults)){const next=c[key]??value;if(next!==before[key])patch[key]=next;}return {slot_id:c.slot_id,patch:{...patch,...overrides[c.slot_id]}};});
    if(pendingDocument!==id){pendingDocument=id;pending=0;}pending++;
    const result=enqueue(async id=>{try{let value;const submit=()=>{const state=editor.getState(id),live=new Set(host.getSlots().map(s=>'SLOT_'+s.id)),ordered=[...changes.filter(c=>live.has(c.slot_id)),...[...live].filter(sid=>!changes.some(c=>c.slot_id===sid)).map(slot_id=>({slot_id,patch:{}}))];const layers=ordered.map(c=>{const current={...defaults,...state.layers?.[c.slot_id],...c.patch};return {slot_id:c.slot_id,...Object.fromEntries(Object.keys(defaults).map(k=>[k,current[k]]))};});return api(id,'/layers','PUT',{expected_revision:state.revision,layers});};try{value=await submit();}catch(error){if(error.status!==409)throw error;await editor.reload(id);value=await submit();}accept(id,value);}catch(error){await editor.reload(id);throw error;}});
    result.then(()=>{if(pendingDocument===id)pending--;sync();},()=>{if(pendingDocument===id)pending--;sync();});
    return result;
  }
  function render(){
    const list=q('#atlasLayers'),scroll=list.scrollTop,slots=host.getSlots(),shown=configs;q('#atlasLayerCount').textContent=shown.length;
    preview?.paint(configs);
    if(!sliderDrag&&!sliderDirty)list.innerHTML=[...shown].reverse().map(c=>{
      const slot=slots.find(s=>'SLOT_'+s.id===c.slot_id);if(!slot)return '';
      const copy=layerCopy(c),active=local?.active?.[c.slot_id],title=slot.id+' · '+copy.operation;
      const thumbnail=copy.result?.thumbnail_url||copy.result?.preview_url;
      const doc=host.getDocument(),maskImage=c.mask_id?c.mask_url:c.mask_kind==='candidate'?copy.result?.alpha_url:null;
      const maskMarkup=maskImage?`<span class="layer-mask-crop"><img src="${escape(maskImage)}" alt="蒙版" style="position:absolute;width:${doc.width/slot.w*100}%;height:${doc.height/slot.h*100}%;left:${-slot.x/slot.w*100}%;top:${-slot.y/slot.h*100}%;object-fit:fill"></span>`:c.mask_kind==='ellipse'?'<svg viewBox="0 0 30 36" aria-label="椭圆蒙版"><ellipse cx="15" cy="18" rx="14" ry="17" fill="white"/></svg>':'<span class="layer-mask-white" aria-label="白色蒙版"></span>';
      return `<article class="atlas-edit-layer${c.slot_id===selected?' selected':''}" data-id="${c.slot_id}" tabindex="0" aria-label="${escape('图层 '+title)}"><div class="layer-row"><button class="eye" data-action="eye" title="${c.visible?'隐藏':'显示'}这次修改" aria-label="${c.visible?'隐藏':'显示'}图层 ${slot.id}" aria-pressed="${c.visible}">${eyeIcon(c.visible)}</button><button class="layer-thumb" data-action="image" title="选择图层图像" aria-label="选择图层图像 ${slot.id}">${thumbnail?`<img src="${escape(thumbnail)}" alt="区域 ${slot.id}">`:'<span class="layer-number">'+slot.id+'</span>'}${copy.running?`<span class="layer-generating" role="status"><i class="layer-spinner" aria-hidden="true"></i><span>生成中</span><time data-start="${copy.task.start}">${duration(copy.task.start)}</time></span>`:copy.result?'<i class="layer-done" aria-hidden="true">✓</i>':''}</button><button ${copy.result?'':'disabled'} class="layer-mask-thumb${c.mask_enabled===false?' disabled-mask':''}" data-action="mask" title="编辑蒙版；Shift+点击禁用，Alt+点击查看灰度" aria-label="编辑图层 ${slot.id} 蒙版">${maskMarkup}${c.mask_enabled===false?'<i>×</i>':''}</button><div class="layer-copy"><b title="${escape(title)}">${slot.id} · ${escape(copy.brief)}</b><small title="${escape(copy.status)}">${escape(copy.status)}</small></div><button class="layer-delete" data-action="delete" title="删除标定及这层效果，可撤销" aria-label="删除标定 ${slot.id}">×</button></div>${c.slot_id===selected?`<div class="layer-edit"><button data-action="up" aria-label="上移图层" ${configs.indexOf(c)===configs.length-1?'disabled':''}>↑</button><button data-action="down" aria-label="下移图层" ${configs.indexOf(c)===0?'disabled':''}>↓</button><input type="range" min="0" max="100" value="${c.opacity}" aria-label="图层透明度"><output>${c.opacity}%</output><button data-action="revert" ${active?'':'disabled'} aria-label="清除此处图层结果">清除效果</button></div>`:''}</article>`;
    }).join('')||'<p class="atlas-layers-empty">暂无图层</p>';
    list.scrollTop=scroll;q('#atlasLayerUndo').disabled=!local?.can_undo;q('#atlasLayerRedo').disabled=!local?.can_redo;q('#atlasGenerate').disabled=batchRunning||preparations.get(documentId)?.status==='running';q('#atlasCancel').hidden=!batchRunning||!!preparations.get(documentId);
    q('#atlasHideAll').textContent=configs.some(c=>c.visible)?'全部隐藏':'全部显示';
    q('#atlasPixelQA').textContent=`蒙版外 ${local?.qa?.changed_outside||0} px`;

  }
  q('#atlasLayers').addEventListener('click',e=>{const item=e.target.closest('article');if(!item)return;const c=config(item.dataset.id),action=e.target.closest('[data-action]')?.dataset.action;if(!c)return;
    if(action==='mask'||action==='image'){const sid=c.slot_id,id=documentId,shift=e.shiftKey,alt=e.altKey;selectionAction=selectionAction.catch(()=>{}).then(async()=>{await editor.flushAll();if(id!==documentId)throw Error('设计图已切换，请重新选择图层');const index=host.getSlots().findIndex(s=>'SLOT_'+s.id===sid);if(index<0)return;select(index,false);selected=sid;editor.close();render();masks.sync(currentMask());if(action==='mask'){if(shift){const current=config(selected);current.mask_enabled=current.mask_enabled===false;render();await saveConfig({[selected]:{mask_enabled:current.mask_enabled}});}else await masks.open(alt?'gray':'overlay');}else await masks.use('select');});selectionAction.catch(fail);return;}
    if(!action&&!e.target.closest('input,button')){const index=slots.findIndex(s=>'SLOT_'+s.id===c.slot_id);if(index>=0){masks.use('select').catch(fail);focusSlotFromCard(index);const box=art.querySelector('.hotspot.active')?.getBoundingClientRect()||art.getBoundingClientRect();editor.open(c.slot_id,box.left+box.width/2,box.bottom).catch(fail);}return;}
    if(action==='eye'){c.visible=!c.visible;render();saveConfig({[c.slot_id]:{visible:c.visible}});}
    if(action==='up'||action==='down'){const i=configs.indexOf(c),j=i+(action==='up'?1:-1);if(j<0||j>=configs.length)return;[configs[i],configs[j]]=[configs[j],configs[i]];render();saveConfig();}
    if(action==='delete')enqueue(()=>host.deleteSlot(c.slot_id)).catch(()=>{});
    if(action==='revert')enqueue(async id=>accept(id,await api(id,'/revert/'+c.slot_id,'POST',{expected_revision:editor.getState().revision}))).catch(()=>{});
  });
  q('#atlasLayers').addEventListener('keydown',e=>{if(e.target.matches('article')&&['Enter',' '].includes(e.key)){e.preventDefault();e.target.click();}});
  q('#atlasLayers').addEventListener('pointerdown',e=>{if(e.target.matches('input[type=range]'))sliderDrag=true;});
  function finishSlider(){sliderDrag=false;if(sliderDirty){sliderDirty=false;const c=config(sliderSlot);saveConfig(c?{[sliderSlot]:{opacity:c.opacity}}:{});}}
  for(const type of ['pointerup','pointercancel'])document.addEventListener(type,()=>{if(sliderDrag)finishSlider();},true);
  window.addEventListener('blur',finishSlider);
  q('#atlasLayers').addEventListener('input',e=>{if(!e.target.matches('input[type=range]'))return;const c=config(e.target.closest('article').dataset.id);if(!c)return;c.opacity=Number(e.target.value);sliderSlot=c.slot_id;sliderDirty=true;e.target.nextElementSibling.textContent=c.opacity+'%';preview?.paint(configs);});
  q('#atlasLayers').addEventListener('change',e=>{if(e.target.matches('input[type=range]'))finishSlider();});
  q('#atlasLayerUndo').onclick=()=>editor.undo();q('#atlasLayerRedo').onclick=()=>editor.redo();
  q('#atlasShowComposite').onclick=()=>masks.use('select').then(()=>window.AtlasWorkspace?.showComposite()).catch(fail);
  q('#atlasHideAll').onclick=()=>{const visible=configs.some(c=>c.visible);configs.forEach(c=>c.visible=!visible);q('#atlasHideAll').textContent=visible?'全部显示':'全部隐藏';render();saveConfig(Object.fromEntries(configs.map(c=>[c.slot_id,{visible:c.visible}])));};
  q('#atlasGenerate').onclick=async()=>{const id=documentId;try{await chain;if(documentId!==id)throw Error('设计图已切换，请在对应设计图生成');await host.runBatch({});}catch(error){fail(error);}};
  q('#atlasCancel').onclick=()=>host.cancelBatch().catch(fail);
  q('#atlasExport').onclick=async()=>{try{await window.AtlasLayers.flush();await enqueue(async id=>{await editor.flushAll();const value=await api(id,'');accept(id,value);const a=document.createElement('a');a.href=value.export_url;a.download='atlas-layers.png';a.click();});}catch(error){fail(error);}};
  async function persistMask(surface,sid,documentAtStart=documentId){const blob=await new Promise(resolve=>surface.toBlob(resolve,'image/png'));await enqueue(async id=>{const body=new FormData();body.append('image',blob,'mask.png');body.append('expected_revision',editor.getState(id).revision);accept(id,await api(id,'/layers/'+sid+'/mask','POST',body));if(id===documentId)note('蒙版已保存');},documentAtStart);}
  q('#atlasMaskToggle').onclick=()=>masks.toggle().catch(fail);
  for(const [id,kind] of [['atlasEllipse','ellipse'],['atlasRectangle','rectangle']])q('#'+id).onclick=()=>masks.shape(kind).catch(fail);
  q('#atlasBrush').textContent='手动蒙版';q('#atlasBrush').onclick=()=>masks.open().catch(fail);
  q('#atlasImportMask').onclick=()=>{importKind='mask';importSlot=selected;importDocument=documentId;upload.accept='image/png';upload.click();};
  q('#atlasImportResult').onclick=()=>{importKind='import';importSlot=selected;importDocument=documentId;upload.accept='image/png,image/jpeg,image/webp';upload.click();};
  upload.onchange=()=>{const file=upload.files[0],kind=importKind,sid=importSlot,idAtStart=importDocument;upload.value='';if(!file||!sid)return;enqueue(async id=>{const body=new FormData();body.append('image',file);body.append('expected_revision',editor.getState().revision);if(kind==='import')body.append('auto_apply','true');const value=await api(id,'/layers/'+sid+'/'+kind,'POST',body);if(kind==='mask')accept(id,value);else await editor.reload(id);note(kind==='mask'?'蒙版已保存，保护区始终优先。':'结果已导入并显示，可继续编辑或撤销。');},idAtStart).catch(()=>{});};
  document.addEventListener('atlas-local-updated',sync);document.addEventListener('slot-selected',sync);document.addEventListener('atlas-document-changed',sync);
  document.addEventListener('atlas-batch-status',e=>{const d=e.detail;if(d.documentId){if(d.phase==='preparing')preparations.set(d.documentId,{slotIds:d.slotIds,startedAt:d.startedAt,status:'running',revisions:Object.fromEntries(Object.entries(editor.getState(d.documentId)?.drafts||{}).map(([sid,draft])=>[sid,draft.revision]))});else if(['failed','unknown'].includes(d.phase)){const p=preparations.get(d.documentId);if(p)p.status=d.phase;}else if(d.phase==='submitted'||d.phase==='finished')preparations.delete(d.documentId);}batchRunning=d.documentId===documentId&&!!d.running;if(d.documentId===documentId)note(['failed','unknown'].includes(d.phase)?d.message||'生成失败':'');sync();});
  document.addEventListener('atlas-queue-updated',sync);
  document.addEventListener('atlas-slot-created',sync);
  window.StudioRouteActivity.poll(()=>{for(const time of q('#atlasLayers').querySelectorAll('time[data-start]'))time.textContent=duration(Number(time.dataset.start));},1000);
  const ready=window.StudioRouteActivity.poll(()=>{if(editor.getState()){ready();sync();}},100,{immediate:false});
  window.AtlasLayers={isPainting:()=>masks.isPainting(),maskTools:masks,flush:async()=>{await selectionAction;finishSlider();await masks.flush();await chain;},snapshot:()=>({documentId,configs:structuredClone(configs),pending,revision:local?.revision,preview:preview?.snapshot()})};
})();
