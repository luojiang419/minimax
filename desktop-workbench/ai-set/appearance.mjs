import {mountPanelWidths} from './panel-widths.mjs';
import './appearance.css';
export function mountAppearance({resize=()=>{},monitorChanged=()=>{},assistantChanged=()=>{}}={}){
  const root=document.documentElement,key='minimax.ai-set.layout.v1',media=matchMedia('(prefers-color-scheme: dark)');
  const monitorKey='minimax.ai-set.monitor-collapsed.v1';
  let monitorCollapsed=false;
  try{monitorCollapsed=localStorage.getItem(monitorKey)==='true';}catch{}
  let mode='system',followHost=false,tokens={},layout={timeline:false,inspector:false,assistant:false},cameraDesign=false;
  try{const saved=JSON.parse(localStorage.getItem(key)||'{}');for(const k of Object.keys(layout))layout[k]=saved[k]===true;}catch{}
  const panelWidths=mountPanelWidths({resize});
  function applyTheme(payload={}){
    if(payload.themeTokens)followHost=true;
    mode=['light','dark','pure-white','system'].includes(payload.mode)?payload.mode:['light','dark','pure-white','system'].includes(payload.theme)?payload.theme:mode;
    const theme=mode==='system'?(media.matches?'dark':'light'):mode;root.dataset.theme=theme;root.dataset.themeMode=mode;
    for(const name of Object.keys(tokens))root.style.removeProperty(name);tokens={};
    for(const [name,value]of Object.entries(payload.themeTokens||{})){if(/^--studio-[a-z-]+$/.test(name)&&typeof value==='string'&&value.length<400){tokens[name]=value;root.style.setProperty(name,value);}}
  }
  const heightKey='minimax.ai-set.timeline-height.v1';let preferredHeight=204,heightDrag=null;
  const resizer=document.createElement('div');resizer.id='timeline-resizer';resizer.tabIndex=0;resizer.setAttribute('role','separator');resizer.setAttribute('aria-orientation','horizontal');resizer.setAttribute('aria-label','调整时间轴高度');resizer.title='上下拖动调整时间轴高度';document.querySelector('#camera-track').before(resizer);
  function readHeight(){try{preferredHeight=Number(localStorage.getItem(heightKey))||204;}catch{}applyHeight();}
  function applyHeight(){const max=Math.max(140,innerHeight-380),value=Math.max(140,Math.min(max,preferredHeight));root.style.setProperty('--timeline-height',Math.round(value)+'px');resizer.setAttribute('aria-valuemin','140');resizer.setAttribute('aria-valuemax',String(max));resizer.setAttribute('aria-valuenow',String(Math.round(value)));requestAnimationFrame(()=>{const button=document.querySelector('[data-motion-height]');if(button)button.textContent=value>=260?'收起轨道':'展开轨道';resize();});}
  function setTimelineHeight(value,{save=true}={}){if(!Number.isFinite(value))return;preferredHeight=Math.round(Math.max(140,Math.min(Math.max(140,innerHeight-380),value)));applyHeight();if(save)try{localStorage.setItem(heightKey,String(preferredHeight));}catch{}}
  function heightDown(event){if(event.button!==0)return;event.preventDefault();resizer.focus({preventScroll:true});heightDrag={id:event.pointerId,y:event.clientY,height:document.querySelector('#camera-track').getBoundingClientRect().height,previous:preferredHeight};resizer.setPointerCapture(event.pointerId);root.classList.add('timeline-resizing');window.getSelection()?.removeAllRanges();}
  function heightMove(event){if(heightDrag?.id!==event.pointerId)return;event.preventDefault();setTimelineHeight(heightDrag.height+heightDrag.y-event.clientY,{save:false});}
  function heightUp(event){if(heightDrag?.id!==event.pointerId)return;heightDrag=null;root.classList.remove('timeline-resizing');setTimelineHeight(preferredHeight);if(resizer.hasPointerCapture(event.pointerId))resizer.releasePointerCapture(event.pointerId);}
  function cancelHeight(){if(!heightDrag)return;preferredHeight=heightDrag.previous;heightDrag=null;root.classList.remove('timeline-resizing');applyHeight();}
  function heightKeydown(event){if(event.key==='Escape'&&heightDrag){event.preventDefault();cancelHeight();return;}if(event.target!==resizer)return;if(['ArrowUp','ArrowDown','Home'].includes(event.key)){event.preventDefault();setTimelineHeight(event.key==='Home'?204:preferredHeight+(event.key==='ArrowUp'?16:-16));}}
  resizer.addEventListener('pointerdown',heightDown);resizer.addEventListener('pointercancel',cancelHeight);resizer.addEventListener('lostpointercapture',cancelHeight);window.addEventListener('pointermove',heightMove);window.addEventListener('pointerup',heightUp);window.addEventListener('blur',cancelHeight);window.addEventListener('resize',applyHeight);document.addEventListener('keydown',heightKeydown);readHeight();
  const toolsKey='minimax.ai-set.tools-collapsed.v1',toolsButton=document.querySelector('[data-action="toggle-tools"]');let toolsCollapsed=false;
  function updateTools(){root.dataset.toolsCollapsed=String(toolsCollapsed);document.querySelector('#ai-set-stage-tools').hidden=toolsCollapsed;document.querySelector('#placement-hint').hidden=toolsCollapsed;const label=toolsCollapsed?'展开片场工具':'收起片场工具';toolsButton.setAttribute('aria-expanded',String(!toolsCollapsed));toolsButton.setAttribute('aria-label',label);toolsButton.title=label;}
  function readTools(){try{toolsCollapsed=localStorage.getItem(toolsKey)==='true';}catch{}updateTools();}
  function setTools(value,{save=true}={}){toolsCollapsed=value;if(save)try{localStorage.setItem(toolsKey,String(toolsCollapsed));}catch{}updateTools();}
  function toggleTools(){setTools(!toolsCollapsed);}
  function toolsKeydown(event){if(event.code==='Space'){event.preventDefault();event.stopPropagation();if(!event.repeat)toolsButton.click();}}
  toolsButton.addEventListener('keydown',toolsKeydown);readTools();
  function updateMonitor(){
    root.dataset.monitorCollapsed=String(monitorCollapsed);
    document.querySelector('#ai-set-camera-monitor').hidden=monitorCollapsed;
    document.querySelector('#ai-set-monitor-launcher').hidden=!monitorCollapsed;
    document.querySelectorAll('[data-action="toggle-monitor"]').forEach(e=>e.setAttribute('aria-expanded',String(!monitorCollapsed)));
    monitorChanged(monitorCollapsed);
  }
  function setMonitor(value,{save=true}={}){
    monitorCollapsed=value;
    if(save)try{localStorage.setItem(monitorKey,String(monitorCollapsed));}catch{}
    updateMonitor();
  }
  function toggleMonitor(){
    setMonitor(!monitorCollapsed);
    document.querySelector(monitorCollapsed?'#ai-set-monitor-launcher':'.monitor-minimize').focus({preventScroll:true});
  }
  function updateLayout(){
    for(const name of Object.keys(layout)){const collapsed=name==='inspector'&&cameraDesign?false:layout[name];root.dataset[name+'Collapsed']=String(collapsed);document.querySelectorAll(`[data-action="toggle-${name}"]`).forEach(e=>{e.setAttribute('aria-expanded',String(!collapsed));if(name!=='assistant')e.textContent=(collapsed?'展开':'收起')+(name==='timeline'?'时间轴':'右侧面板');if(name==='inspector')e.disabled=cameraDesign;});}
    document.querySelector('#ai-assistant-panel').hidden=layout.assistant;document.querySelector('#ai-assistant-launcher').hidden=!layout.assistant;panelWidths.apply();assistantChanged();
    requestAnimationFrame(resize);
  }
  function setCollapsed(name,value,{save=true}={}){if(!Object.hasOwn(layout,name))return;layout[name]=value;if(save)try{localStorage.setItem(key,JSON.stringify(layout));}catch{}updateLayout();}
  function toggle(name){setCollapsed(name,!layout[name]);if(name==='assistant'){const input=document.querySelector('#instruction');(layout.assistant?document.querySelector('#ai-assistant-launcher'):input.disabled?document.querySelector('[data-action=ai-settings]'):input).focus({preventScroll:true});}}
  function systemChanged(){if(!followHost&&mode==='system')applyTheme({mode});}
  function storage(e){if(e.storageArea===localStorage&&(e.key===toolsKey||e.key===null))readTools();if(e.storageArea===localStorage&&(e.key===heightKey||e.key===null))readHeight();if(e.storageArea===localStorage&&(e.key===monitorKey||e.key===null)){try{monitorCollapsed=localStorage.getItem(monitorKey)==='true';}catch{}updateMonitor();}if(!followHost&&(e.key==='studio_theme'||e.key==='canvas_theme'))applyTheme({mode:e.newValue||'system'});}
  let savedMode='system';try{savedMode=localStorage.getItem('studio_theme')||localStorage.getItem('canvas_theme')||'system';}catch{}
  applyTheme({mode:savedMode});updateLayout();updateMonitor();media.addEventListener('change',systemChanged);window.addEventListener('storage',storage);
  return {applyTheme,toggle,toggleMonitor,toggleTools,setCollapsed,setMonitor,setTools,setTimelineHeight,setPanelWidth:panelWidths.set,updateLayout,setCameraDesign(value){cameraDesign=value;updateLayout();},dispose(){toolsButton.removeEventListener('keydown',toolsKeydown);panelWidths.dispose();cancelHeight();resizer.remove();window.removeEventListener('pointermove',heightMove);window.removeEventListener('pointerup',heightUp);window.removeEventListener('blur',cancelHeight);window.removeEventListener('resize',applyHeight);document.removeEventListener('keydown',heightKeydown);media.removeEventListener('change',systemChanged);window.removeEventListener('storage',storage);}};
}
