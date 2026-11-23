// 顶栏通过消息控制克隆iframe，兼容桌面HTTP服务与远程算力节点。
const modes=[['simple','角色替换'],['advanced','多角色替换'],['object','局部编辑'],['face','人脸修复'],['color','色彩修复']];

export function mountCloneHeader(slot,frame,state){
  if(!slot||!frame?.contentWindow||!state.legacy&&!modes.some(([mode])=>mode===state.mode))return;
  if(!document.querySelector('link[data-clone-header-style]')){
    const link=document.createElement('link');link.rel='stylesheet';link.href=new URL('./clone-toolbar.css',import.meta.url).href;link.dataset.cloneHeaderStyle='';document.head.append(link);
  }
  if(!state.legacy)slot.querySelectorAll('.ie-page-toolbar[data-ie-scope="clone"]').forEach(toolbar=>toolbar.remove());
  let toolbar=slot.querySelector('.clone-header-toolbar');
  if(toolbar&&toolbar.dataset.legacy!==String(Boolean(state.legacy))){toolbar.remove();toolbar=null;}
  if(!toolbar){
    toolbar=document.createElement('nav');toolbar.className='clone-header-toolbar'+(state.legacy?' ie-page-toolbar':'');toolbar.dataset.ieScope='clone';toolbar.dataset.legacy=String(Boolean(state.legacy));toolbar.setAttribute('aria-label','克隆模式');
    for(const [value,label] of [['classic','经典克隆'],['smart','智能克隆'],['advanced','进阶编辑']]){
      if(window.MinimaxCloudPortal&&value==='smart')continue;
      const button=document.createElement('button');button.type='button';button.dataset.cloneCenterMode=value;button.textContent=label;
      if(state.legacy&&value!=='smart')button.dataset.ieMode=value==='advanced'?'segments':'single';
      button.onclick=()=>{if(button.getAttribute('aria-pressed')==='true')return;frame.contentWindow.postMessage({type:value==='advanced'?'clone-open-advanced':value==='classic'?(state.legacy?'clone-open-single':'openjutsu-open-legacy'):'openjutsu-open-new'},'*');};toolbar.append(button);
    }
    if(state.legacy){const button=document.createElement('button');button.type='button';button.className='ie-recent-batch';button.textContent='分段任务';button.onclick=()=>frame.contentWindow.postMessage({type:'clone-open-batch'},'*');toolbar.append(button);}
    if(!state.legacy&&!state.inline){for(const [mode,label] of modes){const button=document.createElement('button');button.type='button';button.dataset.cloneMode=mode;button.textContent=label;button.onclick=()=>frame.contentWindow.postMessage({type:'openjutsu-set-mode',mode},'*');toolbar.append(button);}
    }
    slot.append(toolbar);
  }
  const selected=state.legacy?(state.advanced?'advanced':'classic'):'smart';
  const recent=toolbar.querySelector('.ie-recent-batch');if(recent)recent.hidden=!state.recentBatch;
  for(const button of toolbar.querySelectorAll('[data-clone-center-mode]')){const active=button.dataset.cloneCenterMode===selected;button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));}
  for(const button of toolbar.querySelectorAll('[data-clone-mode]')){const active=button.dataset.cloneMode===state.mode;button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));}
  frame.contentWindow.postMessage({type:'openjutsu-toolbar-mounted'},'*');
}
