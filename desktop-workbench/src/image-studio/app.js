import {installReferenceDrop} from './reference-drop.mjs';
import {requestGenerationService} from '../generation-service.js';

const $ = id => document.getElementById(id);
const embedded = new URLSearchParams(location.search).get('embedded') === '1';
document.body.classList.toggle('embedded', embedded);
const state = {references:[], images:[], jobs:[], selected:null, currentJob:'', submitting:false};
const draftKey = 'minimax-image-studio-draft-v1';
let noticeTimer;
let useWorkbenchServiceCheck = false;
let API = /^https?:$/.test(location.protocol) && !location.hostname.endsWith('tauri.localhost') ? location.origin : 'http://127.0.0.1:7860';
function notice(text, persistent=false) { $('notice').textContent=text; $('notice').hidden=false; clearTimeout(noticeTimer); if(!persistent) noticeTimer=setTimeout(()=>$('notice').hidden=true,6000); }
async function api(path, options={}) {
  const response = await fetch(API + path, options);
  const data = await response.json().catch(()=>({}));
  if(!response.ok) throw new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail||`请求失败 ${response.status}`));
  return data;
}
function saveDraft() { const draft=Object.fromEntries(['prompt','size','steps','count','seed'].map(key=>[key,$(key).value])); try{localStorage.setItem(draftKey,JSON.stringify({...draft,currentJob:state.currentJob}));}catch{} }
try { const draft=JSON.parse(localStorage.getItem(draftKey)||'{}'); for(const key of ['prompt','size','steps','count','seed']) if(draft[key]!=null) $(key).value=draft[key]; state.currentJob=draft.currentJob||''; }catch{}
function updateFields() { $('promptCount').textContent=`${$('prompt').value.length} / 12000`; saveDraft(); }

