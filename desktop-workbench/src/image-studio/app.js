import {bindImageWorkflowSelector} from './workflow-selector.js?v=0.4.182';
import {loadExampleMaterials} from '../workflow-examples.js';
import {offlineWorkflowChoices,rememberWorkflowChoices} from '../workflow-choices.js';
import {taskSeconds,durationText} from './task-time.js';
import {SubmissionQueue} from './submission-queue.js';
import {uploadJson,uploadText,createUploadPanel} from './media-upload.js';
import {installReferenceDrop} from './reference-drop.mjs';
import {fetchApiResource,requestGenerationService} from '../generation-service.js';
import {normalizeApiBase,submissionBase,rebaseServiceUrl,rebaseServiceMedia} from '../service-endpoint.js';
import {prepareReferenceImage, IMAGE_STUDIO_REFERENCE_BYTES} from '../reference-image.js';
import {connectedLan,uploadLanMaterial,assertLanTarget} from '../lan-client.js';
import {ImageViewer} from './image-viewer.js?v=0.4.141';
import {LocalImageEditor} from './local-edit.js?v=atlas-upstream';
import {ImageConnection} from './browser-connection.js';
import {bindImageSizeSelectors} from './size-selectors.js';
import {bindGenerationPicker,acceptsGenerationReferences,generationDataUrl,generationPath,readGenerationProfiles} from '../generation-api.js';
import {enhanceReferenceInput, referenceEntries, remapReferences, normalizeUserReferences, validateReferences} from './references.js';

const $ = id => document.getElementById(id);
const embedded = new URLSearchParams(location.search).get('embedded') === '1';
document.body.classList.toggle('embedded', embedded);
const state = {references:[], images:[], jobs:[], selected:null, selection:new Set(), currentJob:'', submitting:false, progressVisible:false};
let modelPreparing=null,modelPrepareToken=0;
let reusingImages=false;
let referenceQueue=Promise.resolve(), referencesLoading=0, referenceEpoch=0;
let imageExampleRequest=0;
const imageReferenceEntries = () => referenceEntries(state.references.map(ref => ({...ref,file:{name:ref.name}})));
const promptReferences = enhanceReferenceInput($('prompt'), imageReferenceEntries);
let previousReferences = [];
let referenceSerial=0;
const referenceId=()=>`image-ref-${Date.now()}-${++referenceSerial}`;
const uploadPanel = createUploadPanel($('previewStage'));
const draftKey = 'minimax-image-studio-draft-v1';
const maxReferences = () => {
  const profile = generationImagePicker.selected();
  if (profile) return acceptsGenerationReferences(profile) ? 20 : 0;
  return imageWorkflows.find(w=>w.id===selectedWorkflowId())?.max_references
    ?? ($('imageModel').value==='minimax-image'?16:$('imageModel').value==='zimage'?1:$('imageModel').value==='krea2'?3:20);
};
let imageWorkflows=[],workflowRevision=0,workflowServiceConnected=false;
const imageWorkflowPicker=bindImageWorkflowSelector($('imageWorkflow'),$('imageModel'),$('steps'),{onUseExample:useImageWorkflowExample});
const selectedWorkflowId=()=>imageWorkflowPicker.id();
function applyWorkflowChoices(data,provisional=false){
  imageWorkflows=(data.workflows||[]).filter(w=>w.type==='图片');
  imageWorkflowPicker.update(data,{provisional});applyImageWorkflow();
}
function showOfflineWorkflows(){
  workflowServiceConnected=false;
  applyWorkflowChoices(offlineWorkflowChoices(API,'图片',endpointMode!=='node'),true);
}
async function refreshWorkflows(){
  const revision=++workflowRevision;
  try{
    const data=await api('/api/image-studio/workflows',{signal:AbortSignal.timeout(5000)});
    if(revision!==workflowRevision)return;
    const connected=workflowServiceConnected;
    workflowServiceConnected=true;
    if(Array.isArray(data.workflows)){
      rememberWorkflowChoices(API,'图片',data);
      applyWorkflowChoices(data);
    }
    checkBackend();
    if(!connected)prepareSelectedModel();
  }catch{
    if(revision!==workflowRevision)return;
    if(workflowServiceConnected)showOfflineWorkflows();
    if(useWorkbenchServiceCheck&&endpointMode==='local')parent.postMessage({type:'image-studio-offline-workflows',revision},'*');
  }
}
function applyImageWorkflow(reset=false){
  const previousModel=$('imageModel').value;imageWorkflowPicker.apply(reset);
  if(previousModel!==$('imageModel').value){
    $('resolution').dispatchEvent(new Event('change'));
    prepareSelectedModel();
  }
  renderReferences();
}
$('imageWorkflow').addEventListener('change',()=>{applyImageWorkflow(true);updateFields();checkBackend();prepareSelectedModel();});
window.addEventListener('message',event=>{
  if(event.source!==parent)return;
  if(event.data?.type==='workflow-center-changed')refreshWorkflows();
  if(event.data?.type==='image-studio-offline-workflows-result'&&event.data.revision===workflowRevision&&!workflowServiceConnected)
    applyWorkflowChoices(event.data.catalog,true);
});
window.addEventListener('focus',refreshWorkflows);
const initialWorkflowsReady=new Promise(resolve=>setTimeout(()=>{showOfflineWorkflows();refreshWorkflows().finally(resolve);},0));
async function prepareSelectedModel(){
  const panel=$('modelPreparation');
  if(!workflowServiceConnected || generationImagePicker.selected() || $('imageModel').value!=='minimax-image'){
    modelPrepareToken++;
    modelPreparing=null;
    panel.hidden=true;
    return;
  }
  const base=API;
  if(modelPreparing===base)return;
  modelPreparing=base;
  const token=++modelPrepareToken;
  const isCurrent=()=>token===modelPrepareToken&&API===base;
  const path='/api/image-studio/minimax-image/prepare';
  panel.hidden=false;
  panel.textContent='正在后台检查 MiniMax Image 模型和依赖，可以先提交生成';
  try{
    let status=await api(path,{method:'POST'});
    while(isCurrent()&&status.state==='preparing'){
      panel.textContent=`${status.message||'正在后台准备模型'} · ${Math.round(status.progress||0)}% · 可以先提交生成`;
      await new Promise(resolve=>setTimeout(resolve,1500));
      if(!isCurrent())return;
      status=await api(path);
    }
    if(!isCurrent())return;
    if(status.state==='failed')throw new Error(status.message||'模型准备失败');
    panel.hidden=true;
    if(status.state==='ready')checkBackend();
  }catch(error){
    if(isCurrent())panel.textContent=`模型预准备失败：${error.message}。提交生成时会重新检查资源。`;
  }finally{
    if(token===modelPrepareToken)modelPreparing=null;
  }
}
let noticeTimer;
let editorRevision = 0;
let useWorkbenchServiceCheck = embedded && ['local','node'].includes(new URLSearchParams(location.search).get('endpointMode'));
let endpointMode = new URLSearchParams(location.search).get('endpointMode') || 'web';
let draftResolution;
let API = /^https?:$/.test(location.protocol) && !location.hostname.endsWith('tauri.localhost') ? location.origin : 'http://127.0.0.1:7860';
const initialApi = new URLSearchParams(location.search).get('apiBase');
if(embedded&&normalizeApiBase(initialApi))API=normalizeApiBase(initialApi);
const imageConnection = new ImageConnection({base:()=>API,connected:()=>Promise.all([refresh(),checkBackend()])});
const generationImagePicker = bindGenerationPicker({
  kind:'image', picker:$('imageGenerationApi'), fields:$('imageGenerationFields'),
  localFields:[$('imageWorkflow').parentElement.querySelector('.workflow-picker') || $('imageWorkflow'),
    document.querySelector('.size-settings'), $('steps').parentElement.parentElement, $('transparent').parentElement],
  enabled:() => endpointMode !== 'node',
  onChange(profile) {
    $('form').noValidate = Boolean(profile);
    $('referenceArea').classList.toggle('generation-api-inactive', Boolean(profile && !acceptsGenerationReferences(profile)));
    renderReferences();
    prepareSelectedModel();
  },
});
async function refreshGenerationProfiles() {
  if (endpointMode === 'node') return generationImagePicker.setProfiles([]);
  try { generationImagePicker.setProfiles(await readGenerationProfiles(api)); }
  catch { generationImagePicker.setProfiles([]); }
}
window.addEventListener('message', event => {
  if (event.source === parent && event.data?.type === 'generation-apis-changed') void refreshGenerationProfiles();
});
window.addEventListener('focus', refreshGenerationProfiles);
function notice(text, persistent=false) { $('notice').textContent=text; $('notice').hidden=false; clearTimeout(noticeTimer); if(!persistent) noticeTimer=setTimeout(()=>$('notice').hidden=true,6000); }
function applyApiEndpoint(endpoint) {
  const base=normalizeApiBase(endpoint.apiBase);
  const previousMode=endpointMode;
  endpointMode=endpoint.endpointMode||endpointMode;
  if(!base||(base===API&&previousMode===endpointMode))return false;
  const previous=API;API=base;
  for(const image of [...state.images,...state.jobs.flatMap(job=>job.images||[]),...(state.selected?[state.selected]:[])])image.url=rebaseServiceUrl(image.url,previous,base);
  for(const ref of state.references)ref.url=rebaseServiceUrl(ref.url,previous,base);
  rebaseServiceMedia(document,previous,base);
  queueMicrotask(refreshGenerationProfiles);
  queueMicrotask(()=>{
    if(previousMode!==endpointMode||endpointMode!=='local')showOfflineWorkflows();
    refreshWorkflows();
  });
  return true;
}
async function api(path, options={}) {
  const response = await fetchApiResource(API,path,options,useWorkbenchServiceCheck,applyApiEndpoint);
  const data = await response.json().catch(()=>({}));
  if(!response.ok) {
    if(response.status===401) imageConnection.required();
    throw new Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail||`请求失败 ${response.status}`));
  }
  return data;
}
function saveDraft() { const draft=Object.fromEntries(['prompt','size','resolution','steps','count','seed','imageModel'].map(key=>[key,$(key).value])); try{localStorage.setItem(draftKey,JSON.stringify({...draft,imageWorkflow:imageWorkflowPicker.selection(),transparent:$('transparent').checked,currentJob:state.currentJob}));}catch{} }
try { const draft=JSON.parse(localStorage.getItem(draftKey)||'{}'); for(const key of ['prompt','size','steps','count','seed','imageModel']) if(draft[key]!=null) $(key).value=draft[key]; $('transparent').checked=draft.transparent===true;state.currentJob=draft.currentJob||''; draftResolution=draft.resolution;imageWorkflowPicker.restore(draft.imageWorkflow,draft.imageModel,draft.steps); }catch{}
if(!$('imageModel').value)$('imageModel').value='qwen-image-2.1';
state.progressVisible=Boolean(state.currentJob);
const sizeSelectors = bindImageSizeSelectors({size:$('size'), aspect:$('aspectRatio'), resolution:$('resolution'),
  custom:$('customSize'), width:$('imageWidth'), height:$('imageHeight'), hint:$('sizeHint'), nativeModel:()=>$('imageModel').value==='minimax-image', initialResolution:draftResolution});
