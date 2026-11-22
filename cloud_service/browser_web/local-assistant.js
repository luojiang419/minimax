// 直接使用 GGUF；浏览器由同源管理 API 执行，桌面连接本机辅助服务。
import {bindLocalAssistantDownloads} from './local-assistant-downloads.js';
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

export function bindLocalAssistant(root, invoke, {providers, save, navigate}) {
  const pane = root.querySelector('[data-setting-pane="assistant"]');
  if (!pane || window.MinimaxCloudPortal || window.MinimaxBrowser?.canManage === false) return {open(){}};
  const link = document.createElement('link');
  link.rel='stylesheet'; link.href=new URL('./local-assistant.css', import.meta.url).href; document.head.append(link);
  const host = document.createElement('details');
  host.className='local-assistant';
  host.innerHTML=`<summary>本地模型 · 图片与视频提示词优化</summary>
    <p>无需 API Key，可直接使用已有 GGUF，或前往“助手模型下载”。视觉模型及其配套组件可分析参考图片及视频抽帧。</p>
    <div class="la-fields"><label>本地模型<select data-la-model aria-label="本地助手模型"></select></label>
      <label>上下文长度（tokens）<input data-la-context type="number" min="0" max="131072" step="1" value="0"></label></div>
    <p>0 = 自动：从 32768 起步，按实际分词扩容至最高 131072，受模型自身上限约束；始终预留输出空间，超限会报错并保留原文。推理完成自动释放模型。</p>
    <div class="la-actions"><button type="button" data-la-save>设为首选助手</button><button type="button" data-la-downloads>浏览并下载模型</button><button type="button" data-la-disable>停用本地助手</button><button type="button" data-la-refresh>刷新模型</button><button type="button" data-la-release>停止本次推理并释放</button></div>
    <div class="la-directory"><label>已有模型目录（绝对路径）<input data-la-directory placeholder="例如 G:\\models\\GGUF"></label><button type="button" data-la-add>添加目录</button></div>
    <p data-la-directories></p><p data-la-status role="status" aria-live="polite">展开后读取本地模型。</p>`;
  pane.querySelector('.provider-toolbar').before(host);
  const q = key => host.querySelector(`[data-la-${key}]`);
  let loaded=false, busy=false, timer, catalog;
  const call = request => invoke('local_assistant', {request});
  const message = value => { q('status').textContent=String(value); };
  const draw = data => {
    catalog=data;
    const current=q('model').value || providers().find(p=>p.baseUrl==='local://assistant')?.defaultModel;
    const rows=data.models.filter(row=>row.ready&&row.engine==='llama').sort((a,b)=>Number(Boolean(b.recommended))-Number(Boolean(a.recommended)));
    q('model').replaceChildren(...rows.map(row=>new Option(`${row.name} · ${(row.size/1024**3).toFixed(1)} GB`,row.id)));
    if (!rows.length) q('model').add(new Option('未发现可用模型，请添加目录或下载',''));
    else if (rows.some(row=>row.id===current)) q('model').value=current;
    if (!loaded) q('context').value=data.config.context_tokens;
    loaded=true;
    q('directories').textContent=`已登记：${data.directories.join('；') || '无'} · 推理组件：${data.runtime.source}`;
    const runtime=data.inference;
    message(runtime.busy?`${runtime.message}${runtime.context_tokens?` · 上下文 ${runtime.context_tokens} tokens`:''}`:
      `${rows.length} 个可用模型。${providers().some(p=>p.baseUrl==='local://assistant'&&p.enabled!==false)?'本地助手已启用。':'选择模型后设为首选助手。'}`);
    clearTimeout(timer);
    if (host.open && runtime.busy) timer=setTimeout(()=>run(refresh),2000);
  };
  const refresh = async () => draw(await call({action:'catalog',refresh:true}));
  async function run(work) {
    if (busy) return;
    busy=true;
    try { await work(); } catch(error) { message(error.message||error); }
    finally { busy=false; }
  }
  host.addEventListener('toggle',()=>{if(host.open)run(refresh);else clearTimeout(timer)});
  q('refresh').addEventListener('click',()=>run(refresh));
  q('add').addEventListener('click',()=>run(async()=>{draw(await call({action:'add_directory',path:q('directory').value.trim()}));q('directory').value=''}));
  const activate = async row => {
    if(!row?.ready || row.engine!=='llama')throw new Error('请先选择可用的本地模型');
    const model=row.id;
    const context=Number(q('context').value);
    await call({action:'config',context_tokens:context});
    await save([{id:'local-assistant',name:`本地 · ${row.name}`.slice(0,100),baseUrl:'local://assistant',apiType:'OpenAI Chat Completions API',
      models:[model],defaultModel:model,enabled:true,autoModels:false,encryptedKey:''},...providers().filter(p=>p.baseUrl!=='local://assistant')]);
    pane.querySelector('.assistant-global-state').textContent='已配置';
    message('已保存，本地模型将优先优化图片与视频提示词；可使用“测试 API”检查对话。');
  };
  q('save').addEventListener('click',()=>run(()=>activate(catalog?.models.find(item=>item.id===q('model').value))));
  const downloads = bindLocalAssistantDownloads(root, {call, navigate, onUse:async row=>{
    await refresh(); q('model').value=row.id; await activate(row);
    host.open=true; navigate('assistant');
  }});
  q('downloads').addEventListener('click',downloads.open);
  q('disable').addEventListener('click',()=>run(async()=>{await save(providers().map(p=>p.baseUrl==='local://assistant'?{...p,enabled:false}:p));message('本地助手已停用。')}));
  q('release').addEventListener('click',()=>run(async()=>{const state=await call({action:'release'});message(state.busy?'已请求停止，正在等待本次推理退出。':'已释放本地助手。')}));
  return {open(){host.open=true;host.scrollIntoView({block:'nearest'});}};
}
