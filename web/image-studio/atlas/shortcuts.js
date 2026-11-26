/* 重构视界复用全局快捷键配置，派发到原有工具栏按钮。 */
(() => {
  'use strict';
  const registry=window.ShortcutActions;
  if(!registry)return;
  const buttons={
    'atlas.manualSelect':'cutBtn',
    'atlas.toggleMask':'maskBtn',
    'atlas.toggleLabels':'labelBtn',
    'atlas.toggleOutput':'cleanBtn',
    'atlas.recognize':'scanBtn',
  };
  const titles=new Map(Object.values(buttons).map(id=>{const button=document.getElementById(id);return [id,button?.getAttribute('aria-label')||button?.getAttribute('title')||button?.textContent.trim()||''];}));
  let overrides={},revision=0;
  function apply(value,{persist=true}={}){
    overrides=registry.sanitizeOverrides(value);revision++;
    if(persist){try{window.minimaxAtlasStorage.setItem(registry.storageKey,JSON.stringify(overrides));}catch{}}
    const bindings=registry.resolvedBindings(overrides);
    for(const [action,id] of Object.entries(buttons)){
      const button=document.getElementById(id);if(!button)continue;
      button.title=titles.get(id)+(bindings[action]?`（${bindings[action]}）`:'');
      const badge=button.querySelector('kbd');if(badge){badge.textContent=bindings[action]||'';badge.hidden=!bindings[action];}
      if(bindings[action])button.setAttribute('aria-keyshortcuts',bindings[action].replace('Ctrl','Control').replace('Space','Spacebar'));
      else button.removeAttribute('aria-keyshortcuts');
    }
  }
  async function load(){
    const before=revision;
    try{
      const response=await window.ShiyinAppSettings.get();
      if(!response.ok)return;
      const data=await response.json();if(before===revision)apply(data.shortcut_bindings||{});
    }catch{}
  }
  function editable(target){return Boolean(target?.closest?.('input,textarea,select,[contenteditable]:not([contenteditable="false"]),[role="textbox"]'));}
  function active(){
    if(document.hidden)return false;
    try{
      const frame=window.frameElement;
      if(frame&&(frame.dataset.routeActive==='0'||!frame.getClientRects().length))return false;
    }catch{}
    return true;
  }
  function keydown(event){
    if(event.defaultPrevented||event.repeat||event.isComposing||event.keyCode===229||!active())return;
    if(editable(event.target)||editable(document.activeElement))return;
    if(document.querySelector('dialog[open],.modal.show,.atlas-queue-preview.show')||document.getElementById('canvasArea')?.classList.contains('atlas-version-mode'))return;
    const action=registry.findAction(event,'atlas',overrides),button=action&&document.getElementById(buttons[action.id]);
    if(!button||button.disabled||button.getAttribute('aria-disabled')==='true'||!button.getClientRects().length)return;
    event.preventDefault();event.stopImmediatePropagation();button.click();
  }
  try{apply(JSON.parse(window.minimaxAtlasStorage.getItem(registry.storageKey)||'{}'),{persist:false});}catch{apply({},{persist:false});}
  window.addEventListener('keydown',keydown,true);
  window.addEventListener('storage',event=>{if(event.key===registry.storageKey){try{apply(JSON.parse(event.newValue||'{}'),{persist:false});}catch{}}});
  window.addEventListener('message',event=>{
    if(event.origin!==location.origin)return;
    if(event.data?.type==='shortcut-bindings:changed')apply(event.data.bindings||{});
    if(event.data?.type==='studio-route-active'&&event.data.active)void load();
  });
  let channel=null,host=null;
  try{channel=new BroadcastChannel(registry.channelName);channel.onmessage=event=>{if(event.data?.type==='shortcut-bindings:changed')apply(event.data.bindings||{});};}catch{}
  try{if(window.parent!==window&&window.parent.location.origin===location.origin){host=window.parent;host.addEventListener('keydown',keydown,true);}}catch{}
  window.addEventListener('focus',()=>void load());
  window.addEventListener('pagehide',()=>{host?.removeEventListener('keydown',keydown,true);channel?.close();},{once:true});
  void load();
})();
