/* 图层蒙版工具：黑藏白显，所有笔画复用正式图层修订与像素合成。 */
(()=>{
  'use strict';
  window.createAtlasMaskEditor=function(adapter){
    const q=s=>document.querySelector(s),area=q('#canvasArea'),art=q('#artboard');
    const canvas=document.createElement('canvas');canvas.id='atlasLayerMask';canvas.hidden=true;art.append(canvas);
    const outline=document.createElement('canvas');outline.id='atlasMaskSelection';outline.hidden=true;art.append(outline);
    const cursor=document.createElement('div');cursor.id='atlasMaskCursor';cursor.hidden=true;area.append(cursor);
    const body=document.createElement('div');body.className='atlas-canvas-body';area.before(body);
    const rail=document.createElement('nav');rail.id='atlasToolRail';rail.setAttribute('aria-label','画布快捷工具');
    const icons={select:'<path d="m5 3 13 9-7 1-3 7-3-17Z"/>',hand:'<path d="M8 12V5a2 2 0 0 1 4 0v7-8a2 2 0 0 1 4 0v9-6a2 2 0 0 1 4 0v9c0 4-3 6-7 6-3 0-4-2-6-4l-4-4a2 2 0 0 1 3-3l2 2Z"/>',brush:'<path d="m9 13 9-10 3 3-10 9M11 15c0 5-4 6-8 5 2-1 0-6 4-7 2 0 3 1 4 2Z"/>',eraser:'<path d="m4 13 10-10 7 7-10 10H8l-5-5 1-2ZM9 8l7 7M11 20h10"/>',rect:'<rect x="3" y="5" width="18" height="14" stroke-dasharray="3 2"/>',ellipse:'<ellipse cx="12" cy="12" rx="9" ry="7" stroke-dasharray="3 2"/>',lasso:'<path d="M7 18c-4-1-5-4-4-8S9 3 15 4s8 7 4 11-12 5-13 1 4-4 4 0-1 5-3 6"/>',zoom:'<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6M10 7v6M7 10h6"/>',fit:'<path d="M9 3H3v6M15 3h6v6M3 15v6h6M21 15v6h-6"/>'};
    const tools=[['select','选择标定','V'],['rect','矩形选区','M'],['hand','手形','H'],['brush','蒙版画笔','B'],['eraser','蒙版橡皮擦','E'],['ellipse','椭圆选区',''],['lasso','套索选区','L'],['zoom','缩放（Alt 缩小）','Z'],['fit','适配画布','']];
    rail.innerHTML=tools.map(([id,label,key])=>`<button type="button" data-tool="${id}" title="${label}${key?' ('+key+')':''}" aria-label="${label}" aria-pressed="${id==='select'}"><svg viewBox="0 0 24 24" aria-hidden="true">${icons[id]}</svg>${key?'<kbd>'+key+'</kbd>':''}</button>`).join('')+'<button type="button" id="atlasMaskColors" title="交换前景色/背景色 (X)，恢复默认 (D)" aria-label="交换蒙版黑白颜色"><i></i><i></i></button>';
    body.append(rail,area);
    // 迁移现有按钮，保留快捷键设置、识别与显示菜单的原有事件。
    const originalCut=q('#cutBtn');originalCut.dataset.tool='rect';originalCut.title='矩形选区 (M)';originalCut.setAttribute('aria-label','矩形选区');originalCut.setAttribute('aria-keyshortcuts','M');originalCut.innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true">${icons.rect}</svg><kbd>M</kbd>`;rail.querySelector('[data-tool=rect]').replaceWith(originalCut);
    const extraIcons={labelBtn:'<path d="M9 3 7 21M17 3l-2 18M3 9h18M2 15h18"/>',cleanBtn:'<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',scanBtn:'<path d="m12 2 2 7 7 3-7 2-2 8-3-8-7-2 7-3 3-7Z"/>',maskBtn:'<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="12" cy="12" r="6"/>'};
    for(const [id,label] of [['maskBtn','标定遮罩显示'],['labelBtn','显示编号'],['cleanBtn','输出视图'],['scanBtn','AI 识别']]){const b=q('#'+id);b.title=label;b.setAttribute('aria-label',label);b.innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true">${extraIcons[id]}</svg>`;rail.insertBefore(id==='maskBtn'?q('#maskTool'):b,q('#atlasMaskColors'));}
    q('.canvas-toolbar .toolset').hidden=true;
    q('#maskBtn').addEventListener('click',()=>requestAnimationFrame(()=>{const menu=q('#maskMenu');if(!menu.classList.contains('open'))return;const bounds=body.getBoundingClientRect(),anchor=q('#maskTool').getBoundingClientRect();menu.style.width=Math.max(160,Math.min(240,bounds.width-rail.offsetWidth-16))+'px';menu.style.maxHeight=Math.max(100,bounds.height-16)+'px';menu.style.overflowY='auto';menu.style.top=Math.max(bounds.top+8,Math.min(anchor.top,bounds.bottom-menu.offsetHeight-8))-anchor.top+'px';}));
    const options=document.createElement('div');options.id='atlasMaskOptions';options.hidden=true;
    options.innerHTML='<b>图层蒙版</b><label>大小 <input id="atlasMaskSize" type="number" min="1" max="500" value="40" aria-label="画笔大小"> px</label><label>硬度 <input id="atlasMaskHardness" type="range" min="0" max="100" value="100" aria-label="画笔硬度"><output>100%</output></label><label>不透明度 <input id="atlasMaskOpacity" type="range" min="1" max="100" value="100" aria-label="画笔不透明度"><output>100%</output></label><span id="atlasMaskSaveStatus" role="status">黑色隐藏 · 白色显示</span>';
    body.before(options);
    const panel=document.createElement('div');panel.id='atlasMaskProperties';panel.hidden=true;
    panel.innerHTML='<header><b>图层蒙版</b><button id="atlasMaskClose" title="结束蒙版编辑" aria-label="结束蒙版编辑">完成</button></header><p>橡皮擦隐藏生成边缘，画笔恢复；X 可交换黑白，只修改蒙版。标定外和保护区保持锁定。</p><div class="atlas-mask-commands"><button id="atlasMaskWhite">全部显示</button><button id="atlasMaskBlack">全部隐藏</button><button id="atlasMaskInvert">反相</button><button id="atlasMaskDisable" aria-pressed="false">禁用蒙版</button><button id="atlasMaskDelete">删除蒙版</button><button id="atlasMaskGray" aria-pressed="false">灰度视图</button><button id="atlasMaskOverlay" aria-pressed="true">红色叠加</button></div><div class="atlas-mask-selection-actions"><span>选区</span><button id="atlasMaskFillWhite">填充白色</button><button id="atlasMaskFillBlack">填充黑色</button><button id="atlasMaskDeselect">取消选择</button></div><small>B 画笔 · E 橡皮擦 · X 换色 · [ ] 笔径<br>Shift+点击缩略图禁用 · Alt+点击查看灰度</small>';
    q('#atlasLayers').before(panel);
    let context=null,raw=null,signature='',epoch=0,tool='select',foreground=255,view='overlay',visible=false,editing=false,stroke=null,selection=null,selectionPoints=null,pending=0,dirty=false,failed=false;
    const maskTools=new Set(['brush','eraser','rect','ellipse','lasso']),failedMasks=new Map(),saves=new Set();
    let markPoints=null,markPointer=null,markDocument=null;
    const marking=()=>!editing&&['lasso','ellipse'].includes(tool)&&state.cutMode;
    function updateMark(p){if(tool==='ellipse')markPoints[1]=p;else markPoints.push(p);}
    function clearMark(){const pointer=markPointer;markPointer=null;markPoints=null;state.dragStart=null;outline.hidden=true;if(pointer!==null&&area.hasPointerCapture?.(pointer))area.releasePointerCapture(pointer);}
    function markPoint(e){const r=art.getBoundingClientRect(),d=window.atlasLocalHost.getDocument();return{x:Math.max(0,Math.min(d.width,(e.clientX-r.left)/r.width*d.width)),y:Math.max(0,Math.min(d.height,(e.clientY-r.top)/r.height*d.height))};}
    function drawMark(){const d=window.atlasLocalHost.getDocument();if(!d||!markPoints?.length)return;outline.width=d.width;outline.height=d.height;outline.hidden=false;const c=outline.getContext('2d');c.lineWidth=2*d.width/Math.max(1,art.getBoundingClientRect().width);c.setLineDash([c.lineWidth*3,c.lineWidth*2]);c.strokeStyle='white';c.beginPath();if(tool==='ellipse'){const a=markPoints[0],b=markPoints.at(-1);c.ellipse((a.x+b.x)/2,(a.y+b.y)/2,Math.abs(b.x-a.x)/2,Math.abs(b.y-a.y)/2,0,0,Math.PI*2);}else{c.moveTo(markPoints[0].x,markPoints[0].y);for(const p of markPoints.slice(1))c.lineTo(p.x,p.y);c.closePath();}c.stroke();}
    function finishMark(cancel=false){if(markPointer===null)return;const pointer=markPointer;markPointer=null;state.dragStart=null;if(area.hasPointerCapture?.(pointer))area.releasePointerCapture(pointer);
      if(cancel){clearMark();state.draftCut=null;renderDraft();return;}
      const xs=markPoints.map(p=>p.x),ys=markPoints.map(p=>p.y),x=Math.floor(Math.min(...xs)),y=Math.floor(Math.min(...ys)),w=Math.ceil(Math.max(...xs))-x,h=Math.ceil(Math.max(...ys))-y;
      const polygonArea=tool==='ellipse'?Math.PI*w*h/4:Math.abs(markPoints.reduce((sum,p,i)=>{const b=markPoints[(i+1)%markPoints.length];return sum+p.x*b.y-b.x*p.y;},0))/2;
      if(markPoints.length<(tool==='ellipse'?2:3)||w<12||h<12||polygonArea<72){clearMark();state.draftCut=null;renderDraft();toast('圈选范围过小，请重新圈选');return;}
      state.draftCut={x,y,w,h};renderDraft();drawMark();const p=markPoints.at(-1),r=art.getBoundingClientRect(),d=window.atlasLocalHost.getDocument();positionCutbar(r.left+p.x/d.width*r.width,r.top+p.y/d.height*r.height);
    }
    let actions=Promise.resolve();
    function command(fn){const expected=adapter.current(),result=actions.catch(()=>{}).then(()=>{const current=adapter.current();if(expected?.id!==current?.id||expected?.sid!==current?.sid)throw Error('图层已切换，请在对应图层继续操作');return fn();});actions=result;result.catch(adapter.fail);return result;}
    const surface=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c;};
    const clone=c=>{const copy=surface(c.width,c.height);copy.getContext('2d').drawImage(c,0,0);return copy;};
    function status(text){q('#atlasMaskSaveStatus').textContent=text;}
    function slotPath(ctx){const s=context.slot;ctx.beginPath();ctx.rect(s.x,s.y,s.w,s.h);}
    function clampMask(){
      if(!raw||!context)return;const c=raw.getContext('2d'),{slot,slots}=context;
      c.fillStyle='black';c.fillRect(0,0,raw.width,slot.y);c.fillRect(0,slot.y+slot.h,raw.width,raw.height);c.fillRect(0,slot.y,slot.x,slot.h);c.fillRect(slot.x+slot.w,slot.y,raw.width,slot.h);
      for(const s of slots)for(const box of s.ai?.protected_boxes||[])c.fillRect(...box);
    }
    function draw(){
      if(!raw||!context||!visible){canvas.hidden=true;return;}
      if(canvas.width!==raw.width||canvas.height!==raw.height){canvas.width=raw.width;canvas.height=raw.height;}const c=canvas.getContext('2d'),s=context.slot;c.clearRect(0,0,canvas.width,canvas.height);
      if(view==='gray')c.drawImage(raw,s.x,s.y,s.w,s.h,s.x,s.y,s.w,s.h);
      else{const data=raw.getContext('2d').getImageData(s.x,s.y,s.w,s.h);for(let i=0;i<data.data.length;i+=4){const a=255-data.data[i];data.data[i]=255;data.data[i+1]=65;data.data[i+2]=82;data.data[i+3]=Math.round(a*.45);}c.putImageData(data,s.x,s.y);}
      canvas.hidden=false;canvas.dataset.view=view;
    }
    function ui(){
      rail.querySelectorAll('[data-tool]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.tool===tool)));
      q('#atlasMaskColors').dataset.white=String(foreground===255);options.hidden=!editing;panel.hidden=!editing;
      area.classList.toggle('atlas-mask-paint',editing&&maskTools.has(tool));area.classList.toggle('atlas-mask-grayscale',visible&&view==='gray');
      q('#atlasMaskGray').setAttribute('aria-pressed',String(view==='gray'));q('#atlasMaskOverlay').setAttribute('aria-pressed',String(view==='overlay'));
      const disabled=context?.config.mask_enabled===false;q('#atlasMaskDisable').textContent=disabled?'启用蒙版':'禁用蒙版';q('#atlasMaskDisable').setAttribute('aria-pressed',String(disabled));
      q('#atlasMaskToggle').setAttribute('aria-pressed',String(visible));
      for(const id of ['atlasMaskFillWhite','atlasMaskFillBlack','atlasMaskDeselect'])q('#'+id).disabled=!selection;
      adapter.mark?.(editing);
    }
    function drawSelection(){
      outline.width=raw?.width||1;outline.height=raw?.height||1;outline.hidden=!selectionPoints?.length;
      if(outline.hidden)return;const ctx=outline.getContext('2d');ctx.lineWidth=2*outline.width/Math.max(1,art.getBoundingClientRect().width);ctx.setLineDash([ctx.lineWidth*3,ctx.lineWidth*2]);ctx.strokeStyle='white';ctx.beginPath();
      const [a,b]=[selectionPoints[0],selectionPoints.at(-1)];if(tool==='rect')ctx.rect(Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(b.x-a.x),Math.abs(b.y-a.y));else if(tool==='ellipse')ctx.ellipse((a.x+b.x)/2,(a.y+b.y)/2,Math.abs(b.x-a.x)/2,Math.abs(b.y-a.y)/2,0,0,Math.PI*2);else{ctx.moveTo(a.x,a.y);for(const p of selectionPoints.slice(1))ctx.lineTo(p.x,p.y);ctx.closePath();}ctx.stroke();selection=new Path2D();
      if(tool==='rect')selection.rect(Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(b.x-a.x),Math.abs(b.y-a.y));else if(tool==='ellipse')selection.ellipse((a.x+b.x)/2,(a.y+b.y)/2,Math.abs(b.x-a.x)/2,Math.abs(b.y-a.y)/2,0,0,Math.PI*2);else{selection.moveTo(a.x,a.y);for(const p of selectionPoints.slice(1))selection.lineTo(p.x,p.y);selection.closePath();}
    }
    function deselect(){selection=null;selectionPoints=null;outline.hidden=true;ui();}
    const maskSignature=next=>JSON.stringify([next.id,next.sid,next.config.mask_id,next.config.mask_kind,next.result.id,next.slot.x,next.slot.y,next.slot.w,next.slot.h,next.slots.map(s=>s.ai?.protected_boxes)]);
    function save(){const task=saveWork();saves.add(task);task.then(()=>saves.delete(task),()=>saves.delete(task));return task;}
    async function saveWork(){
      if(!dirty||!raw||!context)return;dirty=false;const snapshot=clone(raw),{id,sid}=context;pending++;status('正在保存蒙版…');
      try{await adapter.persist(snapshot,sid,id);failedMasks.delete(id+':'+sid);failed=false;status('蒙版已自动保存');}catch(error){failedMasks.set(id+':'+sid,{snapshot,id,sid});failed=true;if(context?.id===id&&context?.sid===sid){dirty=true;status('保存失败，保留笔画；点击完成重试');}adapter.fail(error);}
      finally{pending--;if(!pending&&!dirty){const next=adapter.current();if(next?.result&&next.id===id&&next.sid===sid&&context?.id===id&&context?.sid===sid){context=next;signature=maskSignature(next);draw();ui();}else sync(next);}}
    }
    async function load(next){
      raw=null;canvas.hidden=true;const token=++epoch,s=next.slot,c=next.config,r=next.result;
      const recovery=failedMasks.get(next.id+':'+next.sid);if(recovery){raw=clone(recovery.snapshot);dirty=true;failed=true;clampMask();draw();status('已恢复未保存的笔画，请重试保存');return;}
      const target=surface(next.doc.width,next.doc.height),ctx=target.getContext('2d');ctx.fillStyle='black';ctx.fillRect(0,0,target.width,target.height);
      const url=c.mask_id?c.mask_url:c.mask_kind==='candidate'?r?.alpha_url:null;
      if(url){const img=new Image();img.crossOrigin='use-credentials';img.src=url;await img.decode();ctx.drawImage(img,0,0);}else{ctx.fillStyle='white';ctx.beginPath();if(c.mask_kind==='ellipse')ctx.ellipse(s.x+s.w/2,s.y+s.h/2,s.w/2,s.h/2,0,0,Math.PI*2);else ctx.rect(s.x,s.y,s.w,s.h);ctx.fill();}
      if(token!==epoch)return;raw=target;clampMask();draw();
    }
    function sync(next){
      if(marking()){if(markDocument&&markDocument!==window.atlasLocalHost?.getDocument()?.document_id)setCutMode(false);else{ui();return;}}
      if(!next?.result||!next?.slot){if(stroke)endStroke();if(dirty&&!pending)void save();context=null;epoch++;raw=null;signature='';editing=false;visible=false;tool=state.cutMode?'rect':'select';deselect();draw();ui();return;}
      const changed=context?.id!==next.id||context?.sid!==next.sid;
      if(changed){if(stroke)endStroke();if(dirty)void save();dirty=false;failed=false;editing=false;visible=false;tool=state.cutMode?'rect':'select';deselect();}
      context=next;const stamp=maskSignature(next);
      if((changed||stamp!==signature)&&!stroke&&!dirty&&(!pending||changed)){signature=stamp;void load(next).catch(adapter.fail);}ui();
    }
    async function ready(){
      sync(adapter.current());if(!context)throw Error('请先在图层面板选择一个已生成的图层');
      const expected={id:context.id,sid:context.sid},check=()=>{if(context?.id!==expected.id||context?.sid!==expected.sid)throw Error('图层已切换，请重新选择蒙版工具');};
      if(failed&&dirty){await save();if(failed)throw Error('蒙版尚未保存，请重试后再切换工具');}
      if(!raw)await load(context);check();if(!raw)throw Error('蒙版正在加载，请稍后重试');
      window.AtlasWorkspace?.stopMotion();if(area.classList.contains('local-mask-visible'))await window.atlasLocalEditor?.flushAll();check();window.atlasLocalEditor?.close();if(state.cutMode)setCutMode(false);if(state.panMode)q('#panModeBtn').click();
      if(area.classList.contains('atlas-version-mode'))window.AtlasWorkspace?.showComposite(false);
      editing=true;visible=true;draw();ui();
    }
    async function use(next){
      if(stroke)endStroke();if(next==='fit'){q('#fitViewBtn').click();return;}
      // 同一个矩形工具：蒙版编辑中建立像素选区，普通画布中新建标定框。
      if(next==='rect'&&!editing){originalCut.click();return;}
      if(['lasso','ellipse'].includes(next)&&!editing){
        if(marking()&&tool===next){setCutMode(false);return;}
        const doc=window.atlasLocalHost?.getDocument();if(!doc)throw Error('请先添加设计图');
        if(dirty)await save();window.atlasLocalEditor?.close();window.AtlasWorkspace?.stopMotion();
        setCutMode(true);state.draftCut=null;renderDraft();tool=next;markDocument=doc.document_id;visible=false;deselect();draw();ui();
        q('#canvasNote').textContent=(next==='ellipse'?'椭圆':'套索')+'标定 · 拖动圈选，Enter 或确定创建外接标定框';toast('拖动圈选区域，按 Enter 或确定创建标定框');return;
      }
      if(maskTools.has(next)){await ready();tool=next;visible=true;}
      else{if(dirty)await save();editing=false;visible=false;cursor.hidden=true;deselect();if(state.cutMode)setCutMode(false);if(state.panMode)q('#panModeBtn').click();if(next==='hand')q('#panModeBtn').click();tool=next;}
      draw();ui();
    }
    function point(e){const r=art.getBoundingClientRect();return{x:(e.clientX-r.left)/r.width*raw.width,y:(e.clientY-r.top)/r.height*raw.height};}
    function stamp(p){const ctx=stroke.ink.getContext('2d'),size=Math.max(1,Math.min(500,Number(q('#atlasMaskSize').value)||40)),radius=size/2,color=tool==='eraser'?255-foreground:foreground,hardness=Number(q('#atlasMaskHardness').value)/100;
      ctx.save();slotPath(ctx);ctx.clip();if(selection)ctx.clip(selection);
      if(hardness===1)ctx.fillStyle=`rgb(${color},${color},${color})`;else{const gradient=ctx.createRadialGradient(p.x,p.y,radius*hardness,p.x,p.y,radius);gradient.addColorStop(0,`rgba(${color},${color},${color},1)`);gradient.addColorStop(1,`rgba(${color},${color},${color},0)`);ctx.fillStyle=gradient;}
      ctx.beginPath();ctx.arc(p.x,p.y,radius,0,Math.PI*2);ctx.fill();ctx.restore();dirty=true;
    }
    function move(e){const p=point(e);if(!stroke.last){stamp(p);}else{const dx=p.x-stroke.last.x,dy=p.y-stroke.last.y,step=Math.max(1,Number(q('#atlasMaskSize').value)*.15),n=Math.max(1,Math.ceil(Math.hypot(dx,dy)/step));for(let i=1;i<=n;i++)stamp({x:stroke.last.x+dx*i/n,y:stroke.last.y+dy*i/n});}stroke.last=p;
      const ctx=raw.getContext('2d'),s=context.slot;ctx.drawImage(stroke.before,s.x,s.y,s.w,s.h,s.x,s.y,s.w,s.h);ctx.save();ctx.globalAlpha=Number(q('#atlasMaskOpacity').value)/100;ctx.drawImage(stroke.ink,s.x,s.y,s.w,s.h,s.x,s.y,s.w,s.h);ctx.restore();clampMask();draw();}
    function endStroke(cancel=false){if(!stroke)return;const active=stroke;stroke=null;try{if(area.hasPointerCapture(active.pointer))area.releasePointerCapture(active.pointer);}catch{}
      if(cancel){raw=active.before;dirty=false;selectionPoints=null;selection=null;outline.hidden=true;draw();ui();return;}
      if(active.selection){const xs=selectionPoints.map(p=>p.x),ys=selectionPoints.map(p=>p.y);if(selectionPoints.length<2||Math.max(...xs)-Math.min(...xs)<1||Math.max(...ys)-Math.min(...ys)<1){deselect();return;}drawSelection();ui();}else void save();
    }
    area.addEventListener('pointerdown',e=>{
      if(e.target.closest('button,input,select,textarea,.atlas-local-panel,#atlasSharedSidebar,.view-controls,.cutbar')||e.button!==0||e.ctrlKey||e.metaKey||state.spaceDown||area.classList.contains('atlas-version-mode'))return;
      if(tool==='zoom'){e.preventDefault();e.stopImmediatePropagation();q(e.altKey?'#zoomOutBtn':'#zoomInBtn').click();return;}
      if(marking()){
        const r=art.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)return;
        e.preventDefault();e.stopImmediatePropagation();clearMark();markDocument=window.atlasLocalHost.getDocument().document_id;markPointer=e.pointerId;markPoints=[markPoint(e)];state.dragStart=markPoints[0];state.draftCut=null;resetCutbarPosition();renderDraft();area.tabIndex=-1;area.focus({preventScroll:true});area.setPointerCapture(e.pointerId);drawMark();return;
      }
      if(!editing||!maskTools.has(tool)||!raw||!context)return;const p=point(e),s=context.slot;if(p.x<s.x||p.y<s.y||p.x>=s.x+s.w||p.y>=s.y+s.h)return;
      e.preventDefault();e.stopImmediatePropagation();area.tabIndex=-1;area.focus({preventScroll:true});const isSelection=['rect','ellipse','lasso'].includes(tool);stroke={pointer:e.pointerId,before:clone(raw),ink:isSelection?null:surface(raw.width,raw.height),selection:isSelection,last:null};area.setPointerCapture(e.pointerId);
      if(isSelection){deselect();selectionPoints=[p];drawSelection();}else move(e);
    },true);
    area.addEventListener('pointermove',e=>{
      if(marking()&&markPointer===e.pointerId){e.preventDefault();e.stopImmediatePropagation();updateMark(markPoint(e));drawMark();return;}
      if(raw&&editing&&['brush','eraser'].includes(tool)){const r=area.getBoundingClientRect(),scale=art.getBoundingClientRect().width/raw.width,size=Number(q('#atlasMaskSize').value)*scale;cursor.style.cssText=`left:${e.clientX-r.left}px;top:${e.clientY-r.top}px;width:${size}px;height:${size}px`;cursor.hidden=false;}
      if(!stroke||stroke.pointer!==e.pointerId)return;e.preventDefault();e.stopImmediatePropagation();if(stroke.selection){const p=point(e);if(tool==='lasso')selectionPoints.push(p);else selectionPoints[1]=p;drawSelection();}else move(e);
    },true);
    for(const type of ['pointerup','pointercancel','lostpointercapture'])area.addEventListener(type,e=>{if(markPointer===e.pointerId){e.stopImmediatePropagation();if(type==='pointerup')updateMark(markPoint(e));finishMark(type!=='pointerup');return;}if(!stroke||e.pointerId!==stroke.pointer)return;e.stopImmediatePropagation();endStroke(type!=='pointerup');},true);
    area.addEventListener('pointerleave',()=>{cursor.hidden=true;});window.addEventListener('blur',()=>{if(markPointer!==null)finishMark(true);if(stroke)endStroke(true);cursor.hidden=true;});
    async function fill(color,selectedOnly=false){await ready();if(selectedOnly&&!selection)return;const ctx=raw.getContext('2d');ctx.save();slotPath(ctx);ctx.clip();if(selectedOnly)ctx.clip(selection);ctx.fillStyle=color?'white':'black';ctx.fillRect(0,0,raw.width,raw.height);ctx.restore();clampMask();dirty=true;draw();await save();}
    async function invert(){await ready();const ctx=raw.getContext('2d'),d=ctx.getImageData(0,0,raw.width,raw.height);for(let i=0;i<d.data.length;i+=4)d.data[i]=d.data[i+1]=d.data[i+2]=255-d.data[i];ctx.putImageData(d,0,0);clampMask();dirty=true;draw();await save();}
    const run=fn=>()=>command(fn).catch(()=>{});
    originalCut.addEventListener('click',e=>{if(marking())setCutMode(false);if(!editing)return;e.preventDefault();e.stopImmediatePropagation();void command(()=>use('rect')).catch(()=>{});},true);
    q('#cleanBtn').addEventListener('click',()=>{if(editing||marking())void use('select').catch(adapter.fail);},true);
    rail.addEventListener('click',e=>{const b=e.target.closest('[data-tool]');if(b===originalCut)return;const id=b?.dataset.tool;if(id)void use(id).catch(adapter.fail);});
    q('#atlasMaskColors').onclick=()=>{foreground=255-foreground;ui();};
    for(const input of options.querySelectorAll('input[type=range]'))input.oninput=()=>{input.nextElementSibling.textContent=input.value+'%';};
    q('#atlasMaskWhite').onclick=run(()=>fill(255));q('#atlasMaskBlack').onclick=run(()=>fill(0));q('#atlasMaskInvert').onclick=run(invert);
    q('#atlasMaskFillWhite').onclick=run(()=>fill(255,true));q('#atlasMaskFillBlack').onclick=run(()=>fill(0,true));q('#atlasMaskDeselect').onclick=deselect;
    q('#atlasMaskDisable').onclick=run(async()=>{await ready();await adapter.change({mask_enabled:context.config.mask_enabled===false});ui();});
    q('#atlasMaskDelete').onclick=run(async()=>{await ready();await adapter.change({mask_id:null,mask_kind:'rectangle',mask_enabled:true});signature='';sync(adapter.current());});
    for(const [id,mode] of [['atlasMaskGray','gray'],['atlasMaskOverlay','overlay']])q('#'+id).onclick=()=>{view=mode;draw();ui();};
    q('#atlasMaskClose').onclick=run(()=>use('select'));
    function allowedKey(e){if(document.hidden||e.defaultPrevented||e.repeat||e.isComposing||e.keyCode===229||e.target?.closest?.('input,textarea,select,[contenteditable=true]')||document.querySelector('dialog[open],.modal.show,.atlas-queue-preview.show')||area.classList.contains('atlas-version-mode'))return false;try{if(window.frameElement&&(window.frameElement.dataset.routeActive==='0'||!window.frameElement.getClientRects().length))return false;}catch{}return true;}
    window.addEventListener('keydown',e=>{
      if(!allowedKey(e))return;const key=e.key.toLowerCase();let fn;
      if(e.ctrlKey||e.metaKey){if(!editing)return;if(key==='i')fn=invert;else if(key==='d')fn=deselect;else return;}
      else if(e.altKey)return;
      else{try{const registry=window.ShortcutActions;if(registry?.findAction(e,'atlas',registry.sanitizeOverrides(JSON.parse(window.minimaxAtlasStorage.getItem(registry.storageKey)||'{}'))))return;}catch{}
        const id={v:'select',h:'hand',b:'brush',e:'eraser',m:window.ShortcutActions?null:'rect',l:'lasso',z:'zoom'}[key];if(id)fn=()=>use(id);else if(editing&&key==='x')fn=()=>{foreground=255-foreground;ui();};else if(editing&&key==='d')fn=()=>{foreground=255;ui();};else if(editing&&['[',']'].includes(key))fn=()=>{q('#atlasMaskSize').value=String(Math.max(1,Math.min(500,Number(q('#atlasMaskSize').value)+(key===']'?5:-5))));};else if((editing||state.cutMode)&&key==='escape')fn=()=>{if(stroke)endStroke(true);else if(selection)deselect();else return use('select');};}
      if(fn){e.preventDefault();e.stopImmediatePropagation();void command(fn).catch(()=>{});}
    },true);
    window.addEventListener('beforeunload',e=>{if(dirty||pending||failedMasks.size){e.preventDefault();e.returnValue='';}});
    // 确认、退出及其他工具也会结束框选，同步合并按钮的高亮和工具状态。
    const updateCutMode=setCutMode;setCutMode=function(on){clearMark();markDocument=null;updateCutMode(on);if(!editing)tool=on?'rect':'select';ui();};
    q('#resetCutBtn').addEventListener('click',clearMark);
    return {sync,use,isPainting:()=>editing&&maskTools.has(tool),flush:async()=>{await actions;if(stroke)endStroke();if(dirty)await save();while(saves.size)await Promise.all([...saves]);for(const [key,item] of failedMasks){if(item.id!==adapter.current()?.id)continue;await adapter.persist(item.snapshot,item.sid,item.id);failedMasks.delete(key);if(context?.sid===item.sid){dirty=false;failed=false;}}await adapter.wait();if(dirty)throw Error('蒙版尚未保存，请重试');if(!pending)status('蒙版已自动保存');},open:(mode='overlay')=>command(async()=>{await ready();view=mode;tool='brush';draw();ui();}),toggle:()=>command(async()=>{if(visible)await use('select');else{await ready();draw();ui();}}),shape:kind=>command(async()=>{await ready();await adapter.change({mask_kind:kind,mask_id:null,mask_enabled:true});signature='';sync(adapter.current());}),snapshot:()=>({tool,editing,visible,view,pending,dirty,foreground,sid:context?.sid,loaded:!!raw,recoverable:failedMasks.size})};
  };
})();
