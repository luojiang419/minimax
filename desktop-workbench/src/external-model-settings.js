// 只传原路径或文件头指纹，不上传模型权重。
export async function externalDropPayload(transfer) {
  const paths = [];
  for (const line of `${transfer.getData('text/uri-list')}\n${transfer.getData('text/plain')}`.split(/\r?\n/)) {
    const value=line.trim().replace(/^"|"$/g,'');
    if (!value || value.startsWith('#')) continue;
    if (value.startsWith('file:')) {
      const url=new URL(value);
      paths.push(decodeURIComponent((url.hostname && url.hostname!=='localhost' ? '//'+url.hostname : '')+url.pathname).replace(/^\/(?=[A-Za-z]:)/,''));
    } else if (/^(?:[A-Za-z]:[\\/]|\\\\|\/)/.test(value)) paths.push(value);
  }
  const files = [];
  async function collect(entry,depth=0) {
    if(depth>16 || files.length>256) throw Error('一次最多拖入 256 个模型文件，较大的模型库请使用目录识别');
    if(entry.isFile) files.push(await new Promise((resolve,reject)=>entry.file(resolve,reject)));
    else if(entry.isDirectory) {
      const reader=entry.createReader();let batch;
      while((batch=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject))).length) for(const child of batch)await collect(child,depth+1);
    }
  }
  // drop 返回后浏览器会保护 DataTransfer，先同步取得全部句柄再异步遍历。
  const fallbackFiles=Array.from(transfer.files || []);
  const items=Array.from(transfer.items || []).filter(item=>item.kind==='file')
    .map(item=>({entry:item.webkitGetAsEntry?.(),file:item.getAsFile?.()}));
  for (const {entry,file} of items) {
    if(entry)await collect(entry);else if(file)files.push(file);
  }
  if(!files.length)files.push(...fallbackFiles);
  const supported=files.filter(file=>/\.(safetensors|gguf)$/i.test(file.name));
  if(supported.length>256)throw Error('一次最多拖入 256 个模型文件');
  for(const file of supported)if(typeof file.path==='string' && file.path)paths.push(file.path);
  if(paths.length)return {paths:[...new Set(paths)],files:[]};
  if(!supported.length)throw Error('请拖入模型目录、safetensors/GGUF 文件或完整模型路径');
  if(!globalThis.crypto?.subtle)throw Error('当前浏览器无法识别文件指纹，请粘贴模型完整路径或使用目录选择');
  return {paths:[],files:await Promise.all(supported.map(async file=>({name:file.name,size:file.size,
    header_sha256:Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.slice(0,65536).arrayBuffer())),b=>b.toString(16).padStart(2,'0')).join('')})))};
}

