/* Atlas 正式画布交互与公共侧栏。 */
(() => {
  'use strict';
  const q=s=>document.querySelector(s),host=window.atlasLocalHost;
  if(!host)return;
  const ds={pinned:false,get paint(){return window.AtlasLayers?.isPainting()||false;}};
  const art=q('#artboard'),area=q('#canvasArea'),editor=q('#atlasLocalPanel');
  // 首次进入不铺满标定色块，仍可通过原遮罩菜单手动开启。
  state.maskMode='off';refreshMaskPreview();
  let editorHeight=148,editorManual=false,editorSlot='',editorReflow=0;
  editor.classList.add('atlas-region-editor');
  function editorSize(){
    const bounds=area.getBoundingClientRect(),width=Math.max(180,Math.min(320,bounds.width-96));editor.style.setProperty('--atlas-editor-width',width+'px');
    // 窄编辑器的操作栏会换行，按固定内容实际高度留位，避免生成/保存按钮被裁掉。
    const fixed=editor.hidden?0:[...editor.children].filter(el=>el.id!=='atlasLocalParameters'&&getComputedStyle(el).display!=='none').reduce((height,el)=>{const style=getComputedStyle(el);return height+el.getBoundingClientRect().height+(parseFloat(style.marginTop)||0)+(parseFloat(style.marginBottom)||0);},22);
    const minimum=Math.max(q('#atlasLocalRefs').children.length?184:144,Math.ceil(fixed)+(q('#atlasLocalParameters').hidden?0:70)),maxHeight=Math.max(minimum,Math.min(360,(bounds.height-102)*.48));
    editor.style.setProperty('--atlas-editor-max-height',maxHeight+'px');return{width,height:editor.hidden?Math.min(editorHeight,maxHeight):editor.getBoundingClientRect().height};
  }
  function placeEditorBelow(){
    if(editor.hidden||editorManual)return;const slot=slots[state.selected];if(!slot)return;
    const bounds=area.getBoundingClientRect(),board=art.getBoundingClientRect(),size=editorSize(),scale=board.width/canvas.width;
    const center=board.left+(slot.x+slot.w/2)*scale,bottom=board.top+(slot.y+slot.h)*scale;
    const left=Math.max(bounds.left+12,Math.min(bounds.right-size.width-68,center-size.width/2)),top=Math.max(8,Math.min(innerHeight-size.height-12,Math.max(bounds.top+12,Math.min(bounds.bottom-size.height-58,bottom+16))));
    if(Math.abs((parseFloat(editor.style.left)||0)-left)>.1)editor.style.left=left+'px';if(Math.abs((parseFloat(editor.style.top)||0)-top)>.1)editor.style.top=top+'px';
  }
  function reflowEditor(){cancelAnimationFrame(editorReflow);editorReflow=requestAnimationFrame(()=>{if(editor.hidden){editorManual=false;return;}const height=editorSize().height,changed=Math.abs(height-editorHeight)>4;editorHeight=height;if(changed&&focusActive&&!editorManual)fitSlotFromCard(state.selected);placeEditorBelow();});}
  editor.querySelector('header').addEventListener('pointerdown',e=>{if(e.button===0&&!e.target.closest('button'))editorManual=true;});
  new ResizeObserver(reflowEditor).observe(editor);new MutationObserver(reflowEditor).observe(editor,{attributes:true,attributeFilter:['hidden'],childList:true,subtree:true,characterData:true});
  const workspace=q('#workspace'),inspector=q('.inspector');inspector.id='atlasInspector';
  const sidebar=document.createElement('aside');sidebar.id='atlasSharedSidebar';sidebar.className='panel';sidebar.setAttribute('aria-label','编辑工具侧栏');sidebar.innerHTML='<section id="atlasSidebarBody" hidden><header id="atlasSidebarHeader"><b id="atlasSidebarTitle"></b><div><button id="atlasSidebarPin" class="icon-btn" type="button" aria-label="固定侧栏" aria-pressed="false" title="固定侧栏">固定 ♧</button></div></header><div id="atlasSidebarContent"></div></section><nav id="atlasSidebarRail" aria-label="右侧工具"></nav>';workspace.append(sidebar);workspace.classList.add('atlas-shared-sidebar');
  const sidebarBody=q('#atlasSidebarBody'),sidebarContent=q('#atlasSidebarContent'),sidebarRail=q('#atlasSidebarRail');let sidebarView=null,sidebarManuallyCollapsed=false;
  const slotPanel=q('.slot-panel');slotPanel.id='atlasSlotsPane';sidebarContent.append(slotPanel);slotPanel.hidden=true;inspector.hidden=true;inspector.inert=true;inspector.setAttribute('aria-hidden','true');inspector.style.display='none';inspector.dataset.retired='true';
  const slotsToggle=document.createElement('button');slotsToggle.id='atlasSlotsHandle';slotsToggle.className='atlas-layers-handle';slotsToggle.type='button';slotsToggle.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/></svg><small>槽位</small><b id="atlasSlotsCount">0</b>';sidebarRail.append(slotsToggle);
  const sidebarClose=document.createElement('button');sidebarClose.id='atlasSidebarClose';sidebarClose.className='icon-btn';sidebarClose.type='button';sidebarClose.textContent='收起 ›';sidebarClose.setAttribute('aria-label','收起右侧面板');q('#atlasSidebarHeader>div').append(sidebarClose);
  sidebarClose.onclick=()=>{const button=sidebarButtons[sidebarView];setSidebar(null,{manual:true});button?.focus();};
  sidebarClose.addEventListener('keydown',e=>{if(e.code==='Space')e.stopPropagation();});
  function fitSlotFromCard(index){
    const slot=slots[index];if(!slot||!state.fitWidth||!slot.w||!slot.h)return;
    const bounds=area.getBoundingClientRect(),right=bounds.right-32;
    const left=bounds.left+32,top=bounds.top+44,bottom=bounds.bottom-58;
    const width=Math.max(1,right-left),height=Math.max(1,bottom-top),reserve=editorSize().height+16,scale=Math.min(8,width/slot.w,Math.max(40,height-reserve)/slot.h)*.92;
    const centerY=top+(height-(slot.h*scale+reserve))/2+slot.h*scale/2;
    animateView({zoom:scale*canvas.width/state.fitWidth,panX:left+width/2-(bounds.left+bounds.width/2)-(slot.x+slot.w/2-canvas.width/2)*scale,panY:centerY-(bounds.top+bounds.height/2)-(slot.y+slot.h/2-canvas.height/2)*scale});
  }
  const focusVeil=document.createElement('div');focusVeil.id='atlasFocusVeil';focusVeil.setAttribute('aria-hidden','true');focusVeil.innerHTML='<i class="focus-piece"></i>'.repeat(8);area.append(focusVeil);
  const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
  let focusActive=false,focusRect=null,viewMotion=null,viewFrame=0,focusPointer=null,focusExiting=false,focusExitTimer=0,blankPointer=null;
  function bezierEase(progress){if(progress<=0||progress>=1)return progress;let lo=0,hi=1;for(let n=0;n<16;n++){const t=(lo+hi)/2,x=3*(1-t)*(1-t)*t*.22+3*(1-t)*t*t*.36+t*t*t;if(x<progress)lo=t;else hi=t;}return 1-(1-(lo+hi)/2)**3;}
  function updateFocusAperture(){
    const slot=slots[state.selected];if((!focusActive&&!focusExiting)||!slot)return;
    const bounds=area.getBoundingClientRect(),board=art.getBoundingClientRect(),scale=board.width/canvas.width;
    const target={left:board.left-bounds.left+slot.x*scale-8,top:board.top-bounds.top+slot.y*scale-8,right:board.left-bounds.left+(slot.x+slot.w)*scale+8,bottom:board.top-bounds.top+(slot.y+slot.h)*scale+8};
    if(viewMotion?.holeFrom){const t=viewMotion.progress;for(const key of Object.keys(target))target[key]=viewMotion.holeFrom[key]+(target[key]-viewMotion.holeFrom[key])*t;}
    const clamp=(v,max)=>Math.max(0,Math.min(max,v));target.left=clamp(target.left,bounds.width);target.right=clamp(target.right,bounds.width);target.top=clamp(target.top,bounds.height);target.bottom=clamp(target.bottom,bounds.height);
    focusRect=target;const {left,top,right,bottom}=target;
    // 四边保留真实空洞，四角单独裁切，避免整层背景滤镜模糊选中图像。
    const radius=Math.min((parseFloat(getComputedStyle(area).getPropertyValue('--atlas-slot-radius'))||12)+8,(right-left)/2,(bottom-top)/2);
    const pieces=[[0,0,bounds.width,top],[0,bottom,bounds.width,bounds.height-bottom],[0,top,left,bottom-top],[right,top,bounds.width-right,bottom-top],
      [left,top,radius,radius],[right-radius,top,radius,radius],[left,bottom-radius,radius,radius],[right-radius,bottom-radius,radius,radius]];
    const r=radius,clips=[`M0 0H${r}A${r} ${r} 0 0 0 0 ${r}Z`,`M0 0H${r}V${r}A${r} ${r} 0 0 0 0 0Z`,
      `M0 0A${r} ${r} 0 0 0 ${r} ${r}H0Z`,`M${r} 0V${r}H0A${r} ${r} 0 0 0 ${r} 0Z`];
    [...focusVeil.children].forEach((piece,index)=>{const [x,y,w,h]=pieces[index];piece.style.cssText=`left:${x}px;top:${y}px;width:${w}px;height:${h}px;clip-path:${index<4?'none':`path('${clips[index-4]}')`}`;});
  }
  const originalApplyView=applyView;applyView=function(){
    if(viewMotion){
      // 动画中只同步视图和标定层；隐藏的逐框菜单在结束后统一定位。
      const viewport=q('#canvasViewport'),width=state.fitWidth*state.zoom,layoutWidth=Math.min(width,canvas.width);viewport.style.width=layoutWidth+'px';viewport.style.transform=`translate(${state.panX}px,${state.panY}px) scale(${width/layoutWidth})`;q('#zoomResetBtn').textContent=Math.round(width/canvas.width*100)+'%';
      const bounds=area.getBoundingClientRect(),board=art.getBoundingClientRect(),annotations=q('#annotationLayer');annotations.style.left=board.left-bounds.left+'px';annotations.style.top=board.top-bounds.top+'px';annotations.style.width=board.width+'px';annotations.style.height=board.height+'px';
    }else originalApplyView();updateFocusAperture();placeEditorBelow();
  };
  const originalSyncSlotPosition=syncSlotPosition;syncSlotPosition=function(index){originalSyncSlotPosition(index);updateFocusAperture();placeEditorBelow();};
  function stopViewMotion(){cancelAnimationFrame(viewFrame);viewFrame=0;const moving=!!viewMotion;viewMotion=null;area.dataset.atlasViewMoving='false';if(moving){originalApplyView();updateFocusAperture();}}
  function cancelFocusExit(){clearTimeout(focusExitTimer);focusExiting=false;editor.classList.remove('atlas-focus-exiting');}
  function clearVisualFocus(){cancelFocusExit();stopViewMotion();focusActive=false;area.classList.remove('atlas-focus-active');}
  function enableVisualFocus(){cancelFocusExit();focusActive=true;area.classList.add('atlas-focus-active');updateFocusAperture();}
  function animateView(target,{focusing=true}={}){
    const holeFrom=focusRect?{...focusRect}:null;stopViewMotion();if(focusing){cancelFocusExit();enableVisualFocus();}else{focusExiting=true;focusActive=false;area.classList.remove('atlas-focus-active');}
    const from={zoom:state.zoom,panX:state.panX,panY:state.panY},duration=reducedMotion.matches?0:580,start=performance.now();
    const motion={holeFrom,progress:0};viewMotion=motion;area.dataset.atlasViewMoving='true';
    const tick=now=>{if(viewMotion!==motion)return;const t=duration?Math.min(1,(now-start)/duration):1,ease=bezierEase(t);motion.progress=ease;for(const k of ['zoom','panX','panY'])state[k]=from[k]+(target[k]-from[k])*ease;applyView();if(t<1)viewFrame=requestAnimationFrame(tick);else{stopViewMotion();updateFocusAperture();}};
    if(duration)viewFrame=requestAnimationFrame(tick);else tick(start);
  }
  function exitVisualFocus(){
    if(!focusActive)return;stopViewMotion();const previous={width:state.fitWidth*state.zoom,panX:state.panX,panY:state.panY};
    fitView(false);state.zoom=previous.width/state.fitWidth;state.panX=previous.panX;state.panY=previous.panY;applyView();animateView({zoom:1,panX:0,panY:0},{focusing:false});
    if(!editor.hidden)editor.classList.add('atlas-focus-exiting');
    focusExitTimer=setTimeout(()=>{if(!focusExiting)return;focusExiting=false;window.atlasLocalEditor?.close();editor.classList.remove('atlas-focus-exiting');},reducedMotion.matches?0:580);
  }
  // 卡片与画布选择共用聚焦视图，避免先瞬移再缓动。
  focusSlotFromCard=function(index){const slot=slots[index];if(!slot)return;if(state.cutMode)setCutMode(false);if(state.clean||art.classList.contains('clean')){state.clean=false;art.classList.remove('clean');q('#cleanBtn').classList.remove('active');q('#canvasNote').style.display='block';}if(!state.showLabels){state.showLabels=true;q('#labelBtn').classList.add('active');}select(index,false);fitSlotFromCard(index);};
  area.addEventListener('wheel',e=>{if(!e.target.closest('.atlas-layers-dock,.atlas-queue-dock,.atlas-queue-preview'))stopViewMotion();},true);
  document.addEventListener('pointerdown',e=>{const hot=e.target.closest('.hotspot');if(hot&&e.button===0&&!isCanvasPanGesture(e)&&!state.cutMode&&!e.target.closest('button,.resize-handle')){focusPointer={index:Number(hot.dataset.index),x:e.clientX,y:e.clientY,moved:false};enableVisualFocus();}else focusPointer=null;if(!focusExiting&&e.target.closest('#canvasArea')&&!e.target.closest('.atlas-layers-dock,.atlas-queue-dock,.atlas-queue-preview'))stopViewMotion();},true);
  document.addEventListener('pointermove',e=>{if(focusPointer&&Math.hypot(e.clientX-focusPointer.x,e.clientY-focusPointer.y)>4)focusPointer.moved=true;},true);
  // 原画布在pointerup重建标定节点，不能依赖旧节点之后还会发出click。
  document.addEventListener('pointerup',()=>{const point=focusPointer;focusPointer=null;if(point&&!point.moved)requestAnimationFrame(()=>fitSlotFromCard(point.index));},true);
  document.addEventListener('pointercancel',()=>{focusPointer=null;},true);
  area.addEventListener('keydown',e=>{const hot=e.target.closest('.hotspot');if(hot&&e.target===hot&&['Enter',' '].includes(e.key))fitSlotFromCard(Number(hot.dataset.index));});
  q('#fitViewBtn').addEventListener('click',e=>{if(!focusActive)return;e.preventDefault();e.stopImmediatePropagation();exitVisualFocus();},true);
  // window捕获先于原队列的document捕获，避免Escape被旧面板截断。
  window.addEventListener('keydown',e=>{if(e.key!=='Escape'||area.classList.contains('atlas-version-mode'))return;if(focusActive){e.preventDefault();exitVisualFocus();}if(sidebarView&&!document.querySelector('.modal.show,dialog[open],.atlas-queue-preview.show')){e.preventDefault();e.stopImmediatePropagation();}},true);
  for(const id of ['cleanBtn','cutBtn','layoutLeftBtn','layoutBottomBtn'])q('#'+id).addEventListener('click',clearVisualFocus,true);
  const dock=q('#atlasLayersDock');sidebarContent.append(dock);
  function open(){setSidebar('layers');}
  const queueDock=q('.atlas-queue-dock'),queueHandle=q('.atlas-queue-handle'),queuePreview=q('.atlas-queue-preview');
  const compareVersions=queueDock.querySelector('.atlas-queue-compare');compareVersions.hidden=true;q('#atlasSidebarTitle').after(compareVersions);
  const clearVersions=queueDock.querySelector('.atlas-queue-clear');clearVersions.hidden=true;q('#atlasSidebarHeader>div').prepend(clearVersions);
  queueHandle.classList.add('atlas-layers-handle');queueHandle.querySelector('.atlas-queue-symbol').innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="3" width="12" height="14" rx="2"/><path d="M16 17v4H4V7h4M11 7h6M11 10h6M11 13h4"/></svg>';
  const versionLabel=document.createElement('small');versionLabel.innerHTML='生成<br>版本';queueHandle.querySelector('.atlas-queue-symbol').after(versionLabel);
  queueDock.setAttribute('aria-label','生成版本面板');queueDock.querySelector('.atlas-queue-head b').textContent='生成版本';
  // 原组件刷新任务时仍会写入旧名称，只同步标签，保留原计数节点与任务闭包。
  new MutationObserver(()=>{const label=queueHandle.getAttribute('aria-label')||'';if(label.includes('生成队列'))queueHandle.setAttribute('aria-label',label.replaceAll('生成队列','生成版本'));}).observe(queueHandle,{attributes:true,attributeFilter:['aria-label']});
  const layerHandle=q('#atlasLayersHandle'),sidebarButtons={slots:slotsToggle,layers:layerHandle,queue:queueHandle},sidebarPanes={slots:slotPanel,queue:queueDock,layers:dock};
  sidebarContent.append(queueDock);queueDock.append(queuePreview);sidebarRail.append(layerHandle,queueHandle);
  const sidebarTitles={slots:'编号槽位',queue:'生成版本',layers:'图层'};
  const updateSlotCount=()=>{const count=Object.keys(state.files).length;q('#atlasSlotsCount').textContent=count+'/'+slots.length;};
  new MutationObserver(updateSlotCount).observe(q('#slotList'),{childList:true,subtree:true,attributes:true,attributeFilter:['class']});updateSlotCount();
  for(const [view,button] of Object.entries(sidebarButtons)){
    button.title=sidebarTitles[view];button.setAttribute('aria-controls',sidebarPanes[view].id);button.setAttribute('aria-label',sidebarTitles[view]);
    button.addEventListener('click',e=>{e.preventDefault();e.stopImmediatePropagation();setSidebar(view,{manual:true});},true);
    button.addEventListener('keydown',e=>{if(e.code==='Space')e.stopPropagation();if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;e.preventDefault();const buttons=Object.values(sidebarButtons),index=buttons.indexOf(button),next=e.key==='Home'?0:e.key==='End'?buttons.length-1:(index+(e.key==='ArrowDown'?1:buttons.length-1))%buttons.length;buttons[next].focus();});
  }
  for(const type of ['pointerenter','pointerleave','focusin','focusout'])queueDock.addEventListener(type,e=>e.stopImmediatePropagation(),true);
  let sidebarFrame=0,sidebarMotion=null,sidebarFade=null,sidebarContentFade=null;
  function animateSidebar(){
    cancelAnimationFrame(sidebarFrame);const from=sidebar.getBoundingClientRect().width,target=sidebarView?parseFloat(getComputedStyle(workspace).getPropertyValue('--atlas-sidebar-open-width')):50,duration=reducedMotion.matches?0:580,start=performance.now(),motion={};sidebarMotion=motion;sidebar.dataset.moving='true';
    const tick=now=>{if(sidebarMotion!==motion)return;const t=duration?Math.min(1,(now-start)/duration):1;workspace.style.setProperty('--atlas-sidebar-width',(from+(target-from)*bezierEase(t))+'px');applyView();if(t<1){sidebarFrame=requestAnimationFrame(tick);return;}sidebarMotion=null;sidebar.dataset.moving='false';workspace.style.removeProperty('--atlas-sidebar-width');if(!sidebarView){sidebarBody.hidden=true;for(const pane of Object.values(sidebarPanes)){pane.hidden=true;pane.classList.remove('open');}}if(!focusExiting&&!area.classList.contains('atlas-version-mode')){if(focusActive)fitSlotFromCard(state.selected);else fitView(false);}};
    if(duration)sidebarFrame=requestAnimationFrame(tick);else tick(start);
  }
  function setSidebar(view,{manual=false}={}){
    if(view&&!sidebarPanes[view])return;
    // 收起只响应明确操作；任务刷新和流程联动不能覆盖用户手动收起的选择。
    if(manual)sidebarManuallyCollapsed=!view;
    else if(view&&(sidebarManuallyCollapsed||ds.pinned&&sidebarView&&view!==sidebarView))return;
    const previous=sidebarView,resized=!!previous!==!!view,wasHidden=sidebarBody.hidden,bodyStyle=getComputedStyle(sidebarBody),opacity=wasHidden?'0':bodyStyle.opacity,transform=wasHidden?'translateX(14px)':bodyStyle.transform;
    // 在切换布局目标前保留当前宽度，反向点击也能从当前帧接续。
    if(resized)workspace.style.setProperty('--atlas-sidebar-width',sidebar.getBoundingClientRect().width+'px');sidebarView=view;
    if(view!=='queue'&&queuePreview.classList.contains('show'))queuePreview.querySelector('.atlas-queue-close').click();
    clearVersions.hidden=view!=='queue';compareVersions.hidden=view!=='queue';
    sidebar.dataset.view=view||'';workspace.classList.toggle('atlas-sidebar-open',!!view);if(view)sidebarBody.hidden=false;
    for(const [key,pane] of Object.entries(sidebarPanes)){if(view||wasHidden){pane.hidden=key!==view;pane.classList.toggle('open',key===view);}const button=sidebarButtons[key];button.setAttribute('aria-expanded',String(key===view));button.setAttribute('aria-pressed',String(key===view));}
    if(view)q('#atlasSidebarTitle').textContent=sidebarTitles[view];
    if(resized){sidebarFade?.cancel();sidebarFade=sidebarBody.animate([{opacity,transform},{opacity:view?1:0,transform:view?'translateX(0)':'translateX(14px)'}],{duration:reducedMotion.matches?0:580,easing:'cubic-bezier(.22,1,.36,1)',fill:'forwards'});sidebarBody.style.pointerEvents=view?'':'none';animateSidebar();}
    else if(view&&previous!==view){sidebarContentFade?.cancel();sidebarContentFade=sidebarContent.animate([{opacity:0,transform:'translateX(10px)'},{opacity:1,transform:'translateX(0)'}],{duration:reducedMotion.matches?0:360,easing:'cubic-bezier(.22,1,.36,1)'});}
  }
  const nativeQueueShow=window.AtlasGenerationQueue.show;window.AtlasGenerationQueue.show=function(...args){nativeQueueShow.apply(this,args);if(queuePreview.classList.contains('show')){setSidebar('queue');if(sidebarView!=='queue'){queueDock.classList.remove('open');queueHandle.setAttribute('aria-expanded','false');}}};
  setSidebar('layers');
  window.AtlasVersionViewer.create({area,preview:queuePreview,list:queueDock.querySelector('.atlas-queue-list'),beforeOpen:stopViewMotion});
  // 点击可操作控件和面板内容不属于空白点击，避免打断编辑。
  const isBlankTarget=target=>!target.closest('#atlasSharedSidebar,.modal,#atlasLocalPanel,button,a,input,select,textarea,label,summary,[role="button"],[contenteditable="true"],.slot-card,.hotspot');
  document.addEventListener('pointerdown',e=>{blankPointer=e.button===0&&!isCanvasPanGesture(e)&&!state.cutMode&&isBlankTarget(e.target)?{x:e.clientX,y:e.clientY,moved:false}:null;},true);
  document.addEventListener('pointermove',e=>{if(blankPointer&&Math.hypot(e.clientX-blankPointer.x,e.clientY-blankPointer.y)>4){blankPointer.moved=true;if(focusExiting&&viewMotion&&state.panning){state.panStart.panX=state.panX;state.panStart.panY=state.panY;stopViewMotion();}}},true);
  document.addEventListener('click',e=>{const point=blankPointer;blankPointer=null;if(point&&!point.moved&&!ds.paint&&!state.cutMode&&isBlankTarget(e.target)){exitVisualFocus();}});
  document.addEventListener('pointercancel',()=>{blankPointer=null;},true);
  q('#atlasSidebarPin').onclick=()=>{ds.pinned=!ds.pinned;q('#atlasSidebarPin').setAttribute('aria-pressed',String(ds.pinned));q('#atlasSidebarPin').textContent=ds.pinned?'已固定 ◉':'固定 ♧';q('#atlasSidebarPin').title=ds.pinned?'取消固定侧栏':'固定侧栏';q('#atlasSidebarPin').setAttribute('aria-label',q('#atlasSidebarPin').title);};
  document.addEventListener('atlas-document-changed',event=>{if(event.detail?.preserveEditor&&!editor.hidden){editorSize();fitSlotFromCard(state.selected);return;}editorManual=false;editorSlot='';clearVisualFocus();});
  document.addEventListener('slot-selected',()=>{const sid=slots[state.selected]?.id;if(sid!==editorSlot){editorSlot=sid;editorManual=false;}placeEditorBelow();});
  window.addEventListener('resize',()=>{stopViewMotion();reflowEditor();});
  function resizeView(){
    if(!area.clientWidth||!area.clientHeight||sidebarMotion||focusExiting||area.classList.contains('atlas-version-mode'))return;
    stopViewMotion();if(focusActive)fitSlotFromCard(state.selected);else fitView(false);
  }
  window.AtlasWorkspace={showComposite:(fit=true)=>{if(queuePreview.classList.contains('show'))queuePreview.querySelector('.atlas-queue-close').click();if(fit){clearVisualFocus();window.atlasLocalEditor?.close();fitView(false);}},showLayers:open,show:view=>setSidebar(view),exitFocus:exitVisualFocus,stopMotion:stopViewMotion,resizeView};
})();
