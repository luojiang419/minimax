import {fetchApiResource,requestGenerationService} from '../generation-service.js';
import {normalizeApiBase} from '../service-endpoint.js';

if(!crypto.randomUUID)crypto.randomUUID=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
const $=id=>document.getElementById(id);
const embedded=window.parent!==window;
document.documentElement.classList.toggle('embedded',embedded);
let API=normalizeApiBase(new URLSearchParams(location.search).get('apiBase'))||(/^https?:$/.test(location.protocol)&&!location.hostname.endsWith('tauri.localhost')?location.origin:'http://127.0.0.1:7860');
let bridge=embedded&&['local','node'].includes(new URLSearchParams(location.search).get('endpointMode'));
let source=null,pictures=[],mode='simple',tasks=[],selected=null,busy=false,polling=false,signature='',endpointRevision=0,initPromise,lastEditNonce=null,cloudSelected=false;
const names={simple:'角色替换',advanced:'多角色替换',advanced_maxq:'双角色高质量',object:'局部编辑',mask:'替换范围预览',face:'人脸修复',color:'色彩修复'};
const modelLabels={model:'H3主模型',describer:'视觉描述模型',text_encoder:'H3文本编码器',video_vae:'视频VAE',audio_vae:'音频VAE',lora:'加速LoRA'};
const numeric={start:'start',length:'length',steps:'steps',seed:'seed',clip_seconds:'clipSeconds',motion:'motion',width:'width',height:'height'};
const fields={resolution:'resolution',margin:'margin',edit_mode:'editMode',target:'target',change_to:'changeTo',face_style:'faceStyle'};
const flags={hat_fix:'hatFix',no_lip_sync:'noLipSync',keep_outline:'keepOutline'};
function error(value){$('error').hidden=!value;$('error').textContent=value||'';}
function status(message,progress=null){$('statusText').textContent=message;$('progress').hidden=progress===null;$('progress').value=progress||0;}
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
  error('服务地址已切换，请在当前服务重新选择素材。');
}
async function api(path,options={}){
  const response=await fetchApiResource(API,'/api/clone'+path,{cache:'no-store',credentials:'include',...options},bridge,applyEndpoint);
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
  if(embedded)window.parent.postMessage({type:'openjutsu-toolbar-state',mode},'*');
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
  return data;
}
function saveDraft(){try{localStorage.setItem('minimax.openjutsu.draft.'+API,JSON.stringify({data:payload(),source,pictures}));}catch{}}
async function restore(data,asset=null,refs=null){
  setMode(data.mode==='advanced_maxq'?'advanced':data.mode==='mask'?'simple':data.mode);
  for(const [key,id] of Object.entries({...numeric,...fields}))if(data[key]!==undefined)$(id).value=data[key];
  for(const [key,id] of Object.entries(flags))if(data[key]!==undefined)$(id).checked=data[key];
  $('maxQuality').checked=data.mode==='advanced_maxq';$('customSize').hidden=$('resolution').value!=='custom';
  for(const key of Object.keys(modelLabels))if(data[key]!==undefined&&$('model_'+key))$('model_'+key).value=data[key];
  const revision=endpointRevision;
  const src=asset||await api('/assets/'+data.source_id);
  const images=refs||await Promise.all((data.pictures||[]).map(async p=>({...await api('/assets/'+p.id),role:p.role})));
  if(revision!==endpointRevision)return;
  source=src;pictures=images;showSource();renderPictures();saveDraft();
}
function showSource(){if(!source)return;setSrc($('sourceVideo'),absolute(source.url));$('sourceVideo').hidden=false;$('sourceName').textContent=`${source.name} · ${Number(source.duration).toFixed(1)}秒`;$('sourceEmpty').hidden=true;}
async function upload(file,kind){
  const revision=endpointRevision;
  const form=new FormData();form.append('kind',kind);form.append('file',file);
  status('正在上传 '+file.name);const asset=await api('/assets',{method:'POST',body:form});
  if(revision!==endpointRevision)throw new Error('上传期间服务地址变化，请在当前服务重新上传');
  return asset;
}
async function uploadSource(file){if(!file)return;error('');busy=true;buttons();try{source=await upload(file,'video');$('start').value=0;$('length').value=0;showSource();saveDraft();status('视频已就绪');}catch(e){error(e.message);}finally{busy=false;buttons();$('videoFile').value='';}}
async function uploadPictures(files){error('');busy=true;buttons();try{const max=mode==='advanced'?4:1;if(pictures.length+files.length>max)throw new Error(`当前模式最多提供${max}张参考图`);for(const file of files){const asset=await upload(file,'image');pictures.push({...asset,role:''});renderPictures();}saveDraft();status('参考图已就绪');}catch(e){error(e.message);}finally{busy=false;buttons();$('pictureFile').value='';}}
function buttons(){for(const id of ['generate','mask','addPicture','pictureUpload'])$(id).disabled=busy;}
function bindDrop(element,callback,multiple=false){element.addEventListener('dragover',event=>{event.preventDefault();element.classList.add('drag');});element.addEventListener('dragleave',()=>element.classList.remove('drag'));element.addEventListener('drop',event=>{event.preventDefault();element.classList.remove('drag');if(busy)return;const files=Array.from(event.dataTransfer.files);callback(multiple?files:files[0]);});}
async function submit(override){if(busy)return;busy=true;buttons();error('');try{
  if(cloudSelected)throw new Error('新版克隆需要本地或算力节点，请先在顶部切换运行模式。');
  if(!source)throw new Error('请先上传源视频');
  if(override!=='mask'&&['simple','face'].includes(mode)&&pictures.length!==1)throw new Error('请上传1张角色参考图');
  if(override!=='mask'&&mode==='advanced'&&(pictures.length<1||pictures.length>4))throw new Error('请上传1至4张角色参考图');
  if(override==='mask'&&mode==='advanced'&&pictures.length>1)status('范围预览显示主要人物，正式生成按角色分别匹配');
  const service=await requestGenerationService(API,bridge);if(!service.allowed)return;applyEndpoint(service);
  const task=await api('/openjutsu/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload(override))});
  selected=task.id;tasks.unshift(task);signature='';renderTasks();saveDraft();status('任务已加入队列');await refresh();
}catch(e){error(e.message);}finally{busy=false;buttons();}}
function display(task){
  selected=task.id;$('selection').textContent=names[task.kind]||task.kind;
  if(task.request?.source_id){setSrc($('sourceVideo'),absolute(`/api/clone/assets/${task.request.source_id}/media`));$('sourceVideo').hidden=false;$('sourceEmpty').hidden=true;}
  status(task.message,task.status==='running'?task.progress:null);
  error(task.status==='error'?task.message:'');
  if(task.status==='done'&&task.result?.video){
    const url=absolute(task.result.video);setSrc($('resultVideo'),url);$('resultVideo').hidden=false;$('resultEmpty').hidden=true;$('download').hidden=false;$('download').href=url;$('download').download=`clone-${task.id}.mp4`;
    $('resultTitle').textContent=task.kind==='mask'?'替换范围预览':'克隆结果';
    window.parent.postMessage({type:'clone-result-playback-available',available:true},'*');
  }else{$('resultVideo').hidden=true;$('resultEmpty').hidden=false;$('download').hidden=true;}
}
function renderTasks(){
  const root=$('tasks');root.replaceChildren();if(!tasks.length){const p=document.createElement('p');p.className='empty-history';p.textContent='生成任务会保存在这里，可随时查看或重新编辑';root.append(p);return;}
  for(const task of tasks){const card=document.createElement('article');card.className='task'+(task.id===selected?' selected':'');
    const strong=document.createElement('strong');strong.textContent=names[task.kind]||task.kind;
    const p=document.createElement('p');p.textContent=task.message;
    const state=document.createElement('span');state.className='state'+(task.status==='error'?' error':'');state.textContent={queued:'等待中',running:'处理中',done:'已完成',error:'失败',canceled:'已取消'}[task.status]||task.status;
    const actions=document.createElement('div');actions.className='actions';const view=document.createElement('button');view.className='quiet';view.textContent='查看';view.onclick=()=>{display(task);signature='';renderTasks();};
    const edit=document.createElement('button');edit.className='quiet';edit.textContent='重新编辑';edit.onclick=()=>restore(task.request).catch(e=>error(e.message));
    actions.append(state,view,edit);
    if(['queued','running'].includes(task.status)){const cancel=document.createElement('button');cancel.className='quiet';cancel.textContent=task.cancel_requested?'停止中':'取消';cancel.disabled=task.cancel_requested;cancel.onclick=async()=>{try{await api('/openjutsu/tasks/'+task.id,{method:'DELETE'});await refresh();}catch(e){error(e.message);}};actions.append(cancel);}
    card.append(strong,p,actions);root.append(card);
  }
}
async function refresh(){if(polling)return;polling=true;const revision=endpointRevision;try{const data=await api('/openjutsu/tasks');if(revision!==endpointRevision)return;tasks=data.items||[];const next=JSON.stringify(tasks)+selected;if(next!==signature){signature=next;if(!selected&&tasks[0])selected=tasks[0].id;const task=tasks.find(t=>t.id===selected);if(task)display(task);renderTasks();}}catch(e){error(e.message);}finally{polling=false;}}
document.querySelectorAll('[data-mode]').forEach(button=>button.onclick=()=>{setMode(button.dataset.mode);saveDraft();});
$('videoFile').onchange=()=>uploadSource($('videoFile').files[0]);$('pictureFile').onchange=()=>uploadPictures(Array.from($('pictureFile').files));
for(const id of ['addPicture','pictureUpload'])$(id).onclick=()=>$('pictureFile').click();
bindDrop($('videoDrop'),uploadSource);bindDrop($('pictureSection'),uploadPictures,true);
$('generate').onclick=()=>submit();$('mask').onclick=()=>submit('mask');$('refresh').onclick=()=>refresh();
$('resolution').onchange=()=>{$('customSize').hidden=$('resolution').value!=='custom';saveDraft();};
for(const element of document.querySelectorAll('input:not([type=file]),select,textarea'))element.addEventListener('change',saveDraft);
$('sync').onclick=async()=>{try{const task=tasks.find(t=>t.id===selected);$('sourceVideo').currentTime=task?.request.start||Number($('start').value);$('resultVideo').currentTime=0;await Promise.all([$ ('sourceVideo').play(),...(!$('resultVideo').hidden?[$('resultVideo').play()]:[])]);}catch(e){error('视频尚未加载完成：'+e.message);}};
window.addEventListener('message',event=>{if(event.source!==window.parent)return;const data=event.data||{};
  if(data.type==='openjutsu-toolbar-mounted')document.documentElement.classList.add('toolbar-in-parent');
  if(data.type==='openjutsu-set-mode'&&Object.hasOwn(names,data.mode)&&data.mode!=='mask'&&data.mode!=='advanced_maxq'){setMode(data.mode);saveDraft();}
  if(data.type==='openjutsu-open-legacy'){const url=new URL('legacy.html',location.href);url.search=location.search;location.assign(url.href);return;}
  if(data.type==='cloud-h3-state'){
    theme(data.theme);bridge=data.serviceCheck===true;
    cloudSelected=['platform_h3','compshare_h3'].includes(data.engine);
    if(['platform_h3','compshare_h3'].includes(data.engine)&&new URLSearchParams(location.search).get('openjutsu')!=='1'){const url=new URL('legacy.html',location.href);url.search=location.search;location.replace(url.href);return;}
    applyEndpoint(data);refresh();
    if(data.openjutsuEdit?.nonce&&data.openjutsuEdit.nonce!==lastEditNonce){lastEditNonce=data.openjutsuEdit.nonce;Promise.resolve(initPromise).then(()=>restore(data.openjutsuEdit.request)).catch(e=>error(e.message));}
  }
  if(data.type==='clone-hidden')for(const id of ['sourceVideo','resultVideo'])$(id).pause();
  if(data.type==='clone-toggle-result-playback'){const video=$('resultVideo');if(!video.hidden)video.paused?video.play().catch(()=>{}):video.pause();}
});
async function init(){
  try{const config=await api('/openjutsu/config');for(const [key,label] of Object.entries(modelLabels)){const row=document.createElement('label');row.textContent=label;const input=document.createElement('input');input.id='model_'+key;input.value=config.defaults[key];input.addEventListener('change',saveDraft);row.append(input);$('modelFields').append(row);}
    try{const saved=JSON.parse(localStorage.getItem('minimax.openjutsu.draft.'+API)||'null');if(saved?.source)await restore(saved.data,saved.source,saved.pictures);}catch{}
    await refresh();
  }catch(e){error('无法连接新版克隆服务：'+e.message+'。请启动或升级当前节点服务。');}
}
setMode('simple');initPromise=init();setInterval(()=>{if(!document.hidden)refresh();},2500);
window.parent.postMessage({type:'clone-ready'},'*');
