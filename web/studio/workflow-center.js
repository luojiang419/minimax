import {attachWorkflowPicker} from './workflow-picker.js';
import {offlineWorkflowChoices,rememberWorkflowChoices,workflowChoiceLabel} from './workflow-choices.js';
import {externalDropPayload} from './external-model-settings.js';

const families=['Qwen2.1','MiniMaxImage','Krea2','ZImage','H3','MOSS'];
const fields=[['main','主模型',['图片主模型','视频主模型']],['base','Base 主模型',['图片主模型']],['encoder','文本编码器',['文本编码器']],['vae','VAE',['VAE']],['audio','音频 VAE',['音频 VAE']],['style','风格参考 LoRA',['LoRA']]];
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const btn=(text,action)=>{const n=el('button',text,'secondary');n.type='button';n.onclick=action;return n;};
const input=(label,value='',type='text')=>{const n=el('input');n.type=type;n.value=value;n.setAttribute('aria-label',label);return n;};
const select=(label,options,value)=>{const n=el('select');n.setAttribute('aria-label',label);for(const [v,t,disabled] of options){const o=new Option(t,v);o.disabled=Boolean(disabled);n.add(o);}if(value!=null)n.value=value;return n;};
const label=(text,control)=>{const n=el('label',text);n.append(control);return n;};
const size=bytes=>bytes?bytes>=1e9?`${(bytes/1e9).toFixed(2)} GB`:`${(bytes/1e6).toFixed(1)} MB`:'待核实';
const taskLabels={queued:'排队中',downloading:'下载中',verifying:'校验中',paused:'已暂停',interrupted:'已中断',failed:'下载失败',completed:'已完成'};
const isActive=task=>['queued','downloading','verifying'].includes(task?.state);

