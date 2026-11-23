// 纯云端入口复用正式工作台的页面、编辑器、素材和任务逻辑。
import {platformApi} from './platform-api.js';
import {fileDataUrl} from './cloud-h3.js';
import {transcodeCloudVideo,prepareCloudReferenceVideo} from './clone-center/cloud-video.js';

window.MinimaxCloudPortal=true;
const root=document.querySelector('#minimax-plan');
const originalFetch=window.fetch.bind(window);
const ACCESS='minimax-platform-access';
window.fetch=async(input,options={})=>{
  const url=new URL(typeof input==='string'||input instanceof URL?input:input.url,location.href);
  if(url.origin===location.origin&&(url.pathname.startsWith('/portal/')||url.pathname.startsWith('/api/'))){
    const headers=new Headers(options.headers||(typeof input==='object'?input.headers:undefined));
    const token=sessionStorage.getItem(ACCESS);if(token&&!headers.has('Authorization'))headers.set('Authorization','Bearer '+token);
    return originalFetch(input,{...options,headers});
  }
  return originalFetch(input,options);
};
window.MinimaxCloud={fetch:window.fetch,transcodeVideo:transcodeCloudVideo};
let videoNoticeTimer;
window.addEventListener('cloud-video-progress',({detail})=>{
  let notice=document.querySelector('.cloud-video-status');
  if(!notice){notice=document.createElement('p');notice.className='cloud-video-status';notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');document.body.append(notice);}
  clearTimeout(videoNoticeTimer);notice.hidden=false;
  notice.textContent=detail.phase==='running'?`正在浏览器裁切转码 ${Math.floor(detail.percent||0)}% · 请保持页面打开`:detail.phase==='done'?'浏览器转码完成，正在准备上传片段':detail.message||'浏览器转码失败';
  if(detail.phase!=='running')videoNoticeTimer=setTimeout(()=>{notice.hidden=true;},detail.phase==='done'?3000:7000);
});
Object.defineProperty(window.MinimaxCloud,'clonePaused',{get:()=>Boolean(boot.preferences.clone_paused)});
window.MinimaxCloud.setClonePaused=async paused=>{
  boot.preferences.clone_paused=Boolean(paused);
  await command('persist_workbench_state',{kind:'preferences',data:boot.preferences});
  window.dispatchEvent(new Event('cloud-clone-pause'));
  return {paused:Boolean(paused)};
};
window.addEventListener('message',event=>{
  if(event.origin===location.origin&&event.data?.type==='platform-logout')location.reload();
});
const DEFAULTS={generation_engine:'platform_h3',cloud_clone_reference_type:'source',workbench_reference_model:'fl2va',
  close_behavior:'tray',acceleration_mode:'sage_attention',sage_attention_enabled:true,default_steps:12,preflight_enabled:false,
  free_gpu_cache_after_task:false,f11_fullscreen_enabled:true,reduce_motion:false,nsfw_enabled:false,nsfw_profile:'aftermidnight',
  download_mode:'manual',download_directory:'',vram_reserve_gb:0};
let boot={providers:[],state:{cloudTasks:[],upscales:[]},preferences:{}},sessionUser='';
async function request(path,options={}){
  const response=await fetch(path,options);const data=await response.json().catch(()=>({}));
  if(!response.ok)throw Object.assign(new Error(typeof data.detail==='string'?data.detail:`请求失败 (${response.status})`),{status:response.status});
  return data;
}
const command=(name,args={})=>request('/portal/command/'+encodeURIComponent(name),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args)});
const settings=()=>({...DEFAULTS,...boot.preferences,generation_engine:'platform_h3'});
function showPage(name){root.querySelector(`.dock [data-target="${name}"]`)?.click()}
async function resultUrl(id){
  const result=await platformApi.task(id);const url=new URL(result.task?.content?.url||'');
  if(url.protocol!=='https:')throw new Error('成片地址暂不可用');return url.href;
}
function downloadLink(url,name){
  const link=document.createElement('a');link.href=url;link.target='_blank';link.rel='noopener noreferrer';link.download=name||'video.mp4';
  document.body.append(link);link.click();link.remove();
}
async function invoke(name,args={}){
  if(['get_assistant_settings','set_assistant_enabled','save_assistant_providers','fetch_assistant_models','chat_assistant_api','optimize_server_prompt','upsert_workbench_task','persist_workbench_state'].includes(name)){
    const result=await command(name,args);
    if(name==='save_assistant_providers')boot.providers=result;
    return result;
  }
  if(name==='get_panel_settings')return settings();
  if(name==='set_generation_engine'){
    if(args.engine!=='platform_h3')throw new Error('当前入口使用平台云端生成');return settings();
  }
  if(name==='service_status')return {running:true,web_url:location.origin,web_port:Number(location.port)||443,managed:false,message:'云端服务已连接'};
  if(name==='get_upscale_settings')return {settings:{engine:'realesrgan',topaz_model:'prob-4',topaz_path:''},models:[],topaz:{ready:false},starlight:{}};
  if(name==='get_external_models')return {paths:[],models:[],roots:[],scan_roots:[]};
  if(name==='restore_workbench_state')return boot.state;
  if(name==='list_local_works')return request('/api/works/page?'+new URLSearchParams({offset:args.offset||0,limit:args.limit||24,query:args.query||'',order:args.order||'desc',media_type:args.mediaType||'all',...(args.rating==null?{}:{rating:args.rating})}));
  if(name==='cloud_h3_browser_download')return downloadLink(await resultUrl(args.taskId));
  if(name==='hide_cloud_work')return command(name,args);
  if(name==='export_clone_comparison'){
    // 新原片只存在浏览器；对比导出仅上传同一选区的压缩片段。
    const owner=platformApi.userId();
    const check=()=>{if(owner!==platformApi.userId())throw new Error('登录账号已变化，请重新导出');};
    const clipped=await prepareCloudReferenceVideo(args.sourceId,Number(args.start),Number(args.end),{check});check();
    const body=new FormData();body.append('file',clipped);body.append('kind','video');
    const material=await request('/portal/materials',{method:'POST',body});check();
    const response=await fetch('/portal/comparison',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sourceId:material.id,taskId:args.taskId,start:0,end:Number(args.end)-Number(args.start)})});
    if(!response.ok){const data=await response.json().catch(()=>({}));throw new Error(data.detail||'对比导出失败')}
    const url=URL.createObjectURL(await response.blob());downloadLink(url,'clone-comparison.mp4');setTimeout(()=>URL.revokeObjectURL(url),60000);return {browserDownload:true};
  }
  if(name==='open_work_video_path'){
    const works=await request('/api/works/page?limit=200');const work=works.items.find(row=>row.filename===args.sourceFilename);
    if(!work)throw new Error('作品不存在');return downloadLink(await resultUrl(work.id),work.filename);
  }
  if(name==='delete_unified_work'){
    const works=await request('/api/works/page?limit=200');const work=works.items.find(row=>row.filename===args.filename);
    if(!work)throw new Error('作品不存在');return command('hide_cloud_work',{id:work.id});
  }
  if(name==='cloud_h3_clip_video'){
    const response=await originalFetch(args.dataUrl);const blob=await response.blob();
    const file=new File([blob],'reference.mp4',{type:blob.type||'video/mp4'});
    const clipped=await transcodeCloudVideo(file,{start:args.start,end:args.end});
    return {data_url:await fileDataUrl(clipped),size:clipped.size};
  }
  if(name==='cloud_h3_transcode_video'){
    const response=await originalFetch(args.dataUrl),blob=await response.blob();
    const clipped=await transcodeCloudVideo(new File([blob],'reference.mp4',{type:blob.type||'video/mp4'}),{maxBytes:args.maxBytes});
    return {data_url:await fileDataUrl(clipped),size:clipped.size};
  }
  if(name==='set_reduce_motion'||name==='set_f11_fullscreen_enabled'){
    boot.preferences[name==='set_reduce_motion'?'reduce_motion':'f11_fullscreen_enabled']=Boolean(args.enabled);
    await command('persist_workbench_state',{kind:'preferences',data:boot.preferences});return settings();
  }
  if(name==='open_generated_directory'||name==='open_data_directory'){showPage('works');return}
  if(name==='copyable_addresses')return [location.origin];
  if(name==='aux_runtime_available')return true;
  if(name==='cloud_clone_capabilities')return {native_materials:true};
  if(name==='cloud_h3_configured')return false;
  if(name==='get_update_settings')return {policy:'manual',networkMode:'direct',manualProxyUrl:''};
  if(name==='install_directory_status')return {path:'',source:'cloud'};
  if(name==='reference_image_cache_status')return {buckets:[]};
  if(name==='storage_paths')return {project:'云端账号数据',output:'服务器',models:'云端托管',runtime:'云端托管'};
  throw new Error('此操作不适用于纯云端用户入口');
}
window.__TAURI__={core:{invoke,convertFileSrc:path=>path},event:{listen:async()=>()=>{}},window:{getCurrentWindow:()=>({
  isFullscreen:async()=>Boolean(document.fullscreenElement),setFullscreen:async value=>value?document.documentElement.requestFullscreen():document.exitFullscreen(),
})}};

