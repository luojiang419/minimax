// 复用完整版页面；所有运行、模型与辅助处理调用当前绑定的服务器。
const native={...window.__TAURI__.core};
const endpoint=await native.invoke('lan_client_endpoint');
const base=endpoint.web_url;
let state=await native.invoke('lan_client_state'),boot;
window.MinimaxLan=state;
document.documentElement.dataset.lite='true';
async function request(path,options={}){
  const response=await fetch(base+path,options);
  const value=await response.json();
  if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:`服务器请求失败 (${response.status})`);
  return value;
}
const post=(path,value)=>request(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
const localCommands=new Set(['lan_client_endpoint','lan_client_state','lan_device_identity','get_panel_settings','set_download_mode','pick_download_directory','pick_works_directory','set_download_directory','set_close_behavior','set_reduce_motion','set_f11_fullscreen_enabled','open_generated_directory','open_data_directory','open_collaboration_path','open_work_video_path','list_local_works','persist_work_ratings','delete_local_image_work','delete_local_video_work','delete_unified_work','download_node_work','sync_batch_archive','remote_archive_delete','persist_workbench_state','upsert_workbench_task','restore_workbench_state','archive_node_work','open_external_url','lite_save_file','get_update_settings','save_update_settings','check_workbench_update','install_workbench_update']);
async function settings(){const client=await native.invoke('get_panel_settings');return {...client,...boot.settings,download_mode:client.download_mode,download_directory:client.download_directory,generation_engine:'local',compute_node_enabled:false,compute_nodes:[],compute_nodes_configured:true,assistant_providers:[]};}
async function saveBlob(blob,filename){
 const data=await new Promise(resolve=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.readAsDataURL(blob);});
 return native.invoke('lite_save_file',{data,filename});
}
async function saveResponse(response,filename){
  if(!response.ok){const error=await response.json();throw new Error(error.detail||'导出失败');}
  return saveBlob(await response.blob(),filename);
}
async function invoke(name,args={}){
  if(name==='get_panel_settings'||name==='set_generation_engine')return settings();
  if(name==='pick_download_directory'){
    const current=await settings();
    const directory=await native.invoke('pick_works_directory',{current:current.download_directory});
    if(directory===null)return current;
    const storage=await request('/api/lan/local/storage');
    await post('/api/lan/local/storage',{...storage,works_directory:directory});
    await native.invoke('set_download_directory',{directory});
    window.dispatchEvent(new Event('lite-storage-changed'));return settings();
  }
  if(name==='open_generated_directory'){
    const storage=await request('/api/lan/local/storage');
    return storage.works_directory?native.invoke('open_collaboration_path',{path:storage.works_directory}):native.invoke(name,args);
  }
  if(name==='service_endpoint')return endpoint;
  if(name==='service_status'||name==='start_aux_service'){
    const server=await request('/api/status');
    const status={running:true,managed:false,backend_running:server.ready===true,web_url:base,native_client:true,message:`已连接 ${window.MinimaxLan?.server?.device_name||'服务器'} · 本机不执行计算`};
    return name==='start_aux_service'?{status}:status;
  }
  if(['service_runtime_available','aux_runtime_available'].includes(name))return true;
  if(name==='cloud_clone_capabilities')return {native_materials:false};
  if(name==='cloud_h3_configured')return false;
  if(name==='platform_load_refresh_token'||name==='platform_load_login')return null;
  if(name==='install_directory_status')return {path:'服务器托管',source:'server'};
  if(name==='reference_image_cache_status')return {buckets:[]};
  if(name==='storage_paths')return {project:'Lite 客户端数据',output:'本机作品目录',models:'服务器托管',runtime:'服务器托管'};
  if(name==='copyable_addresses')return [base];
  if(name==='companion_integration')return {providers:[],videoStudio:false,audio:false};
  if(name==='open_workbench'){document.querySelector('.dock [data-target="workbench"]').click();return;}
  if(name==='download_work')return native.invoke('download_node_work',{baseUrl:base,output:'/outputs/'+encodeURIComponent(args.sourceFilename),suggestedFilename:args.suggestedFilename||args.sourceFilename});
  if(name==='cloud_h3_download'){
    const saved=await saveResponse(await fetch(new URL(args.url,base)),args.filename||'作品.mp4');return saved.path;
  }
  if(name==='upscale_video'){
    const task=await post('/api/upscale',{filename:args.sourceFilename});
    for(;;){const result=await request('/api/upscale/'+encodeURIComponent(task.task_id||task.id));
      if(['failed','error'].includes(result.status))throw new Error(result.error||'服务器超分失败');
      if(result.status==='done')return result;
      await new Promise(resolve=>setTimeout(resolve,1500));}
  }
  if(name==='export_clone_comparison'){
    const body=new FormData();body.append('options',JSON.stringify(args));
    if(args.resultVideo&&!args.resultVideo.startsWith('/')){
      const url=/^https?:/.test(args.resultVideo)?args.resultVideo:native.convertFileSrc(args.resultVideo);
      body.append('result',await(await fetch(url)).blob(),'generated.mp4');
    }
    return saveResponse(await fetch(base+'/api/lan/client/comparison',{method:'POST',body}),`对比视频-${args.taskId}.mp4`);
  }
  if(name==='cloud_h3_clip_video'||name==='cloud_h3_transcode_video'){
    const file=new File([await(await fetch(args.dataUrl)).blob()],'source.mp4',{type:'video/mp4'});
    const blob=await window.MinimaxLite.processVideo(file,args);
    const data=await new Promise(resolve=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.readAsDataURL(blob);});
    return {data_url:data,size:blob.size};
  }
  if(localCommands.has(name))return native.invoke(name,args);
  return post('/api/workbench/command/'+encodeURIComponent(name),args);
}
const overlay=document.createElement('div');overlay.className='lite-connect';
overlay.innerHTML='<form><h1>MiniMax Lite</h1><p>连接工作室服务器，继续使用完整工作台。计算与模型由服务器提供，作品保存到本机。</p><p data-discovery-status>正在发现局域网服务器…</p><div data-devices></div><input name="address" aria-label="服务器地址" placeholder="http://192.168.1.10:47864" required><input name="code" aria-label="服务器访问码" type="password" inputmode="numeric" placeholder="服务器访问码" required><p role="status"></p><div class="lite-connect-actions"><button type="submit">连接服务器</button><button type="button" data-refresh>刷新发现</button><button type="button" data-update>检查更新</button></div></form>';
document.body.append(overlay);
const app=document.querySelector('#minimax-plan');app.inert=true;
function error(message){overlay.hidden=false;app.inert=true;overlay.querySelector('[role=status]').textContent=String(message);}
const deviceCards=new Map();
const addressInput=overlay.querySelector('[name=address]');
let selectedDeviceId='';
function selectDeviceCards(){
  const address=addressInput.value.trim().replace(/\/+$/,'');
  for(const [id,card] of deviceCards){
    const selected=selectedDeviceId?id===selectedDeviceId:card.dataset.address===address;
    card.classList.toggle('selected',selected);card.setAttribute('aria-pressed',String(selected));
    card.querySelector('[data-device-action]').textContent=selected?'已选择':'选择服务器';
  }
}
addressInput.addEventListener('input',()=>{selectedDeviceId='';selectDeviceCards();});
async function devices(){
  state=await native.invoke('lan_client_state');
  const list=overlay.querySelector('[data-devices]');
  const servers=state.devices.filter(device=>device.server_enabled);
  overlay.querySelector('[data-discovery-status]').textContent=state.discovery_error|| (servers.length?`已发现 ${servers.length} 台服务器`:'正在等待服务器广播，也可填写服务器地址连接。');
  const currentIds=new Set(servers.map(device=>device.device_id));
  for(const [id,card] of deviceCards)if(!currentIds.has(id)){card.remove();deviceCards.delete(id);}
  for(const device of servers){
    let card=deviceCards.get(device.device_id);
    if(!card){
      card=document.createElement('button');card.type='button';card.className='lite-device';
      card.innerHTML='<span class="lite-device-header"><span class="lite-device-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="4" y="3" width="16" height="18" rx="3"/><path d="M4 9h16M4 15h16"/><path d="M8 6h.01M8 12h.01M8 18h.01" stroke-linecap="round" stroke-width="2.5"/></svg></span><span class="lite-device-heading"><strong data-device-name></strong><span class="lite-device-type">局域网服务器</span></span><span class="lite-device-online"><i></i>在线</span></span><span class="lite-device-address" data-device-address></span><span class="lite-device-footer"><span class="lite-device-load" data-device-load></span><span class="lite-device-action"><span data-device-action>选择服务器</span><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="m6 3 5 5-5 5"/></svg></span></span>';
      card.onclick=()=>{
        selectedDeviceId=device.device_id;addressInput.value=card.dataset.address;
        selectDeviceCards();overlay.querySelector('[name=code]').focus();
      };
      deviceCards.set(device.device_id,card);list.append(card);
    }
    card.dataset.address=device.base_url;
    card.querySelector('[data-device-name]').textContent=device.device_name;
    card.querySelector('[data-device-address]').textContent=device.base_url;
    card.querySelector('[data-device-load]').textContent=device.busy?'任务处理中':'空闲';
    card.querySelector('[data-device-load]').classList.toggle('busy',device.busy);
    card.setAttribute('aria-label',`${device.device_name}，${device.base_url}`);
    if(selectedDeviceId===device.device_id)addressInput.value=device.base_url;
  }
  selectDeviceCards();
}