export function bindWorkflowCenter(root,invoke){
  const host=root.querySelector('[data-setting-pane="workflows"]');
  if(!host)return {load:async()=>{}};
  let state, draft, active='workflows', busy=false, filter='', category='', workflowFilter='', selected=new Set(), timer;
  let loading, loadedAt=0, revision=0, polling=false, checkingCompletion=false;
  const tasks=new Map(), operations=new Map(), resourcesById=new Map();
  const panes=Object.fromEntries(['workflows','model-composer','model-downloads'].map(key=>[key,root.querySelector(`[data-setting-pane="${key}"]`)]));
  const settingsPage=host.closest('[data-page="settings"]');
  const status=el('p','','wc-status');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const command=request=>invoke('workflow_center',{request:{overview:true,...request}});
  async function run(action){if(busy)return;busy=true;try{await action();}catch(error){status.textContent=String(error.message||error);}finally{busy=false;}}
  function announce(){window.dispatchEvent(new Event('workflow-center-changed'));for(const f of document.querySelectorAll('iframe'))f.contentWindow?.postMessage({type:'workflow-center-changed'},'*');}
  async function mutate(request){const result=await command(request);setState(result.state||result);render();announce();return result;}
  function toolbar(pane){const n=el('div',null,'wc-toolbar');pane.replaceChildren(n);pane.append(status);return n;}
  function toolbarGroup(kind,...controls){const group=el('div',null,`wc-toolbar-${kind}`);group.append(...controls);return group;}
  function table(pane,headers){const wrap=el('div',null,'wc-table-wrap');const t=el('table');t.setAttribute('role','table');const head=el('thead');head.setAttribute('role','rowgroup');const row=el('tr');row.setAttribute('role','row');headers.forEach(s=>{const cell=el('th',s);cell.setAttribute('role','columnheader');cell.scope='col';row.append(cell);});head.append(row);const body=el('tbody');body.setAttribute('role','rowgroup');t.append(head,body);wrap.append(t);pane.append(wrap);return body;}
  function appendRow(body,row,...cells){
    row.setAttribute('role','row');
    const headers=body.previousElementSibling.rows[0].cells;
    cells.forEach((cell,index)=>{
      cell.setAttribute('role','cell');
      cell.dataset.label=headers[index].textContent;
    });
    row.append(...cells);body.append(row);
  }
  function changePage(key){root.querySelector(`[data-setting="${key}"]`)?.click();}
  function badge(text){return el('span',text,'wc-badge');}
  function resource(id){return resourcesById.get(id);}
  function allowedFamilies(){return families.filter(f=>!state.allowed_families||state.allowed_families.includes(f));}
  function defaultSelect(kind){
    const options=[['',kind==='图片'?'Qwen 2.1 图片生成（默认）':'沿用现有生成配置'],...state.workflows.filter(w=>w.type===kind).map(w=>[w.id,`${w.name} · ${w.ready?'可用':w.supported?'缺少资源':'待适配'}`,!w.ready&&w.id!==state.defaults[kind]])];
    const s=select(`默认${kind}工作流`,options,state.defaults[kind]);s.onchange=()=>run(()=>mutate({action:'default',kind,id:s.value}));return label(`默认${kind}`,s);
  }
  function renderWorkflows(){
    const pane=panes.workflows, bar=toolbar(pane);
    const search=input('搜索工作流',workflowFilter,'search');search.placeholder='搜索工作流';search.oninput=()=>{workflowFilter=search.value;renderWorkflowRows(body);};
    const create=btn('创建工作流',()=>{draft=structuredClone(state.workflows.find(w=>w.id==='qwen-default'));changePage('model-composer');renderComposer();});
    create.className='primary';
    bar.append(toolbarGroup('fields',defaultSelect('图片'),defaultSelect('视频')),
      toolbarGroup('actions',search,create,btn('刷新',()=>run(()=>load(active,true)))));
    const body=table(pane,['工作流 / 架构','资源状态','采样','操作']);renderWorkflowRows(body);
  }
  function renderWorkflowRows(body){
    body.replaceChildren();for(const w of state.workflows.filter(w=>`${w.name} ${w.family}`.toLowerCase().includes(workflowFilter.toLowerCase()))){
      const row=el('tr'), info=el('td');info.append(el('strong',w.name),el('small',`${w.type} · ${w.family}${w.builtin?' · 内置预设':' · 自定义'}${w.default?' · 当前默认':''}`));
      const ready=el('td');ready.append(badge(w.ready?'资源齐全':w.runtime_ready===false?'缺少扩展环境':w.missing.length?`缺少 ${w.missing.length} 项`:'待适配'));ready.append(el('small',w.supported?w.missing.map(id=>resource(id)?.name||id).join('、'):'原始多阶段 / 后处理预设，需完成节点及输入适配后应用'));
      const actions=el('td');const edit=btn('编辑组合',()=>{draft=structuredClone(w);changePage('model-composer');renderComposer();});edit.disabled=!allowedFamilies().includes(w.family);edit.title=edit.disabled?'此后处理预设尚未接入生成组合编辑器':'';actions.append(edit);
      if(['moody_fps','seedvr2'].includes(w.postprocess))actions.append(btn('用于视频后处理',()=>run(async()=>{const data=await invoke('get_upscale_settings',{path:null});await invoke('save_upscale_settings',{settings:{...data.settings,engine:w.postprocess,moody_fps:data.settings.moody_fps||{scale:1.75,multiplier:4,speed:1}}});status.textContent='已选择 '+w.name+'；作品中的超分操作将使用此独立链路';})));
      if(w.missing.length||operations.has(`workflow:${w.id}`))actions.append(downloadButton(`workflow:${w.id}`,'补齐资源',()=>w.missing));
      if(w.ready&&['图片','视频'].includes(w.type))actions.append(btn('设为默认',()=>run(()=>mutate({action:'default',kind:w.type,id:w.id}))));
      if(!w.builtin)actions.append(btn('删除工作流',()=>run(async()=>{if(await confirmDialog('删除工作流',`删除“${w.name}”配置，模型文件保留。`))await mutate({action:'delete_workflow',id:w.id});})));
      appendRow(body,row,info,ready,el('td',`${w.steps} steps · CFG ${w.cfg}`),actions);
    }
    updateDownloads();
  }
  function choices(family,categories,value){
    const list=state.resources.filter(r=>r.family===family&&categories.includes(r.category));
    return [['','请选择'],...list.map(r=>[r.id,`${r.name} · ${r.version||''} · ${r.state}${list.filter(other=>other.name===r.name&&other.version===r.version).length>1?' · '+(r.path||r.filename||r.id):''}`])];
  }
  function renderComposer(){
    const pane=panes['model-composer'], available=state.workflows.filter(w=>allowedFamilies().includes(w.family));
    if(!available.length){toolbar(pane);pane.append(el('p','当前节点暂无可用工作流，请先补齐基础模型。'));return;}
    if(!draft||!allowedFamilies().includes(draft.family))draft=structuredClone(available[0]);draft.loras ||= [];
    const bar=toolbar(pane);
    const base=select('基础工作流',available.map(w=>[w.id,w.name]),draft.id);base.onchange=()=>{draft=structuredClone(state.workflows.find(w=>w.id===base.value));renderComposer();};
    const name=input('新工作流名称',draft.name);name.placeholder='新工作流名称';name.oninput=()=>draft.name=name.value;
    const family=select('工作流架构',allowedFamilies().map(f=>[f,f]),draft.family);family.onchange=()=>{draft=structuredClone(state.workflows.find(w=>w.family===family.value&&w.supported));renderComposer();};
    const save=btn('保存修改',()=>run(async()=>{
      if(!paneValid(pane))return;
      await pendingLoras;
      const result=await mutate({action:'update',workflow:{...draft,name:name.value}});draft=structuredClone(result.workflow);status.textContent='工作流修改已保存，后续生成使用新设置';renderComposer();
    }));save.disabled=!state.workflows.some(w=>w.id===draft.id);
    save.className='primary';
    const saveNew=btn('保存为新工作流',()=>run(async()=>{
      if(!paneValid(pane))return;
      await pendingLoras;
      const result=await mutate({action:'save',workflow:{...draft,name:name.value}});draft=structuredClone(result.workflow);status.textContent='工作流已保存，可在默认下拉和对应创作页选择';renderComposer();
    }));
    bar.append(toolbarGroup('fields',label('基础工作流',base),label('架构',family),label('名称',name)),toolbarGroup('actions',save,saveNew));
    const grid=el('div',null,'wc-composer');pane.append(grid);
    const component=el('section',null,'wc-components wc-model-components');component.append(el('strong','模型组件'));grid.append(component);
    for(const [key,title,categories] of fields){
      if(key==='audio'&&draft.family!=='H3'||key==='style'&&(draft.family!=='Krea2'||draft.recipe)||key==='base'&&draft.recipe!=='zib-zit')continue;
      const row=el('div',null,'wc-component');const s=select(title,choices(key==='base'?'ZImageBase':draft.family,categories,draft[key]),draft[key]||'');s.onchange=()=>{draft[key]=s.value;renderComposer();};
      row.append(label(title,s),el('small',resource(draft[key])?.path||'可拖入此组件对应的模型文件或完整路径'),btn('选择文件',()=>run(()=>pickModel(key))));
      drop(row,key);component.append(row);
    }
    const loras=el('section',null,'wc-components');loras.append(el('strong','LoRA 与采样'));grid.append(loras);
    const workflow=draft;
    for(const [index,item] of workflow.loras.entries()){
      const row=el('div',null,'wc-lora');const enabled=input('启用 LoRA','', 'checkbox');enabled.checked=item.enabled!==false;enabled.onchange=()=>{item.enabled=enabled.checked;saveLoras(workflow);};
      const s=select(`LoRA ${index+1}`,choices(draft.family,['LoRA'],item.id),item.id);s.options[0].disabled=true;s.onchange=()=>{item.id=s.value;saveLoras(workflow);};const strength=input(`LoRA ${index+1} 强度`,item.strength,'number');strength.min=-2;strength.max=2;strength.step='any';strength.onchange=()=>{
        if(strength.value===''||!strength.validity.valid){strength.value=item.strength;status.textContent='请输入 -2 到 2 之间的强度';return;}
        item.strength=strength.valueAsNumber;saveLoras(workflow);
      };
      row.append(enabled,s,strength,btn('移除',()=>{workflow.loras.splice(index,1);renderComposer();saveLoras(workflow);}));drop(row,'lora',index);loras.append(row);
    }
    const picker=input('选择 LoRA 文件','','file');picker.hidden=true;picker.accept='.safetensors,.gguf';
    picker.onchange=()=>{const file=picker.files[0];if(file)run(()=>addLora(workflow,{file}));};
    const add=btn('＋ 添加 LoRA / 拖入文件',()=>{
      if(window.MinimaxBrowser){picker.click();return;}
      run(async()=>{
        const path=await invoke('pick_external_model_path',{kind:'file'});
        if(path)await addLora(workflow,{path});
      });
    });
    drop(add,'lora');loras.append(picker,add);
    const library=choices(workflow.family,['LoRA']).slice(1);
    if(library.length){
      const existing=select('从模型库添加 LoRA',[['','从模型库添加…'],...library],'');
      existing.onchange=()=>attachLora(workflow,existing.value);
      loras.append(existing);
    }
    const sampling=el('div',null,'wc-sampling');loras.append(sampling);
    if(draft.family==='H3'){const route=select('H3 路线',[['FL2VA','FL2VA 首尾帧 / 视频参考'],['REF2VA','REF2VA 参考素材']],draft.route||'FL2VA');route.onchange=()=>draft.route=route.value;sampling.append(label('生成路线',route));}
    const steps=input('工作流采样步数',draft.steps,'number');steps.required=true;steps.disabled=draft.family==='MiniMaxImage';steps.min=draft.family==='H3'||draft.recipe?4:1;steps.max=80;steps.oninput=()=>draft.steps=Number(steps.value);sampling.append(label(draft.recipe?'主采样步数':'采样步数',steps));
    const cfg=input('工作流 CFG',draft.cfg,'number');cfg.min=0;cfg.max=30;cfg.step=.1;cfg.disabled=['H3','MiniMaxImage'].includes(draft.family);cfg.oninput=()=>draft.cfg=Number(cfg.value);sampling.append(label(draft.family==='H3'?'CFG（H3 使用基础引导器）':draft.recipe?'首阶段 CFG':'CFG',cfg));
    renderAdvanced(pane);
    const skills=state.resources.filter(r=>r.category==='提示词资源'&&r.family===draft.family&&r.bundled);
    if(draft.family==='MOSS'&&!draft.prompt_skill)draft.prompt_skill='skill-moss';
    const technique=select('配套提示词技巧',[...(draft.family==='MOSS'?[]:[['','工作台默认规范']]),...skills.map(r=>[r.id,r.name])],draft.prompt_skill||'');
    technique.onchange=()=>draft.prompt_skill=technique.value;
    const techniqueField=label('提示词技巧',technique);techniqueField.className='wc-technique';pane.append(techniqueField);
    const related=(draft.companion_resources||[]).map(id=>resource(id)).filter(Boolean);
    if(related.length){const group=el('div',null,'wc-note');group.append(el('strong','配套资源'));for(const r of related){const line=el('p',r.name);if(['工作流文件','提示词资源'].includes(r.category))line.append(btn('查看原始资源',()=>run(async()=>{const data=await command({action:'resource_content',id:r.id});const {body,footer,d}=dialog(r.name);const text=el('textarea');text.readOnly=true;text.value=data.text;text.style.cssText='width:100%;min-height:50vh';body.append(el('small',`版本 ${r.version||''} · SHA-256 ${data.sha256}`),text);footer.append(btn('保存原文件',()=>{const url=URL.createObjectURL(new Blob([data.text],{type:'application/json;charset=utf-8'}));const a=el('a');a.href=url;a.download=data.source_name||data.filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}),btn('关闭',()=>d.close()));})));group.append(line);}pane.append(group);}
    const check=el('p',null,'wc-note');if(draft.recipe)pane.append(el('p','二次采样留空时按主步数比例执行，分块放大留空时使用模板值；高级设置可分别覆盖。','wc-note'));const ids=[...fields.map(([k])=>draft[k]).filter(Boolean),...draft.loras.filter(l=>l.enabled!==false).map(l=>l.id)];check.textContent=(draft.supported===false?'当前编辑器保存基础生成组件组合；原预设中的多阶段修复、放大和补帧需要另行适配。':'')+(ids.some(id=>!resource(id)?.ready)?'缺失文件仍可保存为草稿，补齐资源后才能应用。':'所有已选资源可用；保存后可设为默认或在创作页选择。');pane.append(check);
  }
  function paneValid(pane){for(const n of pane.querySelectorAll('input'))if(!n.reportValidity())return false;return true;}
  function renderAdvanced(pane){
    if(draft.id==='h3-default')return;
    const details=el('details',null,'wc-advanced');details.open=Boolean(draft.advanced&&Object.keys(draft.advanced).length);
    details.append(el('summary','高级采样设置'));
    details.append(el('p',draft.recipe?'各阶段独立调整，留空或选择“自动”沿用原工作流。主采样总步数在上方设置。':'此工作流只有主采样阶段。留空或选择“自动”沿用原工作流。','wc-note'));
    const grid=el('div',null,'wc-composer');details.append(grid);
    const put=(stage,key,value)=>{draft.advanced||={};draft.advanced[stage]||={};if(value==='')delete draft.advanced[stage][key];else draft.advanced[stage][key]=value;if(!Object.keys(draft.advanced[stage]).length)delete draft.advanced[stage];};
    for(const [stage,title] of [['main','主采样'],...(draft.recipe?[['secondary','二次采样'],...(draft.recipe==='moss-hd'?[]:[['upscale','分块放大']])]:[])]){
      const section=el('section',null,'wc-components');section.append(el('strong',title));grid.append(section);
      const current=()=>draft.advanced?.[stage]||{};
      const number=(key,text,min,max,step=1)=>{const n=input(`${title}${text}`,current()[key]??'','number');n.min=min;n.max=max;n.step=step;n.placeholder='自动';n.oninput=()=>put(stage,key,n.value===''?'':Number(n.value));section.append(label(text,n));};
      if(stage!=='main')number('steps','步数',1,80);
      if(draft.family!=='H3')number('cfg','CFG',0,30,.1);
      if(!draft.recipe||stage==='upscale'||stage==='secondary'&&['krea','krea-v5'].includes(draft.recipe))number('denoise','降噪强度',0,1,.01);
      if(draft.recipe&&(stage==='main'||stage==='secondary'&&!['krea','krea-v5'].includes(draft.recipe))){number('start_at_step','起始步数',0,79);number('end_at_step','结束步数',1,80);}
      for(const [key,text,values] of [['sampler_name','采样器',draft.family==='H3'?['res_multistep','euler']:['euler','euler_ancestral','dpmpp_2m','dpmpp_2m_sde','res_multistep','er_sde']],['scheduler','调度器',['simple','beta','sgm_uniform','normal','karras','exponential']]]){
        const s=select(`${title}${text}`,[['','自动'],...values.map(v=>[v,v])],current()[key]||'');s.onchange=()=>put(stage,key,s.value);section.append(label(text,s));
      }
    }
    details.append(btn('恢复高级参数为自动',()=>{delete draft.advanced;renderComposer();}));pane.append(details);
  }
  let pendingLoras=Promise.resolve();
  function saveLoras(workflow){
    const loras=structuredClone(workflow.loras);
    status.textContent='正在应用 LoRA…';
    pendingLoras=pendingLoras.then(async()=>{
      const saved=state.workflows.find(w=>w.id===workflow.id);
      const result=await command({action:'update',workflow:{...saved,loras}});
      setState(result.state);announce();
      status.textContent='LoRA 设置已应用到「'+saved.name+'」，下次生成生效';
    }).catch(error=>{status.textContent='LoRA 设置未应用：'+(error.message||error);});
    return pendingLoras;
  }
  function attachLora(workflow,id,index){
    if(index!=null)workflow.loras[index].id=id;
    else if(!workflow.loras.some(item=>item.id===id))workflow.loras.push({id,strength:1,enabled:true});
    if(workflow===draft)renderComposer();
    return saveLoras(workflow);
  }
  async function addLora(workflow,{path,file},index){
    status.textContent='正在导入 LoRA…';
    let result;
    if(path){
      result=await command({action:'import',path,family:workflow.family,role:'lora'});
    }else{
      const form=new FormData();form.append('file',file);form.append('family',workflow.family);
      const base=window.MinimaxBrowser?location.origin:(await invoke('service_endpoint')).web_url;
      const response=await fetch(new URL('/api/workbench/workflow-lora',base),{method:'POST',body:form});
      result=await response.json();
      if(!response.ok)throw Error(result.detail||'LoRA 导入失败');
    }
    if(!result.ids.length)throw Error(result.warnings.join('；')||'未识别到兼容的 LoRA');
    setState(result.state);
    await attachLora(workflow,result.ids[0],index);
  }
  async function importModel(path,key){
    const result=await command({action:'import',path,family:draft.family,role:fields.find(([k])=>k===key)?.[0]==='main'&&draft.route==='REF2VA'?'ref_model':({main:'model',base:'base_model',encoder:'clip',audio:'audio_vae'}[key]||key)});
    setState(result.state);if(!result.ids.length)throw Error(result.warnings.join('；')||'未识别到兼容模型');
    draft[key]=result.ids[0];
    renderComposer();status.textContent=result.warnings.join('；')||'已引用原文件；保存工作流后应用';
  }
  async function pickModel(key){let path;try{path=await invoke('pick_external_model_path',{kind:'file'});}catch{const selected=resource(draft[key]);path=await browse(selected?.path?.replace(/[\\/][^\\/]+$/,'')||state.settings.directory,true);}if(path)await importModel(path,key);}
  function drop(node,key,index){
    node.classList.add('wc-drop');node.addEventListener('dragover',e=>{e.preventDefault();e.stopPropagation();node.classList.add('wc-dragging');});node.addEventListener('dragleave',()=>node.classList.remove('wc-dragging'));
    node.addEventListener('drop',event=>{event.preventDefault();event.stopPropagation();node.classList.remove('wc-dragging');if(key==='lora'){
      const workflow=draft, files=Array.from(event.dataTransfer.files);
      if(files.length){
        run(async()=>{for(const [offset,file] of files.entries())await addLora(workflow,{file,path:file.path},offset===0?index:undefined);});
      }else{
        const payload=externalDropPayload(event.dataTransfer);
        run(async()=>{const {paths}=await payload;for(const [offset,path] of paths.entries())await addLora(workflow,{path},offset===0?index:undefined);});
      }
      return;
    }
    const payload=externalDropPayload(event.dataTransfer);payload.catch(()=>{});run(async()=>{const value=await payload;let path=value.paths[0];if(!path&&value.files.length){const found=await command({action:'resolve_drop',files:value.files});path=found.paths[0];}if(!path){status.textContent='浏览器隐藏了原文件路径，请定位此模型的原文件';path=await browse('',true);}if(path)await importModel(path,key);});});
  }
  function renderDownloads(){
    const pane=panes['model-downloads'],bar=toolbar(pane);bar.append(el('span',`默认位置：${state.settings.directory||state.model_root+'（按类别）'}`,'wc-path'));
    const search=input('搜索模型',filter,'search');search.placeholder='搜索模型 / 版本 / 文件名';search.oninput=()=>{filter=search.value;renderDownloadRows(body);};
    const categories=[...new Set(state.resources.map(r=>r.category))];const type=select('模型类别',[['','全部类别'],...categories.map(c=>[c,c])],category);type.onchange=()=>{category=type.value;renderDownloadRows(body);};
    bar.append(toolbarGroup('fields',search,type),toolbarGroup('actions',btn('下载设置',()=>run(settingsDialog)),
      downloadButton('batch','下载所选',()=>[...selected]),btn('刷新',()=>run(()=>load(active,true)))));
    const body=table(pane,['选择','模型 / 版本','类别 / 架构','来源 / 路由','容量','状态 / 进度 / 速度','位置','操作']);renderDownloadRows(body);
  }
  function renderDownloadRows(body){
    body.replaceChildren();const list=state.resources.filter(r=>(!category||r.category===category)&&`${r.name} ${r.version} ${r.filename||''}`.toLowerCase().includes(filter.toLowerCase()));
    for(const r of list){const row=el('tr');row.dataset.resourceId=r.id;
      const tick=input(`选择 ${r.name}`,'','checkbox');tick.checked=selected.has(r.id);tick.disabled=!r.downloadable||r.ready;
      tick.onchange=()=>{
        tick.checked?selected.add(r.id):selected.delete(r.id);
        const batch=operations.get('batch');
        if(batch&&!batch.pending&&!batch.ids.some(id=>resource(id)&&isActive(getTask(resource(id)))))operations.delete('batch');
        updateDownloads();
      };const cell=el('td');cell.append(tick);
      const name=el('td');name.append(el('strong',r.name),el('small',r.version||'本地导入'));name.title=r.note||'';
      const origin=el('td',r.source||'本地文件');
      const route=getTask(r).route;
      const network=r.task?.network||state.settings.network;
      const sourceHint=r.bundled||r.kind==='bundled-wildcards'?'随应用提供':r.external?'本地引用':
        !r.downloadable?'来源待核实':route==='proxy'?'用户代理':route==='direct'?'直连':
        network==='auto'?'自动：魔塔直连 / 外部源用用户代理':network==='proxy'?'代理':'直连';
      origin.append(el('small',sourceHint));origin.title=(r.urls||[]).join('\n');
      const progress=el('td');progress.dataset.progress=r.id;updateProgress(progress,r);
      const location=el('td',null,'wc-location');location.append(el('small',r.path||r.task?.target||r.directory||'跟随默认位置'),btn('选择位置',()=>run(async()=>{const path=await browse(r.directory||state.settings.directory||state.model_root);if(path)await mutate({action:'location',id:r.recovered_from||r.id,directory:path});})));location.title=r.path||r.task?.target||'';
      const relink=r.external&&r.id.startsWith('local-');
      const actions=el('td');if(r.can_relink)actions.append(btn('重新引用',()=>run(()=>mutate({action:relink?'relink':'import',id:r.id,path:r.path}))));
      if((!r.ready||r.task?.state==='completed')&&r.downloadable)actions.append(downloadButton(`resource:${r.id}`,'下载',()=>[r.id]));
      if(!r.ready&&!r.downloadable){
        actions.append(el('small',r.download_reason||r.note||'暂无已核实的下载来源','wc-download-reason'));
      }
      if(r.recovered_from)actions.append(el('small','复用已核实资源，与目录条目共享进度。','wc-download-reason'));
      if(!r.ready&&!r.downloadable||relink&&(!r.ready||r.recovered_from)){
        if(!r.bundled&&!r.can_relink)actions.append(btn(relink?'定位原文件':'导入本地文件',()=>run(async()=>{
          let path;
          try{path=await invoke('pick_external_model_path',{kind:'file'});}catch{path=await browse(r.directory||state.model_root,true);}
          if(!path)return;
          if(relink){
            await mutate({action:'relink',id:r.id,path});status.textContent='模型引用已恢复，原工作流可继续使用。';
            return;
          }
          const result=await mutate({action:'import',path});status.textContent=result.warnings?.join('；')||'已登记本地资源';
        })));
      }
      if(r.downloadable){const pause=btn('暂停',()=>pauseDownload(r));pause.dataset.pause=r.id;actions.append(pause);}
      if(!r.recovered_from&&(r.ready||r.task?.target)&&!r.bundled&&!['bundled-wildcards','moss-runtime','workflow-runtime'].includes(r.kind))actions.append(btn(r.ready?'删除模型':'移除',()=>run(()=>remove(r))));
      if(r.id==='skill-moss'&&r.ready)actions.append(btn('用 Moss 技巧编译需求',()=>{const {body,footer,d}=dialog('Moody MOSS · Caption / Layout');const brief=el('textarea');brief.setAttribute('aria-label','MOSS 图片需求');brief.placeholder='描述图片或精确排版需求，技巧会选择 Caption 或 Layout 并按原规范编译';brief.style.cssText='width:100%;min-height:120px';const result=el('textarea');result.readOnly=true;result.setAttribute('aria-label','MOSS 编译结果');result.style.cssText='width:100%;min-height:240px';const width=input('MOSS 画布宽度',1024,'number'),height=input('MOSS 画布高度',1024,'number');for(const n of [width,height]){n.min=256;n.max=4096;n.step=16;}const message=el('p');message.setAttribute('role','status');body.append(brief,label('画布宽度',width),label('画布高度',height),el('small','可独立编译提示词；在图片创作中选择 Moody MOSS 工作流，可直接按此技巧生成。'),result,message);const generate=btn('按原技巧编译',async()=>{generate.disabled=true;message.textContent='正在调用真实 AI 助手与 Moss 原始技巧…';try{const data=await command({action:'prepare_moss_prompt',prompt:brief.value,width:Number(width.value),height:Number(height.value)});result.value=data.prompt;message.textContent='已完成 · '+data.optimizer.workflow_prompt.name+' · '+data.optimizer.workflow_prompt.sha256;}catch(e){message.textContent=e.message||String(e);}finally{generate.disabled=false;}});footer.append(generate,btn('关闭',()=>d.close()));}));
      if(r.source_url)actions.append(btn('来源',()=>window.open(r.source_url,'_blank','noopener')));
      appendRow(body,row,cell,name,el('td',`${r.category} · ${r.family}`),origin,el('td',size(r.bytes)),progress,location,actions);
    }
    updateDownloads();
  }
  function updateProgress(node,r){
    const task=getTask(r), total=task.total||r.bytes, speed=task.speed||0;
    const percent=r.ready||task.state==='completed'?100:total?Math.min(100,(task.downloaded||0)/total*100):0;
    const stage=task.pause_requested&&isActive(task)?'正在暂停':taskLabels[task.state]||r.state;
    const signature=JSON.stringify([r.ready,r.state,r.downloadable,stage,percent,speed,task.message,task.error]);
    if(node.dataset.signature===signature)return;
    node.dataset.signature=signature;
    node.replaceChildren(badge(r.ready?r.state:!r.downloadable?(r.external?'本地文件不可用':'无自动下载来源'):stage));
    if(r.ready||!r.downloadable)return;
    const p=el('progress');p.max=100;p.value=percent;p.setAttribute('aria-label',`${r.name} 下载进度`);node.append(p);
    const rate=speed>=1e6?`${(speed/1e6).toFixed(1)} MB/s`:`${(speed/1024).toFixed(0)} KB/s`;
    node.append(el('small',`${percent.toFixed(1)}% · ${rate}`));
    if(task.message||task.error)node.append(el('small',task.message||task.error));
  }
  async function remove(r){
    const action=r.ready?'delete_model':'remove',details=await command({action,id:r.id});
    const recovery=details.downloadable?'删除后可点击“下载”自动补齐。':'此模型没有已核实的下载来源；删除后需重新导入。';
    if(await confirmDialog(details.delete_file?'删除模型':'移除下载记录',`${details.path||r.name}\n${details.delete_file?'将删除对应模型文件。'+recovery:'将清除下载记录和未完成文件，可重新下载。'}\n影响工作流：${details.affected.join('、')||'无'}；缺件的默认工作流将暂停使用。`)){
      await command({action,id:r.id,confirmed:true});tasks.delete(r.download_id||r.id);operations.delete(`resource:${r.id}`);await load(active,true);announce();
    }
  }
  function dialog(title){const d=el('dialog',null,'wc-dialog');d.setAttribute('aria-label',title);d.append(el('strong',title));const body=el('div',null,'wc-dialog-body'),footer=el('div',null,'wc-dialog-actions');d.append(body,footer);root.append(d);d.addEventListener('close',()=>d.remove());d.showModal();return {d,body,footer};}
  async function confirmDialog(title,message){return new Promise(resolve=>{const {d,body,footer}=dialog(title);body.append(el('p',message));footer.append(btn('取消',()=>d.close()),btn('确认',()=>{resolve(true);d.close();}));d.addEventListener('close',()=>resolve(false));});}
  async function browse(initial='',files=false){return new Promise(resolve=>{
    const {d,body,footer}=dialog(files?'定位模型原文件':'选择文件夹');let current;
    const address=input('文件夹地址',initial||state.model_root);const tools=el('div',null,'wc-browse-tools');const list=el('div',null,'wc-browser-list');const error=el('p');error.setAttribute('role','status');
    async function open(path){try{const value=await command({action:'browse',path});current=value.path;address.value=current;list.replaceChildren();const roots=select('磁盘 / 根目录',value.roots.map(p=>[p,p]));roots.selectedIndex=-1;roots.onchange=()=>open(roots.value);list.append(roots);for(const name of value.directories)list.append(btn('📁 '+name,()=>open(current+'/'+name)));if(files)for(const name of value.files)list.append(btn(name,()=>{resolve(current+'/'+name);d.close();}));error.textContent='';}catch(e){error.textContent=String(e.message||e);}}
    tools.append(address,btn('定位',()=>open(address.value)),btn('上一级',async()=>{const value=await command({action:'browse',path:current||address.value});await open(value.parent);}));body.append(tools,list,error);
    footer.append(btn('取消',()=>d.close()));if(!files)footer.append(btn('选择此文件夹',()=>{if(current){resolve(current);d.close();}}));d.addEventListener('close',()=>resolve(null));open(address.value);
  });}
  async function settingsDialog(){
    const {d,body,footer}=dialog('下载设置');const directory=input('默认下载位置',state.settings.directory);directory.placeholder='留空使用后端安装目录的 models 分类文件夹';const row=el('div',null,'wc-browse-tools');row.append(directory,btn('选择文件夹',async()=>{const path=await browse(directory.value);if(path)directory.value=path;}));
    const auto=input('自动识别目录','','checkbox');auto.checked=state.settings.auto_scan!==false;
    const network=select('下载路由',[['auto','自动（魔塔直连，外部模型使用用户代理）'],['direct','始终直连'],['proxy','始终通过代理']],state.settings.network);const proxy=input('代理地址',state.settings.proxy);proxy.placeholder='留空使用更新设置或系统代理';
    const message=el('p');message.setAttribute('role','status');body.append(label('多阶段工作流扩展环境',el('small',state.extensions_directory||'尚未登记')),btn('选择扩展环境',async()=>{const path=await browse(state.extensions_directory||state.settings.directory||state.model_root);if(path){try{await mutate({action:'extensions',directory:path});message.textContent='扩展环境已登记，下一次生成时生效';}catch(e){message.textContent=e.message||String(e);}}}),el('small','选择包含 custom_nodes 和 python_packages 的已有扩展环境目录。')) ;body.append(label('默认下载位置',row),el('small',`后端默认：${state.model_root}`),btn('使用后端默认',()=>directory.value=''),label('自动识别目录，登记目录内已有模型',auto),label('下载路由',network),label('代理地址',proxy),message);
    footer.append(btn('取消',()=>d.close()),btn('识别目录',async()=>{try{const result=await command({action:'import',path:directory.value||state.model_root});setState(result.state);message.textContent=`已登记 ${result.ids.length} 项。${result.warnings.join('；')}`;render();}catch(e){message.textContent=e.message||String(e);}}),btn('保存',async()=>{try{await mutate({action:'settings',settings:{directory:directory.value.trim(),auto_scan:auto.checked,network:network.value,proxy:proxy.value.trim()}});d.close();}catch(e){message.textContent=e.message||String(e);}}));
  }

  function getTask(r){
    const task=tasks.get(r.download_id||r.id)||tasks.get(r.task?.id)||r.task||{};
    // 刷新已同时看到旧任务完成和文件缺失时，允许重新下载。
    if(!r.ready&&task.state==='completed'&&r.task?.state==='completed'&&(task.updated||0)<=(r.task.updated||0))return {};
    return task;
  }
  function setState(next){
    state=next;loadedAt=Date.now();revision++;
    resourcesById.clear();
    for(const r of next.resources)resourcesById.set(r.id,r);
    selected=new Set([...selected].filter(id=>resource(id)?.downloadable&&!resource(id)?.ready));
    if(next.migration_warnings?.length&&!status.textContent)status.textContent='旧配置中需重新定位的资源：'+next.migration_warnings.join('；');
    mergeTasks(Object.fromEntries(next.resources.filter(r=>r.task?.state)
      .map(r=>[r.task.id||r.download_id||r.id,r.task])));
  }
  function mergeTasks(changes){
    let completed=false;
    for(const [id,task] of Object.entries(changes||{})){
      const previous=tasks.get(id);
      if(previous&&(task.updated||0)<(previous.updated||0))continue;
      if(task.state==='completed'&&previous?.state!=='completed')completed=true;
      tasks.set(id,task);
    }
    return completed;
  }
  function downloadButton(key,title,ids){
    const button=btn(title,()=>startDownload(key,ids()));
    button.dataset.downloadKey=key;
    button.downloadIds=ids;button.downloadTitle=title;
    return button;
  }
  function operationStatus(key,ids){
    const op=operations.get(key);
    const resources=[...new Map((op?.ids||ids).map(resource).filter(Boolean)
      .map(r=>[r.download_id||r.id,r])).values()];
    const downloadable=resources.filter(r=>r.downloadable);
    const relevant=downloadable.map(r=>[r,getTask(r)]);
    let bytes=0, total=0, completed=0;
    for(const [r,task] of relevant){
      const expected=task.total||r.bytes||0;
      const done=r.ready||task.state==='completed';
      completed+=Number(done);total+=expected;
      bytes+=done?expected:Math.min(expected,task.downloaded||0);
    }
    const percent=total?Math.round(bytes*1000/total)/10:0;
    if(op?.pending)return {percent,phase:'submitting',disabled:true};
    const activeTasks=relevant.map(([,task])=>task).filter(isActive);
    if(activeTasks.length){
      const phase=activeTasks.every(task=>task.pause_requested)?'pausing':
        activeTasks.some(task=>task.state==='downloading')?'downloading':
        activeTasks.some(task=>task.state==='verifying')?'verifying':'queued';
      return {percent,phase,disabled:true};
    }
    const failed=op?.error||relevant.find(([,task])=>task.state==='failed')?.[1]?.error;
    if(failed)return {percent,phase:'failed',detail:failed};
    if(completed&&completed===relevant.length&&downloadable.length===resources.length)return {percent:100,phase:'completed',disabled:true};
    const resume=relevant.find(([r,task])=>!r.ready&&['paused','interrupted','failed'].includes(task.state));
    if(resume)return {percent,phase:resume[1].state,detail:resume[1].message||resume[1].error};
    return {disabled:ids.length===0,phase:key.startsWith('workflow:')&&resources.length&&!downloadable.length?'unavailable':null};
  }
  function updateDownloads(){
    const pane=panes[active];
    const labels={...taskLabels,submitting:'正在提交',pausing:'正在暂停',paused:'继续下载',interrupted:'继续下载',failed:'重试下载',unavailable:'查看缺失原因'};
    for(const button of pane.querySelectorAll('[data-download-key]')){
      const current=operationStatus(button.dataset.downloadKey,button.downloadIds());
      const label=labels[current.phase]||button.downloadTitle;
      const text=current.percent==null?label:`${label} ${current.percent}%`;
      if(button.textContent!==text)button.textContent=text;
      button.disabled=Boolean(current.disabled);
      button.dataset.phase=current.phase||'';
      button.style.setProperty('--wc-progress',`${current.percent||0}%`);
      button.title=current.detail||'';
    }
    for(const node of pane.querySelectorAll('[data-progress]')){
      const r=resource(node.dataset.progress);if(r)updateProgress(node,r);
    }
    for(const button of pane.querySelectorAll('[data-pause]')){
      const r=resource(button.dataset.pause), task=r&&getTask(r);
      button.hidden=!isActive(task);button.disabled=Boolean(task?.pause_requested);
    }
  }
  async function startDownload(key,ids){
    if(!ids.length||operations.get(key)?.pending)return;
    const items=ids.map(resource).filter(Boolean);
    const pending=items.filter(r=>!r.ready&&r.downloadable);
    const unavailable=items.filter(r=>!r.ready&&!r.downloadable)
      .map(r=>`${r.name}：${r.download_reason||r.note||'无自动下载来源'}`);
    if(!pending.length){
      if(unavailable.length){
        const {d,body,footer}=dialog('缺失资源');
        unavailable.forEach(reason=>body.append(el('p',reason)));
        footer.append(btn('关闭',()=>d.close()));
      }else{
        status.textContent='所选资源已就绪';
      }
      return;
    }
    const op={ids,pending:true,error:''};operations.set(key,op);
    status.textContent='正在提交下载…';updateDownloads();
    try{
      const result=await command({action:'queue_downloads',ids:pending.map(r=>r.id)});
      const completed=mergeTasks(result.tasks);
      const errors=Object.entries(result.errors||{}).map(([id,error])=>`${resource(id)?.name||id}：${error}`);
      op.error=[...errors,...unavailable].join('；');
      status.textContent=op.error||'任务已加入下载，可在当前页面查看进度。';
      if(completed||result.ready?.length)refreshCompleted();
    }catch(error){
      op.error=error.message||String(error);status.textContent=op.error;
    }finally{
      op.pending=false;updateDownloads();schedulePoll(200);
    }
  }
  async function pauseDownload(r){
    const task=getTask(r);
    if(!isActive(task)||task.pause_requested)return;
    const id=task.id||r.download_id||r.id;
    tasks.set(id,{...task,pause_requested:true});updateDownloads();
    try{
      const result=await command({action:'pause',id});
      mergeTasks(result.tasks);status.textContent='正在暂停，已下载的内容将用于续传。';
    }catch(error){
      tasks.set(id,task);status.textContent=error.message||String(error);
    }finally{updateDownloads();schedulePoll(200);}
  }
  function render(){
    if(!state)return;
    if(active==='workflows')renderWorkflows();
    if(active==='model-composer')renderComposer();
    if(active==='model-downloads')renderDownloads();
    updateDownloads();
  }
  async function fetchState(){
    if(loading)return loading;
    const started=revision;
    loading=command({action:'state'}).then(next=>{
      if(revision===started)setState(next);
    }).finally(()=>{loading=null;});
    return loading;
  }
  async function load(key=active,force=false){
    const changed=key!==active;active=key;
    if(!state){
      const bar=toolbar(panes[active]);bar.append(el('span','正在读取工作流与模型…'));
    }else if(changed||!panes[active].contains(status))render();
    if(force||!state||Date.now()-loadedAt>=15000){
      if(state)status.textContent='正在刷新资源状态…';
      try{
        await fetchState();
        if(status.textContent==='正在刷新资源状态…')status.textContent='';
        render();
      }catch(error){
        if(!state){const bar=toolbar(panes[active]);bar.append(btn('重新加载',()=>load(active,true)));}
        status.textContent='读取资源失败：'+(error.message||error);
      }
    }
    updateDownloads();schedulePoll(200);
  }
  async function refreshCompleted(){
    if(checkingCompletion)return;
    checkingCompletion=true;
    try{
      if(loading)await loading.catch(()=>{});
      await fetchState();
      if(active!=='model-composer'&&!root.querySelector('.wc-dialog'))render();
      announce();
    }catch(error){status.textContent='下载状态已更新，刷新资源失败：'+(error.message||error);}
    finally{checkingCompletion=false;}
  }
  function schedulePoll(delay){
    clearTimeout(timer);timer=setTimeout(poll,delay);
  }
  async function poll(){
    const pane=panes[active];
    if(polling)return;
    if(!state||document.hidden||!pane.classList.contains('active')||(settingsPage&&!settingsPage.classList.contains('active'))){
      schedulePoll(3000);return;
    }
    polling=true;
    try{
      const {tasks:changes}=await command({action:'download_status'});
      const completed=mergeTasks(changes);updateDownloads();
      if(status.textContent.startsWith('读取下载进度失败：'))status.textContent='';
      if(completed)refreshCompleted();
    }catch(error){status.textContent='读取下载进度失败：'+(error.message||error);}
    finally{polling=false;schedulePoll([...tasks.values()].some(isActive)?900:3000);}
  }
  return {load,get state(){return state;}};
}

