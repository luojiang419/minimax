// 将工作流 ID 与模型家族分开，避免把用户方案误当作底模名称。
export function bindImageWorkflows(select, api, changed) {
  let choices=[],previousDefault=null;
  let preferred='';
  try{preferred=JSON.parse(localStorage.getItem('minimax-image-studio-draft-v1')||'{}').imageModel||''}catch{}
  const id=()=>select.value.startsWith('workflow:')?select.value.slice(9):null;
  const current=()=>choices.find(w=>w.id===id());
  const family=()=>({'Krea2':'krea2','ZImage':'zimage'}[current()?.family]|| (select.value==='krea2'?'krea2':'qwen21'));
  const model=()=>({krea2:'krea2',zimage:'zimage',qwen21:'qwen-image-2.1'}[family()]);
  function restore(identifier,legacy){
    const value='workflow:'+(identifier||(legacy==='krea2'?'krea-basic':legacy==='zimage'?'z-native':'qwen-default'));
    preferred=value;
    if([...select.options].some(o=>o.value===value))select.value=value;
  }
  function update(data){
    if(!Array.isArray(data.workflows))return;
    const old=select.value,currentDefault=previousDefault,canonicalOld=preferred.startsWith('workflow:')?preferred:old==='qwen-image-2.1'?'workflow:qwen-default':old;
    choices=data.workflows.filter(w=>w.type==='图片');select.replaceChildren();select.add(new Option('Krea2 · 已有模型配置','krea2'));
    for(const workflow of choices){const option=new Option(`${workflow.name} — ${workflow.state}`,`workflow:${workflow.id}`);option.disabled=!workflow.usable&&workflow.id!=='qwen-default';select.add(option)}
    let desired=old.startsWith('workflow:')?old:preferred.startsWith('workflow:')?preferred:preferred==='krea2'?'krea2':`workflow:${data.defaultId}`;
    if(currentDefault&&old===`workflow:${currentDefault}`&&currentDefault!==data.defaultId)desired=`workflow:${data.defaultId}`;
    select.value=[...select.options].some(o=>o.value===desired)?desired:`workflow:${data.defaultId}`;
    if(!select.value)select.value='workflow:qwen-default';
    previousDefault=data.defaultId;preferred='';changed?.(canonicalOld!==select.value);
  }
  async function refresh(){try{update(await api('/api/image-studio/workflows'))}catch(error){console.warn('工作流列表暂不可用',error)}}
  select.addEventListener('change',()=>preferred=select.value);
  window.addEventListener('message',event=>{if(event.source===parent&&event.data?.type==='workbench-workflow-options')update(event.data)});
  setTimeout(refresh,0);
  async function verify(){if(!current()?.requires_runtime)return;try{const data=await api('/api/image-studio/workflows');if(!Array.isArray(data.workflows))throw Error('unsupported')}catch{throw Error('生成服务尚未更新，请在任务空闲时重启本地服务后使用该工作流')}}
  return {id,family,model,restore,refresh,verify,steps:()=>current()?.steps||(family()==='krea2'?8:family()==='zimage'?9:20)};
}