overlay.querySelector('[data-update]').onclick=()=>document.querySelector('.title-update-check').click();
const updateStatus=document.createElement('p');updateStatus.className='lite-update-status';overlay.querySelector('form').append(updateStatus);
const updateResult=document.querySelector('.update-result');
new MutationObserver(()=>{updateStatus.textContent=updateResult.textContent;}).observe(updateResult,{childList:true,characterData:true,subtree:true});
overlay.querySelector('[data-refresh]').onclick=()=>devices().catch(error);
overlay.querySelector('form').onsubmit=async event=>{event.preventDefault();try{
  await post('/api/lan/local/connect',{base_url:overlay.querySelector('[name=address]').value.trim(),access_code:overlay.querySelector('[name=code]').value});location.reload();
}catch(cause){error(cause.message);}};
window.MinimaxLite={apiBase:base,saveBlob,serverId:state.server?.device_id,
  restoreArchive(saved){const identity=state.server.device_id;return {...saved,remoteTasks:(saved.remoteTasks||[]).map(row=>row.archiveKey.startsWith(identity+'|')?{...row,sourceBase:base,externalUrl:row.output?base+row.output:''}:row),nodeSources:[{id:base,since:Date.now()/1000}]};}};
await import('./media-client.js');
if(state.server){
  try{
    boot=await request('/api/workbench/bootstrap');
    if(boot.liteClientVersion!==1)throw new Error('请先在服务器安装本版 Lite 服务端适配，再连接使用完整工作台。');
    window.MinimaxLite.invoke=invoke;
    window.MinimaxLan=state;
    await import('../demo-runtime.js');
    window.MinimaxLite.ready=true;overlay.hidden=true;app.inert=false;
    window.addEventListener('lan-assistant-state',()=>{if(!window.MinimaxLan?.server)location.reload();});
  }catch(cause){error(cause.message);}
}

window.addEventListener('message',async event=>{
 if(event.data?.type!=='lite-save-file')return;
 const frame=[...document.querySelectorAll('iframe[src]')].find(frame=>frame.contentWindow===event.source&&new URL(frame.src).origin===event.origin);
 if(!frame)return;
 try{const saved=await saveBlob(event.data.blob,event.data.filename);event.source.postMessage({type:'lite-save-result',nonce:event.data.nonce,saved},event.origin);}
 catch(error){event.source.postMessage({type:'lite-save-result',nonce:event.data.nonce,error:String(error)},event.origin);}
});

let discoveryTimer;
async function pollDiscovery(){
  try{await devices();}catch(cause){overlay.querySelector('[data-discovery-status]').textContent=String(cause.message||cause);}
  if(!overlay.hidden)discoveryTimer=setTimeout(pollDiscovery,2000);
}
if(!overlay.hidden)void pollDiscovery();
window.addEventListener('pagehide',()=>clearTimeout(discoveryTimer),{once:true});