// 外部模型采用同一行列结构；全部用户路径通过文本节点渲染。
export function bindExternalModelSettings(root, invoke) {
  const container = root.querySelector('.external-model-rows');
  if (!container) return {load:async()=>{}};
  let loaded = false;
  let resetting = false, resetRevision = 0;
  const pendingActions = new Set();
  const rows = new Map();
  const el = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  function createRow(data) {
    const row = el('tr'); row.dataset.modelFamily = data.family;
    const title = el('td'); title.append(el('strong', data.name), el('small', data.family === 'h3' ? '视频模型' : '图片模型'));
    const source = el('td');
    const input = el('input'); input.type = 'text'; input.value = data.settings.path;
    input.placeholder = '粘贴目录或模型文件完整路径'; input.setAttribute('aria-label',`${data.name} 模型地址`);
    const tools = el('div', null, 'external-path-tools');
    const components = el('td', null, 'external-components');
    const loraCell = el('td', null, 'external-loras');
    const actionCell = el('td');
    const status = el('p', '', 'external-model-status'); status.setAttribute('role', 'status');
    const details = el('details'); details.append(el('summary', '识别详情'));
    const warning = el('p'); details.append(warning);
    const selects = new Map();
    let current = structuredClone(data.settings), busy = false, loraChoices = [], loraList = [];
    const button = (parent, label, action, className) => {
      const node = el('button',label,className || 'secondary');node.type='button';node.onclick=()=>run(action);parent.append(node);return node;
    };
    function values() {
      return {...current, path:input.value.trim(), components:Object.fromEntries([...selects].filter(([,s])=>s.value && s.value!=='__default__').map(([key,s])=>[key,s.value])),
        default_roles:[...selects].filter(([,s])=>s.value==='__default__').map(([key])=>key),
        lora_path:loraInput?.value.trim() || '', loras:loraList.filter(item=>item.path).map(item=>({path:item.path,strength:item.strength}))};
    }
    async function run(action) {
      if (busy || resetting) return;
      busy = true;status.textContent='正在处理，请稍候…';
      row.querySelectorAll('button,input,select').forEach(n=>n.disabled=true);
      const pending = Promise.resolve().then(action);
      pendingActions.add(pending);
      try { await pending; }
      catch(error) { status.textContent=String(error.message || error); }
      finally { pendingActions.delete(pending);busy=false;row.querySelectorAll('button,input,select').forEach(n=>n.disabled=resetting); }
    }
    function renderLoras() {
      if (!loraRows) return;
      loraRows.replaceChildren();
      for (const item of loraList) {
        const line=el('div',null,'external-lora-item');const select=el('select');
        select.setAttribute('aria-label',`${data.name} LoRA`);select.add(new Option('不加载',''));
        const choices=new Map(loraChoices.map(value=>[value.path,value.name]));
        if(item.path&&!choices.has(item.path))choices.set(item.path,item.path.split(/[\\/]/).pop());
        for(const [path,name] of choices){const option=new Option([...choices.values()].filter(v=>v===name).length>1?`${name} · ${path}`:name,path);option.title=path;select.add(option);}select.value=item.path;
        select.onchange=()=>item.path=select.value;
        const strength=el('input');strength.type='number';strength.min='-2';strength.max='2';strength.step='0.05';strength.value=item.strength;
        strength.setAttribute('aria-label',`${data.name} LoRA 强度`);strength.oninput=()=>item.strength=Number(strength.value);
        line.append(select,strength);button(line,'移除',()=>{loraList=loraList.filter(value=>value!==item);renderLoras();});loraRows.append(line);
      }
    }
    function render(result) {
      current=structuredClone(result.settings);input.value=current.path;
      selects.clear();components.replaceChildren();
      for(const [role,label] of Object.entries(result.roles)) {
        const field=el('label',label),select=el('select');select.setAttribute('aria-label',`${data.name} ${label}`);
        const defaultText=!current.path&&!Object.keys(current.components).length&&data.family!=='krea2'?'使用工作台默认组件':'未指定 / 未发现';
        select.add(new Option(result.ambiguous.includes(role)?'多个候选 · 请选择':['style','turbo'].includes(role)?'未启用外部组件':data.family==='h3'?'自动识别 / 保持默认':defaultText,''));
        if(data.family==='h3')select.add(new Option('使用工作台默认组件','__default__'));
        const candidates=result.candidates[role] || [];
        for(const item of candidates) {const option=new Option(candidates.filter(c=>c.name===item.name).length>1?`${item.name} · ${item.path}`:item.name,item.path);option.title=item.path;select.add(option);}
        select.value=current.default_roles?.includes(role)?'__default__':current.components[role] || '';select.title=select.value;
        select.onchange=()=>{select.title=select.value==='__default__'?'使用工作台默认组件':select.value;status.textContent='组件选择已调整，保存后生效';};
        const choice=el('div',null,'external-component-choice');choice.append(select);
        const pickButton=button(choice,'…',async()=>{
          const path=await invoke('pick_external_model_path',{kind:'file'});if(path===null){status.textContent='已取消选择';return;}
          select.add(new Option(path.split(/[\\/]/).pop(),path));select.value=path;
          const detected=await invoke('scan_external_models',{family:data.family,settings:values()});
          render(detected);
          if(detected.settings.components[role]!==path)throw Error(`所选文件不是可用的${label}，请检查模型格式或架构`);
        },'secondary external-component-pick');pickButton.setAttribute('aria-label',`选择 ${data.name} ${label}文件`);
        field.append(choice);bindDrop(field,data.family,role);components.append(field);selects.set(role,select);
      }
      loraChoices=result.candidates.lora || [];loraList=structuredClone(current.loras || []);
      if(loraInput)loraInput.value=current.lora_path || '';
      renderLoras();status.textContent=result.message;
      warning.textContent=[...result.warnings,...Object.entries(current.components).map(([role,path])=>`${result.roles[role]}：${path}`)].join('\n') || '可指定上级目录递归查找；权重保留在原位置。';
    }
    async function scan() {
      render(await invoke('scan_external_models',{family:data.family,settings:values()}));
    }
    async function pick(kind, target=input) {
      const value=await invoke('pick_external_model_path',{kind});
      if(value!==null) {
        target.value=value;if(target===input){current.components={};selects.forEach(s=>s.value='');}await scan();
        if(target===loraInput&&kind==='file'&&loraChoices.some(item=>item.path===value)&&!loraList.some(item=>item.path===value)) {
          loraList.push({path:value,strength:1});renderLoras();status.textContent='LoRA 已选择，保存后下一任务生效';
        }
      }
      else status.textContent='已取消选择';
    }
    input.oninput=()=>{current.components={};selects.forEach(s=>s.value='');status.textContent='路径已修改，请重新识别并保存';};
    input.onchange=()=>run(scan);
    button(tools,'目录',()=>pick('directory'));button(tools,'文件',()=>pick('file'));button(tools,'识别',scan);
    source.append(input,tools,el('small','递归查找子文件夹 · 直接复用原文件'));
    let loraInput=null,loraRows=null;
    {
      loraInput=el('input');loraInput.type='text';loraInput.placeholder='LoRA 目录或文件（可选）';
      loraInput.setAttribute('aria-label',`${data.name} LoRA 地址`);
      loraCell.append(loraInput);const loraTools=el('div',null,'external-path-tools');loraCell.append(loraTools);
      button(loraTools,'目录',()=>pick('directory',loraInput));button(loraTools,'文件',()=>pick('file',loraInput));button(loraTools,'识别',scan);
      loraRows=el('div');loraCell.append(loraRows);
      button(loraCell,'＋ 添加 LoRA',()=>{loraList.push({path:loraChoices[0]?.path || '',strength:1});renderLoras();});
    }
    if(data.family==='h3') loraCell.append(el('small','未指定组件沿用默认；VSA 固定专用主模型且不支持自定义 LoRA'));
    button(actionCell,'保存',async()=>{
      // 保存前重新识别，路径手动修改后不会沿用旧组件。
      const detected=await invoke('scan_external_models',{family:data.family,settings:values()});render(detected);
      if(detected.ambiguous.length)throw Error('发现多个候选，请选择具体组件后保存');
      const saved=await invoke('save_external_models',{family:data.family,settings:values()});render(saved);
      status.textContent=`已保存 · ${saved.message} · 下一任务生效`;
    },'primary');
    button(actionCell,data.family==='krea2'?'清除配置':'恢复默认',async()=>{
      render(await invoke('save_external_models',{family:data.family,settings:{path:'',components:{},lora_path:'',loras:[]}}));
      status.textContent='已清除外部配置 · 下一任务生效';
    });
    actionCell.append(status,details);row.append(title,source,components,loraCell,actionCell);container.append(row);render(data);rows.set(data.family,{row,render,values});
    bindDrop(source,data.family);bindDrop(loraCell,data.family,'lora');
  }
  let dropQueue=Promise.resolve();
  function bindDrop(target,family=null,role=null) {
    target.classList.add('external-model-drop');
    target.title='可拖入模型文件、目录或完整路径进行引用';
    target.addEventListener('dragover',event=>{event.preventDefault();event.stopPropagation();event.dataTransfer.dropEffect='link';target.classList.add('external-drop-active');});
    target.addEventListener('dragleave',event=>{if(!target.contains(event.relatedTarget))target.classList.remove('external-drop-active');});
    target.addEventListener('drop',event=>{
      event.preventDefault();event.stopPropagation();target.classList.remove('external-drop-active');
      if(resetting)return;
      const revision=resetRevision;
      ++scanRevision;clearTimeout(scanTimer);
      const payload=externalDropPayload(event.dataTransfer);
      // 立即启动读取，串行应用结果，防止多次拖入覆盖其他组件选择。
      payload.catch(()=>{});
      dropQueue=dropQueue.then(async()=>{
        if(revision!==resetRevision)return;
        const status=family?rows.get(family).row.querySelector('.external-model-status'):libraryStatus;
        status.textContent='正在识别拖入的模型引用…';
        try {
          const result=await invoke('import_external_model_paths',{...await payload,family,role,
            settings:Object.fromEntries([...rows].map(([key,item])=>[key,item.values()]))});
          if(revision!==resetRevision)return;
          for(const model of result.models)rows.get(model.family)?.render(model);
          status.textContent=result.message;
        } catch(error) {status.textContent=String(error.message || error);}
      });
    });
  }
  const libraryPath = root.querySelector('.external-library-path');
  const libraryStatus = root.querySelector('.external-library-status');
  let scanRevision = 0, scanTimer;
  async function discover() {
    if(resetting)return;
    const path = libraryPath.value.trim();
    const revision = ++scanRevision;
    if (!path) { libraryStatus.textContent='请选择模型目录'; return; }
    libraryStatus.textContent='正在递归识别模型与配套组件…';
    try {
      const result = await invoke('scan_external_model_directory',{path,settings:Object.fromEntries([...rows].map(([key,item])=>[key,item.values()]))});
      if (revision !== scanRevision || libraryPath.value.trim() !== path) return;
      for (const model of result.models) rows.get(model.family)?.render(model);
      libraryStatus.textContent=result.message;
    } catch(error) {
      if (revision === scanRevision) libraryStatus.textContent=String(error.message || error);
    }
  }
  if (libraryPath) {
    bindDrop(root.querySelector('.external-library-tools'));
    libraryPath.oninput=()=>{++scanRevision;clearTimeout(scanTimer);scanTimer=setTimeout(discover,600);};
    libraryPath.onchange=()=>{clearTimeout(scanTimer);discover();};
    root.querySelector('.external-library-scan').onclick=()=>{clearTimeout(scanTimer);discover();};
    root.querySelector('.external-library-pick').onclick=async()=>{
      const revision=resetRevision;
      try {
        const path=await invoke('pick_external_model_path',{kind:'directory'});
        if(resetting || revision!==resetRevision)return;
        if(path!==null){libraryPath.value=path;await discover();}
      } catch(error) {if(revision===resetRevision)libraryStatus.textContent=String(error.message || error);}
    };
  }
  const resetButton=root.querySelector('.external-models-reset');
  if(resetButton)resetButton.onclick=async()=>{
    if(!loaded || resetting)return;
    resetting=true;++resetRevision;++scanRevision;clearTimeout(scanTimer);
    const controls=[...root.querySelectorAll('[data-setting-pane="external-models"] button,[data-setting-pane="external-models"] input,[data-setting-pane="external-models"] select')];
    controls.forEach(node=>node.disabled=true);
    libraryStatus.textContent='正在恢复默认模型…';
    try {
      // 等待先前保存完成，再一次写入全部默认值，避免旧请求覆盖重置。
      await Promise.allSettled([...pendingActions,dropQueue]);
      const result=await invoke('reset_external_models');
      for(const model of result.models)rows.get(model.family)?.render(model);
      libraryPath.value='';
      try {
        const key='minimax-image-studio-draft-v1';
        const draft=JSON.parse(localStorage.getItem(key)||'{}');
        localStorage.setItem(key,JSON.stringify({...draft,imageModel:'qwen-image-2.1',steps:20}));
      } catch {}
      root.querySelector('.image-studio-frame')?.contentWindow?.postMessage({type:'image-studio-default-model'},'*');
      libraryStatus.textContent='已清空所有外部模型及 LoRA 配置，恢复工作台默认模型 · 下一次生成生效';
    } catch(error) {libraryStatus.textContent=String(error.message || error);}
    finally {
      resetting=false;controls.filter(node=>node.isConnected).forEach(node=>node.disabled=false);
      container.querySelectorAll('button,input,select').forEach(node=>node.disabled=false);
    }
  };
  return {load:async()=>{
    if(loaded)return;
    const status=root.querySelector('.external-models-state');
    try {
      status.textContent='正在读取…';const result=await invoke('get_external_models');container.replaceChildren();
      result.models.forEach(createRow);loaded=true;if(resetButton)resetButton.disabled=false;status.textContent='本机权重 · 不复制、不下载';
    } catch(error) {status.textContent=String(error.message || error);}
  }};
}
