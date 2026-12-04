// 直接使用 GGUF；浏览器由同源管理 API 执行，桌面连接本机辅助服务。
import {bindLocalAssistantDownloads} from './local-assistant-downloads.js';
import {activeLocalAssistant} from './assistant-providers.js';
export async function localAssistantCommand(invoke, name, args = {}) {
  let service = await invoke('service_status');
  if (!service.running) {
    await invoke('start_aux_service');
    service = await invoke('service_status');
  }
  const base = new URL(service.web_url);
  if (!['127.0.0.1','localhost','[::1]'].includes(base.hostname)) throw new Error('本地助手必须连接本机服务');
  const response = await fetch(new URL(`/api/workbench/command/${name}`, base), {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(args),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '本地助手请求失败');
  return data;
}

export function bindLocalAssistant(root, invoke, {providers, save, navigate, test}) {
  const pane = root.querySelector('[data-setting-pane="assistant"]');
  if (!pane || window.MinimaxCloudPortal) return;
  if (window.MinimaxBrowser?.settingsPreview) {
    bindLocalAssistantDownloads(root, {navigate});
    return;
  }
  if (window.MinimaxBrowser?.canManage === false) return;
  const link = document.createElement('link');
  link.rel='stylesheet'; link.href=new URL('./local-assistant.css', import.meta.url).href; document.head.append(link);
  const host = document.createElement('section');
  host.className='local-assistant';
  host.innerHTML=`<div class="setting la-mode">
      <div><strong>使用本地模型</strong><small data-la-mode></small></div>
      <button class="toggle off" type="button" role="switch" aria-label="使用本地模型" aria-checked="false" data-la-toggle></button>
    </div>
    <div class="la-residency"><button type="button" data-la-lifecycle>加载模型</button><span data-la-inference role="status" aria-live="polite">本地模型未加载</span></div>
    <details><summary>模型与上下文设置</summary>
    <p>无需 API Key，可直接使用已有 GGUF，或前往“助手模型下载”。视觉模型及其配套组件可分析参考图片及视频抽帧。</p>
    <div class="la-fields"><label>本地模型<select data-la-model aria-label="本地助手模型"></select></label>
      <label>上下文长度（tokens）<input data-la-context type="number" min="0" max="131072" step="1" value="0"></label></div>
    <p>0 = 自动：从 32768 起步，按实际分词扩容至最高 131072，受模型自身上限约束；始终预留输出空间，超限会报错并保留原文。对话后模型保持常驻，提交图片或视频生成任务时自动卸载并让出资源，也可手动卸载。</p>
    <div class="la-actions"><button type="button" data-la-save>保存模型设置</button><button type="button" data-la-test>测试本地模型</button><button type="button" data-la-downloads>浏览并下载模型</button><button type="button" data-la-refresh>刷新模型</button></div>
    <div class="la-directory"><label>已有模型目录（绝对路径）<input data-la-directory placeholder="例如 G:\\models\\GGUF"></label><button type="button" data-la-add>添加目录</button></div>
    <p data-la-directories></p></details>
    <p data-la-status role="status" aria-live="polite"></p>`;
  pane.append(host);
  const q = key => host.querySelector(`[data-la-${key}]`);
  const details = host.querySelector('details');
  const savedLocal = () => providers().find(p=>p?.baseUrl==='local://assistant');
  let loaded=false, busy=false, timer, catalog, inference={}, loading=false, releasing=false;
  const call = request => invoke('local_assistant', {request});
  const message = value => { q('status').textContent=String(value); };
  const render = () => {
    const local=activeLocalAssistant(providers());
    q('toggle').classList.toggle('off', !local);
    q('toggle').setAttribute('aria-checked',String(Boolean(local)));
    q('mode').textContent=local?'图片与视频提示词优化仅使用本地模型。':'开启后，图片与视频提示词优化将改用本地模型。';
    q('toggle').disabled=busy;
    q('test').disabled=busy||!local;
    q('save').disabled=busy||!q('model').value;
    const resident=Boolean(inference.loaded||inference.pid);
    const unloading=resident||inference.busy||loading;
    q('lifecycle').textContent=releasing?'正在卸载…':unloading?'卸载模型':'加载模型';
    q('lifecycle').disabled=releasing||(!unloading&&busy);
    q('inference').textContent=inference.message||(resident?'本地模型已加载':inference.busy?'正在加载本地模型':'本地模型未加载');
  };
  const draw = data => {
    catalog=data;
    const current=q('model').value || savedLocal()?.defaultModel;
    const rows=data.models.filter(row=>row.ready&&row.engine==='llama').sort((a,b)=>Number(Boolean(b.recommended))-Number(Boolean(a.recommended)));
    q('model').replaceChildren(...rows.map(row=>new Option(`${row.name} · ${(row.size/1024**3).toFixed(1)} GB`,row.id)));
    if (!rows.length) q('model').add(new Option('未发现可用模型，请添加目录或下载',''));
    else if (current && !rows.some(row=>row.id===current)) q('model').add(new Option('已选模型不可用，请重新选择',''),0);
    if (current) q('model').value=rows.some(row=>row.id===current)?current:'';
    if (!loaded) q('context').value=data.config.context_tokens;
    loaded=true;
    q('directories').textContent=`已登记：${data.directories.join('；') || '无'} · 推理组件：${data.runtime.source}${data.runtime.device_name?` · ${data.runtime.device_name}`:''}`;
    const runtime=data.inference;
    inference=runtime;
    message(runtime.busy?`${runtime.message}${runtime.context_tokens?` · 上下文 ${runtime.context_tokens} tokens`:''}`:
      `${rows.length} 个可用模型。`);
    clearTimeout(timer);
    if (details.open && (runtime.busy || data.runtime.preparing)) timer=setTimeout(()=>run(refresh),2000);
    render();
  };
  const refresh = async () => draw(await call({action:'catalog',refresh:true}));
  async function run(work) {
    if (busy) return;
    busy=true; render();
    try { await work(); } catch(error) { message(error.message||error); }
    finally { busy=false; render(); }
  }
  details.addEventListener('toggle',()=>{
    if (!details.open) clearTimeout(timer);
    else if (!loaded || catalog.inference.busy) run(refresh);
  });
  q('refresh').addEventListener('click',()=>run(refresh));
  q('model').addEventListener('change',render);
  q('add').addEventListener('click',()=>run(async()=>{draw(await call({action:'add_directory',path:q('directory').value.trim()}));q('directory').value=''}));
  const selectedModel = () => catalog?.models.find(row=>row.id===q('model').value);
  const saveModel = async (row, enabled) => {
    if(!row?.ready || row.engine!=='llama')throw new Error('请先选择可用的本地模型');
    const model=row.id;
    const context=Number(q('context').value);
    await call({action:'config',context_tokens:context});
    await save([{id:'local-assistant',name:`本地 · ${row.name}`.slice(0,100),baseUrl:'local://assistant',apiType:'OpenAI Chat Completions API',
      models:[model],defaultModel:model,enabled,autoModels:false,encryptedKey:''},...providers().filter(p=>p.baseUrl!=='local://assistant')]);
  };
  q('toggle').addEventListener('click',()=>run(async()=>{
    if (activeLocalAssistant(providers())) {
      await save(providers().map(p=>p.baseUrl==='local://assistant'?{...p,enabled:false}:p));
      inference=await call({action:'release'});
      message('本地模型已关闭，API 配置可用。');
      return;
    }
    details.open=true;
    await refresh();
    await saveModel(selectedModel(),true);
    message('本地模型已开启。');
  }));
  q('save').addEventListener('click',()=>run(async()=>{
    await saveModel(selectedModel(),Boolean(activeLocalAssistant(providers())));
    message('已保存模型设置。');
  }));
  q('test').addEventListener('click',()=>{
    const local=activeLocalAssistant(providers());
    if(local)test(local);
  });
  const downloads = bindLocalAssistantDownloads(root, {call, navigate, onUse:async row=>{
    await refresh(); q('model').value=row.id; await saveModel(row,true);
    message('已保存模型设置，本地模型已开启。');
    render(); details.open=true; navigate('assistant');
  }});
  q('downloads').addEventListener('click',downloads.open);
  const refreshState=async()=>{inference=await call({action:'status'});render()};
  q('lifecycle').addEventListener('click',async()=>{
    if(inference.loaded||inference.pid||inference.busy||loading){
      releasing=true;render();
      try{inference=await call({action:'release'});message(inference.busy?'已请求卸载，正在等待推理退出。':'')}
      catch(error){message(error.message||error)}
      finally{releasing=false;render()}
      return;
    }
    run(async()=>{
      await refresh();
      const row=selectedModel();
      if(!row)throw new Error('请先选择可用的本地模型');
      loading=true;render();
      try{inference=await call({action:'load',model:row.id});message('')}
      finally{loading=false;await refreshState()}
    });
  });
  setInterval(()=>{
    if(!document.hidden&&host.getClientRects().length)refreshState().catch(error=>message(error.message||error));
  },1500);
  render();
}