export function bindVideoWorkflowSelector(root,getBase,{prepare=async()=>{},readLocalChoices=async()=>{},useBundled=()=>true,onUseExample}={}){
  const s=root.querySelector('.video-workflow-select');if(!s)return;
  let defaults='',workflows=[],lastKey='',policy={};
  let catalogBase,online=false,refreshRevision=0;
  const mode=()=>root.dataset.videoMode||root.querySelector('[data-work-mode].active')?.dataset.workMode||'references';
  const effective=()=>s.value||(policy.effective_mode==='vsa_4step'?'__legacy__':policy.automatic?(mode()==='references'?policy.reference_workflow:'__legacy__'):defaults);
  const selected=()=>workflows.find(w=>w.id===effective())||(policy.automatic&&effective()==='h3-ref-turbo4-flow'
    ?{id:effective(),name:'多参考视频 · 四步快速预览',steps:4,ready:false,route:'REF2VA'}:null);
  const picker=attachWorkflowPicker(s,{kind:'视频',showHelp:false,onUseExample,resolve:value=>value?workflows.find(w=>w.id===value):selected()});
  function apply(reset=false){
    const w=selected(),key=policy.automatic?`${mode()}:${effective()}:${w?.steps||policy.base_steps}`:w?`${w.id}:${w.steps}`:'';
    s.title=w?.description||'选择视频生成方式';
    const steps=root.querySelector('.steps-input');
    if(steps){
      if((w||policy.automatic)&&(reset||key!==lastKey))steps.value=w?.steps||policy.base_steps||12;
      steps.title=w?'本次生成可修改步数；默认值和高级参数可在设置 → 工作流编辑中保存':'';
    }
    lastKey=key;
    picker.refresh();
    return Boolean(w);
  }
  function render(){
    const value=s.value,id=policy.automatic?(mode()==='references'?policy.reference_workflow:'__legacy__'):defaults;
    const def=workflows.find(w=>w.id===id);
    const text=(policy.effective_mode==='vsa_4step'?'':def?.name)||(policy.automatic&&id==='h3-ref-turbo4-flow'?'多参考视频 · 四步快速预览':'标准视频生成（H3）');
    const legacy=new Option('标准视频生成（H3）','__legacy__');
    legacy.hidden=policy.effective_mode==='vsa_4step'||!id||id==='__legacy__'||id==='h3-default';
    s.replaceChildren(new Option(`默认：${text}`,''),legacy);
    for(const w of workflows){const o=new Option(workflowChoiceLabel(w),w.id);o.title=w.description||w.name;o.disabled=w.supported===false||(mode()!=='references'&&w.route==='REF2VA');s.add(o);}
    // 默认方案不是标准 H3 时提供独立标准入口；隐藏目录中的重复项。
    const standard=s.querySelector('option[value="h3-default"]');if(standard)standard.hidden=true;
    s.value=value==='__legacy__'||workflows.some(w=>w.id===value)?value:'';
    if(mode()!=='references'&&selected()?.route==='REF2VA')s.value='';
    apply();root.dispatchEvent(new Event('video-workflow-selected'));
  }
  function applyChoices(data){
    defaults=data.defaults?.['视频']||'';workflows=data.workflows.filter(w=>w.type==='视频');
    if(data.hardware_acceleration)policy=data.hardware_acceleration;
    render();
  }
  function showOffline(base){online=false;catalogBase=base;applyChoices(offlineWorkflowChoices(base,'视频',useBundled()));}
  async function refresh(){
    const revision=++refreshRevision;
    await Promise.resolve();
    if(revision!==refreshRevision)return;
    if(catalogBase!==getBase())showOffline(getBase());
    try{
      await prepare();
      const base=getBase();
      if(revision!==refreshRevision)return;
      if(catalogBase!==base)showOffline(base);
      const response=await fetch(base+'/api/workflows',{signal:AbortSignal.timeout(5000)});
      if(!response.ok)throw new Error(`工作流目录读取失败 (${response.status})`);
      const data=await response.json();
      if(revision!==refreshRevision||base!==getBase())return;
      if(!Array.isArray(data.workflows))return;
      rememberWorkflowChoices(base,'视频',data);online=true;applyChoices(data);
    }catch{
      if(revision!==refreshRevision)return;
      const base=getBase();
      if(online||catalogBase!==base)showOffline(base);
      const data=await readLocalChoices().catch(()=>null);
      if(data&&revision===refreshRevision&&base===getBase())applyChoices(data);
    }
  }
  s.addEventListener('change',()=>{apply(true);root.dispatchEvent(new Event('video-workflow-selected'));});
  root.addEventListener('video-generation-mode-changed',()=>{render();refresh();});
  window.addEventListener('workflow-center-changed',refresh);root.querySelector('[data-target="workbench"]')?.addEventListener('click',refresh);const initialReady=refresh();
  return {id:()=>s.value||(policy.effective_mode==='vsa_4step'?'__legacy__':policy.automatic?'':defaults||'__legacy__'),apply,selected,ready:()=>initialReady,
    setPolicy:value=>{if(value?.effective_mode==='vsa_4step'&&policy.effective_mode!=='vsa_4step')s.value='';policy=value||{};render();},
    commitUpgradeDefaults:()=>{
      if(!policy.automatic||!policy.retired_vsa_default)return;
      const signature=`${policy.version}:${policy.vram_gb}:${policy.reference_workflow}`;
      if(localStorage.getItem('minimax-hardware-defaults-applied')===signature)return;
      s.value='';apply(true);root.dispatchEvent(new Event('video-workflow-selected'));
      localStorage.setItem('minimax-hardware-defaults-applied',signature);
    }};
}
