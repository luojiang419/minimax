import {attachWorkflowPicker} from '../workflow-picker.js';
import {workflowChoiceLabel} from '../workflow-choices.js';
// 工作流是唯一可见选择；旧模型字段仅保留为任务协议和历史回填状态。
const MODELS = [
  {model:'qwen-image-2.1',family:'Qwen2.1',name:'Qwen 2.1 图片生成',steps:20},
  {model:'minimax-image',family:'MiniMaxImage',name:'原生生图与编辑（MiniMax）',steps:6},
  {model:'krea2',family:'Krea2',name:'基础文生图（Krea2）',steps:8},
  {model:'zimage',family:'ZImage',name:'基础文生图（Z图像）',steps:20},
  {model:'moss',family:'MOSS',name:'基础生图与排版（MOSS）',steps:20},
];
const nativeValue = model => `__native__:${model}`;
const GROUPS = new Map([['Qwen2.1','Qwen 2.1'],['MiniMaxImage','H3 Image'],['Krea2','Krea2'],['MOSS','MOSS']]);

export function bindImageWorkflowSelector(select, model, steps,{onUseExample}={}){
  let workflows=[],defaultId='',allowed=null,lastKey='',loaded=false,pending=null,unresolved=null;
  const groups = new Map();
  const groupFor = row => groups.get(GROUPS.has(row.family)?row.family:'other');
  const native = value => MODELS.find(row=>nativeValue(row.model)===value);
  const permitted = row => !allowed||allowed.includes(row.family);
  const id = () => native(select.value)||select.value==='__legacy__'?'__legacy__':select.value||defaultId||'__legacy__';
  const workflow = () => workflows.find(row=>row.id===id());
  const picker=attachWorkflowPicker(select,{kind:'图片',onUseExample,resolve:value=>{
    const row=workflows.find(w=>w.id===(value||defaultId));
    if(row)return row;
    const base=native(value)||MODELS.find(permitted)||MODELS[0];
    return {...base,name:base.name,id:value};
  }});
  function addNative(row){
    const value=nativeValue(row.model);
    if(![...select.options].some(option=>option.value===value)){
      const option=new Option(row.name,value);option.title='直接使用此模型的基础生成流程';groupFor(row).append(option);
    }
    return value;
  }
  function choose(value,legacyModel=model.value){
    if(value==='__legacy__')value=nativeValue(legacyModel);
    const row=native(value);
    if(row&&permitted(row))value=addNative(row);
    select.value=[...select.options].some(option=>option.value===value)?value:'';
  }
  function restore(value,legacyModel=model.value,storedSteps){
    const selection=value??(legacyModel&&legacyModel!=='qwen-image-2.1'?nativeValue(legacyModel):'');
    pending={value:selection,model:legacyModel,steps:storedSteps};
    unresolved=null;
    if(loaded)choose(selection,legacyModel);
  }
  function update(data,{provisional=false}={}){
    const selection=pending||unresolved||{value:select.value,model:model.value};
    workflows=(data.workflows||[]).filter(row=>row.type==='图片');defaultId=data.defaults?.['图片']||'';allowed=data.allowed_families||null;
    const def=workflows.find(row=>row.id===defaultId);
    const fallback=MODELS.find(permitted)||MODELS[0];
    const first=new Option(`默认：${def?workflowChoiceLabel(def):fallback.name}`,'');
    first.disabled=Boolean(def&&!def.supported);first.title=def?.description||'使用默认图片工作流';select.replaceChildren(first);
    for(const [family,label] of [...GROUPS,['other','可选工作流']]){
      const group=document.createElement('optgroup');group.label=label;
      if(family==='other')group.dataset.collapsible='true';
      groups.set(family,group);select.append(group);
    }
    for(const row of workflows){
      const option=new Option(workflowChoiceLabel(row),row.id);
      option.disabled=!row.supported;option.title=row.description||row.name;groupFor(row).append(option);
    }
    // 兼容只提供原生模型的旧服务；已有对应工作流时不重复列出模型类型。
    for(const row of MODELS)if(permitted(row)&&!workflows.some(w=>w.family===row.family))addNative(row);
    loaded=true;choose(selection.value,selection.model);
    unresolved=provisional&&selection.value&&!native(selection.value)&&selection.value!=='__legacy__'&&select.value!==selection.value
      ?{...selection,steps:selection.steps??steps.value}:null;
    pending=!unresolved&&selection.steps!=null?selection:null;
  }
  function apply(reset=false){
    if(reset)unresolved=null;
    const w=workflow(),base=native(select.value)||MODELS.find(row=>row.family===w?.family)||MODELS.find(permitted)||MODELS[0];
    model.value=base.model;
    const key=`${w?.id||select.value||'default'}:${w?.steps??base.steps}`;
    steps.min=w?.recipe?4:1;steps.disabled=base.model==='minimax-image';
    if(steps.disabled)steps.value=6;
    else if(pending?.steps!=null&&!reset)steps.value=pending.steps;
    else if(reset||key!==lastKey)steps.value=w?.steps??base.steps;
    steps.title=w?'本次生成可修改步数；默认值和高级参数可在设置 → 工作流编辑中保存':'';
    select.title=w?.description||base.name;lastKey=key;pending=null;picker.refresh();
  }
  return {update,apply,restore,id,workflow,selection:()=>pending?.value??unresolved?.value??select.value};
}