function updateFields() { editorRevision++; $('promptCount').textContent=`${$('prompt').value.length} / 12000`; saveDraft(); updateReferenceLoading(0); }

document.querySelectorAll('[data-prompt]').forEach(button=>button.addEventListener('click',()=>{$('prompt').value=button.dataset.prompt;updateFields();}));
for(const key of ['prompt','size','steps','count','seed','transparent']) $(key).addEventListener('input',updateFields);
updateFields();
async function dataUrl(file, maxBytes=IMAGE_STUDIO_REFERENCE_BYTES) {
  const prepared = await prepareReferenceImage(file, maxBytes);
  return new Promise((resolve,reject)=>{
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error('参考图读取失败'));
    reader.readAsDataURL(prepared);
  });
}
async function useImageWorkflowExample({workflow,value,example,signal}){
  if(state.submitting||referencesLoading)throw Error('当前输入仍在处理，请稍后使用示例');
  const request=++imageExampleRequest,revision=editorRevision,epoch=referenceEpoch;
  const files=await loadExampleMaterials(example,{signal});
  const prepared=[];
  for (const item of files) {
    if (signal.aborted) throw new DOMException('已取消示例载入','AbortError');
    prepared.push({id:referenceId(), name:item.name, url:await dataUrl(item.file)});
  }
  if(signal.aborted)throw new DOMException('已取消示例载入','AbortError');
  if(request!==imageExampleRequest||revision!==editorRevision||epoch!==referenceEpoch)throw Error('输入已变化，示例未覆盖当前内容，请重试');
  const target=workflow.id||value,current=imageWorkflows.find(row=>row.id===target);
  if((target&&target!=='__legacy__'&&!target.startsWith('__native__:')&&!current)||(current&&current.family!==workflow.family))throw Error('工作流已变化，请刷新教程后重试');
  if(current?.supported===false)throw Error('此工作流尚未适配，当前不能载入案例');
  if(current?.max_references!=null&&prepared.length>current.max_references)throw Error('此案例参考图数量超出当前工作流能力');
  const keys=['prompt','size','resolution','steps','count','seed','imageModel'];
  const before={values:Object.fromEntries(keys.map(key=>[key,$(key).value])),workflow:imageWorkflowPicker.selection(),transparent:$('transparent').checked,references:state.references.map(ref=>({...ref}))};
  function apply(snapshot){
    referenceEpoch++;state.references=[];previousReferences=[];$('prompt').value='';
    imageWorkflowPicker.restore(snapshot.workflow,snapshot.values.imageModel,snapshot.values.steps);applyImageWorkflow();
    state.references=snapshot.references.map(ref=>({...ref}));previousReferences=imageReferenceEntries();
    $('prompt').value=snapshot.values.prompt;sizeSelectors.setSize(snapshot.values.size,snapshot.values.resolution);
    for(const key of ['steps','count','seed'])if(key!=='steps'||!$('steps').disabled)$(key).value=snapshot.values[key];
    $('transparent').checked=snapshot.transparent;renderReferences();updateFields();checkBackend();
  }
  const model=workflow.model||({'Qwen2.1':'qwen-image-2.1','MiniMaxImage':'minimax-image','Krea2':'krea2','ZImage':'zimage','MOSS':'moss'}[workflow.family]||'qwen-image-2.1');
  apply({workflow:target,values:{prompt:example.prompt,size:example.size,steps:String(example.steps),count:'1',seed:String(example.seed),imageModel:model},references:prepared,transparent:false});
  return {message:`“${example.title}”已回填，${current?.ready===false?'请确认模型资源就绪后生成':'可点击生成图片'}`,focus:()=>$('prompt-editor')?.focus(),undo:()=>{imageExampleRequest++;apply(before);$('prompt-editor')?.focus();}};
}
function updateReferenceLoading(delta) {
  referencesLoading+=delta;
  let error='';
  try { validateReferences($('prompt').value,'references',imageReferenceEntries()); normalizeUserReferences($('prompt').value,imageReferenceEntries()); }
  catch(reason) { error=reason.message; }
  $('generate').disabled=state.submitting||referencesLoading>0||Boolean(error);
  if($('referenceError')){$('referenceError').textContent=error;$('referenceError').hidden=!error;}
  $('generate').title=error||'Ctrl+Enter 提交，任务在后台运行';
  $('referenceHint').textContent=referencesLoading?'正在准备参考图片…':'添加或拖入图片 · 输入 @ 或点击图片名称引用';
}
function renderReferences() {
  const upload=document.querySelector('[aria-label="参考图片上传区"]');if(upload)upload.hidden=maxReferences()===0&&!state.references.length;
  for(const ref of state.references) ref.id ||= referenceId();
  const current=imageReferenceEntries();
  const updated=remapReferences($('prompt').value,previousReferences,current);
  previousReferences=current;
  if(updated!==$('prompt').value){$('prompt').value=updated;updateFields();}
  const items=state.references.map((ref,index)=>{
    const item=document.createElement('div');item.className='ref';item.title=ref.name;
    const img=document.createElement('img');img.src=ref.url;img.alt=`参考图 ${index+1}`;
    const label=document.createElement('button');label.type='button';label.className='ref-mention';label.textContent=`图片${index+1}`;
    label.title='点击引用这张图片';label.onclick=()=>promptReferences.use(imageReferenceEntries()[index],true);
    const remove=document.createElement('button');remove.type='button';remove.textContent='×';remove.setAttribute('aria-label',`移除参考图 ${index+1}`);
    remove.onclick=()=>{editorRevision++;state.references.splice(index,1);renderReferences();};
    item.append(img,label,remove);return item;
  });
  if(items.length<maxReferences()) {
    const add=document.createElement('button');add.type='button';add.className='ref-add';add.setAttribute('aria-label','添加参考图片');
    const icon=document.createElement('b');icon.textContent='＋';icon.setAttribute('aria-hidden','true');
    const label=document.createElement('small');label.textContent='添加图片';add.append(icon,label);
    add.onclick=()=>$('references').click();items.push(add);
  }
  $('referenceList').replaceChildren(...items);
  layoutReferences();
  $('referenceCount').textContent=`${state.references.length} / ${maxReferences()}`;
  $('clearRefs').disabled=state.references.length===0&&referencesLoading===0;
  promptReferences.refresh();updateReferenceLoading(0);
}
function layoutReferences() {
  const list=$('referenceList'), count=list.children.length;
  if(!count||!list.clientWidth||!list.clientHeight)return;
  const compact=matchMedia('(max-width:680px), (max-width:1000px) and (max-height:500px)').matches;
  const gap=5, minimumSize=36, width=list.clientWidth, height=list.clientHeight;
  const minimumColumns=Math.min(6,Math.max(3,Math.floor((width+gap)/(minimumSize+gap))));
  const minimumRows=Math.ceil(count/minimumColumns);
  $('referenceArea').style.setProperty('--reference-min-grid',`${minimumRows*minimumSize+(minimumRows-1)*gap}px`);
  let columns=3, size=0;
  const compactColumns=compact?(count>12?5:count>6?4:3):3;
  const maximumSize=compact?(count>12?64:count>6?80:96):96;
  // 根据真实容器尺寸找出可完整排下全部卡片的最大缩略图，最多六列。
  for(let candidate=compactColumns;candidate<=6;candidate++) {
    const rows=Math.ceil(count/candidate);
    const next=Math.min(maximumSize,(width-gap*(candidate-1))/candidate,
      compact?maximumSize:(height-gap*(rows-1))/rows);
    if(next>size){columns=candidate;size=next;}
  }
  list.style.setProperty('--reference-columns',columns);
  list.style.setProperty('--reference-rows',Math.ceil(count/columns));
  list.style.setProperty('--reference-size',`${Math.max(1,Math.floor(size))}px`);
}
new ResizeObserver(layoutReferences).observe($('referenceList'));
window.addEventListener('resize',layoutReferences);
function appendReference(reference, epoch) {
  if(epoch!==referenceEpoch)return false;
  if(state.references.length>=maxReferences()){notice(`最多添加 ${maxReferences()} 张参考图`);return false;}
  state.references.push(reference);renderReferences();return true;
}
function addFiles(files) {
  editorRevision++;
  const selected=Array.from(files), epoch=referenceEpoch;
  updateReferenceLoading(1);renderReferences();
  referenceQueue=referenceQueue.then(async()=>{
    for(const file of selected) {
      if(epoch!==referenceEpoch)break;
      if(state.references.length>=maxReferences()){notice(`最多添加 ${maxReferences()} 张参考图`);break;}
      if (!/^image\/(png|jpeg|webp)$/i.test(file.type) && !(file.type === '' && /\.(png|jpe?g|webp)$/i.test(file.name))) {
        notice('请添加 PNG、JPEG 或 WebP 图片');
        continue;
      }
      try {
        const url=connectedLan()?(await uploadLanMaterial(API,file)).url:await dataUrl(file);
        if (!appendReference({name:file.name, url:url.startsWith('/')?API+url:url}, epoch)) break;
      } catch (error) {
        if (epoch === referenceEpoch) notice(error.message);
      }
    }
  }).catch(error=>notice(error.message)).finally(()=>{updateReferenceLoading(-1);renderReferences();});
  return referenceQueue;
}
$('references').addEventListener('change',()=>{addFiles($('references').files);$('references').value='';});
$('prompt').addEventListener('input',()=>updateReferenceLoading(0));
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
const localEditor = new LocalImageEditor({
  apiBase:()=>API,
  onSettings:()=>{
    if(embedded)parent.postMessage({type:'image-studio-settings'},'*');
    else window.open(new URL('/?settings=assistant',API).href,'_blank','noopener');
  },
  submit:submitLocalEdit,
  cancelJob:taskAction,
  readReference:file=>dataUrl(file,3*1024*1024),
  fetchVersions:async source=>{
    if(new URL(source.url).origin!==API)throw new Error('图片所属服务已切换');
    const data=await api(`/api/image-studio/images/${encodeURIComponent(source.id)}/local-edit-versions`);
    return {...data,versions:(data.versions||[]).map(resolveImage)};
  },
  composite:async (image,layers,save,signal)=>{
    const base=new URL(image.url).origin;
    if(base!==API)throw new Error('图片所属服务已切换');
    const response=await fetch(`${base}/api/image-studio/images/${encodeURIComponent(image.id)}/local-edit-composite`,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({layers,save}),signal,
    });
    if(!response.ok){
      if(response.status===401)imageConnection.required();
      const detail=(await response.json().catch(()=>({}))).detail;
      throw new Error(typeof detail==='string'?detail:`图层合成失败（${response.status}）`);
    }
    if(!save)return response.blob();
    const saved=resolveImage(await response.json());
    if(base===API)refresh().catch(()=>{});
    return saved;
  },
  onOpen:open=>{
    if(embedded)parent.postMessage({type:'image-studio-viewer-state',open},'*');
  },
  onResult:image=>{
    const saved=resolveImage(image);
    if(new URL(saved.url).origin!==API)return;
    refreshRevision++;
    state.images=[saved,...state.images.filter(item=>item.id!==saved.id)];
    selectImage(saved);renderGallery();refresh().catch(()=>{});
  },
});
$('localEdit').onclick=()=>{
  const images=state.images.filter(image=>state.selection.has(image.id));
  if(state.selected&&state.selection.has(state.selected.id))images.sort((a,b)=>Number(b.id===state.selected.id)-Number(a.id===state.selected.id));
  localEditor.open(images.length?images:state.selected);
};
function resolveImage(image) { return {...image,url:new URL(image.url,API).href}; }
function normalizeJob(job, defaults={}) {
  return {created_at:Date.now()/1000,prompt:'',size:'',total:1,completed:0,status:'queued',phase:'queued',message:'等待生成队列',...defaults,...job,images:(job.images||[]).map(resolveImage)};
}
function selectImage(image, options={}) {
  const previous=state.images.findIndex(item=>item.id===state.selected?.id),next=state.images.findIndex(item=>item.id===image.id);
  const direction=options.direction??(previous>=0&&next>=0?Math.sign(next-previous):0);
  let selection=new Set(state.selection);
  if(options.preserveSelection){/* 删除后保留仍存在的多选项。 */}
  else if(options.range&&state.selectionAnchor){
    const anchor=state.images.findIndex(item=>item.id===state.selectionAnchor);
    const range=state.images.slice(Math.min(anchor,next),Math.max(anchor,next)+1).map(item=>item.id);
    selection=new Set(options.additive?[...selection,...range]:range);
  }else if(options.additive){if(selection.has(image.id))selection.delete(image.id);else selection.add(image.id);}
  else selection=new Set([image.id]);
  state.selection=selection;
  if(!options.range)state.selectionAnchor=image.id;
  uploadPanel.clear();uploadWatchId='';
  state.selected=image;state.progressVisible=false;$('viewPrompt').disabled=false;$('progress').hidden=true;
  $('preview').hidden=false;$('empty').hidden=true;$('zoom').hidden=false;$('previewControls').hidden=false;
  viewer.setImage(image, {...options,direction});
  $('previewTag').textContent=`${image.model==='krea2'?'Krea2 · ':''}${image.width} × ${image.height}`;$('imageMeta').textContent=`${image.steps} steps · 耗时 ${imageDuration(image)} · ${image.legacy?'历史图片':image.native_resolution?'原生采样':'采样 '+image.sampling_size+' 后放大'}${image.transparent?' · 透明 PNG':''}`;
  if(image.local_edit)$('imageMeta').textContent=`局部编辑 · ${image.local_edit.regions.length} 个修改点 · 耗时 ${imageDuration(image)}`;
  $('imageMeta').title=$('imageMeta').textContent;
  updateSelection();$('useReference').disabled=false;$('download').disabled=downloading;
  document.querySelectorAll('[data-image-id]').forEach(button=>{button.classList.toggle('selected',state.selection.has(button.dataset.imageId));button.setAttribute('aria-pressed',String(state.selection.has(button.dataset.imageId)));});
}
let downloading=false;
let copyingImage=false;
async function fetchOriginalImage(url){
  const response=await fetch(url,{signal:AbortSignal.timeout(60000)});
  if(!response.ok){
    if(response.status===401)imageConnection.required();
    throw new Error(`无法读取原图（HTTP ${response.status}）`);
  }
  return response.blob();
}
async function clipboardPng(blob){
  if(blob.type==='image/png')return blob;
  const bitmap=await createImageBitmap(blob);
  try{
    const canvas=document.createElement('canvas');
    canvas.width=bitmap.width;
    canvas.height=bitmap.height;
    canvas.getContext('2d').drawImage(bitmap,0,0);
    const png=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
    if(!png)throw new Error('无法将原图转换为 PNG');
    return png;
  }finally{bitmap.close();}
}
$('copyImage').onclick=async()=>{
  const image=state.selected;
  if(!image||copyingImage||deletingImages)return;
  const button=$('copyImage');
  copyingImage=true;button.disabled=true;button.textContent='复制中…';
  let readError;
  try{
    if(!navigator.clipboard?.write||typeof ClipboardItem!=='function'){
      throw new Error('当前页面无法访问图片剪贴板，请使用桌面工作台或在 HTTPS 页面中重试');
    }
    // 在点击事件内立即请求写入，原图读取和格式转换由 ClipboardItem 等待。
    const png=fetchOriginalImage(image.url).then(clipboardPng);
    png.catch(error=>{readError=error;});
    await navigator.clipboard.write([new ClipboardItem({'image/png':png})]);
    notice('图片已复制到剪贴板');
  }catch(error){
    const detail=readError?.message||(error.name==='NotAllowedError'?'请允许此页面写入剪贴板后重试':error.message);
    notice(`图片复制失败：${detail}`,true);
  }finally{
    copyingImage=false;button.textContent='复制';updateSelection();
  }
};
let nativeDownload=embedded&&location.hostname.endsWith('tauri.localhost');
function saveOriginalNative(image,filename){
  return new Promise((resolve,reject)=>{
    const nonce=crypto.randomUUID();
    const finish=data=>{clearTimeout(timer);window.removeEventListener('message',receive);data.error?reject(new Error(data.error)):resolve(data.result);};
    const receive=event=>{if(event.source===parent&&event.data?.type==='image-studio-download-result'&&event.data.nonce===nonce)finish(event.data);};
    const timer=setTimeout(()=>finish({error:'保存请求未完成，请检查保存窗口或重试'}),300000);
    window.addEventListener('message',receive);
    parent.postMessage({type:'image-studio-download',nonce,imageId:image.id,filename},'*');
  });
}
$('download').onclick=async()=>{
  const image=state.selected;
  if(!image||downloading)return;
  const button=$('download');downloading=true;button.disabled=true;button.textContent='下载中…';
  try{
    const filename=`${image.model==='krea2'?'krea2':'qwen'}-${image.id}.png`;
    if(nativeDownload){
      button.textContent='等待保存…';
      const result=await saveOriginalNative(image,filename);
      if(!result||typeof result.saved!=='boolean')throw new Error('保存接口未返回有效结果，请重试');
      notice(result.saved?`原图已保存：${result.path}`:'已取消保存');
      return;
    }
    // 跨域原图的 download 属性会被浏览器忽略，先取原始字节再用同源 Blob 下载。
    const url=URL.createObjectURL(await fetchOriginalImage(image.url)),link=document.createElement('a');
    link.href=url;link.download=filename;link.hidden=true;
    document.body.append(link);
    try{link.click();}
    finally{link.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);}
  }catch(error){notice(`原图下载失败：${error.message}`,true);}
  finally{downloading=false;button.disabled=!state.selected;button.textContent='下载原图';}
};
function updateSelection(){
  const count=state.selection.size;
  $('localEdit').disabled=!state.selected||deletingImages;
  $('copyImage').disabled=!state.selected||copyingImage||deletingImages;
  $('selectionCount').textContent=`已选 ${count} 张`;
  $('clearSelection').disabled=!count;
  $('deleteSelected').disabled=!count||deletingImages;
  $('deleteSelected').textContent=count>1?`删除选中 (${count})`:'删除选中';
  $('reuseImages').disabled=!count||reusingImages;
  $('reuseImages').textContent=reusingImages?'正在添加…':'设为参考图';
  $('useVideo').disabled=!count||count>9;
  $('useVideo').title=count>9?'视频参考图片最多 9 张，请减少选择':'';
  $('useVideo').textContent=count>1?`添加 ${count} 张到视频参考`:'用于视频生成';
}
$('clearSelection').onclick=()=>{state.selection.clear();updateSelection();renderGallery();};
function imageDuration(image){const job=state.jobs.find(item=>item.id===image.job_id);return durationText(taskSeconds(image.elapsed_seconds!=null?{...image,status:'completed'}:job));}
$('gallery').title='滚轮左右浏览；Ctrl 单击多选；Shift 单击连续选择';
$('gallery').addEventListener('wheel',event=>{
  if(event.ctrlKey||Math.abs(event.deltaX)>Math.abs(event.deltaY)||!event.deltaY)return;
  const gallery=$('gallery');if(gallery.scrollWidth<=gallery.clientWidth)return;
  event.preventDefault();gallery.scrollLeft+=event.deltaY*(event.deltaMode===1?32:event.deltaMode===2?gallery.clientWidth:1);
},{passive:false});
const labels={error:'准备失败',canceled:'已取消',queued:'排队中',running:'生成中',completed:'已完成',failed:'生成失败'};
const isActive = job => ['queued','running'].includes(job.status);
let deletingImages=false;
const busyJobs=new Set();
async function taskAction(job){
  if(busyJobs.has(job.id))return;
  const active=isActive(job);
  if(!confirm(active?'确认取消这个图片生成任务？未生成的图片将停止生成，已完成的图片会保留。':'确认删除这个生成任务记录？已生成的图片会保留。'))return;
  const base=API;busyJobs.add(job.id);refreshRevision++;
  renderJobs();renderGallery();
  try{
    let updated;
    if(job.pendingSubmission){
      if(active)await pendingQueue.cancel(job.id);else await pendingQueue.remove(job.id);
    }else if(active)updated=normalizeJob(await api(`/api/image-studio/jobs/${encodeURIComponent(job.id)}/cancel`,{method:'POST'}));
    else await api(`/api/image-studio/jobs/${encodeURIComponent(job.id)}`,{method:'DELETE'});
    if(base!==API)return;
    refreshRevision++;
    recentSubmissions.delete(job.id);
    if(!job.pendingSubmission){
      state.jobs=updated?state.jobs.map(row=>row.id===job.id?updated:row):state.jobs.filter(row=>row.id!==job.id);
      if(updated)recentSubmissions.set(job.id,updated);
    }
    if(!active&&state.currentJob===job.id){state.currentJob='';state.progressVisible=false;$('progress').hidden=true;uploadPanel.clear();saveDraft();}
    notice(active?(updated?.status==='canceled'||job.pendingSubmission?'图片生成已取消':'已请求取消，正在确认后端停止'):'生成任务记录已删除');
  }catch(error){notice(`${active?'取消':'删除'}失败：${error.message}`,true);}
  finally{busyJobs.delete(job.id);renderJobs();renderGallery();}
}
$('cancelGeneration').onclick=()=>{const job=state.jobs.find(row=>row.id===state.currentJob);if(job)taskAction(job);};
$('deleteSelected').onclick=async()=>{
  const ids=[...state.selection];
  if(!ids.length||deletingImages||!confirm(`确认删除选中的 ${ids.length} 张图片？原图文件将被删除，无法恢复。`))return;
  deletingImages=true;refreshRevision++;updateSelection();
  const base=API;
  try{
    const results=await Promise.allSettled(ids.map(id=>api(`/api/image-studio/images/${encodeURIComponent(id)}`,{method:'DELETE'})));
    if(base!==API)return;
    refreshRevision++;
    const removed=new Set(ids.filter((id,index)=>results[index].status==='fulfilled'));
    state.images=state.images.filter(image=>!removed.has(image.id));
    const removedJobs=new Set();
    for(const job of [...state.jobs,...recentSubmissions.values()]){
      const affected=job.images.some(image=>removed.has(image.id));
      job.images=job.images.filter(image=>!removed.has(image.id));
      if(affected&&!isActive(job)&&!job.images.length)removedJobs.add(job.id);
    }
    state.jobs=state.jobs.filter(job=>!removedJobs.has(job.id));
    for(const id of removedJobs)recentSubmissions.delete(id);
    if(removedJobs.has(state.currentJob)){state.currentJob='';state.progressVisible=false;$('progress').hidden=true;uploadPanel.clear();saveDraft();}
    for(const id of removed)state.selection.delete(id);
    if(removed.has(state.selectionAnchor))state.selectionAnchor='';
    if(removed.has(state.selected?.id)){
      state.selected=null;
      await viewer.close();
      const next=state.images.find(image=>state.selection.has(image.id));
      if(next)selectImage(next,{preserveSelection:true});
      else{
        for(const id of ['preview','zoom','previewControls'])$(id).hidden=true;
        $('empty').hidden=false;$('previewTag').textContent='等待创作';$('imageMeta').textContent='描述画面，也可以添加参考图片';
        for(const id of ['useReference','download','viewPrompt'])$(id).disabled=true;
      }
    }
    renderJobs();renderGallery();
    const failures=results.filter(result=>result.status==='rejected');
    notice(`已删除 ${removed.size} 张图片${failures.length?`；${failures.length} 张删除失败：${failures[0].reason.message}`:''}`,failures.length>0);
  }finally{deletingImages=false;updateSelection();}
};
function showJob(job) {
  $('viewPrompt').disabled=false;
  state.currentJob=job.id;state.progressVisible=true;saveDraft();
  if(job.status==='completed'&&job.images.length) selectImage(job.images.at(-1));
  else renderProgress(job);
}
function syncListOrder(list, nodes) {
  const remaining = new Set(nodes);
  for (const child of [...list.children]) if (!remaining.has(child)) child.remove();
  nodes.forEach((node, index) => {
    const current = list.children[index];
    if (node !== current) list.insertBefore(node, current || null);
  });
}
function updateLabel(node, value) {
  if (node.textContent !== value) node.textContent = value;
}
let galleryPress=null;
$('gallery').addEventListener('pointerdown',event=>{
  const card=event.target.closest('[data-image-id]');
  galleryPress=event.button===0&&card?{id:card.dataset.imageId,additive:event.ctrlKey||event.metaKey,range:event.shiftKey}:null;
});
$('gallery').addEventListener('pointercancel',()=>{galleryPress=null;});
window.addEventListener('blur',()=>{galleryPress=null;});
function renderGallery() {
  const tasks=state.jobs.filter(job=>isActive(job)||['failed','error','canceled'].includes(job.status)||!job.images.length&&job.status==='completed');
  $('historyCount').textContent=`${state.images.length} 张${tasks.filter(isActive).length?` · ${tasks.filter(isActive).length} 个生成中`:''}`;
  $('galleryEmpty').hidden=state.images.length+tasks.length>0;
  const entries=[...tasks.map(job=>({key:`job:${job.id}`,time:job.created_at,job})),...state.images.map(image=>({key:`image:${image.id}`,time:image.created_at,image}))]
    .sort((a,b)=>(b.time||0)-(a.time||0));
  const existing=new Map([...$('gallery').children].map(node=>[node.dataset.galleryKey,node]));
  const nodes=entries.map(({key,image,job})=>{
    const button=existing.get(key)||document.createElement(image?'button':'div');if(image)button.type='button';else{button.tabIndex=0;button.setAttribute('role','button');button.onkeydown=event=>{if(event.target===button&&['Enter',' '].includes(event.key)){event.preventDefault();showJob(state.jobs.find(item=>item.id===job.id)||job);}};}button.dataset.galleryKey=key;
    if(image) {
      button.dataset.imageId=image.id;button.classList.toggle('selected',state.selection.has(image.id));button.setAttribute('aria-pressed',String(state.selection.has(image.id)));
      button.title=image.prompt;button.setAttribute('aria-label',`查看图片：${image.prompt}`);
      if(!button.firstChild){const img=document.createElement('img');img.loading='lazy';button.append(img);}
      const thumbnail=button.querySelector('img');if(thumbnail.getAttribute('src')!==image.url)thumbnail.src=image.url;thumbnail.alt=image.prompt;
      button.onclick=event=>{
        // 鼠标按下时的组合键保留到 click；提前松开 Ctrl 或期间轮询也不丢失加选。
        const pressed=event.detail>0&&galleryPress?.id===image.id?galleryPress:null;
        galleryPress=null;
        selectImage(state.images.find(item=>item.id===image.id)||image,{
          additive:event.ctrlKey||event.metaKey||pressed?.additive,range:event.shiftKey||pressed?.range,
        });
      };
    } else {
      button.dataset.jobId=job.id;button.className=`gallery-task ${job.status}`;
      button.classList.toggle('selected',state.progressVisible&&state.currentJob===job.id);
      button.title=[job.prompt,job.error||job.message].filter(Boolean).join('\n');
      button.setAttribute('aria-label',`${isActive(job)?'生成中':labels[job.status]}：${job.prompt}`);
      if(!button.firstChild){const icon=document.createElement('i');icon.className='task-spinner';icon.setAttribute('aria-hidden','true');const title=document.createElement('strong');const detail=document.createElement('span');button.append(icon,title,detail);}
      button.querySelector('strong').textContent=job.cancel_requested&&isActive(job)?(job.phase==='cancel_failed'?'停止未确认':'取消中'):job.phase==='prompt'&&job.optimize_prompt?'优化中':job.pendingSubmission?(job.upload?.phase==='uploading'?'上传中':isActive(job)?'准备中':labels[job.status]):isActive(job)?'生成中':labels[job.status];
      if(job.lan){button.querySelector('strong').textContent+=` · ${job.device_name}`;let owner=button.querySelector('[data-lan-owner]');if(!owner){owner=document.createElement('small');owner.dataset.lanOwner='';owner.style.cssText='display:block;text-align:right;margin-top:5px;font-size:10px';button.append(owner);}owner.textContent=job.user_name;}
      button.querySelector('span').textContent=job.pendingSubmission?(job.upload?.phase==='uploading'?`${Math.floor(job.upload.percent||0)}%`:job.message):job.status==='queued'?'排队等待':`${job.completed}/${job.total} 张`;
      let close=button.querySelector('.task-remove');
      if(!close){close=document.createElement('button');close.type='button';close.className='task-remove';close.textContent='×';button.append(close);}
      close.title=close.ariaLabel=isActive(job)?'取消生成':'删除生成任务';close.disabled=busyJobs.has(job.id)||Boolean(job.cancel_requested&&isActive(job)&&job.phase!=='cancel_failed');
      close.onclick=event=>{event.stopPropagation();taskAction(state.jobs.find(item=>item.id===job.id)||job);};
      button.onclick=()=>showJob(state.jobs.find(item=>item.id===job.id)||job);
    }
    return button;
  });
  syncListOrder($('gallery'), nodes);
  viewer.updateNavigation();
}
function renderJobs() {
  localEditor.updateJobs(state.jobs);
  $('jobCount').textContent=state.jobs.length;
  const list = $('jobs');
  const previous = new Map([...list.children].map(item => [item.dataset.jobId, item]));
  const nodes = state.jobs.map(job => {
    let item = previous.get(job.id);
    if (!item) {
      item = document.createElement('div');
      item.dataset.jobId = job.id;
      item.tabIndex = 0;
      item.setAttribute('role', 'button');
      const actions = document.createElement('span');
      const control = document.createElement('button');
      control.type = 'button';
      actions.append(control);
      item.append(document.createElement('strong'), document.createElement('span'), actions);
      item.onclick = () => { showJob(state.jobs.find(row => row.id === job.id)); $('taskHistory').open = false; };
      item.onkeydown = event => {
        if (event.target === item && ['Enter', ' '].includes(event.key)) { event.preventDefault(); item.click(); }
      };
      control.onclick = event => { event.stopPropagation(); taskAction(state.jobs.find(row => row.id === job.id)); };
    }
    const [title, detail, actions] = item.children;
    item.className = `job ${job.status}`;
    updateLabel(title, `${labels[job.status] || job.status} · ${job.completed}/${job.total} 张`);
    updateLabel(detail, job.error || (job.status === 'completed' ? '图片已完成，可用于视频创作' : job.message) || '');
    const control = actions.firstElementChild;
    updateLabel(control, isActive(job) ? '取消生成' : '删除记录');
    control.disabled = busyJobs.has(job.id) || Boolean(job.cancel_requested && isActive(job) && job.phase !== 'cancel_failed');
    const retryable = job.status === 'error' && job.phase !== 'submitting';
    if (retryable && !control.nextElementSibling) {
      const retry = document.createElement('button');
      retry.type = 'button';
      retry.textContent = '重试';
      retry.onclick = event => { event.stopPropagation(); pendingQueue.retry(job.id).catch(error => notice(error.message)); };
      actions.append(retry);
    } else if (!retryable) control.nextElementSibling?.remove();
    return item;
  });
  syncListOrder(list, nodes);
  const current=state.jobs.find(job=>job.id===state.currentJob);if(current)renderProgress(current);
  if($('promptDialog').open)renderPromptInfo();
}
function renderElapsed(job) {
  const end=isActive(job)?Date.now()/1000:job.finished_at||job.completed_at||job.started_at||Date.now()/1000;
  const seconds=Math.max(0,Math.floor(end-(job.started_at||job.created_at||end)));
  $('progressElapsed').textContent=`${job.status==='queued'?'已等待':'已用'} ${Math.floor(seconds/60)} 分 ${String(seconds%60).padStart(2,'0')} 秒`;
}
let uploadWatch=null,uploadWatchId='';
function renderPreparation(job){
  document.querySelectorAll('[data-image-step]').forEach(item=>item.classList.remove('is-active','done'));
  if(job.upload&&job.status==='running'&&state.progressVisible&&['uploading','processing'].includes(job.upload.phase)){
    $('progress').hidden=true;
    if(uploadWatchId!==job.id){uploadPanel.clear();uploadWatchId=job.id;uploadWatch=uploadPanel.watch('参考素材 · '+job.prompt);}
    uploadWatch(job.upload);return;
  }
  uploadPanel.clear();uploadWatchId='';uploadWatch=null;
  $('progress').hidden=!state.progressVisible;
  $('progress').classList.toggle('is-failed',job.status==='error');
  $('progressTitle').textContent=job.status==='error'?'素材准备失败':job.status==='canceled'?'任务已取消':'素材准备任务';
  $('progressText').textContent=job.error||job.message;
  $('progressBatch').textContent='素材上传确认后自动开始生成';
  $('progressValue').textContent=job.upload?uploadText(job.upload):'任务快照已保存在此浏览器';
  $('sampleProgress').removeAttribute('value');renderElapsed(job);
}
function renderProgress(job) {
  $('cancelGeneration').hidden=!isActive(job);
  $('cancelGeneration').disabled=busyJobs.has(job.id)||Boolean(job.cancel_requested&&job.phase!=='cancel_failed');
  $('cancelGeneration').textContent=job.cancel_requested&&job.phase!=='cancel_failed'?'正在取消…':'取消生成';
  if(job.pendingSubmission){renderPreparation(job);return;}
  uploadPanel.clear();
  const active=isActive(job);
  const stage=job.status==='completed'||['decoding','saving'].includes(job.phase)?3:job.phase==='prompt'?0:['sampling','running'].includes(job.phase)?2:job.phase==='queued'?null:1;
  document.querySelectorAll('[data-image-step]').forEach(item=>{const index=Number(item.dataset.imageStep);item.classList.toggle('is-active',active&&index===stage);item.classList.toggle('done',job.status==='completed'||active&&stage!==null&&index<stage);});
  $('progress').hidden=!state.progressVisible||job.status==='completed';
  $('progress').classList.toggle('is-failed',job.status==='failed');
  $('progressTitle').textContent=job.status==='canceled'?'图片生成已取消':job.cancel_requested?'正在取消图片生成':job.status==='failed'?(job.phase==='prompt_failed'?'提示词优化失败':'图片生成失败'):job.phase==='prompt'?(job.optimize_prompt?'AI 正在优化图片提示词':'正在准备提示词'):job.phase==='dependencies'?'正在准备模型':job.status==='queued'?'任务已加入队列':'图片生成中';
  $('progressText').textContent=job.error||job.message||'正在准备图片生成';
  $('progressBatch').textContent=`已完成 ${job.completed} / ${job.total} 张`;
  if(job.local_edit?.regions?.length){
    $('progressBatch').textContent=`修改点 ${job.local_edit_current||0} / ${job.local_edit.regions.length}`;
  }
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
let refreshing=false, refreshRevision=0, clearingAbnormal=false;
async function refresh() {
  if(refreshing||clearingAbnormal||deletingImages||busyJobs.size)return;refreshing=true;
  const base=API,revision=refreshRevision;
  try {
    const [jobs,gallery]=await Promise.all([api('/api/image-studio/jobs'),api('/api/image-studio/images')]);
    if(base!==API||revision!==refreshRevision)return;
    const serverJobs=(jobs.jobs||[]).map(job=>normalizeJob(job));
    serverJobs.forEach(job=>recentSubmissions.delete(job.id));
    const nextJobs=[...(imageQueueReady?pendingQueue.rows().map(job=>normalizeJob(job)):[]),...recentSubmissions.values(),...serverJobs];
    const current=nextJobs.find(job=>job.id===state.currentJob),previous=state.jobs.find(job=>job.id===state.currentJob);
    state.jobs=nextJobs;
    const images=[...nextJobs.flatMap(job=>job.images),...(gallery.images||[]).map(resolveImage)];
    state.images=[...new Map(images.map(image=>[image.id,image])).values()].sort((a,b)=>(b.created_at||0)-(a.created_at||0));
    const following=state.progressVisible&&!viewer.dialog.open;
    if(following&&current?.status==='completed'&&current.images.length)selectImage(current.images.at(-1));
    else if(!state.selected&&state.images.length&&!state.progressVisible)selectImage(state.images[0]);
    renderJobs();renderGallery();
    if(state.connectionFailed){state.connectionFailed=false;checkBackend();}
    if(current?.status==='failed'&&previous?.status!=='failed')notice(current.error||'图片生成失败',true);
  }finally{refreshing=false;if(base!==API)queueMicrotask(()=>refresh().catch(()=>{state.connectionFailed=true;}));}
}
async function checkBackend() { if (generationImagePicker.selected()) {
  $('backendStatus').textContent='使用图片生成 API';
  $('backendDot').classList.add('ready');
  $('backendAddress').textContent='';
  $('backendInfo').title=generationImagePicker.selected().name;
  return;
} try{const selected=$('imageModel').value,workflowId=selectedWorkflowId();const status=await api('/api/image-studio/status?model='+encodeURIComponent(selected)+'&workflow_id='+encodeURIComponent(selectedWorkflowId()));if(selected!==$('imageModel').value||workflowId!==selectedWorkflowId())return;imageConnection.observe(status.browser_authenticated);$('backendStatus').textContent=status.ready?'模型已就绪':'等待模型就绪';$('backendDot').classList.toggle('ready',status.ready);$('backendAddress').textContent=status.backend_url||'';$('backendInfo').title=[status.message,status.backend_url].filter(Boolean).join('\n');}catch(error){$('backendStatus').textContent=imageConnection.requiredKey?'需要 API Key':'服务未连接';$('backendInfo').title='启动后端服务后即可生成图片';$('backendDot').classList.remove('ready');} }
$('refresh').onclick=()=>Promise.all([refresh(),checkBackend()]).catch(error=>notice(error.message));
$('clearAbnormal').onclick=async()=>{
  if(clearingAbnormal)return;
  clearingAbnormal=true;refreshRevision++;
  const button=$('clearAbnormal'),base=API;
  button.disabled=true;button.textContent='清理中…';
  try{
    const results=await Promise.allSettled([
      api('/api/image-studio/jobs/clear-abnormal',{method:'POST'}),
      pendingQueue.clearAbnormal(job=>['failed','error','canceled','cancelled'].includes(job.status)),
    ]);
    const removed=new Set([
      ...(results[0].status==='fulfilled'?results[0].value.removed_ids:[]),
      ...(results[1].status==='fulfilled'?results[1].value:[]),
    ]);
    if(base!==API)return;
    refreshRevision++;
    for(const id of removed)recentSubmissions.delete(id);
    state.jobs=state.jobs.filter(job=>!removed.has(job.id));
    if(removed.has(state.currentJob)){
      state.currentJob='';state.progressVisible=false;$('progress').hidden=true;
      uploadPanel.clear();saveDraft();
    }
    renderJobs();renderGallery();
    const errors=results.filter(result=>result.status==='rejected').map(result=>result.reason.message);
    notice(errors.length?`已清理 ${removed.size} 个异常任务；部分清理失败：${errors.join('；')}`:removed.size?`已清理 ${removed.size} 个异常任务`:'没有需要清理的异常任务',errors.length>0);
  }catch(error){notice(`清理失败：${error.message}`,true);}
  finally{clearingAbnormal=false;button.disabled=false;button.textContent='清理异常';}
};
const pendingQueue = new SubmissionQueue('image-studio',async(data,context)=>{
  await assertLanTarget(data.lanServerId,data.apiBase,!data.generationApi);
  if (data.generationApi) {
    context.check();
    await context.submitting();
    return uploadJson(data.apiBase + generationPath('image'), {
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...data.payload, request_id:context.requestId}), onProgress:context.progress,
    });
  }
  const service=await requestGenerationService(data.apiBase,data.serviceCheck);
  if(!service.allowed)throw new Error('生成服务尚未就绪，可稍后重试');
  const previous=data.apiBase;
  data.apiBase=submissionBase(data,service);
  if(!data.localEdit)data.payload.image=(data.payload.image||[]).map(url=>rebaseServiceUrl(url,previous,data.apiBase));
  applyApiEndpoint({...service,apiBase:data.apiBase});
  context.check();
  await context.submitting();
  const path=data.localEdit?'/api/image-studio/local-edits':'/api/image-studio/jobs';
  try{
    return await uploadJson(data.apiBase+path,{
      headers:{'Content-Type':'application/json'},body:JSON.stringify(data.payload),
      onProgress:context.progress,
    });
  }catch(error){
    if(data.localEdit&&error.status>=400&&error.status<500){
      await context.stage('rejected',error.message);
      if(error.status===401)imageConnection.required();
    }
    throw error;
  }
},()=>{
  if(!imageQueueReady)return;
  state.jobs=[...pendingQueue.rows().map(job=>normalizeJob(job)),...state.jobs.filter(job=>!job.pendingSubmission)];
  renderJobs();renderGallery();
},async(item,result)=>{
  const payload=item.data.payload;
  const job=normalizeJob(result,{prompt:item.prompt??payload.prompt,size:item.size??payload.size,total:item.total??payload.n});
  if(item.data.localEdit)localEditor.rekey(item.id,job.id);
  if(embedded)parent.postMessage({type:'node-task-submitted',kind:'image-job',task:job,apiBase:item.data.apiBase},'*');
  recentSubmissions.set(job.id,job);
  state.jobs=[job,...state.jobs.filter(row=>row.id!==job.id&&row.id!==item.id)];
  if(state.currentJob===item.id){uploadPanel.clear();showJob(job);}
  renderJobs();renderGallery();
  refresh().catch(()=>{});
});
let imageQueueReady=false;
pendingQueue.progressed=job=>{
  const row=state.jobs.find(item=>item.id===job.id);if(row)Object.assign(row,job);
  if(state.currentJob===job.id&&state.progressVisible)renderProgress(normalizeJob(job));
  renderGallery();
};
pendingQueue.ready.then(()=>{imageQueueReady=true;return pendingQueue.start();}).catch(error=>notice(error.message));
async function submitLocalEdit(source,payload){
  const apiBase=new URL(source.url).origin;
  if(apiBase!==API)throw new Error('图片所属的服务已切换，请回到原服务后执行修改');
  const regions=payload.regions.map(({prompt})=>({prompt}));
  const size=`${source.width}x${source.height}`;
  const item=await pendingQueue.add({localEdit:true,payload,apiBase,endpointMode,serviceCheck:useWorkbenchServiceCheck,lanServerId:connectedLan()?.device_id||''},
    {prompt:regions.map(region=>region.prompt).join(' · '),size,model:payload.model,total:1,completed:0,images:[],
      local_edit:{source_image_id:source.id,regions}});
  showJob(normalizeJob(item));renderJobs();renderGallery();
  return item.id;
}
$('form').addEventListener('submit',async event=>{
  event.preventDefault();if(state.submitting)return;
  if(referencesLoading){notice('参考图片正在读取，请稍候');return;}
  if (generationImagePicker.selected()) {
    try { await submitImageApi(); }
    catch (error) { notice(error.message, true); }
    return;
  }
  state.submitting=true;$('generate').disabled=true;
  try {
    const service=await requestGenerationService(API,useWorkbenchServiceCheck,{offerStart:true});
    if(!service.allowed){
      if(service.started){notice('生成服务已启动，可以继续生成图片');refreshWorkflows();}
      return;
    }
    applyApiEndpoint(service);
    await initialWorkflowsReady;
    if(!$('form').reportValidity())return;
    if($('imageModel').value==='krea2'&&state.references.length>3){notice('Krea2 支持最多 3 张风格参考图，请移除多余参考图');return;}
    const seed=$('seed').value.trim();if(seed&&(!/^\d+$/.test(seed)||BigInt(seed)>9007199254740991n)){notice('Seed 请输入 0～9007199254740991 的整数，留空随机');return;}
    if(state.references.length>maxReferences()){notice(`此工作流支持最多 ${maxReferences()} 张参考图，请先移除多余素材`);return;}
    validateReferences($('prompt').value,'references',imageReferenceEntries());
    const prompt=normalizeUserReferences($('prompt').value,imageReferenceEntries()).text.replace(/<Picture (\d+)>/g,'参考图$1').trim();
    if(!prompt)throw Error('请先描述想生成的画面');
    const payload={workflow_id:selectedWorkflowId(),model:$('imageModel').value,optimize_prompt:true,prompt,size:$('size').value,steps:Number($('steps').value),n:Number($('count').value),...(seed?{seed:Number(seed)}:{}),...($('transparent').checked?{transparent:true}:{}),image:state.references.map(ref=>ref.url)};
    const item=await pendingQueue.add({payload,apiBase:API,endpointMode,serviceCheck:useWorkbenchServiceCheck,lanServerId:connectedLan()?.device_id||''},
      {prompt:payload.prompt,size:payload.size,total:payload.n,completed:0,images:[]});
    showJob(normalizeJob(item));renderJobs();renderGallery();
    notice('任务已保存，素材会在后台上传并自动生成，可继续添加下一条');
  }catch(error){notice(error.message,true);}
  finally{state.submitting=false;updateReferenceLoading(0);}
});
async function submitImageApi() {
  const profile = generationImagePicker.selected();
  const prompt = $('prompt').value.trim();
  if (!prompt) throw new Error('请先描述想生成的画面');
  const payload = generationImagePicker.payload(prompt);
  const references = acceptsGenerationReferences(profile) ? state.references.map(ref => ref.url) : [];
  state.submitting = true;
  $('generate').disabled = true;
  try {
    payload.references = await Promise.all(references.map(url => url.startsWith('data:') ? url : generationDataUrl(url)));
    const item = await pendingQueue.add({generationApi:true, payload, apiBase:API,lanServerId:connectedLan()?.device_id||''},
      {prompt, size:String(payload.parameters.size ?? ''), total:Number(payload.parameters.n ?? 1),
        model:profile.model, completed:0, images:[]});
    showJob(normalizeJob(item));
    renderJobs();
    renderGallery();
    notice('任务已加入图片 API 生成队列');
  } finally {
    state.submitting = false;
    updateReferenceLoading(0);
  }
}
void refreshGenerationProfiles();