async function start(member){
  if(sessionUser)return;
  sessionUser=member.id;
  boot=await request('/portal/bootstrap');
  // 进入账号前清除上一账号的页面回执和草稿，配置以服务端为准。
  if(localStorage.getItem('minimax-cloud-browser-owner')!==member.id){
    for(const key of ['minimax-browser-cloud-h3-tasks','minimax-workbench-draft','minimax-upscale-records','minimax-current-job'])localStorage.removeItem(key);
    localStorage.setItem('minimax-cloud-browser-owner',member.id);
  }
  localStorage.setItem('minimax-assistant-providers',JSON.stringify(boot.providers));
  localStorage.setItem('minimax-active-generation-engine','platform_h3');
  localStorage.setItem('minimax-node-mode','false');
  window.MinimaxBrowser={canManage:true,version:'cloud',cloudPortal:true,openPage:showPage};
  document.body.classList.add('cloud-workbench');
  document.querySelector('#cloud-login')?.remove();root.hidden=false;
  await import('./demo-runtime.js');
  root.querySelector('.dock [data-target="settings"]')?.addEventListener('click',()=>root.querySelector('[data-setting="assistant"]')?.click());
}
async function login(){
  const frame=document.createElement('iframe');frame.id='cloud-login';frame.title='云端账号登录';frame.src='./cloud-mode/index.html?embedded=1';document.body.append(frame);
  root.hidden=true;
  const listener=async event=>{
    if(event.source!==frame.contentWindow||event.origin!==location.origin||event.data?.type!=='platform-balance')return;
    window.removeEventListener('message',listener);
    try{await start(await platformApi.request('/me'))}catch(error){document.body.dataset.cloudError=error.message;sessionUser='';location.reload()}
  };
  window.addEventListener('message',listener);
}
try{const member=await platformApi.bootstrap();if(member)await start(member);else await login()}
catch(error){const box=document.createElement('p');box.className='cloud-boot-error';box.textContent=error.message;document.body.append(box)}
