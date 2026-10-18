import {uploadJson,createUploadPanel} from './media-upload.js';
import {installReferenceDrop} from './reference-drop.mjs';
import {requestGenerationService} from '../generation-service.js';
import {ImageViewer} from './image-viewer.js';
import {bindImageSizeSelectors} from './size-selectors.js';

const $ = id => document.getElementById(id);
const embedded = new URLSearchParams(location.search).get('embedded') === '1';
document.body.classList.toggle('embedded', embedded);
const state = {references:[], images:[], jobs:[], selected:null, currentJob:'', submitting:false, progressVisible:false};
const uploadPanel = createUploadPanel($('previewStage'));
const draftKey = 'minimax-image-studio-draft-v1';
let noticeTimer;
let editorRevision = 0;
let useWorkbenchServiceCheck = false;
let draftResolution;
let API = /^https?:$/.test(location.protocol) && !location.hostname.endsWith('tauri.localhost') ? location.origin : 'http://127.0.0.1:7860';
function notice(text, persistent=false) { $('notice').textContent=text; $('notice').hidden=false; clearTimeout(noticeTimer); if(!persistent) noticeTimer=setTimeout(()=>$('notice').hidden=true,6000); }
async function api(path, options={}) {
  const response = await fetch(API + path, options);
  const data = await response.json().catch(()=>({}));
  if(!response.ok) throw new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail||`请求失败 ${response.status}`));
  return data;
}
function saveDraft() { const draft=Object.fromEntries(['prompt','size','resolution','steps','count','seed'].map(key=>[key,$(key).value])); try{localStorage.setItem(draftKey,JSON.stringify({...draft,transparent:$('transparent').checked,currentJob:state.currentJob}));}catch{} }
try { const draft=JSON.parse(localStorage.getItem(draftKey)||'{}'); for(const key of ['prompt','size','steps','count','seed']) if(draft[key]!=null) $(key).value=draft[key]; $('transparent').checked=draft.transparent===true;state.currentJob=draft.currentJob||''; draftResolution=draft.resolution; }catch{}
state.progressVisible=Boolean(state.currentJob);
const sizeSelectors = bindImageSizeSelectors({size:$('size'), aspect:$('aspectRatio'), resolution:$('resolution'),
  custom:$('customSize'), width:$('imageWidth'), height:$('imageHeight'), hint:$('sizeHint'), initialResolution:draftResolution});
function updateFields() { editorRevision++; $('promptCount').textContent=`${$('prompt').value.length} / 12000`; saveDraft(); }

document.querySelectorAll('[data-prompt]').forEach(button=>button.addEventListener('click',()=>{$('prompt').value=button.dataset.prompt;updateFields();}));
for(const key of ['prompt','size','steps','count','seed','transparent']) $(key).addEventListener('input',updateFields);
updateFields();
const dataUrl = file => new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(new Error('参考图读取失败'));reader.readAsDataURL(file);});
let referenceQueue=Promise.resolve(), referencesLoading=0, referenceEpoch=0;
function updateReferenceLoading(delta) {
  referencesLoading+=delta;
  $('generate').disabled=state.submitting||referencesLoading>0;
  $('referenceHint').textContent=referencesLoading?'正在读取参考图片…':'可选 · 点击格子添加，或拖入图片';
}
function renderReferences() {
  const items=state.references.map((ref,index)=>{
    const item=document.createElement('div');item.className='ref';item.title=ref.name;
    const img=document.createElement('img');img.src=ref.url;img.alt=`参考图 ${index+1}`;
    const label=document.createElement('span');label.textContent=index+1;
    const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label',`移除参考图 ${index+1}`);
    remove.onclick=()=>{editorRevision++;state.references.splice(index,1);renderReferences();};
    item.append(img,label,remove);return item;
  });
  if(items.length<20) {
    const add=document.createElement('button');add.type='button';add.className='ref-add';add.setAttribute('aria-label','添加参考图片');
    const icon=document.createElement('b');icon.textContent='＋';icon.setAttribute('aria-hidden','true');
    const label=document.createElement('small');label.textContent='添加图片';add.append(icon,label);
    add.onclick=()=>$('references').click();items.push(add);
  }
  $('referenceList').replaceChildren(...items);
  const columns=items.length>12?6:items.length>6?4:3;
  $('referenceList').style.setProperty('--reference-columns',columns);
  $('referenceList').style.setProperty('--reference-rows',Math.ceil(items.length/columns));
  $('referenceCount').textContent=`${state.references.length} / 20`;
  $('clearRefs').disabled=state.references.length===0&&referencesLoading===0;
}
function appendReference(reference, epoch) {
  if(epoch!==referenceEpoch)return false;
  if(state.references.length>=20){notice('最多添加 20 张参考图');return false;}
  state.references.push(reference);renderReferences();return true;
}
function addFiles(files) {
  editorRevision++;
  const selected=Array.from(files), epoch=referenceEpoch;
  updateReferenceLoading(1);renderReferences();
  referenceQueue=referenceQueue.then(async()=>{
    for(const file of selected) {
      if(epoch!==referenceEpoch)break;
      if(state.references.length>=20){notice('最多添加 20 张参考图');break;}
      if((!/^image\/(png|jpeg|webp)$/i.test(file.type)&&!(file.type===''&&/\.(png|jpe?g|webp)$/i.test(file.name)))||file.size>24*1024*1024){notice('请添加 24MiB 内的 PNG、JPEG 或 WebP 图片');continue;}
      if(!appendReference({name:file.name,url:await dataUrl(file)},epoch))break;
    }
  }).catch(error=>notice(error.message)).finally(()=>{updateReferenceLoading(-1);renderReferences();});
  return referenceQueue;
}
$('references').addEventListener('change',()=>{addFiles($('references').files);$('references').value='';});
$('clearRefs').onclick=()=>{editorRevision++;referenceEpoch++;state.references=[];renderReferences();};
$('clearInput').onclick=()=>{
  $('clearRefs').onclick();
  $('references').value='';
  $('prompt').value='';
  updateFields();
  $('prompt').focus();
};
installReferenceDrop($('referenceArea'),addFiles);
renderReferences();
const recentSubmissions = new Map();
const viewer = new ImageViewer({images:()=>state.images, selected:()=>state.selected, select:selectImage, error:notice,
  onOpen:()=>{state.progressVisible=false;$('progress').hidden=true;renderGallery();}});
