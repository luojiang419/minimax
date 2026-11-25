import {motionEnd} from './action-timeline.mjs';
import {APERTURES,FOCAL_LENGTHS,optics,focalToFov,fovToFocal} from './camera-optics.mjs';
import {cameraKeys,retimeCameraKey,removeCameraKey,cameraSlots,parallelCameras,cameraTracks,cameraClipLimit,TIMELINE_FPS as FPS} from './camera-track.mjs';
import {sampleShot} from './core.mjs';
const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const frame=t=>Math.round(t*FPS),rad=Math.PI/180;
const help={
  record:'暂停后选择帧，调整构图或镜头属性，再点击录制；同一帧再次录制会更新当前关键帧。位置、旋转、焦段、景深、光圈和焦点会一起保存。',
  auto:'开启自动 K 帧后，手动调整构图或镜头属性会直接保存到当前帧；播放时不录制。',
  focal:'按全画幅24mm感光面高度换算焦距，与视野联动。回车或点击空白应用输入；录制关键帧时保存镜头参数。',
  aperture:'大光圈（小f值）虚化更强。回车或点击空白应用输入；录制关键帧时保存光圈。',
  pick:'点击工具后，再点击画面中的模型，自动开启景深并跟随对焦；Esc取消。',
  focus:'修改距离切回手动对焦；跟随按模型实际位置对焦，不改变构图，离开画面时保持最后焦点。',
  range:'拖动轨道首尾或输入帧数调整区间，运镜关键帧按比例缩放；多行摄影机可重叠拍摄。'
};
const hint=key=>`data-camera-help="${esc(help[key])}"`;
function mountCameraHelp(){
  const bubble=document.createElement('div');bubble.id='camera-setting-help';bubble.className='camera-setting-help';bubble.setAttribute('role','tooltip');bubble.hidden=true;document.body.append(bubble);
  let owner=null;
  function hide(){owner?.removeAttribute('aria-describedby');owner=null;bubble.hidden=true;}
  function position(){
    if(!owner?.isConnected){hide();return;}
    const rect=owner.getBoundingClientRect(),panel=owner.closest('.inspector')?.getBoundingClientRect();
    if(rect.bottom<=Math.max(0,panel?.top||0)||rect.top>=Math.min(innerHeight,panel?.bottom||innerHeight)){hide();return;}
    const box=bubble.getBoundingClientRect(),gap=9,pad=10;
    const left=rect.left-box.width-gap>=pad?rect.left-box.width-gap:Math.min(innerWidth-box.width-pad,Math.max(pad,rect.right+gap));
    bubble.style.left=`${Math.max(pad,left)}px`;bubble.style.top=`${Math.max(pad,Math.min(innerHeight-box.height-pad,rect.top+(rect.height-box.height)/2))}px`;
  }
  function show(target){
    hide();if(!target?.isConnected)return;owner=target;bubble.textContent=target.dataset.cameraHelp;bubble.hidden=false;target.setAttribute('aria-describedby',bubble.id);position();
  }
  const target=e=>e.target.closest?.('[data-camera-help]');
  function over(e){const item=target(e);if(item&&(!item.contains(e.relatedTarget)||owner!==item))show(item);}
  function out(e){if(owner&&!owner.contains(e.relatedTarget))hide();}
  function focus(e){const item=target(e);if(item)show(item);}
  function key(e){if(e.key==='Escape')hide();}
  document.addEventListener('pointerover',over);document.addEventListener('pointerout',out);document.addEventListener('focusin',focus);document.addEventListener('focusout',hide);document.addEventListener('scroll',position,true);document.addEventListener('keydown',key);window.addEventListener('resize',hide);
  return {hide,dispose(){hide();bubble.remove();document.removeEventListener('pointerover',over);document.removeEventListener('pointerout',out);document.removeEventListener('focusin',focus);document.removeEventListener('focusout',hide);document.removeEventListener('scroll',position,true);document.removeEventListener('keydown',key);window.removeEventListener('resize',hide);}};
}
export function mountCameraEditor(api){
  let armed='',pending=null,autoTimer=null,panelSignature='',trackSignature='',zoom=1,drag=null,lastClickView=null,selectedKey=null,disposed=false;
  const sectionOpen={transform:false,path:false},settingHelp=mountCameraHelp();
  const surface=document.createElement('div');surface.className='motion-timeline';surface.innerHTML=`<div class="motion-toolbar"><b>时间轴轨道</b><button data-motion-add-camera>＋ 摄影机轨道</button><label>当前帧 <input id="motion-frame" type="number" min="0" step="1" aria-label="时间轴当前帧"></label><span>30 FPS</span><button data-motion-zoom="out" aria-label="缩小时间轴">−</button><button data-motion-zoom="reset">适应</button><button data-motion-zoom="in" aria-label="放大时间轴">＋</button><button data-motion-height>展开轨道</button><button data-motion-delete-selected disabled>删除所选关键帧</button><small>拖动标尺定位 · 点选◆后删除 · 拖动◆改时</small></div><div class="motion-scroll"><div class="motion-surface"></div></div>`;$('#camera-track').append(surface);
  const shotSlots=()=>cameraSlots(api.project());
  const slot=id=>shotSlots().find(s=>s.shot.id===id);
  const recordEnd=s=>s?cameraClipLimit(api.project(),s.shot.id)-s.start:api.project().duration;
  const trackSlot=(id,time)=>{const slots=cameraTracks(api.project()).find(t=>t.id===id)?.slots||[];return slots.find(s=>time>=s.start&&time<s.end)||slots.filter(s=>s.start<=time).at(-1)||slots[0];};
  function selection(){if(!selectedKey)return null;const s=slot(selectedKey.id),index=s?cameraKeys(s.shot).findIndex(k=>Math.abs(k.time-selectedKey.time)<.001):-1;return index<0?null:{...s,index};}
  function selectKey(id,time,{focus=false}={}){selectedKey={id,time};if(!selection())selectedKey=null;else api.selectCamera?.();refresh(true);if(focus)surface.focus({preventScroll:true});}
  function deleteSelected(){const s=selection();if(!s)return false;try{api.assertEditable();remove(s.index,s.shot.id);}catch(error){api.status(error.message,true);}return true;}
  surface.tabIndex=0;
  function disarm(){cancelFocusPick();armed='';pending=null;clearTimeout(autoTimer);autoTimer=null;panelSignature='';}
  function flushAuto(){clearTimeout(autoTimer);autoTimer=null;const item=pending;pending=null;if(!item||api.busy()||api.playing()||armed!==item.id)return;const s=api.currentShot();if(s?.shot.id===item.id&&Math.abs(api.time()-item.time)<.001)api.record(item.view);}
  function manual(view,kind='gesture'){if(!armed||api.playing()||api.busy()||!api.cameraSelected())return;const s=api.currentShot();if(s?.shot.id!==armed)return;pending={id:armed,time:api.time(),view:structuredClone(view)};if(kind==='wheel'){clearTimeout(autoTimer);autoTimer=setTimeout(flushAuto,180);}else flushAuto();}
  function renderPath(s){
    if(!s||!cameraKeys(s.shot).length)return '<p class="muted">录制关键帧后显示摄影机路线。</p>';
    const samples=Array.from({length:41},(_,i)=>sampleShot(api.project(),s.start+s.shot.duration*i/40,s.shot.id).view.position);
    const xs=samples.map(p=>p[0]),zs=samples.map(p=>p[2]),minX=Math.min(...xs),maxX=Math.max(...xs),minZ=Math.min(...zs),maxZ=Math.max(...zs),span=Math.max(maxX-minX,maxZ-minZ,.5),cx=(minX+maxX)/2,cz=(minZ+maxZ)/2,xy=p=>[110+(p[0]-cx)/span*150,85+(p[2]-cz)/span*120];
    return `<div class="camera-map"><span>俯视（X/Z）</span><svg viewBox="0 0 220 170" role="img" aria-label="摄影机运动轨迹"><path d="${samples.map((p,i)=>(i?'L':'M')+xy(p).join(' ')).join(' ')}"/>${cameraKeys(s.shot).map((k,i)=>{const v=sampleShot(api.project(),s.start+k.time,s.shot.id).view,[x,y]=xy(v.position);return `<g role="button" tabindex="0" data-camera-map="${i}" aria-label="跳到第${frame(k.time)}帧"><circle cx="${x}" cy="${y}" r="6"/><text x="${x+9}" y="${y-8}">${i+1}</text></g>`;}).join('')}</svg></div>`;
  }
  function cancelFocusPick(){api.viewport.setFocusPicking(false);}
  function pickFocus(id){
    if(!api.viewport.focusPicking)return;
    try{
      api.assertEditable();const model=api.project().objects.find(o=>o.id===id&&o.visible);
      if(!model){api.status('未点中模型，请点击画面内的模型；Esc取消。');return;}
      cancelFocusPick();const view=api.viewport.view();Object.assign(view,optics(view),{dof:true,focusTarget:id});
      api.editCameraProperties();api.viewport.setView(view);api.viewport.render();
      view.focusDistance=api.viewport.resolvedFocusDistance;api.viewport.setView(view);manual(view);refresh();
      api.status(`已对焦「${model.name}」，焦点将跟随模型；按K记录当前焦点，开启自动K时直接保存。`);
    }catch(error){cancelFocusPick();api.status(error.message,true);refresh();}
  }
  function lensPanel(){
    const options=(values,label)=>'<option value="">自定义</option>'+values.map(n=>`<option value="${n}">${label(n)}</option>`).join('');
    return `<h3>摄影机镜头</h3><div class="camera-optics">
      <label class="field" ${hint('focal')}>镜头焦段 mm<select data-camera-preset="focal" aria-label="常用镜头焦段">${options(FOCAL_LENGTHS,n=>n+' mm')}</select><input type="number" min="8" max="1200" step="1" data-camera-field="focal" aria-label="摄影机焦距"></label>
      <label class="check" ${hint('aperture')}><input id="camera-dof" type="checkbox">开启景深</label>
      <label class="field" ${hint('aperture')}>光圈 f/<select data-camera-preset="aperture" aria-label="常用光圈">${options(APERTURES,n=>'f/'+n)}</select><input type="number" min="0.7" max="64" step="0.1" data-camera-field="aperture" aria-label="摄影机光圈"></label>
      <label class="field" ${hint('focus')}>焦点跟随<select id="camera-focus-target" aria-label="焦点跟随模型"><option value="">手动对焦</option>${api.project().objects.filter(o=>o.visible).map(o=>`<option value="${esc(o.id)}">${esc(o.name)}</option>`).join('')}</select></label>
      <button class="wide" data-camera-focus-pick aria-pressed="false" ${hint('pick')}>⌖ 画面点选对焦</button><label class="field" data-camera-focus-help ${hint('focus')}>手动对焦距离 m<input type="number" min="0.01" max="1000000" step="0.1" data-camera-field="focusDistance" aria-label="摄影机对焦距离"></label>

    </div>`;
  }
  function renderPanel(force=false){
    if(!api.cameraSelected())return;const s=api.currentShot(),keys=s?cameraKeys(s.shot):[],f=frame(Math.max(0,api.time()-(s?.start||0))),sig=JSON.stringify([s?.shot,s?.start,api.project().duration,armed,api.busy(),api.playing(),api.project().objects.map(o=>[o.id,o.name,o.visible])]);
    document.querySelectorAll('[data-camera-section]').forEach(e=>sectionOpen[e.dataset.cameraSection]=e.open);
    if(force||sig!==panelSignature||!$('#camera-key-panel')){panelSignature=sig;settingHelp.hide();$('#inspector-content').innerHTML=`<section id="camera-key-panel"><div class="camera-current"><h3>摄影机关键帧</h3><button data-camera-remove class="danger" title="删除当前摄影机 · Ctrl+Z撤销" ${!s||api.busy()?'disabled':''}>删除摄影机</button></div><div class="camera-key-card"><p class="muted">${esc(s?.shot.name||'未添加镜头')} ${s?`· 0–${frame(recordEnd(s))} 帧`:''}</p><label class="camera-current">当前帧<input id="camera-current-frame" type="number" min="0" max="${frame(recordEnd(s))}" step="1" aria-label="摄影机播放头帧"></label><button class="wide primary" data-camera-record ${hint('record')}>◆ 录制当前关键帧 <kbd>Ctrl+K</kbd></button><label class="check" ${hint('auto')}><input id="camera-auto-key" type="checkbox" ${armed?'checked':''}>自动 K 帧</label>${s?.shot.follow?'<p class="muted">当前启用角色跟拍，目标由角色控制。</p><button class="wide" data-camera-unfollow>改为自由关键帧控制</button>':''}${lensPanel()}<div class="camera-key-nav"><button data-camera-prev>上一关键帧</button><span>${keys.length} 个关键帧</span><button data-camera-next>下一关键帧</button></div><ol class="camera-key-rows">${keys.map((k,i)=>`<li data-camera-row="${i}"><button data-camera-jump="${i}" aria-label="跳到摄影机关键帧${frame(k.time)}">◆ ${frame(k.time)}</button><input data-camera-retime="${i}" type="number" min="0" max="${frame(s.shot.duration)}" step="1" value="${frame(k.time)}" aria-label="关键帧${frame(k.time)}的时间"><button data-camera-delete="${i}" aria-label="删除关键帧${frame(k.time)}">×</button><select data-camera-ease="${i}" aria-label="关键帧${frame(k.time)}插值">${[['smooth','平滑'],['linear','匀速'],['hold','保持']].map(([v,n])=>`<option value="${v}" ${k.interpolation===v?'selected':''}>${n}</option>`).join('')}</select></li>`).join('')}</ol></div><h3>机位运动区间</h3><div class="vectors" ${hint('range')}><label class="field">开始帧<input data-camera-range="start" type="number" min="0" max="${frame(api.project().duration)}" step="1" value="${frame(s?.start||0)}" aria-label="机位运动开始帧"></label><label class="field">结束帧<input data-camera-range="end" type="number" min="3" max="${frame(api.project().duration)}" step="1" value="${frame((s?.start||0)+(s?.shot.duration||0))}" aria-label="机位运动结束帧"></label></div><details class="camera-settings-section" data-camera-section="transform" ${sectionOpen.transform?'open':''}><summary>摄影机变换</summary><div class="camera-settings-content camera-transform"><div class="vectors">${['X','Y','Z'].map((v,i)=>`<label class="field">位置 ${v}<input type="number" step="0.1" min="-1000000" max="1000000" data-camera-field="position.${i}" aria-label="摄影机位置${v}"></label>`).join('')}</div><div class="vectors"><label class="field">水平旋转 °<input type="number" step="1" data-camera-field="yaw" aria-label="摄影机水平旋转"></label><label class="field">俯仰 °<input type="number" min="-89.9" max="89.9" step="1" data-camera-field="pitch" aria-label="摄影机俯仰"></label></div><div class="vectors"><label class="field" ${hint('focal')}>视野 °<input type="number" min="1" max="140" step="1" data-camera-field="fov" aria-label="摄影机视野"></label></div></div></details><details class="camera-settings-section" data-camera-section="path" ${sectionOpen.path?'open':''}><summary>摄影机轨迹</summary><div class="camera-settings-content">${renderPath(s)}</div></details></section>`;}
    const view=api.cameraPropertyView?.()||api.viewport.view(),d=view.target.map((v,i)=>v-view.position[i]),length=Math.hypot(...d)||1,values={yaw:Math.atan2(d[0],-d[2])/rad,pitch:Math.asin(Math.max(-1,Math.min(1,d[1]/length)))/rad,fov:view.fov,focal:fovToFocal(view.fov),...optics(view)};
    for(const e of document.querySelectorAll('[data-camera-field]')){if(e!==document.activeElement){const key=e.dataset.cameraField;e.value=(key.startsWith('position.')?view.position[+key.split('.')[1]]:values[key]).toFixed(2);}}
    const pick=$('[data-camera-focus-pick]');pick.setAttribute('aria-pressed',String(!!api.viewport.focusPicking));pick.textContent=api.viewport.focusPicking?'取消点选对焦（Esc）':'⌖ 画面点选对焦';pick.disabled=api.busy();
    $('#camera-dof').checked=values.dof;
    const target=$('#camera-focus-target');if(target!==document.activeElement)target.value=api.project().objects.some(o=>o.id===values.focusTarget&&o.visible)?values.focusTarget:'';
    $('[data-camera-focus-help]').dataset.cameraHelp=help.focus+`当前对焦：${(api.viewport.resolvedFocusDistance??values.focusDistance).toFixed(2)} m。`;
    for(const select of document.querySelectorAll('[data-camera-preset]'))if(select!==document.activeElement){const n=values[select.dataset.cameraPreset];select.value=[...select.options].find(o=>o.value&&Math.abs(Number(o.value)-n)<.005)?.value||'';}
    if($('#camera-current-frame')!==document.activeElement)$('#camera-current-frame').value=f;
    const existing=keys.some(k=>frame(k.time)===f);$('[data-camera-record]').innerHTML=`◆ ${existing?'更新当前关键帧':'录制当前关键帧'} <kbd>Ctrl+K</kbd>`;
    document.querySelectorAll('[data-camera-row]').forEach((e,i)=>e.classList.toggle('active',frame(keys[i].time)===f));
    $('[data-camera-prev]').disabled=!keys.some(k=>frame(k.time)<f);$('[data-camera-next]').disabled=!keys.some(k=>frame(k.time)>f);
    $('#camera-auto-key').disabled=api.playing()||api.busy();$('[data-camera-record]').disabled=api.playing()||api.busy();
  }
  function renderTracks(force=false){
    const p=api.project(),sig=JSON.stringify([selectedKey,p.shots,p.objects.map(o=>[o.id,o.name,o.kind,o.motion,o.keyframes,o.actionClips?.map(({name,start,end})=>[name,start,end]),o.actionEdits?.map(edit=>[edit.start,edit.end,edit.clips.map(c=>c.name)])]),p.events,p.duration,zoom,api.currentShot()?.shot.id]);
    if(force||sig!==trackSignature){trackSignature=sig;const total=p.duration*FPS,width=Math.max(560,(surface.querySelector('.motion-scroll').clientWidth-112)*zoom),tick=Math.max(1,Math.ceil(total/Math.max(3,width/70)/10)*10),pct=t=>t/p.duration*100;
      const key=(t,attrs,title,chosen=false)=>`<button class="motion-key ${chosen?'selected':''}" aria-pressed="${chosen}" style="left:clamp(10px,${pct(t)}%,calc(100% - 10px))" ${attrs} title="${esc(title)}" aria-label="${esc(title)}">◆</button>`;
      const ruler=Array.from({length:Math.floor(total/tick)+1},(_,i)=>`<span style="left:${i*tick/total*100}%">${i*tick}</span>`).join('');
      const clip=({shot,start})=>`<div class="motion-clip ${api.currentShot()?.shot.id===shot.id?'active':''}" style="left:${pct(start)}%;width:${pct(shot.duration)}%" data-motion-shot="${esc(shot.id)}"><button class="camera-clip-handle head" data-camera-resize="start" data-motion-shot-id="${esc(shot.id)}" aria-label="调整${esc(shot.name)}开始时间" title="拖动调整开始；关键帧按比例缩放"></button><b>${esc(shot.name)}</b><small>${frame(start)}–${frame(start+shot.duration)}</small><button class="camera-clip-handle tail" data-camera-resize="end" data-motion-shot-id="${esc(shot.id)}" aria-label="调整${esc(shot.name)}结束时间" title="拖动调整结束；关键帧按比例缩放"></button></div>`;
      const markers=({shot,start})=>cameraKeys(shot).map((k,i)=>key(start+k.time,`data-motion-key="${i}" data-motion-shot-id="${esc(shot.id)}"`,`摄影机 ${shot.name} 第${frame(start+k.time)}帧`,selectedKey?.id===shot.id&&Math.abs(selectedKey.time-k.time)<.001)).join('');
      const eye=enabled=>`<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>${enabled?'':'<path d="m3 3 18 18"/>'}</svg>`;
      const cameraRows=cameraTracks(p).map(track=>{const selected=trackSlot(track.id,api.time());return `<div class="motion-row camera-row ${track.enabled?'':'track-disabled'}" data-camera-track="${esc(track.id)}"><div class="motion-label camera-track-label"><button class="camera-track-toggle" data-camera-track-toggle="${esc(track.id)}" aria-label="${track.enabled?'禁用':'启用'}摄影机轨道：${esc(track.name)}" aria-pressed="${track.enabled}" title="${track.enabled?'暂时禁用该轨道':'启用该轨道'}">${eye(track.enabled)}</button><button class="camera-track-name" data-camera-track-select="${esc(selected.shot.id)}" title="${esc(track.name)} · ${track.slots.length}个镜头" ${track.enabled?'':'disabled'}>▣ ${esc(track.name)}</button><button class="camera-track-add" data-camera-track-add="${esc(track.id)}" aria-label="在摄影机轨道末尾添加镜头：${esc(track.name)}" title="在轨道末尾追加独立摄影机">＋</button></div><div class="motion-lane camera-lane" data-motion-lane="camera" data-motion-track-id="${esc(track.id)}">${track.slots.map(s=>clip(s)+markers(s)).join('')}</div></div>`;}).join('')||'<div class="motion-row"><span class="motion-label">摄影机 / 切镜</span><div class="motion-lane camera-lane" data-motion-lane="camera"></div></div>';

      const tracked=p.objects.filter(o=>o.actionEdits?.length||o.actionClips?.length||o.keyframes?.length||o.motion?.path?.length||(p.events||[]).some(e=>e.actorId===o.id));if(!tracked.length){const actor=p.objects.find(o=>o.kind==='person');if(actor)tracked.push(actor);}const actors=tracked.map(o=>`<div class="motion-row"><button class="motion-label" aria-label="选择对象轨道：${esc(o.name)}" data-motion-select="${esc(o.id)}">${esc(o.name)}</button><div class="motion-lane" data-motion-lane="object" data-motion-object-id="${esc(o.id)}">${o.motion?.path?.length?`<div class="motion-actor-bar" style="left:${pct(o.motion.start)}%;width:${Math.max(0,pct(Math.min(p.duration,motionEnd(o,p.duration),o.actionClips?.[0]?.start??p.duration)-o.motion.start))}%">走位</div>`:''}${(o.actionClips||[]).map(clip=>`<span class="motion-actor-bar" data-action-clip title="${esc(clip.name||'续写动作')} · ${clip.start.toFixed(2)}–${clip.end.toFixed(2)}秒" style="left:${pct(clip.start)}%;width:${pct(clip.end-clip.start)}%">${esc(clip.name||'续写动作')}</span>`).join('')}${(o.actionEdits||[]).flatMap(edit=>edit.clips).map(clip=>`<span class="motion-event" data-action-edit title="${esc(clip.name||'局部修改')} · ${clip.start.toFixed(2)}–${clip.end.toFixed(2)}秒" style="left:${pct(clip.start)}%;width:${pct(clip.end-clip.start)}%">${esc(clip.name||'局部修改')}</span>`).join('')}${(o.keyframes||[]).map((k,i)=>key(k.time,`data-motion-object-key="${i}" data-motion-object-id="${esc(o.id)}"`,`${o.name} 第${frame(k.time)}帧`)).join('')}</div></div>`).join('');
      surface.querySelector('.motion-surface').style.width=`${width+112}px`;surface.querySelector('.motion-surface').innerHTML=`<div class="motion-row ruler-row"><span class="motion-label">帧 / 30 FPS</span><div class="motion-lane motion-ruler" data-motion-lane="ruler">${ruler}</div></div>${cameraRows}${actors}<div class="motion-row"><span class="motion-label">事件 / 表演</span><div class="motion-lane" data-motion-lane="event">${(p.events||[]).map(e=>`<button class="motion-event" style="left:${pct(e.time)}%;width:${Math.max(1,pct(e.duration))}%" data-motion-event="${e.time}">${esc(e.name||e.action)}</button>`).join('')}</div></div><div class="motion-playhead" style="left:112px"><i></i></div>`;
    }
    updatePlayhead();
  }
  function updatePlayhead(){
    const inner=surface.querySelector('.motion-surface'),playhead=inner?.querySelector('.motion-playhead');if(!playhead)return;
    playhead.style.left=`${112+api.time()/api.project().duration*(parseFloat(inner.style.width)-112)}px`;
    if($('#motion-frame')!==document.activeElement)$('#motion-frame').value=frame(api.time());$('#motion-frame').max=frame(api.project().duration);
  }
  function startDrag(){document.documentElement.classList.add('timeline-dragging');window.getSelection()?.removeAllRanges();}
  function endDrag(){document.documentElement.classList.remove('timeline-dragging');}
  function refresh(force=false){if(disposed)return;if(api.viewport.focusPicking&&(!api.cameraSelected()||api.playing()||api.busy()))cancelFocusPick();const chosen=selection();if(selectedKey&&(!chosen||!api.cameraSelected()||Math.abs(api.time()-chosen.start-selectedKey.time)>.005))selectedKey=null;const deleteButton=surface.querySelector('[data-motion-delete-selected]');deleteButton.disabled=!selection()||api.busy()||api.playing();if(armed&&(api.playing()||api.busy()||!api.cameraSelected()||armed!==api.currentShot()?.shot.id))disarm();renderPanel(force);if(!drag)renderTracks(force);else updatePlayhead();}
  function seek(local){flushAuto();const s=api.currentShot();api.seek((s?.start||0)+local/FPS,s?.shot.id);refresh();}
  function changeKey(index,time){const s=api.currentShot();if(!s)return;api.changeShot(retimeCameraKey({...s.shot,keys:cameraKeys(s.shot)},index,time));api.seek(s.start+time,s.shot.id);selectKey(s.shot.id,time);}
  function remove(index,id){const s=id?slot(id):api.currentShot();if(!s)return;api.assertEditable();const key=cameraKeys(s.shot)[index];if(selectedKey?.id===s.shot.id&&Math.abs(selectedKey.time-key.time)<.001)selectedKey=null;api.changeShot(removeCameraKey({...s.shot,keys:cameraKeys(s.shot)},index));refresh(true);}
  function click(event){const e=event.target.closest('button,[data-camera-map]');if(!e)return;try{
    if(e.dataset.cameraTrackToggle){api.toggleCameraTrack(e.dataset.cameraTrackToggle);return;}if(e.dataset.cameraTrackAdd){api.addCameraClip(e.dataset.cameraTrackAdd);return;}
    if(e.hasAttribute('data-motion-add-camera')){api.addCameraTrack();return;}if(e.dataset.cameraTrackSelect){api.watchCamera(e.dataset.cameraTrackSelect);return;}
    if(e.dataset.motionSelect){api.selectObject(e.dataset.motionSelect);return;}if(e.hasAttribute('data-motion-height')){const expanded=e.textContent==='展开轨道';api.setTimelineHeight(expanded?320:204);e.textContent=expanded?'收起轨道':'展开轨道';return;}
    if(e.hasAttribute('data-motion-delete-selected')){deleteSelected();return;}
    if(e.hasAttribute('data-camera-focus-pick')){api.assertEditable();if(api.viewport.focusPicking){cancelFocusPick();api.status('已取消点选对焦。');}else{flushAuto();api.editCameraProperties();api.viewport.setFocusPicking(true);api.status('点击画面内的模型设置焦点；Esc取消。');}refresh();return;}
    if(e.hasAttribute('data-camera-remove')){api.removeCamera();return;}
    if(e.hasAttribute('data-camera-record')){api.record();return;}
    if(e.hasAttribute('data-camera-unfollow')){api.changeShot({...api.currentShot().shot,follow:''});refresh(true);return;}
    if(e.dataset.cameraJump!==undefined||e.dataset.cameraMap!==undefined){const i=+(e.dataset.cameraJump??e.dataset.cameraMap),s=api.currentShot();const t=cameraKeys(s.shot)[i].time;seek(frame(t));selectKey(s.shot.id,t);return;}
    if(e.hasAttribute('data-camera-prev')||e.hasAttribute('data-camera-next')){const s=api.currentShot(),f=frame(api.time()-s.start),keys=cameraKeys(s.shot),k=e.hasAttribute('data-camera-prev')?keys.filter(k=>frame(k.time)<f).at(-1):keys.find(k=>frame(k.time)>f);if(k)seek(frame(k.time));return;}
    if(e.dataset.cameraDelete!==undefined){remove(+e.dataset.cameraDelete);return;}
    if(e.dataset.motionZoom){zoom=e.dataset.motionZoom==='reset'?1:Math.max(.5,Math.min(8,zoom*(e.dataset.motionZoom==='in'?1.5:1/1.5)));refresh(true);return;}
    if(e.dataset.motionEvent!==undefined)api.seek(+e.dataset.motionEvent);
  }catch(error){api.status(error.message,true);refresh(true);}}
  function change(event){const e=event.target;try{
    if(e.dataset.cameraRange){const s=api.currentShot(),n=Number(e.value);if(!s||!e.value.trim()||!Number.isInteger(n))throw new Error('请输入整数帧');api.changeInterval(s.shot.id,e.dataset.cameraRange==='start'?n/FPS:s.start,e.dataset.cameraRange==='end'?n/FPS:s.start+s.shot.duration);refresh(true);return;}
    if(e.id==='camera-auto-key'){flushAuto();armed=e.checked?(api.currentShot()?.shot.id||''):'';if(!armed&&e.checked){api.record();armed=api.currentShot()?.shot.id||'';}refresh(true);return;}
    if(e.id==='camera-current-frame'){const f=Number(e.value),s=api.currentShot();if(!e.value.trim()||!Number.isInteger(f)||f<0||f>frame(recordEnd(s)))throw new Error('帧数必须在时间轴范围内');seek(f);return;}
    if(e.id==='motion-frame'){const f=Number(e.value);if(!e.value.trim()||!Number.isInteger(f)||f<0||f>frame(api.project().duration))throw new Error('时间轴帧数越界');flushAuto();(api.seekTimeline||api.seek)(f/FPS);return;}
    if(e.dataset.cameraRetime!==undefined){const f=Number(e.value);if(!e.value.trim()||!Number.isInteger(f))throw new Error('请输入整数帧');changeKey(+e.dataset.cameraRetime,f/FPS);return;}
    if(e.dataset.cameraEase!==undefined){const s=api.currentShot(),next={...structuredClone(s.shot),keys:cameraKeys(s.shot)};next.keys[+e.dataset.cameraEase].interpolation=e.value;api.changeShot(next);refresh(true);return;}
    if(e.dataset.cameraField||e.dataset.cameraPreset||e.id==='camera-dof'||e.id==='camera-focus-target'){api.assertEditable();cancelFocusPick();if(e.dataset.cameraPreset&&!e.value){const input=$('[data-camera-field="'+e.dataset.cameraPreset+'"]');input.focus();input.select();return;}const key=e.dataset.cameraField||e.dataset.cameraPreset||({ 'camera-dof':'dof','camera-focus-target':'focusTarget' }[e.id]),n=Number(e.value);if(!['dof','focusTarget'].includes(key)&&(!e.value.trim()||!Number.isFinite(n)))throw new Error('摄影机参数无效');const v=api.cameraPropertyView?.()||api.viewport.view(),d=v.target.map((x,i)=>x-v.position[i]),distance=Math.hypot(...d)||5;
      if(key.startsWith('position.')){if(Math.abs(n)>1000000)throw new Error('位置范围-1000000～1000000米');const i=+key.split('.')[1],delta=n-v.position[i];v.position[i]=n;v.target[i]+=delta;}
      else if(key==='yaw'||key==='pitch'){const yaw=key==='yaw'?n*rad:Math.atan2(d[0],-d[2]),pitch=key==='pitch'?n*rad:Math.asin(d[1]/distance);if(Math.abs(pitch)>89.9*rad)throw new Error('俯仰范围-89.9～89.9度');v.target=v.position.map((p,i)=>p+[Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),-Math.cos(yaw)*Math.cos(pitch)][i]*distance);}
      else if(['dof','aperture','focusDistance','focusTarget'].includes(key)){
        Object.assign(v,optics(v));
        if(key==='dof')v.dof=e.checked;
        if(key==='aperture'){if(n<.7||n>64)throw new Error('光圈范围 f/0.7～f/64');v.aperture=n;}
        if(key==='focusDistance'){if(n<.01||n>1000000)throw new Error('对焦距离范围0.01～1000000米');v.focusDistance=n;v.focusTarget='';}
        if(key==='focusTarget'){v.focusDistance=api.viewport.resolvedFocusDistance??v.focusDistance;v.focusTarget=e.value;}
      }
      else{if(key==='focal'&&(n<8||n>1200))throw new Error('焦段范围8～1200mm');v.fov=key==='focal'?focalToFov(n):n;if(v.fov<1||v.fov>140)throw new Error('视野范围1～140度');}
      (api.editCameraProperties||api.editCameraView)();api.viewport.setView(v);api.viewport.render();manual(v);refresh();
    }
  }catch(error){api.status(error.message,true);refresh(true);}}
  function at(event,lane){const r=lane.getBoundingClientRect();return Math.max(0,Math.min(frame(api.project().duration),Math.round((event.clientX-r.left)/r.width*api.project().duration*FPS)))/FPS;}
  function down(event){const key=event.target.closest('[data-motion-key],[data-motion-object-key]'),lane=event.target.closest('[data-motion-lane]');if(!lane||event.button!==0)return;try{
    const edge=event.target.closest('[data-camera-resize]'),clip=event.target.closest('[data-motion-shot]');
    if(!key&&(edge||clip)){api.assertEditable();if(api.playing())throw new Error('请先暂停再调整机位区间');event.preventDefault();if(event.detail<2)lastClickView=api.viewport.view();flushAuto();const s=slot(edge?.dataset.motionShotId||clip.dataset.motionShot);drag={interval:true,element:surface,lane,pointer:event.pointerId,shot:s,edge:edge?.dataset.cameraResize||'move',start:event.clientX,moved:false,range:{start:s.start,end:s.start+s.shot.duration},clickTime:at(event,lane)};surface.setPointerCapture(event.pointerId);startDrag();return;}
    if(key){api.assertEditable();event.preventDefault();const s=key.dataset.motionShotId?slot(key.dataset.motionShotId):null,index=+(key.dataset.motionKey??key.dataset.motionObjectKey),initialTime=s?s.start+cameraKeys(s.shot)[index].time:api.project().objects.find(o=>o.id===key.dataset.motionObjectId).keyframes[index].time;drag={element:key,lane,pointer:event.pointerId,shot:s,index,object:key.dataset.motionObjectId,start:event.clientX,time:initialTime,initialTime,moved:false};key.setPointerCapture(event.pointerId);startDrag();}
    else{event.preventDefault();if(event.detail<2)lastClickView=api.viewport.view();flushAuto();selectedKey=null;drag={scrub:true,element:lane,lane,pointer:event.pointerId,time:at(event,lane),shot:slot(lane.dataset.motionTrackId)};lane.setPointerCapture(event.pointerId);startDrag();(api.seekTimeline||api.seek)(drag.time);refresh();}
  }catch(error){drag=null;endDrag();api.status(error.message,true);}}
  function move(event){if(!drag||event.pointerId!==drag.pointer)return;event.preventDefault();const delta=(event.clientX-drag.start)/drag.lane.getBoundingClientRect().width*api.project().duration;
    if(drag.interval){drag.moved||=Math.abs(event.clientX-drag.start)>3;if(!drag.moved)return;const d=drag,s=d.shot,round=n=>Math.round(n*FPS)/FPS,min=.1,max=api.project().duration,peers=cameraTracks(api.project()).find(t=>t.slots.some(x=>x.shot.id===s.shot.id)).slots.filter(x=>x.shot.id!==s.shot.id),left=Math.max(0,...peers.filter(x=>x.end<=s.start+.00001).map(x=>x.end)),right=Math.min(max,...peers.filter(x=>x.start>=s.end-.00001).map(x=>x.start));
      let start=s.start,end=s.start+s.shot.duration;if(d.edge==='start')start=Math.max(left,Math.min(end-min,round(start+delta)));else if(d.edge==='end')end=Math.min(right,Math.max(start+min,round(end+delta)));else{start=Math.max(left,Math.min(right-s.shot.duration,round(start+delta)));end=start+s.shot.duration;}d.range={start,end};
      const clip=[...d.lane.querySelectorAll('[data-motion-shot]')].find(e=>e.dataset.motionShot===s.shot.id);clip.style.left=start/max*100+'%';clip.style.width=(end-start)/max*100+'%';clip.querySelector('small').textContent=`${frame(start)}–${frame(end)}`;
      d.lane.querySelectorAll('[data-motion-key]').forEach(e=>{if(e.dataset.motionShotId===s.shot.id){const k=cameraKeys(s.shot)[+e.dataset.motionKey],local=d.edge==='move'?k.time:k.time*(end-start)/s.shot.duration;e.style.left=`clamp(10px,${(start+local)/max*100}%,calc(100% - 10px))`;}});return;
    }
    if(drag.scrub){drag.time=at(event,drag.lane);(api.seekTimeline||api.seek)(drag.time);return;}
    drag.time=Math.max(0,Math.min(frame(api.project().duration),Math.round((drag.initialTime+delta)*FPS)))/FPS;drag.moved||=Math.abs(event.clientX-drag.start)>3;drag.element.style.left=`clamp(10px,${drag.time/api.project().duration*100}%,calc(100% - 10px))`;
  }
  function up(event){if(!drag||event.pointerId!==drag.pointer)return;const d=drag;drag=null;endDrag();try{
    if(d.interval){if(d.moved){api.changeInterval(d.shot.shot.id,d.range.start,d.range.end);}else api.seek(d.clickTime,d.shot.shot.id);refresh(true);return;}
    if(d.scrub){(api.seekTimeline||api.seek)(d.time);refresh(true);return;}
    if(d.moved){if(d.shot){const shot={...d.shot.shot,keys:cameraKeys(d.shot.shot)},local=d.time-d.shot.start;if(parallelCameras(api.project())||shot.id===api.project().shots.at(-1)?.id)shot.duration=Math.max(shot.duration,local);api.changeShot(retimeCameraKey(shot,d.index,local));}else api.retimeObject(d.object,d.index,d.time);}
    const t=d.moved?d.time:d.shot?d.shot.start+cameraKeys(d.shot.shot)[d.index].time:api.project().objects.find(o=>o.id===d.object).keyframes[d.index].time;api.seek(t,d.shot?.shot.id);if(d.shot)selectKey(d.shot.shot.id,t-d.shot.start,{focus:true});
  }catch(error){api.status(error.message,true);}refresh(true);}
  function cancelDrag(){endDrag();if(drag){drag=null;refresh(true);}}
  function context(event){const e=event.target.closest('[data-motion-key],[data-motion-object-key]');if(!e)return;event.preventDefault();try{api.assertEditable();if(e.dataset.motionKey!==undefined)remove(+e.dataset.motionKey,e.dataset.motionShotId);else api.removeObjectKey(e.dataset.motionObjectId,+e.dataset.motionObjectKey);}catch(error){api.status(error.message,true);}refresh(true);}
  function double(event){const lane=event.target.closest('.camera-lane');if(!lane||event.target.closest('.motion-key'))return;try{const view=lastClickView||api.viewport.view(),t=at(event,lane),s=slot(event.target.closest('[data-motion-shot]')?.dataset.motionShot)||trackSlot(lane.dataset.motionTrackId,t);api.recordAt(s?.shot.id,t,view);refresh(true);}catch(error){api.status(error.message,true);}}
  function keydown(e){if(e.key==='Escape'&&api.viewport.focusPicking){cancelFocusPick();refresh();}if(e.key==='Escape'&&drag)cancelDrag();if(e.key==='Enter'&&e.target.matches('[data-camera-map]'))e.target.click();if(e.key==='Enter'&&e.target.matches('#camera-current-frame,[data-camera-retime],[data-camera-field],[data-camera-range],#motion-frame'))e.target.blur();}
  document.addEventListener('click',click);document.addEventListener('change',change);document.addEventListener('keydown',keydown);surface.addEventListener('pointerdown',down);surface.addEventListener('pointercancel',cancelDrag);surface.addEventListener('lostpointercapture',cancelDrag);window.addEventListener('blur',cancelDrag);document.addEventListener('pointermove',move);document.addEventListener('pointerup',up);surface.addEventListener('contextmenu',context);surface.addEventListener('dblclick',double);
  return {refresh,renderPanel,clearSelection(){selectedKey=null;},pickFocus,cancelFocusPick,manual,flushAuto,disarm,selectKey,deleteSelected,dispose(){settingHelp.dispose();endDrag();drag=null;cancelFocusPick();disposed=true;clearTimeout(autoTimer);document.removeEventListener('click',click);document.removeEventListener('change',change);document.removeEventListener('keydown',keydown);document.removeEventListener('pointermove',move);document.removeEventListener('pointerup',up);window.removeEventListener('blur',cancelDrag);surface.remove();}};
}
