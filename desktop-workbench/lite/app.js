import {RemoteTaskArchive} from './remote-tasks.js';
import {uploadLanMaterial} from './lan-client.js';

const $=id=>document.getElementById(id);
const invoke=window.__TAURI__.core.invoke;
let base='', lan=null, kind='video', config=null, storage=null, busy=false, polling=false;
const terminal=new Set(['done','completed','succeeded','failed','error','canceled','cancelled']);
const archive=new RemoteTaskArchive(invoke,async(source,path)=>request(path,{},source),render);
const labels={queued:'排队中',running:'生成中',pending:'准备中',done:'已完成',completed:'已完成',failed:'失败',error:'失败',canceled:'已取消'};
let noticeTimer, gallerySignature='';
function notify(message){$('notice').textContent=String(message);$('notice').hidden=false;clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>$('notice').hidden=true,6000);}
function page(name){for(const id of ['create','works','server'])$(id).hidden=id!==name;document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('selected',b.dataset.page===name));}
async function request(path,options={},source=base){
  const response=await fetch(source+path,options);
  const value=await response.json();
  if(!response.ok)throw new Error(typeof value.detail==='string'?value.detail:`请求失败 (${response.status})`);
  return value;
}
const post=(path,body)=>request(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
function button(text,run){const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=()=>Promise.resolve().then(run).catch(notify);return b;}
function paragraph(text){const p=document.createElement('p');p.textContent=text;return p;}
function syncSubmit(){ $('submit').disabled=!lan?.server||!config||busy;$('submit').textContent=busy?'正在上传并提交…':lan?.server?'开始创作':'连接服务器后开始创作'; }
function render(){
  const tasks=$('tasks');tasks.replaceChildren();
  const rows=archive.rows();
  for(const row of rows.filter(r=>r.kind!=='image').slice(0,20)){
    const card=document.createElement('div');card.className='task';
    const title=document.createElement('strong');title.textContent=`${labels[row.status]||row.status} · ${row.device_name||'服务器'}`;
    card.append(title,paragraph((row.prompt||'').slice(0,100)));
    if(row.archiveError||row.error)card.append(paragraph(row.archiveError||row.error));
    if(row.localPath)card.append(paragraph('已保存到本机'));
    if(row.remoteCleanupPending)card.append(paragraph('本机已保存，等待服务器清理确认'));
    if(!terminal.has(row.status))card.append(button('取消任务',async()=>{
      assertServer(row.liteServerId);
      const route=row.kind==='image-job'?'/api/image-studio/jobs/':'/api/jobs/';
      await request(route+encodeURIComponent(row.id),{method:'DELETE'});await poll();
    }));
    tasks.append(card);
  }
  if(!tasks.children.length)tasks.append(paragraph('还没有创作任务'));
  const works=rows.filter(r=>r.localPath);
  const signature=JSON.stringify(works.map(r=>[r.archiveKey,r.localPath,r.downloadPath,r.prompt]));
  if(signature===gallerySignature)return;
  gallerySignature=signature;
  const gallery=$('gallery');gallery.replaceChildren();
  for(const row of works){
    const card=document.createElement('article');card.className='work';
    const media=document.createElement(row.media_type==='image'?'img':'video');
    media.src=window.__TAURI__.core.convertFileSrc(row.localPath);
    if(row.media_type!=='image'){media.controls=true;media.preload='metadata';}
    card.append(media,paragraph((row.prompt||'作品').slice(0,160)),paragraph(row.downloadPath||row.localPath),button('打开文件',()=>invoke('open_lite_path',{path:row.downloadPath||row.localPath})));
    gallery.append(card);
  }
  if(!gallery.children.length)gallery.append(paragraph('完成的作品将在这里显示，结果会自动保存到本机。'));
}
function renderDirectory(){ $('directory').textContent=storage.works_directory||'默认：Lite 数据目录 / outputs / web'; }
async function refresh(){
  const previous=lan?.server?.device_id;
  lan=await invoke('lan_client_state');window.MinimaxLan=lan;
  $('connection').textContent=lan.server?`已连接 · ${lan.server.device_name}`:'未连接服务器';
  $('disconnect').disabled=!lan.server||busy;
  const devices=$('devices');devices.replaceChildren();
  for(const device of lan.devices.filter(d=>d.server_enabled)){
    const card=button('',()=>{$('address').value=device.base_url;$('code').focus();});card.className='device';
    const title=document.createElement('strong');title.textContent=device.device_name;
    card.append(title,document.createTextNode(device.base_url));devices.append(card);
  }
  if(!devices.children.length)devices.append(paragraph('尚未发现服务器，可填写局域网地址连接。请先在服务器开启服务器模式。'));
  if(lan.server&&(!config||previous!==lan.server.device_id)){
    config=await request('/api/config');populateResolution();
    // 原生通信端口每次启动会变化；只恢复当前绑定服务器的任务。
    for(const row of archive.rows(true))if(row.liteServerId===lan.server.device_id){row.sourceBase=base;row.externalUrl=row.output?base+row.output:'';}
    archive.cache();
  }
  if(!lan.server)config=null;
  syncSubmit();
}
function populateResolution(){
  $('resolution').replaceChildren();
  const values=kind==='image'?['1024x1024','1536x1024','1024x1536']:(config?.resolutions||[]);
  for(const value of values){const option=document.createElement('option');option.value=value;option.textContent=value;$('resolution').append(option);}
  if(kind==='video'&&config?.defaults?.resolution)$('resolution').value=config.defaults.resolution;
}
function assertServer(id){if(!lan?.server||lan.server.device_id!==id)throw new Error('请连接此任务所属的服务器后继续');}
async function remember(type,raw,serverId){
  const row=await archive.remember(base,type,raw,serverId);
  row.liteServerId=serverId;
  await invoke('upsert_workbench_task',{kind:'remote-tasks',task:row});archive.cache();return row;
}
async function poll(){
  if(polling||busy||!lan?.server)return;
  polling=true;
  try{
    const id=lan.server.device_id;
    const queue=await request('/api/lan/queue');
    $('queueInfo').textContent=`服务器队列：${queue.items.filter(t=>t.status==='running').length} 个生成中 · ${queue.items.filter(t=>t.status==='queued').length} 个排队中`;
    for(const row of archive.rows(true).filter(r=>r.liteServerId===id)){
      if(!terminal.has(row.status)){
        const route=row.kind==='image-job'?'/api/image-studio/jobs/':'/api/jobs/';
        try{
          const raw=await request(route+encodeURIComponent(row.id));assertServer(id);
          if(row.kind==='image-job'){
            for(const image of raw.images||[])await remember('image',{...image,lan:true,prompt:row.prompt},id);
            await remember('image-job',{...raw,output:'',result:null},id);
          }else await remember('video',raw,id);
        }catch(error){notify(error.message);}
      }
      archive.schedule(row);
    }
    render();
  }finally{polling=false;}
}
document.querySelectorAll('[data-page]').forEach(b=>b.onclick=()=>page(b.dataset.page));
$('connectPage').onclick=()=>page('server');
$('refresh').onclick=()=>refresh().catch(notify);
$('connectionForm').onsubmit=async event=>{
  event.preventDefault();if(busy||polling||archive.queue.active||archive.queue.waiting.length){notify('任务正在提交、同步或保存，请稍后切换连接');return;}
  try{
    await post('/api/lan/local/connect',{base_url:$('address').value.trim(),access_code:$('code').value});
    $('code').value='';config=null;await refresh();page('create');notify('已连接服务器');
  }catch(error){notify(error.message);}
};
$('disconnect').onclick=async()=>{if(busy||polling||archive.queue.active||archive.queue.waiting.length){notify('任务正在提交、同步或保存，请稍后切换连接');return;}try{await post('/api/lan/local/disconnect',{});await refresh();}catch(error){notify(error.message);}};
$('pickDirectory').onclick=async()=>{
  try{const settings=await invoke('pick_download_directory');if(!settings.download_directory)return;
    storage=await post('/api/lan/local/storage',{works_directory:settings.download_directory,shared_directory:''});renderDirectory();
  }catch(error){notify(error.message);}
};
async function openDirectory(){const settings=await invoke('get_panel_settings');if(storage.works_directory||settings.download_directory)await invoke('open_lite_path',{path:storage.works_directory||settings.download_directory});else notify('请先选择作品保存文件夹');}
$('openDirectory').onclick=()=>openDirectory().catch(notify);$('worksDirectory').onclick=$('openDirectory').onclick;
document.querySelectorAll('[data-kind]').forEach(b=>b.onclick=()=>{
  kind=b.dataset.kind;document.querySelectorAll('[data-kind]').forEach(x=>x.classList.toggle('selected',x===b));
  $('videoModeLabel').hidden=$('durationLabel').hidden=kind==='image';
  $('referenceHint').textContent=kind==='image'?'可选图片作为创作参考。':'首尾帧模式按顺序取前两张图片；多参考支持图片、视频和音频。';populateResolution();
});
$('generate').onsubmit=async event=>{
  event.preventDefault();if(busy||polling||!lan?.server||!config)return;
  busy=true;syncSubmit();const serverId=lan.server.device_id;
  const selectedKind=kind;
  try{
    const materials=[];
    for(const file of $('files').files){
      if(selectedKind==='image'&&!file.type.startsWith('image/'))throw new Error('图片创作只接受图片参考');
      materials.push({file,material:await uploadLanMaterial(base,file)});
    }
    assertServer(serverId);
    const prompt=$('prompt').value.trim();let raw;
    if(selectedKind==='image'){
      raw=await post('/api/image-studio/jobs',{prompt,optimize_prompt:false,size:$('resolution').value,n:1,image:materials.map(m=>m.material.url)});
      await remember('image-job',{...raw,prompt,output:''},serverId);
    }else{
      const mode=$('mode').value;
      if(mode==='references'&&!materials.length)throw new Error('多参考模式至少需要一项参考素材');
      if(mode==='keyframes'&&materials.some(m=>!m.file.type.startsWith('image/')))throw new Error('首尾帧模式只接受图片');
      if(mode==='keyframes'&&materials.length>2)throw new Error('首尾帧模式最多选择两张图片');
      const payload={prompt,mode,resolution:$('resolution').value,duration:Number($('duration').value)};
      if(mode==='keyframes'){if(materials[0])payload.first_frame=materials[0].material.url;if(materials[1])payload.last_frame=materials[1].material.url;}
      else for(const [field,type] of [['reference_images','image'],['reference_videos','video'],['reference_audios','audio']])payload[field]=materials.filter(m=>m.file.type.startsWith(type+'/')).map(m=>m.material.url);
      raw=await post('/api/generate',payload);await remember('video',{...raw,prompt},serverId);
    }
    notify('任务已交给服务器，完成后自动保存到本机');render();
  }catch(error){notify(error.message);}
  finally{busy=false;syncSubmit();}
};
async function boot(){
  const endpoint=await invoke('lan_client_endpoint');base=endpoint.web_url;
  const saved=await invoke('restore_workbench_state');archive.restore(saved);
  storage=await request('/api/lan/local/storage');renderDirectory();
  await refresh();render();if(!lan.server)page('server');
  setInterval(()=>refresh().catch(error=>{config=null;syncSubmit();notify(error.message);}),8000);
  setInterval(()=>poll().catch(error=>notify(error.message)),2500);await poll();
}
boot().catch(notify);