function promptRecord(){
  const current=state.jobs.find(job=>job.id===state.currentJob);
  return state.progressVisible&&current?current:state.selected||current;
}
let promptViewEntries=[],modelPromptViewEntries=[];
for(const id of ['rawPromptView','optimizedPromptView','generationPromptView'])
  enhanceReferenceInput($(id),()=>id==='rawPromptView'?promptViewEntries:modelPromptViewEntries);
function renderPromptInfo(){
  const record=promptRecord();if(!record)return;
  const job=record.job_id?state.jobs.find(item=>item.id===record.job_id):record;
  const info=record.prompt_optimizer||job?.prompt_optimizer;
  const references=record.references||job?.references||[];
  promptViewEntries=referenceEntries(references.map((ref,index)=>({id:`${job?.id||record.id}-${index}`,
    file:{name:ref.name||`参考图${index+1}`},url:new URL(ref.url,API).href})));
  const mapping=record.prompt_reference_map||job?.prompt_reference_map||[];
  const groups=new Map();
  for(const map of mapping){const number=Number(map.image?.match(/\d+/)?.[0]);if(number){const group=groups.get(number)||[];group.push(map.original);groups.set(number,group);}}
  modelPromptViewEntries=groups.size?[...groups].map(([number,originals])=>{
    const source=promptViewEntries[originals[0]-1];
    return {...source,id:`model-${number}`,number,tag:`<Picture ${number}>`,
      ...(originals.length>1?{displayName:'参考拼图',url:'',file:{name:`图片${originals.join('、')}`}}:{})};
  }):promptViewEntries;
  $('rawPromptView').value=record.raw_prompt??job?.raw_prompt??record.prompt??'';
  $('optimizedPromptView').value=record.optimized_prompt||job?.optimized_prompt||'尚无优化结果';
  $('generationPromptView').value=record.generation_prompt||job?.generation_prompt||'尚未提交给图片生成模型';
  $('optimizerInfo').textContent=info?.status==='completed'
    ?`${info.name||'AI 助手'} · ${info.model||''} · ${info.workflow_prompt?.name|| (info.rule_version==='minimax-image-official-pe'?'MiniMax Image 官方模板':info.rule_version==='krea2-pe-v1'?'Krea2 图片规范':`Qwen2.1 官方${info.task==='edit'?'编辑':'文生图'}规范`)} · 优化耗时 ${durationText(info.elapsed_seconds)}${info.task==='edit'&&!info.vision?' · 依据文字需求优化，参考图由生成模型使用':''}`
    :info?.source==='original'&&['not_configured','disabled'].includes(info.status)
      ?`${info.status==='disabled'?'AI 助手已关闭':'未配置可用的 AI 助手'}，使用原始提示词生成`
      :record.optimize_prompt||job?.optimize_prompt?(record.error||job?.error||'正在等待 AI 助手优化'):'历史任务或 API 原始提示词';
  document.querySelectorAll('[data-copy-prompt]').forEach(button=>{button.disabled=!({rawPromptView:record.raw_prompt??job?.raw_prompt??record.prompt,optimizedPromptView:record.optimized_prompt||job?.optimized_prompt,generationPromptView:record.generation_prompt||job?.generation_prompt})[button.dataset.copyPrompt];});
}
$('viewPrompt').onclick=()=>{renderPromptInfo();$('promptDialog').showModal();};
$('closePromptDialog').onclick=()=>$('promptDialog').close();
document.querySelectorAll('[data-copy-prompt]').forEach(button=>button.addEventListener('click',async()=>{
  const field=$(button.dataset.copyPrompt);
  try{await navigator.clipboard.writeText(field.value);notice('提示词已复制');}
  catch{field.focus();field.select();notice('提示词已选中，请按 Ctrl+C 复制');}
}));
$('form').addEventListener('keydown',event=>{
  if(event.key==='Enter'&&(event.ctrlKey||event.metaKey)&&!event.isComposing){event.preventDefault();if(!$('generate').disabled)$('form').requestSubmit($('generate'));}
});
$('useReference').onclick=restoreSelectedImage;
async function restoreSelectedImage(){
  if(!state.selected)return;
  const image=state.selected,revision=editorRevision,epoch=++referenceEpoch;
  $('useReference').disabled=true;updateReferenceLoading(1);renderReferences();
  try{
    const job=image.job_id ? await api(`/api/image-studio/jobs/${encodeURIComponent(image.job_id)}`) : {};
    const references=[];
    for (const [index, ref] of (job.references||[]).entries()) {
      if (epoch!==referenceEpoch) break;
      const url=new URL(ref.url,API);
      const response=url.origin===API
        ? await fetchApiResource(API,url.pathname+url.search,{},useWorkbenchServiceCheck,applyApiEndpoint)
        : await fetch(url);
      if(!response.ok)throw new Error(`原参考图 ${index+1} 读取失败，请重新添加`);
      references.push({name:ref.name||`参考图 ${index+1}.png`,url:await dataUrl(await response.blob())});
    }
    if(epoch!==referenceEpoch||revision!==editorRevision||state.selected?.id!==image.id){notice('编辑内容已变化，未覆盖当前输入');return;}
    const size=job.size||`${image.width}x${image.height}`;
    const count=String(job.total??1);
    if(![...$('count').options].some(option=>option.value===count))$('count').add(new Option(count,count));
    // 历史任务的参考图必须先整体替换，不能按当前草稿的旧编号重映射。
    state.references=references.map(ref=>({...ref,id:referenceId()}));previousReferences=imageReferenceEntries();
    $('prompt').value=job.raw_prompt??job.prompt??image.raw_prompt??image.prompt??'';
    const previousWorkflow=job.workflow?.id||image.workflow?.id;
    imageWorkflowPicker.restore(previousWorkflow&&imageWorkflows.some(w=>w.id===previousWorkflow)?previousWorkflow:'__legacy__',job.model??image.model??'qwen-image-2.1');
    sizeSelectors.setSize(size);$('imageModel').value=['krea2','zimage','moss','minimax-image'].includes(job.model??image.model)?(job.model??image.model):'qwen-image-2.1';applyImageWorkflow();$('steps').value=job.steps??image.steps??20;
    $('count').value=count;$('seed').value=job.id ? (job.seed??'') : (image.seed??'');
    $('transparent').checked=(job.transparent??image.transparent)===true;
    renderReferences();updateFields();checkBackend();
    $('prompt').focus();$('prompt').scrollIntoView({block:'nearest'});
    notice(job.local_edit ? '已回填修改描述、底图和参数。可点击「局部编辑」在当前图片上重新标定。' : job.mask ? '已回填描述、参考图和参数；原任务的蒙版请通过 API 复用，页面生成不会使用蒙版' : job.reference_count>references.length ? '已回填提示词和参数；旧任务未保存原参考图，请重新添加' : '已回填本次生成的提示词、参考图和参数，可继续编辑');
  }catch(error){notice(error.message,true);}
  finally{updateReferenceLoading(-1);renderReferences();$('useReference').disabled=!state.selected;}
}
function goVideo(images) {
  const imageIds=(images||[]).map(image=>image.id);
  if(imageIds.length>9){notice('视频参考图片最多 9 张，请减少选择');return;}
  if(embedded)parent.postMessage({type:'image-studio-video',imageIds,apiBase:API,endpointMode},'*');
  else location.href=imageIds.length?'/?'+new URLSearchParams(imageIds.map(id=>['image_id',id])):'/';
}
$('reuseImages').onclick=()=>{
  const images=[...state.selection].map(id=>state.images.find(image=>image.id===id)).filter(Boolean);
  if(!images.length||reusingImages)return;
  const epoch=referenceEpoch, base=API;
  const isCurrent=()=>epoch===referenceEpoch&&base===API;
  reusingImages=true;
  editorRevision++;
  updateSelection();
  updateReferenceLoading(1);
  renderReferences();
  referenceQueue=referenceQueue.then(async()=>{
    if(!isCurrent())return;
    const ensureCapacity=()=>{
      const remaining=Math.max(0,maxReferences()-state.references.length);
      if(images.length>remaining)throw new Error(`当前还能添加 ${remaining} 张参考图，请减少选择或移除部分参考图`);
    };
    ensureCapacity();
    const references=[];
    for(const image of images){
      const blob=await fetchOriginalImage(image.url);
      if(!isCurrent())return;
      references.push({name:`参考图-${image.id}.png`,url:await dataUrl(blob)});
      if(!isCurrent())return;
    }
    ensureCapacity();
    state.references.push(...references);
    notice(`已添加 ${references.length} 张参考图`);
  }).catch(error=>{
    if(isCurrent())notice(`设为参考图失败：${error.message}`,true);
  }).finally(()=>{
    reusingImages=false;
    updateSelection();
    updateReferenceLoading(-1);
    renderReferences();
  });
};
$('useVideo').onclick=()=>goVideo([...state.selection].map(id=>state.images.find(image=>image.id===id)).filter(Boolean));
$('openVideo').onclick=event=>{if(embedded){event.preventDefault();goVideo(null);}};
window.addEventListener('message',event=>{
  if(event.source!==parent)return;
  if(event.data?.type==='image-studio-default-model'){
    imageWorkflowPicker.restore('__legacy__','qwen-image-2.1');applyImageWorkflow(true);$('steps').value=20;
    updateFields();renderReferences();checkBackend();return;
  }
  if(event.data?.type==='image-studio-viewer-close'){localEditor.close();viewer.close();return;}
  if(event.data?.type!=='image-studio-theme')return;
  const theme=event.data.theme;
  if(['night','ivory','pure'].includes(theme))document.body.dataset.theme=theme;
  useWorkbenchServiceCheck=event.data.serviceCheck===true;
  if(typeof event.data.nativeDownload==='boolean')nativeDownload=event.data.nativeDownload;
  if(applyApiEndpoint(event.data)){
    refresh().catch(()=>{state.connectionFailed=true;});checkBackend();
  }
});
window.addEventListener('message', async event=>{
  if(event.source===parent&&event.data?.type==='image-studio-lan-reference'){
    const material=event.data.material;
    if(!state.references.some(ref=>ref.sha256===material.sha256))appendReference({name:material.filename,url:event.data.apiBase+material.url,sha256:material.sha256},referenceEpoch);
    parent.postMessage({type:'image-studio-lan-reference-received'},'*');return;
  }
  if(event.source!==parent||event.origin!==location.origin||event.data?.type!=='image-studio-ai-set')return;
  const items=event.data.items;
  if(!Array.isArray(items)||!items.length||items.some(item=>item.blob?.type!=='image/png'))return;
  if(items.length+state.references.length>maxReferences()){
    notice(`当前还能添加 ${maxReferences()-state.references.length} 张参考图，请移除部分素材或按机位导入`,true);return;
  }
  if(!$('prompt').value.trim()){
    $('prompt').value=items.map(item=>item.prompt).filter(Boolean).join('\n');
    $('prompt').dispatchEvent(new Event('input',{bubbles:true}));
  }
  await addFiles(items.map(item=>new File([item.blob],item.fileName,{type:'image/png'})));
});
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
setInterval(()=>{if(!document.hidden)refresh().catch(error=>{state.connectionFailed=true;$('backendStatus').textContent=imageConnection.requiredKey?'需要 API Key':'连接中断';$('backendInfo').title=error.message;$('backendDot').classList.remove('ready');});},2500);

setInterval(()=>{if(!document.hidden&&state.progressVisible){const job=state.jobs.find(item=>item.id===state.currentJob);if(job)renderElapsed(job);}},1000);