document.querySelectorAll('[data-prompt]').forEach(button=>button.addEventListener('click',()=>{$('prompt').value=button.dataset.prompt;updateFields();}));
for(const key of ['prompt','size','steps','count','seed']) $(key).addEventListener('input',updateFields);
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
    remove.onclick=()=>{state.references.splice(index,1);renderReferences();};
    item.append(img,label,remove);return item;
  });
  if(items.length<16) {
    const add=document.createElement('button');add.type='button';add.className='ref-add';add.setAttribute('aria-label','添加参考图片');
    const icon=document.createElement('b');icon.textContent='＋';icon.setAttribute('aria-hidden','true');
    const label=document.createElement('small');label.textContent='添加图片';add.append(icon,label);
    add.onclick=()=>$('references').click();items.push(add);
    while(items.length<3){const empty=document.createElement('button');empty.type='button';empty.className='ref-placeholder';empty.setAttribute('aria-label',`添加参考图片 ${items.length+1}`);empty.onclick=()=>$('references').click();items.push(empty);}
  }
  $('referenceList').replaceChildren(...items);
  const columns=items.length>12?6:items.length>6?4:3;
  $('referenceList').style.setProperty('--reference-columns',columns);
  $('referenceList').style.setProperty('--reference-rows',Math.ceil(items.length/columns));
  $('referenceCount').textContent=`${state.references.length} / 16`;
  $('clearRefs').disabled=state.references.length===0&&referencesLoading===0;
}
function appendReference(reference, epoch) {
  if(epoch!==referenceEpoch)return false;
  if(state.references.length>=16){notice('最多添加 16 张参考图');return false;}
  state.references.push(reference);renderReferences();return true;
}
function addFiles(files) {
  const selected=Array.from(files), epoch=referenceEpoch;
  updateReferenceLoading(1);renderReferences();
  referenceQueue=referenceQueue.then(async()=>{
    for(const file of selected) {
      if(epoch!==referenceEpoch)break;
      if(state.references.length>=16){notice('最多添加 16 张参考图');break;}
      if((!/^image\/(png|jpeg|webp)$/i.test(file.type)&&!(file.type===''&&/\.(png|jpe?g|webp)$/i.test(file.name)))||file.size>20*1024*1024){notice('请添加 20MB 内的 PNG、JPEG 或 WebP 图片');continue;}
      if(!appendReference({name:file.name,url:await dataUrl(file)},epoch))break;
    }
  }).catch(error=>notice(error.message)).finally(()=>{updateReferenceLoading(-1);renderReferences();});
  return referenceQueue;
}
$('references').addEventListener('change',()=>{addFiles($('references').files);$('references').value='';});
$('clearRefs').onclick=()=>{referenceEpoch++;state.references=[];renderReferences();};
installReferenceDrop($('referenceArea'),addFiles);
renderReferences();
function selectImage(image) {
  state.selected=image;$('preview').src=image.url;$('preview').hidden=false;$('empty').hidden=true;$('zoom').hidden=false;
  $('previewTag').textContent=`${image.width} × ${image.height}`;$('imageMeta').textContent=`${image.steps} steps · Seed ${image.seed} · ${image.native_resolution?'原生采样':'采样 '+image.sampling_size+' 后放大'}`;
  $('imageMeta').title=$('imageMeta').textContent;
  $('useVideo').disabled=false;$('useReference').disabled=false;$('download').href=image.url;$('download').download=`qwen-${image.id}.png`;$('download').removeAttribute('aria-disabled');
  document.querySelectorAll('[data-image-id]').forEach(button=>button.classList.toggle('selected',button.dataset.imageId===image.id));
}
function renderGallery() {
  $('historyCount').textContent=`${state.images.length} 张`;$('galleryEmpty').hidden=state.images.length>0;
  $('gallery').replaceChildren(...state.images.map(image=>{const button=document.createElement('button');button.type='button';button.dataset.imageId=image.id;button.className=state.selected?.id===image.id?'selected':'';button.title=image.prompt;button.setAttribute('aria-label',`查看图片：${image.prompt}`);const img=document.createElement('img');img.src=image.url;img.alt=image.prompt;img.loading='lazy';button.append(img);button.onclick=()=>selectImage(image);return button;}));
}
const labels={queued:'等待 GPU',running:'生成中',completed:'已完成',failed:'失败'};
function renderJobs() {
  $('jobCount').textContent=state.jobs.length;
  $('jobs').replaceChildren(...state.jobs.slice(0,5).map(job=>{const item=document.createElement('button');item.type='button';item.className=`job ${job.status}`;const title=document.createElement('strong');title.textContent=`${labels[job.status]||job.status} · ${job.completed}/${job.total} 张`;const text=document.createElement('span');text.textContent=job.error||(job.status==='completed'?'图片已完成，可用于视频创作':job.message);item.append(title,text);item.onclick=()=>{state.currentJob=job.id;saveDraft();if(job.images.length)selectImage(job.images.at(-1));renderProgress(job);};return item;}));
  const current=state.jobs.find(job=>job.id===state.currentJob);if(current)renderProgress(current);
}
function renderProgress(job) { const stage=job.status==='completed'?3:job.phase==='sampling'?2:job.phase==='prompt'||job.phase==='queued'?0:1;document.querySelectorAll('[data-image-step]').forEach(item=>{const index=Number(item.dataset.imageStep);item.classList.toggle('is-active',job.status==='running'&&index===stage);item.classList.toggle('done',index<stage);}); const active=['queued','running'].includes(job.status);$('progress').hidden=!active;$('progressText').textContent=job.message;const bar=$('sampleProgress');if(job.phase==='sampling'&&job.sample_total>0&&Number.isFinite(job.sample_step)){bar.max=job.sample_total;bar.value=job.sample_step;}else bar.removeAttribute('value'); }
let refreshing=false;
async function refresh() {
  if(refreshing)return;refreshing=true;
  try {
    const [jobs,gallery]=await Promise.all([api('/api/image-studio/jobs'),api('/api/image-studio/images')]);
    const resolveImage = image => ({...image,url:new URL(image.url, API).href});
    gallery.images = gallery.images.map(resolveImage);
    jobs.jobs = jobs.jobs.map(job => ({...job,images:job.images.map(resolveImage)}));
    const current=jobs.jobs.find(job=>job.id===state.currentJob);const previous=state.jobs.find(job=>job.id===state.currentJob);
    const galleryChanged=state.images.map(image=>image.id).join(',')!==gallery.images.map(image=>image.id).join(',');
    state.jobs=jobs.jobs;state.images=gallery.images;
    renderJobs();if(galleryChanged)renderGallery();
    if(state.connectionFailed){state.connectionFailed=false;checkBackend();}
    if(current?.images.length&&(!previous||previous.images.length<current.images.length))selectImage(current.images.at(-1));
    else if(!state.selected&&state.images.length)selectImage(state.images[0]);
    if(current?.status==='failed'&&previous?.status!=='failed')notice(current.error||'图片生成失败',true);
  }finally{refreshing=false;}
}
async function checkBackend() { try{const status=await api('/api/image-studio/status');$('backendStatus').textContent=status.ready?'模型已就绪':'等待模型就绪';$('backendDot').classList.toggle('ready',status.ready);$('backendAddress').textContent=status.backend_url||'';$('backendInfo').title=[status.message,status.backend_url].filter(Boolean).join('\n');}catch(error){$('backendStatus').textContent='服务未连接';$('backendInfo').title='启动后端服务后即可生成图片';$('backendDot').classList.remove('ready');} }
$('refresh').onclick=()=>Promise.all([refresh(),checkBackend()]).catch(error=>notice(error.message));
$('form').addEventListener('submit',async event=>{
  event.preventDefault();if(state.submitting)return;
  if(referencesLoading){notice('参考图片正在读取，请稍候');return;}
  const seed=$('seed').value.trim();if(seed&&(!/^\d+$/.test(seed)||BigInt(seed)>9007199254740991n)){notice('Seed 请输入 0～9007199254740991 的整数，留空随机');return;}
  const payload={prompt:$('prompt').value.trim(),size:$('size').value,steps:Number($('steps').value),n:Number($('count').value),...(seed?{seed:Number(seed)}:{}),image:state.references.map(ref=>ref.url)};
  state.submitting=true;$('generate').disabled=true;
  try {
    const service = await requestGenerationService(API, useWorkbenchServiceCheck);
    if (!service.allowed) return;
    API = service.apiBase;
    const job=await api('/api/image-studio/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});state.currentJob=job.id;saveDraft();notice('图片任务已加入共用 GPU 队列，可继续添加任务');}catch(error){notice(error.message,true);}finally{state.submitting=false;updateReferenceLoading(0);}
  refresh().catch(error=>notice(error.message));
});
$('useReference').onclick=async()=>{if(!state.selected)return;if(state.references.length>=16){notice('参考图已满，请先移除部分参考图');return;}const image=state.selected,epoch=referenceEpoch;updateReferenceLoading(1);renderReferences();try{const response=await fetch(image.url);if(!response.ok)throw new Error('图片读取失败');if(appendReference({name:`qwen-${image.id}.png`,url:await dataUrl(await response.blob())},epoch)){$('referenceArea').scrollIntoView({block:'nearest'});notice('已加入参考图，修改画面描述后可继续编辑');}}catch(error){notice(error.message);}finally{updateReferenceLoading(-1);renderReferences();}};
function goVideo(image) {if(embedded){parent.postMessage({type:'image-studio-video',imageId:image?.id||null},'*');}else{location.href=image?`/?image_id=${encodeURIComponent(image.id)}`:'/';}}
$('useVideo').onclick=()=>state.selected&&goVideo(state.selected);
$('openVideo').onclick=event=>{if(embedded){event.preventDefault();goVideo(null);}};
function zoom(){if(state.selected){$('largeImage').src=state.selected.url;$('imageDialog').showModal();}}
$('preview').onclick=zoom;$('zoom').onclick=zoom;$('closeDialog').onclick=()=>$('imageDialog').close();$('imageDialog').addEventListener('click',event=>{if(event.target===$('imageDialog'))$('imageDialog').close();});
window.addEventListener('message',event=>{if(event.source!==parent||event.data?.type!=='image-studio-theme')return;const theme=event.data.theme;if(['night','ivory','pure'].includes(theme))document.body.dataset.theme=theme;useWorkbenchServiceCheck=event.data.serviceCheck===true;if(/^https?:\/\//.test(event.data.apiBase))API=event.data.apiBase;});
document.addEventListener('click',event=>{const history=$('taskHistory');if(history.open&&!history.contains(event.target))history.open=false;});
if(embedded)parent.postMessage({type:'image-studio-ready'},'*');
await Promise.all([checkBackend(),refresh().catch(()=>{state.connectionFailed=true;})]);
setInterval(()=>{if(!document.hidden)refresh().catch(error=>{state.connectionFailed=true;$('backendStatus').textContent='连接中断';$('backendInfo').title=error.message;$('backendDot').classList.remove('ready');});},2500);
