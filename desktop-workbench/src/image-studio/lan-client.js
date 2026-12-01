export function currentLanState(){return globalThis.window?.MinimaxLan||null;}

if(typeof window!=='undefined')window.addEventListener('message',event=>{
  if(event.source!==window.parent||event.data?.type!=='workbench-lan-state')return;
  window.MinimaxLan=event.data.state;
});

export function connectedLan() {
  return currentLanState()?.server || null;
}

export function lanAssistantProviders(base) {
  const state = currentLanState();
  if (!state?.server && !state?.server_enabled) return null;
  return state.assistant?.enabled ? [{id:'server-managed', name:`${state.server?.device_name||state.device_name} · AI 助手`,
    baseUrl:base, defaultModel:'服务器统一配置', models:['服务器统一配置'],
    apiType:'OpenAI Chat Completions API', enabled:true, serverManaged:true}] : [];
}

export async function lanAssistantCommand(base, name, args={}) {
  if (name === 'get_assistant_settings') {
    const state = currentLanState();
    return {enabled:Boolean(state.assistant?.enabled), serverManaged:true};
  }
  const route = name === 'chat_assistant_api' ? 'chat' : ['optimize_server_prompt','optimize_assistant_prompt'].includes(name) ? 'optimize' : '';
  if (!route) throw new Error('已连接服务器，本地 AI 助手不可选；请在服务器上修改配置');
  for (;;) {
    const response = await fetch(`${base}/api/lan/assistant/${route}`, {
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(args.request||{}),signal:args.signal,
    });
    const data = await response.json();
    // 本地模型助手所在设备正在生成：请求未执行，等待后重试，不当作优化失败。
    if (response.status === 409 && Number(data.retry_after) > 0) {
      await args.waiting?.(typeof data.detail==='string'?data.detail:'等待 AI 助手空闲');
      args.check?.();
      await new Promise(resolve => setTimeout(resolve, Number(data.retry_after) * 1000));
      args.check?.();
      continue;
    }
    if (!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'服务器助手请求失败');
    return data;
  }
}

export async function assertLanTarget(expected,base,probe=true){
  let current=connectedLan()?.device_id||'';
  if(probe&&(expected!==undefined&&currentLanState()||current)){
    const response=await fetch(base+'/api/lan/local/state');
    if(response.ok)current=(await response.json()).server?.device_id||'';
  }
  if((expected||'')!==current)throw new Error('服务器连接已变化，请切回原服务器后重试此任务');
}

export async function uploadLanMaterial(base, file, signal) {
  if (file.lanMaterial && file.lanBase === base) return file.lanMaterial;
  const bytes = await file.arrayBuffer();
  const digest = [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(value=>value.toString(16).padStart(2,'0')).join('');
  let response = await fetch(`${base}/api/lan/materials/${digest}`,{signal});
  if (response.status === 404) {
    response = await fetch(`${base}/api/lan/materials/${digest}?filename=${encodeURIComponent(file.name)}`, {
      method:'PUT',body:bytes,signal,headers:{'Content-Type':'application/octet-stream'},
    });
  }
  const material = await response.json();
  if (!response.ok) throw new Error(typeof material.detail==='string'?material.detail:'参考素材上传失败');
  return material;
}

export async function lanMyWorks(params, {api,invoke,signal}) {
  const filter=Object.fromEntries(params), limit=Number(filter.limit), offset=Number(filter.offset);
  async function collect(read){
    const items=[];let pageOffset=0,page;
    do{page=await read(pageOffset);items.push(...page.items);pageOffset+=page.items.length;}
    while(page.items.length&&pageOffset<page.total);
    return items;
  }
  const server=await collect(start=>api('/api/works/page?'+new URLSearchParams({...filter,offset:start,limit:200}),{signal}));
  const local=await collect(start=>invoke('list_local_works',{offset:start,limit:200,order:filter.order,query:filter.query,
    mediaType:filter.media_type,...(filter.rating==null?{}:{rating:Number(filter.rating)})}));
  const managed=await api('/api/lan/local/works?'+new URLSearchParams(filter),{signal});
  const seen=new Set();
  const excluded=new Set(managed.excluded_filenames||[]);
  const own=[...managed.items,...local.filter(work=>!excluded.has(work.filename))].filter(work=>{
    const identity=work.filename||work.id;
    if(seen.has(identity))return false;seen.add(identity);return true;
  }).map(work=>({...work,clientLocal:true,clientLocalPath:work.clientLocalPath||work.localPath}));
  const items=[...server,...own];
  items.sort((a,b)=>(Number(a.created_at)-Number(b.created_at))*(filter.order==='asc'?1:-1));
  return {items:items.slice(offset,offset+limit),total:items.length,has_more:offset+limit<items.length};
}
