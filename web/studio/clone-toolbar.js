// 顶栏通过消息控制克隆iframe，兼容桌面HTTP服务与远程算力节点。
const modes=[['simple','角色替换'],['advanced','多角色替换'],['object','局部编辑'],['face','人脸修复'],['color','色彩修复']];

export function mountCloneHeader(slot,frame,state){
  if(!slot||!frame?.contentWindow||!state.legacy&&!modes.some(([mode])=>mode===state.mode))return;
  if(!document.querySelector('link[data-clone-header-style]')){
    const link=document.createElement('link');link.rel='stylesheet';link.href=new URL('./clone-toolbar.css',import.meta.url).href;link.dataset.cloneHeaderStyle='';document.head.append(link);
  }
  let toolbar=slot.querySelector('.clone-header-toolbar');
  if(toolbar&&toolbar.dataset.legacy!==String(Boolean(state.legacy))){toolbar.remove();toolbar=null;}
  if(!toolbar){
    if(!state.legacy)slot.querySelectorAll('[data-ie-scope="clone"]').forEach(old=>old.remove());
    toolbar=document.createElement('nav');toolbar.className='clone-header-toolbar';toolbar.dataset.ieScope='clone';toolbar.dataset.legacy=String(Boolean(state.legacy));toolbar.setAttribute('aria-label','克隆模式');
    if(state.legacy){const button=document.createElement('button');button.type='button';button.className='clone-legacy-entry';button.textContent='新版克隆';button.onclick=()=>frame.contentWindow.postMessage({type:'openjutsu-open-new'},'*');toolbar.append(button);}
    else {for(const [mode,label] of modes){const button=document.createElement('button');button.type='button';button.dataset.cloneMode=mode;button.textContent=label;button.onclick=()=>frame.contentWindow.postMessage({type:'openjutsu-set-mode',mode},'*');toolbar.append(button);}
    const legacy=document.createElement('button');legacy.type='button';legacy.className='clone-legacy-entry';legacy.textContent='云端克隆 / 旧任务';legacy.onclick=()=>frame.contentWindow.postMessage({type:'openjutsu-open-legacy'},'*');toolbar.append(legacy);
    }
    slot.append(toolbar);
  }
  for(const button of toolbar.querySelectorAll('[data-clone-mode]')){const active=button.dataset.cloneMode===state.mode;button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));}
  frame.contentWindow.postMessage({type:'openjutsu-toolbar-mounted'},'*');
}