function resolveImage(image) { return {...image,url:new URL(image.url,API).href}; }
function normalizeJob(job, defaults={}) {
  return {created_at:Date.now()/1000,prompt:'',size:'',total:1,completed:0,status:'queued',phase:'queued',message:'等待生成队列',...defaults,...job,images:(job.images||[]).map(resolveImage)};
}
function selectImage(image, options={}) {
  const previous=state.images.findIndex(item=>item.id===state.selected?.id),next=state.images.findIndex(item=>item.id===image.id);
  const direction=options.direction??(previous>=0&&next>=0?Math.sign(next-previous):0);
  state.selected=image;state.progressVisible=false;$('progress').hidden=true;
  $('preview').hidden=false;$('empty').hidden=true;$('zoom').hidden=false;$('previewControls').hidden=false;
  viewer.setImage(image, {...options,direction});
  $('previewTag').textContent=`${image.width} × ${image.height}`;$('imageMeta').textContent=`${image.steps} steps · Seed ${image.seed} · ${image.legacy?'历史图片':image.native_resolution?'原生采样':'采样 '+image.sampling_size+' 后放大'}${image.transparent?' · 透明 PNG':''}`;
  $('imageMeta').title=$('imageMeta').textContent;
  $('useVideo').disabled=false;$('useReference').disabled=false;$('download').href=image.url;$('download').download=`qwen-${image.id}.png`;$('download').removeAttribute('aria-disabled');
  document.querySelectorAll('[data-image-id]').forEach(button=>button.classList.toggle('selected',button.dataset.imageId===image.id));
}
const labels={queued:'排队中',running:'生成中',completed:'已完成',failed:'生成失败'};
const isActive = job => ['queued','running'].includes(job.status);
function showJob(job) {
  state.currentJob=job.id;state.progressVisible=true;saveDraft();
  if(job.status==='completed'&&job.images.length) selectImage(job.images.at(-1));
  else renderProgress(job);
}
let gallerySignature='';
function renderGallery() {
  const tasks=state.jobs.filter(job=>isActive(job)||job.status==='failed'||!job.images.length&&job.status==='completed');
  $('historyCount').textContent=`${state.images.length} 张${tasks.filter(isActive).length?` · ${tasks.filter(isActive).length} 个生成中`:''}`;
  $('galleryEmpty').hidden=state.images.length+tasks.length>0;
  const entries=[...tasks.map(job=>({key:`job:${job.id}`,time:job.created_at,job})),...state.images.map(image=>({key:`image:${image.id}`,time:image.created_at,image}))]
    .sort((a,b)=>(b.time||0)-(a.time||0));
  const existing=new Map([...$('gallery').children].map(node=>[node.dataset.galleryKey,node]));
  const nodes=entries.map(({key,image,job})=>{
    const button=existing.get(key)||document.createElement('button');button.type='button';button.dataset.galleryKey=key;
    if(image) {
      button.dataset.imageId=image.id;button.classList.toggle('selected',state.selected?.id===image.id);
      button.title=image.prompt;button.setAttribute('aria-label',`查看图片：${image.prompt}`);
      if(!button.firstChild){const img=document.createElement('img');img.src=image.url;img.alt=image.prompt;img.loading='lazy';button.append(img);}
      button.onclick=()=>selectImage(state.images.find(item=>item.id===image.id)||image);
    } else {
      button.dataset.jobId=job.id;button.className=`gallery-task ${job.status}`;
      button.classList.toggle('selected',state.progressVisible&&state.currentJob===job.id);
      button.title=[job.prompt,job.error||job.message].filter(Boolean).join('\n');
      button.setAttribute('aria-label',`${isActive(job)?'生成中':labels[job.status]}：${job.prompt}`);
      if(!button.firstChild){const icon=document.createElement('i');icon.className='task-spinner';icon.setAttribute('aria-hidden','true');const title=document.createElement('strong');const detail=document.createElement('span');button.append(icon,title,detail);}
      button.querySelector('strong').textContent=isActive(job)?'生成中':labels[job.status];
      button.querySelector('span').textContent=job.status==='queued'?'排队等待':`${job.completed}/${job.total} 张`;
      button.onclick=()=>showJob(state.jobs.find(item=>item.id===job.id)||job);
    }
    return button;
  });
  const signature=entries.map(entry=>entry.key).join('|');
  if(signature!==gallerySignature){$('gallery').replaceChildren(...nodes);gallerySignature=signature;}
  viewer.updateNavigation();
}
function renderJobs() {
  $('jobCount').textContent=state.jobs.length;
  $('jobs').replaceChildren(...state.jobs.map(job=>{const item=document.createElement('button');item.type='button';item.className=`job ${job.status}`;const title=document.createElement('strong');title.textContent=`${labels[job.status]||job.status} · ${job.completed}/${job.total} 张`;const text=document.createElement('span');text.textContent=job.error||(job.status==='completed'?'图片已完成，可用于视频创作':job.message);item.append(title,text);item.onclick=()=>{showJob(job);$('taskHistory').open=false;};return item;}));
  const current=state.jobs.find(job=>job.id===state.currentJob);if(current)renderProgress(current);
}
function renderElapsed(job) {
  const seconds=Math.max(0,Math.floor(Date.now()/1000-(job.started_at||job.created_at||Date.now()/1000)));
  $('progressElapsed').textContent=`${job.status==='queued'?'已等待':'已用'} ${Math.floor(seconds/60)} 分 ${String(seconds%60).padStart(2,'0')} 秒`;
}
function renderProgress(job) {
  const active=isActive(job);
  const stage=job.status==='completed'||['decoding','saving'].includes(job.phase)?3:job.phase==='prompt'?0:['sampling','running'].includes(job.phase)?2:job.phase==='queued'?null:1;
  document.querySelectorAll('[data-image-step]').forEach(item=>{const index=Number(item.dataset.imageStep);item.classList.toggle('is-active',active&&index===stage);item.classList.toggle('done',job.status==='completed'||active&&stage!==null&&index<stage);});
  $('progress').hidden=!state.progressVisible||job.status==='completed';
  $('progress').classList.toggle('is-failed',job.status==='failed');
  $('progressTitle').textContent=job.status==='failed'?'图片生成失败':job.phase==='prompt'?'正在准备提示词':job.phase==='dependencies'?'正在准备模型':job.status==='queued'?'任务已加入队列':'图片生成中';
  $('progressText').textContent=job.error||job.message||'正在准备图片生成';
  $('progressBatch').textContent=`已完成 ${job.completed} / ${job.total} 张`;
  renderElapsed(job);
  const bar=$('sampleProgress');let value=null;
  if(job.phase==='sampling'&&job.sample_total>0&&Number.isFinite(job.sample_step)) {
    value=Math.max(0,Math.min(100,100*job.sample_step/job.sample_total));
    $('progressValue').textContent=`第 ${Math.min(job.total,job.completed+1)} / ${job.total} 张 · 采样 ${job.sample_step} / ${job.sample_total} · ${Math.round(value)}%`;
  } else if(job.phase==='dependencies'&&Number.isFinite(job.dependency_progress)) {
    value=Math.max(0,Math.min(100,job.dependency_progress));$('progressValue').textContent=`模型准备 ${Math.round(value)}%`;
  } else $('progressValue').textContent=job.status==='failed'?'可修改需求后重新添加任务':job.status==='queued'?'等待执行资源，当前任务已保存':'当前阶段持续处理中';
  if(value===null)bar.removeAttribute('value');else{bar.max=100;bar.value=value;}
  document.querySelectorAll('[data-job-id]').forEach(card=>card.classList.toggle('selected',state.progressVisible&&card.dataset.jobId===job.id));
}
$('closeProgress').onclick=()=>{state.progressVisible=false;$('progress').hidden=true;renderGallery();};
let refreshing=false;
async function refresh() {
  if(refreshing)return;refreshing=true;
  try {
    const [jobs,gallery]=await Promise.all([api('/api/image-studio/jobs'),api('/api/image-studio/images')]);
    const serverJobs=(jobs.jobs||[]).map(job=>normalizeJob(job));
    serverJobs.forEach(job=>recentSubmissions.delete(job.id));
    const nextJobs=[...recentSubmissions.values(),...serverJobs];
    const current=nextJobs.find(job=>job.id===state.currentJob),previous=state.jobs.find(job=>job.id===state.currentJob);
    state.jobs=nextJobs;
    const images=[...(gallery.images||[]).map(resolveImage),...nextJobs.flatMap(job=>job.images)];
    state.images=[...new Map(images.map(image=>[image.id,image])).values()].sort((a,b)=>(b.created_at||0)-(a.created_at||0));
    const following=state.progressVisible&&!viewer.dialog.open;
    if(following&&current?.status==='completed'&&current.images.length)selectImage(current.images.at(-1));
    else if(!state.selected&&state.images.length&&!state.progressVisible)selectImage(state.images[0]);
    renderJobs();renderGallery();
    if(state.connectionFailed){state.connectionFailed=false;checkBackend();}
    if(current?.status==='failed'&&previous?.status!=='failed')notice(current.error||'图片生成失败',true);
  }finally{refreshing=false;}
}
async function checkBackend() { try{const status=await api('/api/image-studio/status');$('backendStatus').textContent=status.ready?'模型已就绪':'等待模型就绪';$('backendDot').classList.toggle('ready',status.ready);$('backendAddress').textContent=status.backend_url||'';$('backendInfo').title=[status.message,status.backend_url].filter(Boolean).join('\n');}catch(error){$('backendStatus').textContent='服务未连接';$('backendInfo').title='启动后端服务后即可生成图片';$('backendDot').classList.remove('ready');} }
$('refresh').onclick=()=>Promise.all([refresh(),checkBackend()]).catch(error=>notice(error.message));
$('form').addEventListener('submit',async event=>{
  event.preventDefault();if(state.submitting)return;
  if(referencesLoading){notice('参考图片正在读取，请稍候');return;}
  const seed=$('seed').value.trim();if(seed&&(!/^\d+$/.test(seed)||BigInt(seed)>9007199254740991n)){notice('Seed 请输入 0～9007199254740991 的整数，留空随机');return;}
  const payload={prompt:$('prompt').value.trim(),size:$('size').value,steps:Number($('steps').value),n:Number($('count').value),...(seed?{seed:Number(seed)}:{}),...($('transparent').checked?{transparent:true}:{}),image:state.references.map(ref=>ref.url)};
  state.submitting=true;$('generate').disabled=true;
  const generateLabel=$('generate').innerHTML;$('generate').textContent='正在提交任务…';
  try {
    const service = await requestGenerationService(API, useWorkbenchServiceCheck);
    if (!service.allowed) return;
    API = service.apiBase;
    state.progressVisible=false;$('progress').hidden=true;
    const track=uploadPanel.watch(state.references.length ? state.references.length+' 张参考图' : '生成请求');
    const result=await uploadJson(API+'/api/image-studio/jobs',{headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),onProgress:track});
    uploadPanel.clear();
    const job=normalizeJob(result,{prompt:payload.prompt,size:payload.size,total:payload.n});
    if(embedded)parent.postMessage({type:'node-task-submitted',kind:'image-job',task:job,apiBase:API},'*');
    recentSubmissions.set(job.id,job);state.jobs=[job,...state.jobs.filter(item=>item.id!==job.id)];
    if(job.images.length)state.images=[...new Map([...job.images,...state.images].map(image=>[image.id,image])).values()];
    showJob(job);renderJobs();renderGallery();notice('图片任务已加入共用 GPU 队列，可继续添加任务');}catch(error){notice(error.message,true);}finally{state.submitting=false;$('generate').innerHTML=generateLabel;updateReferenceLoading(0);}
  refresh().catch(error=>notice(error.message));
});
$('useReference').onclick=restoreSelectedImage;
async function restoreSelectedImage(){
  if(!state.selected)return;
  const image=state.selected,revision=editorRevision,epoch=++referenceEpoch;
  $('useReference').disabled=true;updateReferenceLoading(1);renderReferences();
  try{
    const job=image.job_id ? await api(`/api/image-studio/jobs/${encodeURIComponent(image.job_id)}`) : {};
    const references=await Promise.all((job.references||[]).map(async(ref,index)=>{
      const response=await fetch(new URL(ref.url,API));
      if(!response.ok)throw new Error(`原参考图 ${index+1} 读取失败，请重新添加`);
      return {name:ref.name||`参考图 ${index+1}.png`,url:await dataUrl(await response.blob())};
    }));
    if(epoch!==referenceEpoch||revision!==editorRevision||state.selected?.id!==image.id){notice('编辑内容已变化，未覆盖当前输入');return;}
    const size=job.size||`${image.width}x${image.height}`;
    const count=String(job.total??1);
    if(![...$('count').options].some(option=>option.value===count))$('count').add(new Option(count,count));
    $('prompt').value=job.prompt??image.prompt??'';
    sizeSelectors.setSize(size);$('steps').value=job.steps??image.steps??20;
    $('count').value=count;$('seed').value=job.id ? (job.seed??'') : (image.seed??'');
    $('transparent').checked=(job.transparent??image.transparent)===true;
    state.references=references;renderReferences();updateFields();
    $('prompt').focus();$('prompt').scrollIntoView({block:'nearest'});
    notice(job.mask ? '已回填描述、参考图和参数；原任务的蒙版请通过 API 复用，页面生成不会使用蒙版' : job.reference_count>references.length ? '已回填提示词和参数；旧任务未保存原参考图，请重新添加' : '已回填本次生成的提示词、参考图和参数，可继续编辑');
  }catch(error){notice(error.message,true);}
  finally{updateReferenceLoading(-1);renderReferences();$('useReference').disabled=!state.selected;}
}
function goVideo(image) {if(embedded){parent.postMessage({type:'image-studio-video',imageId:image?.id||null},'*');}else{location.href=image?`/?image_id=${encodeURIComponent(image.id)}`:'/';}}
$('useVideo').onclick=()=>state.selected&&goVideo(state.selected);
$('openVideo').onclick=event=>{if(embedded){event.preventDefault();goVideo(null);}};
window.addEventListener('message',event=>{if(event.source!==parent)return;if(event.data?.type==='image-studio-viewer-close'){viewer.close();return;}if(event.data?.type!=='image-studio-theme')return;const theme=event.data.theme;if(['night','ivory','pure'].includes(theme))document.body.dataset.theme=theme;useWorkbenchServiceCheck=event.data.serviceCheck===true;if(/^https?:\/\//.test(event.data.apiBase))API=event.data.apiBase;});
window.addEventListener('message', async event=>{
  if(event.source!==parent || event.data?.type!=='image-studio-edit')return;
  parent.postMessage({type:'image-studio-edit-received'},'*');
  try {
    const image=resolveImage(await api(`/api/image-studio/images/${encodeURIComponent(event.data.imageId)}`));
    selectImage(image);await restoreSelectedImage();
  }catch(error){notice(error.message,true);}
});
document.addEventListener('click',event=>{const history=$('taskHistory');if(history.open&&!history.contains(event.target))history.open=false;});
if(embedded)parent.postMessage({type:'image-studio-ready'},'*');
const editImageId = !embedded && new URLSearchParams(location.search).get('edit_image');
const initialEditRevision = editorRevision;
await Promise.all([checkBackend(),refresh().catch(()=>{state.connectionFailed=true;})]);
if(editImageId && initialEditRevision === editorRevision){
  try {
    const image=resolveImage(await api(`/api/image-studio/images/${encodeURIComponent(editImageId)}`));
    if(initialEditRevision === editorRevision){ selectImage(image);await restoreSelectedImage(); }
    const url=new URL(location.href);url.searchParams.delete('edit_image');history.replaceState(null,'',url);
  }catch(error){notice(`作品回填失败：${error.message}`,true);}
}
setInterval(()=>{if(!document.hidden)refresh().catch(error=>{state.connectionFailed=true;$('backendStatus').textContent='连接中断';$('backendInfo').title=error.message;$('backendDot').classList.remove('ready');});},2500);

setInterval(()=>{if(!document.hidden&&state.progressVisible){const job=state.jobs.find(item=>item.id===state.currentJob);if(job)renderElapsed(job);}},1000);
