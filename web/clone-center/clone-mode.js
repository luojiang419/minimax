// 选择保存在创作页所属源，兼容桌面HTTP、算力节点和版本化Web资源。
export const CLONE_MODE_KEY='minimax.clone-center.mode.v1';
const entries={classic:'legacy.html',smart:'index.html'};
for(const type of ['pageswap','pagereveal'])window.addEventListener(type,event=>{
  const transition=event.viewTransition;
  if(transition)for(const key of ['ready','finished','updateCallbackDone'])transition[key]?.catch(()=>{});
});
let saveBeforeLeave;
export function setCloneModeSaver(save){saveBeforeLeave=save;}
export function cloneModeUrl(mode){
  const url=new URL(entries[mode],location.href);url.search=location.search;
  url.searchParams.set('cloneMode',mode);url.searchParams.delete('openjutsu');
  return url;
}
export async function openCloneMode(mode,{remember=true,replace=false,advanced=false,single=false}={}){
  if(window.MinimaxCloudPortal&&mode==='smart')mode='classic';
  if(!Object.hasOwn(entries,mode))return;
  try{await saveBeforeLeave?.();}catch(error){window.dispatchEvent(new CustomEvent('clone-mode-save-error',{detail:error}));return;}
  if(remember)try{localStorage.setItem(CLONE_MODE_KEY,mode);}catch{}
  if(advanced)try{localStorage.setItem('minimax.editor-mode.v1.clone','advanced');}catch{}
  if(single)try{localStorage.setItem('minimax.editor-mode.v1.clone','simple');}catch{}
  const url=cloneModeUrl(mode);
  replace?location.replace(url.href):location.assign(url.href);
}
export function mountCloneMode(mode){
  if(!document.querySelector('link[data-clone-navigation]')){
    const link=document.createElement('link');link.rel='stylesheet';link.href=new URL('./legacy-navigation.css',import.meta.url).href;link.dataset.cloneNavigation='';document.head.append(link);
  }
  const nav=document.createElement('nav');nav.className='clone-mode-switch';nav.setAttribute('aria-label','克隆中心模式');
  for(const [value,label] of [['classic','经典克隆'],['smart','智能克隆'],['advanced','进阶编辑']]){
    if(window.MinimaxCloudPortal&&value==='smart')continue;
    const button=document.createElement('button');button.type='button';button.textContent=label;button.dataset.cloneCenterMode=value;button.setAttribute('aria-pressed',String(value===mode));
    button.title=value==='classic'?'旧版克隆中心，支持单段和分段编辑':'新版克隆中心，支持角色替换、画笔蒙版等工具';
    button.onclick=()=>{if(mode==='classic'&&value!=='smart')window.dispatchEvent(new CustomEvent('clone-mode-select-editor',{detail:value==='advanced'}));else if(value!==mode)openCloneMode(value==='advanced'?'classic':value,{advanced:value==='advanced',single:value==='classic'});};nav.append(button);
  }
  const select=advanced=>{const selected=mode==='smart'?'smart':advanced?'advanced':'classic';for(const button of nav.children)button.setAttribute('aria-pressed',String(button.dataset.cloneCenterMode===selected));};
  let advanced=false;try{advanced=localStorage.getItem('minimax.editor-mode.v1.clone')==='advanced';}catch{}
  select(advanced);window.addEventListener('clone-editor-mode-change',event=>select(event.detail===true));
  document.querySelector('#assetsPanel .panelhead')?.append(nav);
  return nav;
}
