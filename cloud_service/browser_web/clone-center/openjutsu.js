import {fetchApiResource,requestGenerationService,requestApiEndpoint} from '../generation-service.js';
import {normalizeApiBase} from '../service-endpoint.js';
import {taskTimeLabel} from '../task-time.js';
import {uploadJson,uploadText} from '../media-upload.js';
import {bindCloneComparison, renderComparisonPairs} from './comparison.js';
import {bindClipTimeline} from './clip-timeline.js';
import {bindRegionEditor} from './region-editor.js';
import {mountCloneMode,openCloneMode} from './clone-mode.js';

mountCloneMode('smart');

if(!crypto.randomUUID)crypto.randomUUID=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
const $=id=>document.getElementById(id);
const embedded=window.parent!==window;
document.documentElement.classList.toggle('embedded',embedded);
let API=normalizeApiBase(new URLSearchParams(location.search).get('apiBase'))||(/^https?:$/.test(location.protocol)&&!location.hostname.endsWith('tauri.localhost')?location.origin:'http://127.0.0.1:7860');
let bridge=embedded&&['local','node'].includes(new URLSearchParams(location.search).get('endpointMode'));
let source=null,pictures=[],mode='simple',tasks=[],selected=null,busy=false,polling=false,signature='',endpointRevision=0,initPromise,lastEditNonce=null,cloudSelected=false,failedVideo=null,editing=false,selectedVariant='original';
const names={simple:'角色替换',advanced:'多角色替换',advanced_maxq:'双角色高质量',object:'局部编辑',mask:'替换范围预览',face:'人脸修复',color:'色彩修复',generate:'视频克隆'};
const taskCards=new Map();
const modelLabels={model:'H3主模型',describer:'视觉描述模型',text_encoder:'H3文本编码器',video_vae:'视频VAE',audio_vae:'音频VAE',lora:'加速LoRA'};
const numeric={start:'start',length:'length',steps:'steps',seed:'seed',clip_seconds:'clipSeconds',motion:'motion',width:'width',height:'height'};
const fields={resolution:'resolution',margin:'margin',edit_mode:'editMode',target:'target',change_to:'changeTo',face_style:'faceStyle',action:'objectAction'};
const flags={hat_fix:'hatFix',no_lip_sync:'noLipSync',keep_outline:'keepOutline',biggest_only:'biggestOnly'};
flags.upscale='upscale';
function error(value){$('error').hidden=!value;$('error').textContent=value||'';}
function status(message,progress=null){$('statusText').textContent=message;$('progress').hidden=progress===null;$('progress').value=progress||0;$('status').hidden=progress===null&&!/正在|上传|等待|检查/.test(message||'');}
function theme(value){document.documentElement.dataset.theme=['ivory','pure'].includes(value)?value:'night';}
try{theme(localStorage.getItem('minimax-theme'));}catch{}
window.addEventListener('storage',event=>{if(event.key==='minimax-theme')theme(event.newValue);});
function setSrc(element,value){if(element.getAttribute('src')!==value){element.src=value;element.load();}}
function absolute(path){return new URL(path,API+'/').href;}
function applyEndpoint(endpoint){
  const base=normalizeApiBase(endpoint.apiBase);
  if(!base||base===API)return;
  API=base;endpointRevision++;source=null;pictures=[];tasks=[];selected=null;signature='';
  $('sourceVideo').removeAttribute('src');$('sourceVideo').load();$('sourceEmpty').hidden=false;
  $('sourceVideo').hidden=true;
  $('resultVideo').hidden=true;$('resultEmpty').hidden=false;$('download').hidden=true;
  $('sourceName').textContent='保留原片的运镜、动作与声音';renderPictures();renderTasks();
  clipEditor.reset();
  regionEditor.reset();
  error('服务地址已切换，请在当前服务重新选择素材。');
}
async function api(path,options={}){
  let response;
  try{response=await fetchApiResource(API,'/api/clone'+path,{cache:'no-store',...options},bridge,applyEndpoint);}
  catch(e){throw new Error(`无法连接克隆服务 ${API}，请检查服务是否启动后重试。${e.message==='Failed to fetch'?'':e.message}`);}
  const data=await response.json().catch(()=>({detail:'服务返回了无法读取的响应'}));
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail||data));
  return data;
}
function setMode(value){mode=value;document.querySelectorAll('[data-mode]').forEach(b=>{b.classList.toggle('active',b.dataset.mode===value);b.setAttribute('aria-pressed',String(b.dataset.mode===value));});
  $('pictureSection').hidden=value==='color';$('objectSection').hidden=value!=='object';$('swapOptions').hidden=!['simple','advanced'].includes(value);
  $('maxQualityLabel').hidden=value!=='advanced';$('faceStyleLabel').hidden=value!=='face';$('mask').hidden=!['simple','advanced'].includes(value);
  $('pictureHint').textContent=value==='advanced'?'按顺序添加1至4张角色参考，可填写每张图片替换原片中的哪一位。':value==='object'?'参考图可选；也可以只填写替换要求。':'上传清晰的角色照片，自动替换原片中的主要人物';
  $('generate').textContent=value==='color'?'修复色彩':value==='face'?'修复人脸':'开始克隆';
  renderPictures();
  updateObjectTools();
  if(embedded)window.parent.postMessage({type:'openjutsu-toolbar-state',mode,inline:true},'*');
}
function renderPictures(){
  const root=$('pictures');root.replaceChildren();
  pictures.forEach((picture,index)=>{
    const row=document.createElement('div');row.className='picture';
    const img=document.createElement('img');img.src=absolute(picture.url||`/api/clone/assets/${picture.id}/media`);img.alt=`角色参考 ${index+1}`;
    const label=document.createElement('label');label.style.margin='0';const text=document.createElement('span');text.textContent=`角色 ${index+1}`;
    const input=document.createElement('input');input.placeholder='替换谁（可留空自动识别）';input.value=picture.role||'';input.maxLength=200;input.setAttribute('aria-label',`角色${index+1}的对应人物`);input.oninput=()=>{picture.role=input.value;saveDraft();};label.append(text,input);
    const remove=document.createElement('button');remove.className='quiet';remove.textContent='×';remove.setAttribute('aria-label',`移除角色${index+1}`);remove.onclick=()=>{pictures.splice(index,1);renderPictures();saveDraft();};
    row.append(img,label,remove);root.append(row);
  });
  $('addPicture').hidden=mode!=='advanced'||pictures.length>=4;
  $('pictureUpload').hidden=pictures.length>=(mode==='advanced'?4:1);
}
function payload(override){
  const data={mode:override||(mode==='advanced'&&$('maxQuality').checked?'advanced_maxq':mode),source_id:source?.id,pictures:pictures.map(p=>({id:p.id,role:p.role||''}))};
  for(const [key,id] of Object.entries(numeric))data[key]=Number($(id).value);
  for(const [key,id] of Object.entries(fields))data[key]=$(id).value;
  for(const [key,id] of Object.entries(flags))data[key]=$(id).checked;
  for(const key of Object.keys(modelLabels)){const value=$('model_'+key)?.value.trim();if(value)data[key]=value;}
  if(data.mode==='mask'||data.mode==='color')data.pictures=[];
  if(data.mode==='object'&&data.edit_mode==='remove')data.pictures=[];
  if(data.mode==='object')Object.assign(data,regionEditor.payload(data.edit_mode));
  return data;
}
function saveDraft(){try{localStorage.setItem('minimax.openjutsu.draft.'+API,JSON.stringify({data:payload(),source,pictures}));}catch{}}
async function restore(data,asset=null,refs=null){
  if(!['simple','advanced','advanced_maxq','object','mask','face','color'].includes(data.mode)){
    let context=data;
    if(!context.source_id&&data.depth_id)context=(await api('/tasks/'+data.depth_id)).request;
    if(!context?.source_id)throw new Error('历史任务的源视频不可用，请重新上传参考视频。');
    const ids=(data.reference_images||data.people?.flatMap(person=>person.images||[])||[]).map(value=>typeof value==='string'?value:value.id).filter(value=>/^[a-f0-9]{32}$/.test(value||''));
    const dimensions=String(data.resolution||'').match(/(\d+)x(\d+)/);
    data={...data,mode:ids.length>1?'advanced':'simple',source_id:context.source_id,start:Number(context.start)||0,
      length:Math.max(0,Number(context.end)-Number(context.start))||Number(data.output_duration)||0,pictures:ids.map(id=>({id,role:''})),
      resolution:dimensions?'custom':'480p',...(dimensions?{width:Number(dimensions[1]),height:Number(dimensions[2])}:{}),
      steps:Number(data.steps)||6,seed:data.seed!=null&&data.seed!==''&&Number.isFinite(Number(data.seed))?Number(data.seed):42};
  }
  editing=true;selected=null;
  setMode(data.mode==='advanced_maxq'?'advanced':data.mode==='mask'?'simple':data.mode);
  for(const [key,id] of Object.entries({...numeric,...fields}))if(data[key]!==undefined)$(id).value=data[key];
  for(const [key,id] of Object.entries(flags))if(data[key]!==undefined)$(id).checked=data[key];
  $('maxQuality').checked=data.mode==='advanced_maxq';$('customSize').hidden=$('resolution').value!=='custom';
  for(const key of Object.keys(modelLabels))if(data[key]!==undefined&&$('model_'+key))$('model_'+key).value=data[key];
  const revision=endpointRevision;
  const src=asset||await api('/assets/'+data.source_id);
  const images=refs||await Promise.all((data.pictures||[]).map(async p=>({...await api('/assets/'+p.id),role:p.role})));
  if(revision!==endpointRevision)return;
  source=src;pictures=images;regionEditor.restore(data);showSource();renderPictures();updateObjectTools();saveDraft();
}
function setPreview(view){const result=view==='result'&&!$('resultVideo').hidden;$('sourcePane').hidden=result;$('resultPane').hidden=!result;$('sourceEditor').hidden=result;$('previewSource').setAttribute('aria-selected',String(!result));$('previewResult').setAttribute('aria-selected',String(result));if(result)$('sourceVideo').pause();else $('resultVideo').pause();}
function showSource(){if(!source)return;setSrc($('sourceVideo'),absolute(source.url));$('sourceVideo').hidden=false;$('sourceName').textContent=`${source.name} · ${Number(source.duration).toFixed(1)}秒`;$('sourceEmpty').hidden=true;clipEditor.configure({duration:source.duration,start:Number($('start').value),length:Number($('length').value)});setPreview('source');}
async function upload(file,kind){
  const endpoint=await requestApiEndpoint(API,bridge,true);applyEndpoint(endpoint);const revision=endpointRevision;
  const form=new FormData();form.append('kind',kind);form.append('file',file);
  status('正在上传 '+file.name);const asset=await uploadJson(API+'/api/clone/assets',{body:form,onProgress:stats=>status(file.name+' · '+uploadText(stats))});
  if(revision!==endpointRevision)throw new Error('上传期间服务地址变化，请在当前服务重新上传');
  return asset;
}
async function uploadSource(file){if(!file)return;error('');busy=true;editing=true;selected=null;source=null;regionEditor.reset();clipEditor.reset();buttons();$('retryVideoUpload').hidden=true;try{source=await upload(file,'video');failedVideo=null;$('start').value=0;$('length').value=0;showSource();saveDraft();status('视频已就绪');}catch(e){failedVideo=file;$('retryVideoUpload').hidden=false;error(e.message==='Failed to fetch'?'视频上传连接失败，请检查服务并点击重试。':e.message);}finally{busy=false;buttons();$('videoFile').value='';}}
async function uploadPictures(files){error('');busy=true;buttons();try{const max=mode==='advanced'?4:1;if(pictures.length+files.length>max)throw new Error(`当前模式最多提供${max}张参考图`);for(const file of files){const asset=await upload(file,'image');pictures.push({...asset,role:''});renderPictures();}saveDraft();status('参考图已就绪');}catch(e){error(e.message);}finally{busy=false;buttons();$('pictureFile').value='';}}
function buttons(){for(const id of ['generate','mask','addPicture','pictureUpload','editRegion'])$(id).disabled=busy;}
function bindDrop(element,callback,multiple=false){element.addEventListener('dragover',event=>{event.preventDefault();element.classList.add('drag');});element.addEventListener('dragleave',()=>element.classList.remove('drag'));element.addEventListener('drop',event=>{event.preventDefault();element.classList.remove('drag');if(busy)return;const files=Array.from(event.dataTransfer.files);callback(multiple?files:files[0]);});}
async function submit(override){if(busy)return;busy=true;buttons();error('');try{
  if(cloudSelected)throw new Error('当前生成方式需要本地或算力节点，请先在顶部切换运行模式。');
  if(!source)throw new Error('请先上传源视频');
  if(mode==='object'&&$('editMode').value==='add'&&!regionEditor.payload('add').placement.length)throw new Error('请先框选新物体的放置区域');
  if((Number($('length').value)||source.duration-Number($('start').value))<2-.001)throw new Error('所选片段至少需要2秒，请调整I/O入出点。');
  if(override!=='mask'&&['simple','face'].includes(mode)&&pictures.length!==1)throw new Error('请上传1张角色参考图');
  if(override!=='mask'&&mode==='advanced'&&(pictures.length<1||pictures.length>4))throw new Error('请上传1至4张角色参考图');
  if(override==='mask'&&mode==='advanced'&&pictures.length>1)status('范围预览显示主要人物，正式生成按角色分别匹配');
  const service=await requestGenerationService(API,bridge);if(!service.allowed)return;applyEndpoint(service);
  const task=await api('/openjutsu/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload(override))});
  selected=task.id;tasks.unshift(task);signature='';renderTasks();saveDraft();status('任务已加入队列');await refresh();
}catch(e){error(e.message);}finally{busy=false;buttons();}}
function display(task){
  if(selected!==task.id)selectedVariant='original';
  selected=task.id;$('selection').textContent=names[task.kind]||task.kind;
  if(task.request?.source_id||task.request?.depth_id){setSrc($('sourceVideo'),absolute(task.engine==='legacy'?`/api/clone/openjutsu/tasks/${task.id}/source`:`/api/clone/assets/${task.request.source_id}/media`));$('sourceVideo').hidden=false;$('sourceEmpty').hidden=true;}
  status(task.message,task.status==='running'?task.progress:null);
  error(task.status==='error'?task.message:'');
  if(task.status==='done'&&task.result?.video){
    const url=absolute(selectedVariant==='upscaled'&&task.result.upscaled_video?task.result.upscaled_video:task.result.video);setSrc($('resultVideo'),url);$('resultVideo').hidden=false;$('resultEmpty').hidden=true;$('download').hidden=false;$('download').href=url;$('download').download=`clone-${task.id}.mp4`;$('previewResult').disabled=false;$('sync').disabled=false;setPreview('result');
    $('resultTitle').textContent=task.kind==='mask'?'替换范围预览':'克隆结果';
    window.parent.postMessage({type:'clone-result-playback-available',available:true},'*');
  }else{$('resultVideo').hidden=true;$('resultEmpty').hidden=false;$('download').hidden=true;$('previewResult').disabled=true;$('sync').disabled=true;setPreview('source');}
  comparison.update(task);
}
function renderTasks(){
  const root=$('tasks');if(!tasks.length){taskCards.clear();root.replaceChildren();const p=document.createElement('p');p.className='empty-history';p.textContent='生成任务会保存在这里，可随时查看或重新编辑';root.append(p);return;}
  root.querySelector('.empty-history')?.remove();
  const present=new Set(tasks.map(task=>task.id));
  for(const [key,entry] of taskCards)if(!present.has(key)){entry.card.remove();taskCards.delete(key);}
  tasks.forEach((task,index)=>{
    const fingerprint=JSON.stringify([task.kind,task.status,task.request,task.result,task.cancel_requested,task.upscale_status,task.upscale_error]);
    let entry=taskCards.get(task.id);
    if(!entry||entry.fingerprint!==fingerprint){
      const old=entry?.card;entry=createTaskCard(task);entry.fingerprint=fingerprint;taskCards.set(task.id,entry);old?.replaceWith(entry.card);
    }
    entry.task=task;entry.card.classList.toggle('selected',task.id===selected);
    if(entry.message.textContent!==task.message)entry.message.textContent=task.message||'';
    entry.progress.value=Math.max(0,Math.min(100,Number(task.progress)||0));
    if(root.children[index]!==entry.card)root.insertBefore(entry.card,root.children[index]||null);
  });
  updateTaskTimes();
}
function createTaskCard(task){
  const card=document.createElement('article');card.className='task';card.dataset.taskId=task.id;
  card.tabIndex=0;card.setAttribute('aria-label',`复刻 ${task.id.slice(0,6)}，双击打开视频对比`);
  card.addEventListener('click',event=>{if(!event.target.closest('button')){display(taskCards.get(task.id)?.task||task);renderTasks();}});
  card.addEventListener('dblclick',event=>{if(task.status==='done'&&!event.target.closest('.actions'))comparison.open(taskCards.get(task.id)?.task||task);});
  card.addEventListener('keydown',event=>{if(event.target===card&&event.key==='Enter'){event.preventDefault();if(task.status==='done')comparison.open(task);else display(task);}});
  const head=document.createElement('div');head.className='job-head';
  const thumbnail=document.createElement('button');thumbnail.type='button';thumbnail.className='job-thumbnail';thumbnail.setAttribute('aria-label',`查看复刻 ${task.id.slice(0,6)}`);thumbnail.onclick=()=>{display(taskCards.get(task.id)?.task||task);renderTasks();};
  const stateNames={queued:'等待中',running:'处理中',done:'已完成',error:'失败',canceled:'已取消'};
  const fallback=document.createElement('span');fallback.textContent=stateNames[task.status]||task.status;thumbnail.append(fallback);
  if(task.status==='done'&&task.result?.video){const image=document.createElement('img');image.src=absolute(`/api/clone/openjutsu/tasks/${task.id}/thumbnail`);image.alt=`复刻 ${task.id.slice(0,6)} 成片缩略图`;image.loading='lazy';image.decoding='async';image.onload=()=>{fallback.hidden=true;};image.onerror=()=>{image.hidden=true;fallback.hidden=false;};thumbnail.append(image);}
  const copy=document.createElement('div');copy.className='job-copy';const title=document.createElement('strong');title.className='job-title';title.textContent=`复刻 ${task.id.slice(0,6)}`;title.title=task.request?.source_name||names[task.kind]||task.kind;
  const meta=document.createElement('div');meta.className='job-meta';const request=task.request||{},result=task.result||{};
  const resolution=result.width&&result.height?`${result.width}×${result.height}`:request.resolution==='custom'?`${request.width}×${request.height}`:request.resolution;
  meta.textContent=[stateNames[task.status]||task.status,names[task.kind]||task.kind,resolution,Number(result.duration||request.length)>0?`${Number(Number(result.duration||request.length).toFixed(2))}秒`:null,request.steps?`${request.steps}步`:null,request.pictures?.length?`${request.pictures.length}张图`:null].filter(Boolean).join(' · ');
  const elapsed=document.createElement('div');elapsed.className='job-elapsed';copy.append(title,meta,elapsed);head.append(thumbnail,copy);
  const message=document.createElement('p');message.className='job-message';const progress=document.createElement('progress');progress.className='job-progress';progress.max=100;progress.hidden=task.status!=='running';progress.setAttribute('aria-label','克隆生成进度');
  const actions=document.createElement('div');actions.className='actions';const view=document.createElement('button');view.className='quiet';view.textContent='查看';view.onclick=()=>{display(taskCards.get(task.id)?.task||task);renderTasks();};
  const edit=document.createElement('button');edit.className='quiet';edit.textContent='重新编辑';edit.onclick=()=>restore(task.request).catch(e=>error(e.message));actions.append(view,edit);
  if(task.status==='done'&&task.kind!=='mask'){
    const variants=document.createElement('div');variants.className='job-variants';
    const original=document.createElement('button');original.textContent='原片';original.onclick=()=>{selected=task.id;selectedVariant='original';display(task);};variants.append(original);
    if(task.result?.upscaled_video){const button=document.createElement('button');button.textContent='2× 超分';button.onclick=()=>{selected=task.id;selectedVariant='upscaled';display(task);};variants.append(button);}
    else{const button=document.createElement('button');button.textContent=task.upscale_status==='running'?'超分生成中…':task.upscale_status==='failed'?'重试 2× 超分':'生成 2× 超分';button.disabled=task.upscale_status==='running';button.onclick=()=>startUpscale(task);variants.append(button);}
    if(task.upscale_error){const note=document.createElement('small');note.className='job-upscale-error';note.textContent=task.upscale_error;card.append(note);}
    actions.prepend(variants);
  }
  if(['queued','running'].includes(task.status)){const cancel=document.createElement('button');cancel.className='quiet';cancel.textContent=task.cancel_requested?'停止中':'取消';cancel.disabled=task.cancel_requested;cancel.onclick=async()=>{try{await api('/openjutsu/tasks/'+task.id,{method:'DELETE'});await refresh();}catch(e){error(e.message);}};actions.append(cancel);}
  for(const button of actions.querySelectorAll('button'))button.title=button.textContent;
  card.prepend(head,message,progress);card.append(actions);return {card,message,elapsed,progress,task};
}
function updateTaskTimes(){for(const entry of taskCards.values()){const text=taskTimeLabel(entry.task);entry.elapsed.hidden=!text;if(entry.elapsed.textContent!==text)entry.elapsed.textContent=text;}}
async function refresh(){if(polling)return;polling=true;const revision=endpointRevision;try{const data=await api('/openjutsu/tasks');if(revision!==endpointRevision)return;tasks=data.items||[];const next=JSON.stringify(tasks)+selected;if(next!==signature){signature=next;if(!editing&&!selected&&tasks[0])selected=tasks[0].id;const task=tasks.find(t=>t.id===selected);if(task)display(task);renderTasks();}}catch(e){error(e.message);}finally{polling=false;}}
async function startUpscale(task){try{error('');await api('/openjutsu/tasks/'+task.id+'/upscale',{method:'POST'});await refresh();}catch(e){error(e.message);}}
const comparisonPlayer=bindCloneComparison({getApiBase:()=>API,onError:error,exportComparison:async(task,variant,comparisonView)=>{
  const query = new URLSearchParams({variant, view:JSON.stringify(comparisonView)});
  if (task.upscaleOnly) query.set('upscale_only', 'true');
  const response=await fetchApiResource(API,`/api/clone/openjutsu/tasks/${task.id}/comparison?${query}`,{},bridge,applyEndpoint);
  if(!response.ok)throw new Error((await response.json()).detail||'对比视频导出失败');
  const blob=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=blob;a.download=`clone-comparison-${task.id}.mp4`;a.click();setTimeout(()=>URL.revokeObjectURL(blob),1000);
}});
let comparisonTask = null;
const comparison = {
  open(task) { comparisonTask = task; showComparisonPair(''); },
  update(task) {
    if (comparisonTask?.id !== task.id || !$('videoCompareDialog').open) return;
    comparisonTask = task;
    showComparisonPair($('videoComparePair').value);
  },
  close() { comparisonTask = null; comparisonPlayer.close(); },
};
function showComparisonPair(selectedPair) {
  const task = comparisonTask;
  const pair = renderComparisonPairs($('videoComparePair'), true, Boolean(task.result?.upscaled_video), selectedPair);
  const upscaleOnly = pair === 'generated-upscaled';
  const job = {...task, upscaleOnly, variant:pair.endsWith('-upscaled') ? 'upscaled' : 'original',
    source_url:upscaleOnly ? absolute(task.result.original_video || task.result.video) : task.source_url};
  if ($('videoCompareDialog').open) comparisonPlayer.update(job);
  else comparisonPlayer.open(job);
}
$('videoComparePair').onchange=()=>showComparisonPair($('videoComparePair').value);
const regionEditor=bindRegionEditor({getContext:()=>({url:source?absolute(source.url):null,start:Number($('start').value),length:Number($('length').value)||Number(source?.duration)-Number($('start').value),resolution:$('resolution').value,width:Number($('width').value),height:Number($('height').value),editMode:$('editMode').value}),onChange:saveDraft,onError:error});
const clipEditor=bindClipTimeline({video:$('sourceVideo'),onError:error,onSourceEdit:()=>setPreview('source'),onChange:range=>{$('start').value=range.start;$('length').value=range.length;regionEditor.reset();saveDraft();}});
function updateObjectTools(){const edit=$('editMode').value;$('editRegion').hidden=!['change','add'].includes(edit);$('editRegion').textContent=edit==='add'?'框选物体放置区域':'画笔 / 蒙版编辑';$('objectActionLabel').hidden=edit!=='add';$('keepOutline').closest('label').hidden=edit!=='change';$('biggestOnly').closest('label').hidden=edit==='add';$('targetLabel').textContent=edit==='add'?'放置位置':edit==='background'?'保留的主体':'跟踪对象';$('pictureSection').hidden=mode==='color'||mode==='object'&&edit==='remove';}
$('editRegion').onclick=()=>regionEditor.open();
$('editMode').addEventListener('change',()=>{updateObjectTools();saveDraft();});
for(const id of ['target','resolution','width','height'])$(id).addEventListener('change',()=>{regionEditor.reset();saveDraft();});
document.querySelectorAll('[data-mode]').forEach(button=>button.onclick=()=>{setMode(button.dataset.mode);saveDraft();});
$('videoFile').onchange=()=>uploadSource($('videoFile').files[0]);$('pictureFile').onchange=()=>uploadPictures(Array.from($('pictureFile').files));
for(const id of ['addPicture','pictureUpload'])$(id).onclick=()=>$('pictureFile').click();
bindDrop($('videoDrop'),uploadSource);bindDrop($('pictureSection'),uploadPictures,true);
$('generate').onclick=()=>submit();$('mask').onclick=()=>submit('mask');$('refresh').onclick=()=>refresh();
$('retryVideoUpload').onclick=()=>uploadSource(failedVideo);
$('previewSource').onclick=async()=>{const task=tasks.find(t=>t.id===selected);if(task&&(task.engine==='legacy'||task.request?.source_id&&source?.id!==task.request.source_id)){try{await restore(task.request);}catch(e){error(e.message);}return;}setPreview('source');};$('previewResult').onclick=()=>setPreview('result');
$('parametersToggle').onclick=()=>{const open=$('generationParameters').hidden;$('generationParameters').hidden=!open;$('parametersToggle').setAttribute('aria-expanded',String(open));};
$('resolution').onchange=()=>{$('customSize').hidden=$('resolution').value!=='custom';saveDraft();};
for(const element of document.querySelectorAll('input:not([type=file]),select,textarea'))element.addEventListener('change',saveDraft);
$('sync').onclick=()=>{const task=tasks.find(t=>t.id===selected);if(task?.status==='done')comparison.open(task);};
window.addEventListener('message',event=>{if(event.source!==window.parent)return;const data=event.data||{};
  if(data.type==='openjutsu-toolbar-mounted')document.documentElement.classList.add('toolbar-in-parent');
  if(data.type==='openjutsu-set-mode'&&Object.hasOwn(names,data.mode)&&data.mode!=='mask'&&data.mode!=='advanced_maxq'){setMode(data.mode);saveDraft();}
  if(data.type==='openjutsu-open-legacy'){openCloneMode('classic',{single:true});return;}
  if(data.type==='clone-open-advanced'){openCloneMode('classic',{advanced:true});return;}
  if(data.type==='cloud-h3-state'){
    theme(data.theme);bridge=data.serviceCheck===true;
    cloudSelected=['platform_h3','compshare_h3'].includes(data.engine);
    if(cloudSelected&&new URLSearchParams(location.search).get('cloneMode')!=='smart'){openCloneMode('classic',{remember:false,replace:true});return;}
    applyEndpoint(data);refresh();
    if(data.openjutsuEdit?.nonce&&data.openjutsuEdit.nonce!==lastEditNonce){lastEditNonce=data.openjutsuEdit.nonce;Promise.resolve(initPromise).then(()=>restore(data.openjutsuEdit.request)).catch(e=>error(e.message));}
  }
  if(data.type==='clone-hidden'){for(const id of ['sourceVideo','resultVideo'])$(id).pause();comparison.close();}
  if(data.type==='clone-toggle-result-playback'){const video=$('resultVideo');if(!video.hidden)video.paused?video.play().catch(()=>{}):video.pause();}
});
async function init(){
  try{const config=await api('/openjutsu/config');for(const [key,label] of Object.entries(modelLabels)){const row=document.createElement('label');row.textContent=label;const input=document.createElement('input');input.id='model_'+key;input.value=config.defaults[key];input.addEventListener('change',saveDraft);row.append(input);$('modelFields').append(row);}
    try{const saved=JSON.parse(localStorage.getItem('minimax.openjutsu.draft.'+API)||'null');if(saved?.source)await restore(saved.data,saved.source,saved.pictures);}catch{}
    await refresh();
  }catch(e){error('无法连接克隆服务：'+e.message+'。请启动或升级当前节点服务。');}
}
setMode('simple');initPromise=init();setInterval(()=>{if(!document.hidden)refresh();},2500);
setInterval(()=>{if(!document.hidden)updateTaskTimes();},1000);
window.parent.postMessage({type:'clone-ready'},'*');
