import {setServiceBase,studioFetch} from './service.mjs';
import {motionGeometry,insertMotionAnchor,removeMotionAnchor} from './motion-curves.mjs';
import {catalog,parameterDefaults,clone,uid,freshProject,validate,transaction,template,templates,sceneSnapshot,sampleShot,defaultMotion} from './core.mjs';
import {Viewport} from './viewport.mjs';
import {runAgent,requestAgent} from './agent.mjs';
import {createProgramExecutor} from './program-client.mjs';
import {mountAssistant} from './assistant.mjs';
import {sameSetSetting} from './set-settings.mjs';
import {recordVideo} from './media.mjs';
import './workbench.css';
import {mountAppearance} from './appearance.mjs';
import {mountPanels} from './panels.mjs';
import {mountCameraEditor} from './camera-editor.mjs';
import {mountConstruction} from './construction.mjs';
import {dockIcon} from './dock-icons.mjs';
import cameraLockIcon from './third_party/phosphor-ai-set/camera-lock.svg';
import cameraUnlockIcon from './third_party/phosphor-ai-set/camera-unlock.svg';
import {cameraShotAt,cameraKeys,putCameraKey,cameraSlots,parallelCameras,cameraTimelineEnd,materializeCameraStarts,retimeCameraInterval,cameraTracks,enabledCameraSlots,cameraEnabled,appendCameraClip,setCameraTrackEnabled,cameraClipLimit} from './camera-track.mjs';

const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let hostVisible=parent===window;
const routeActive=()=>hostVisible&&!document.hidden;
function refreshActivity(){
  if(routeActive()&&!frameId){last=performance.now();frameId=requestAnimationFrame(tick);}
  else if(!routeActive()){cancelAnimationFrame(frameId);frameId=0;playing=false;}
}
let project=freshProject(),selected='',mode='scene',placement='select',history=[],future=[],session=null,providers=[],job=null,draft=null,time=0,playing=false,previewCamera=false,last=performance.now(),frameId=0,disposed=false;
let selectedIds=new Set(),assistant=null;
let cameraInspectorOnly=false;
let cameraLive=false,cameraPreviewImmersive=false,cameraViewLocked=false,previewReturnFocus=null;
let cameraShotId='',cameraTrackSignature='',monitorId='',monitorSignature='',lastMonitorDraw=-Infinity;
let worldView=null,colorGesture=null;let appearance=null;let cameraEditor=null,cameraSelected=false;let construction=null;let extensions=null;let changed=false,saveTimer=null,currentScene='',pending=new Map(),busy=false,caption='';
document.body.innerHTML=`<header><div class="brand">◉ <b>AI片场</b><span>WORLD / STAGE / SHOOT</span></div><input id="project-name" aria-label="工程名称" maxlength="200"><span id="saved" role="status">本地片场</span><button data-action="templates">场景模板</button><button data-action="undo" title="Ctrl+Z">↶ 撤销</button><button data-action="redo" title="Ctrl+Shift+Z">↷</button><button data-action="export-project">导出工程</button><button data-action="import-project">导入</button><button data-action="toggle-inspector" class="layout-toggle" aria-expanded="true" aria-controls="ai-set-inspector">收起右侧面板</button><button data-action="close" class="subtle">返回视频创作 ×</button></header>
<main><nav class="dock" aria-label="片场工具"><small>搭世界</small>${[['environment','环境'],['scene','场景'],['actor','角色'],['scenes','场次'],['shoot','拍摄'],['assets','素材']].map(([k,n])=>`<button data-mode="${k}" aria-label="${n}" title="${n}">${dockIcon(k)}${n}</button>`).join('')}<div class="dock-bottom"><button data-action="help" title="操作帮助">?</button></div></nav>
<aside class="library"><div class="panel-title"><h2 id="panel-title">搭建场景</h2><button data-action="home" title="查看全景">⌖</button></div><section id="library-content"></section></aside>
<div class="stage"><div id="viewport"></div><button class="camera-view-lock" data-action="camera-view-lock" aria-label="锁定摄影机视角" aria-pressed="false" title="锁定摄影机视角，专注设计镜头" hidden>${cameraUnlockIcon}</button><button class="monitor-launcher" id="ai-set-monitor-launcher" data-action="toggle-monitor" aria-label="展开摄影机监视器" title="展开摄影机监视器" aria-controls="ai-set-camera-monitor" aria-expanded="false" hidden><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8M12 17v4" stroke-linecap="round"/></svg></button><section class="camera-monitor" id="ai-set-camera-monitor" aria-label="摄影机监视器"><div class="monitor-heading"><div class="monitor-label"><span>摄影机监视器</span><small id="monitor-state">未添加机位</small></div><button class="monitor-minimize" data-action="toggle-monitor" aria-label="最小化摄影机监视器" title="最小化摄影机监视器" aria-controls="ai-set-camera-monitor" aria-expanded="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M5 17h14" stroke-linecap="round"/></svg></button></div><button class="monitor-picture" data-action="monitor-view" aria-label="进入监视摄影机视角" title="点击进入此摄影机视角"><canvas id="monitor-canvas" hidden></canvas><span id="monitor-empty">记录机位后可预览</span></button><select id="monitor-camera" aria-label="选择监视摄影机"><option value="">自动切镜</option></select><div class="monitor-exports"><button data-action="export-monitor">导出此机位</button><button data-action="export-cameras">导出全部机位</button></div></section><div class="stage-controls"><div class="stage-toolbar"><button class="pill stage-tools-toggle" data-action="toggle-tools" aria-label="收起片场工具" title="收起片场工具" aria-expanded="true" aria-controls="ai-set-stage-tools"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m14 7 5-5 3 3-5 5M4 20l10-10M3 5l2-2 5 5-2 2-5-5Zm6 4 11 11"/></svg></button><div class="stage-top" id="ai-set-stage-tools" role="toolbar" aria-label="片场工具"><span class="pill" id="world-time">14:00</span><select class="pill" id="navigation-mode" aria-label="取景模式"><option value="orbit">环绕取景</option><option value="walk">步行进入</option><option value="fly">自由飞行</option></select><button class="pill" data-action="camera">世界视角</button><button class="pill" data-action="toggle-paths" aria-pressed="true" title="全局显示或隐藏对象动线；移动中的对象自动隐藏动线">隐藏动线</button><label class="pill lens-label">视角 <input id="fov" type="number" min="1" max="140" step="1" value="45" aria-label="镜头视野">°</label><button class="pill" data-action="camera-edit">编辑运镜</button><button class="pill" data-action="camera-key" title="K：记录摄影机位置、朝向、焦段、景深、光圈和焦点">◆ 录制关键帧 K</button><button class="pill" data-action="snapshot">拍摄 PNG</button><button class="pill" data-action="add-shot">＋ 记录机位</button></div></div><div id="placement-hint" class="hint">右键转向 · Alt 拖动环绕 · 中键或 Shift 平移 · 滚轮缩放 · 双击聚焦</div></div><div id="subtitle"></div><div class="ai-bar" id="ai-assistant-panel"><div class="ai-title"><b>✦ 片场助手</b><span>用文字搭景、排戏、运镜</span><button data-action="ai-settings" title="助手设置">⚙</button><button data-action="toggle-assistant" title="收纳片场助手" aria-label="收纳片场助手" aria-controls="ai-assistant-panel" aria-expanded="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M5 17h14" stroke-linecap="round"/></svg></button></div><div id="ai-settings" hidden><select id="provider" aria-label="AI平台"></select><select id="model" aria-label="AI模型"></select><button type="button" data-action="open-assistant-settings">配置 AI 助手</button></div><div class="ai-input"><textarea id="instruction" rows="2" placeholder="在海边建一座灯塔，让两个人沿街走来，再加一个跟拍镜头…" aria-label="片场指令"></textarea><button data-action="run-ai" class="primary">发送 ↵</button><button data-action="cancel" hidden>取消</button></div><div id="status" role="status">从模板开始，或在左侧选择构件，点击地面放置。</div><div id="draft-actions" hidden><span>AI方案已预览，确认后保存到片场</span><button data-action="apply-draft" class="primary">应用方案</button><button data-action="discard-draft">放弃</button></div></div><button class="assistant-launcher" id="ai-assistant-launcher" data-action="open-assistant" title="展开片场助手" aria-label="展开片场助手" aria-controls="ai-assistant-panel" aria-expanded="false" hidden><span aria-hidden="true">✦</span></button></div>
<aside class="inspector" id="ai-set-inspector"><div class="panel-title"><h2>属性</h2><span id="object-count"></span><button class="panel-collapse" data-action="toggle-inspector" aria-expanded="true" aria-controls="ai-set-inspector" aria-label="折叠右侧面板">‹</button></div><section id="inspector-content"></section></aside></main>
<div id="camera-track" aria-label="镜头运动轨道"><div class="camera-track-controls"><select id="camera-shot" aria-label="当前运镜镜头"></select><label>镜头内 <input id="camera-time" aria-label="镜头内时间" type="number" min="0" step="0.01"> s</label><div id="camera-key-strip"></div><select id="camera-interpolation" aria-label="新关键帧插值"><option value="smooth">平滑</option><option value="linear">匀速</option><option value="hold">保持</option></select><span id="camera-state"></span><button class="timeline-collapse" data-action="toggle-timeline" aria-expanded="true" aria-controls="camera-track">收起时间轴</button></div></div><footer><button data-action="play" id="play">▶ 预演</button><input id="timeline" type="range" min="0" max="10" step="0.01" value="0" aria-label="预演时间"><span id="clock">0.0 / 10.0s</span><label>片长 <input id="duration" type="number" min="0.1" max="300" step="0.1" value="10"> s</label><select id="resolution" aria-label="输出尺寸"><option value="1280x720">16:9 · 720p</option><option value="1920x1080">16:9 · 1080p</option><option value="720x1280">9:16 · 720p</option><option value="1024x1024">1:1 · 1K</option></select><button data-action="storyboard">分镜图组</button><label class="check"><input id="burn-subtitles" type="checkbox">对白字幕</label><button data-action="export-all-scenes">全片拼接</button><button data-action="export-video" class="primary">导出白模为参考</button></footer>
<dialog id="template-dialog"><div class="dialog-heading"><div><small>START WITH A WORLD</small><h1>从一个世界，开始拍戏。</h1><p>选择可继续编辑的程序化场景，或从空白开始。</p></div><button data-action="dismiss-template" aria-label="关闭模板">×</button></div><div class="template-grid">${Object.entries(templates).map(([k,n],i)=>`<button data-template="${k}" class="template-card"><div class="template-art art-${k}"><span>${['○','♧','⌂','▥','⛩','▤'][i%6]}</span></div><b>${n}</b><small>${k==='blank'?'自由构建你的片场':'建筑 · 环境 · 角色，可逐件编辑'}</small></button>`).join('')}</div><p class="muted">本地构件与预演可离线使用；AI编排使用设置中已配置的模型。</p></dialog>
<input id="project-file" type="file" accept="application/json,.json" hidden>`;

const viewport=new Viewport($('#viewport'),{onCameraCommit:kind=>cameraEditor?.manual(viewport.view(),kind),onCameraChange:()=>editCameraView(),onPreviewExit:()=>!cameraViewLocked&&exitCameraPreview(),onFocusPick:id=>cameraEditor?.pickFocus(id),onCameraPick:selectCameraProperties,onMotionEditStart:id=>{assertEditable();editCameraView();const o=project.objects.find(o=>o.id===id);time=Math.min(o.motion.start,project.duration);updateClock();viewport.render(time);},onMotionAnchorSelect:()=>{cameraSelected=false;renderInspector();},onMotionEdit:(id,motion)=>saveMotionEdit(id,motion),onMotionInsert:hit=>{assertEditable();const o=project.objects.find(o=>o.id===hit.id);if(!o||o.locked)throw new Error('对象不存在或已锁定');const motion=insertMotionAnchor(o,hit.segment,hit.t);selected=o.id;cameraSelected=false;cameraEditor?.disarm();editCameraView();time=Math.min(o.motion.start,project.duration);viewport.select(o.id);viewport.motionPaths.selectAnchor(o.id,hit.segment);saveMotionEdit(o.id,motion);status('已增加动线锚点；拖动方形点改位置、圆形控制柄改曲率，Ctrl+Z撤销。');},onPick:(id,options)=>setObjectSelection(id,options),onError:message=>status(message,true),onSculpt:(point,end)=>extensions?.sculpt(point,end),onMove:(id,position)=>{if(!extensions?.move(id,position))edit([{type:'update',id,changes:{position}}]);},onPlace:(kind,position)=>{
  if(busy||draft)return;if(extensions?.place(kind,position))return;if(kind==='path'){const o=project.objects.find(x=>x.id===selected);if(!o)return status('请先选择对象',true);const motion=o.motion||defaultMotion(),path=[...motion.path,position];try{saveMotionEdit(o.id,{...motion,path,...(motion.curves?{curves:[...motion.curves,null]}:{})});}catch(error){status(error.message,true);}}
  else edit([{type:'add',kind,position}]);
}});
const programExecutor=createProgramExecutor(viewport);
worldView=viewport.view();
appearance=mountAppearance({resize:()=>viewport.resize(),monitorChanged:()=>{lastMonitorDraw=-Infinity;},assistantChanged:()=>assistant?.syncLayout()});
assistant=mountAssistant({appearance,status,busy:()=>busy,hasDraft:()=>!!draft});
const pathVisibilityKey='minimax.ai-set.paths-visible.v1';
try{viewport.motionPaths.visible=localStorage.getItem(pathVisibilityKey)!=='false';}catch{}
function updatePathToggle(){const b=$('[data-action="toggle-paths"]');b.textContent=viewport.motionPaths.visible?'隐藏动线':'显示动线';b.setAttribute('aria-pressed',String(viewport.motionPaths.visible));}
updatePathToggle();
const readControl=id=>$(id).value;
const writeControl=(id,value)=>{$(id).value=value;};
const layoutOptions={save:false};
const currentAssistantChoice=()=>({provider:readControl('#provider'),model:readControl('#model')});
function selectAssistantChoice(choice){
  if(!choice||!providers.some(provider=>provider.id===choice.provider&&provider.chat_models.includes(choice.model)))return;
  writeControl('#provider',choice.provider);
  models(choice.model);
}
const collapseControl=name=>[
  ()=>document.documentElement.dataset[name+'Collapsed']==='true',
  value=>appearance.setCollapsed(name,value,layoutOptions)
];
const workbenchControls={
  resolution:[()=>readControl('#resolution'),value=>writeControl('#resolution',value)],
  burnSubtitles:[()=>$('#burn-subtitles').checked,value=>{$('#burn-subtitles').checked=value;}],
  navigation:[()=>readControl('#navigation-mode'),value=>{writeControl('#navigation-mode',value);viewport.setNavigation(value);if(previewCamera)cameraLive=true;}],
  viewportFov:[()=>viewport.camera.fov,value=>{viewport.setView({...viewport.view(),fov:value});if(worldView)worldView={...worldView,fov:value};}],
  cameraInterpolation:[()=>readControl('#camera-interpolation'),value=>writeControl('#camera-interpolation',value)],
  pathsVisible:[()=>viewport.motionPaths.visible,value=>{viewport.motionPaths.visible=value;updatePathToggle();}],
  assistantDock:[()=>readControl('#assistant-dock'),value=>assistant.setDock(value,{persist:false})],
  assistantChoice:[currentAssistantChoice,selectAssistantChoice],
  monitorCamera:[()=>monitorId,value=>{monitorId=value;lastMonitorDraw=-Infinity;if(previewCamera){cameraShotId=value;cameraLive=false;}}],
  timelineCollapsed:collapseControl('timeline'),
  inspectorCollapsed:collapseControl('inspector'),
  assistantCollapsed:collapseControl('assistant'),
  toolsCollapsed:[()=>document.documentElement.dataset.toolsCollapsed==='true',value=>appearance.setTools(value,layoutOptions)],
  monitorCollapsed:[()=>document.documentElement.dataset.monitorCollapsed==='true',value=>appearance.setMonitor(value,layoutOptions)],
  timelineHeight:[()=>Number($('#timeline-resizer').getAttribute('aria-valuenow')),value=>appearance.setTimelineHeight(value,layoutOptions)],
  libraryWidth:[()=>Math.max(160,Math.round($('.library').getBoundingClientRect().width)),value=>appearance.setPanelWidth('library',value,{persist:false})],
  inspectorWidth:[()=>Math.max(240,Math.round($('.inspector').getBoundingClientRect().width)),value=>appearance.setPanelWidth('inspector',value,{persist:false})]
};
const readWorkbenchSettings=()=>Object.fromEntries(Object.entries(workbenchControls).map(([key,[read]])=>[key,read()]));
const previousWorkbenchValues={};
let appliedWorkbenchSettings={};
function syncWorkbenchSettings(settings={}){
  if(Object.keys(workbenchControls).every(key=>sameSetSetting(settings[key],appliedWorkbenchSettings[key])))return;
  const current=readWorkbenchSettings();
  for(const [key,[,write]] of Object.entries(workbenchControls)){
    if(sameSetSetting(settings[key],appliedWorkbenchSettings[key]))continue;
    if(!Object.hasOwn(appliedWorkbenchSettings,key))previousWorkbenchValues[key]=current[key];
    write(settings[key]??previousWorkbenchValues[key]);
  }
  appliedWorkbenchSettings=settings;
}
function status(text,error=false){if(assistant?.report(text))return;$('#status').hidden=false;$('#status').textContent=text;$('#status').dataset.error=String(error);}
function setBusy(value){busy=value;assistant?.setState();if(value)cameraEditor?.disarm();viewport.disabled=value||!!draft;document.querySelectorAll('[data-edit],#project-name,#duration,#project-file,#camera-shot,#camera-time,#motion-frame,#camera-current-frame,#camera-interpolation,[data-camera-range]').forEach(e=>e.disabled=value||!!draft);$('#timeline').disabled=value;$('#instruction').disabled=value;document.querySelector('[data-action="run-ai"]').hidden=value;document.querySelector('[data-action="cancel"]').hidden=!value;updateMonitorControls();}
function assertEditable(){if(busy||draft)throw new Error(draft?'请先应用或放弃当前AI方案':'请等待当前操作完成，或取消');}
function pushUndo(){history.push(clone(project));if(history.length>30)history.shift();future=[];}
function flushProject(){if(session){parent.postMessage({type:'storyai:ai-set-project',payload:{project,instanceId:session.instanceId}},location.origin);}else{try{localStorage.setItem('minimax.ai-set.standalone.v1',JSON.stringify(project));$('#saved').textContent='已保存到本机';}catch{status('本机缓存空间不足，请导出工程',true);}}changed=false;void extensions?.persist();}
function persist(){saveCurrentScene(project);changed=true;$('#saved').textContent='正在保存…';clearTimeout(saveTimer);saveTimer=setTimeout(flushProject,180);}
function commit(p,options){colorGesture=null;validate(p);pushUndo();project=p;playing=false;update(options);persist();}
function edit(ops){try{assertEditable();commit(transaction(project,ops));}catch(e){status(e.message,true);viewport.setProject(project);}}
function update({preserveLibrary=false}={}){viewport.setProject(project);syncWorkbenchSettings(project.settings);viewport.select(selected,{preserveAnchor:true});syncAssistantSelection();$('#project-name').value=project.name;$('#duration').value=project.duration;$('#timeline').max=project.duration;time=Math.min(time,project.duration);$('#object-count').textContent=`${project.objects.length} 件`;$('#world-time').textContent=`${String(Math.floor(project.environment.hour)).padStart(2,'0')}:${String(Math.round(project.environment.hour%1*60)).padStart(2,'0')}`;if(!preserveLibrary)renderLibrary();renderInspector();updateClock();setBusy(busy);}
function option(k,v,n){return `<option value="${esc(k)}" ${k===v?'selected':''}>${esc(n||k)}</option>`;}
function input(label,key,value,type='number',attrs=''){return `<label class="field">${label}<input data-edit data-field="${key}" type="${type}" value="${esc(value)}" ${attrs}></label>`;}
function renderSceneObjects(objects){
  const actors=mode==='actor';
  const heading=actors
    ? `<div class="section-label scene-object-heading"><span>场景对象</span><div class="scene-object-switches"><label class="check"><input id="show-actor-names" type="checkbox" ${objects.length?'data-edit':'disabled'}>显示名称</label><label class="check"><input id="hide-actors" data-edit type="checkbox" ${viewport.hideActors?'checked':''}>隐藏角色</label></div></div>`
    : '<div class="section-label">场景对象</div>';
  const rows=objects.map((o,i)=>{
    const nameId=`scene-object-name-${i}`,actionId=`scene-object-visibility-${i}`,id=esc(o.id);
    const rename=actors&&!o.locked?' data-actor-name title="双击修改名称"':'';
    return `<div class="object-row">
      <button type="button" data-select="${id}" class="${selected===o.id?'active':''}"><span>${i+1}. <span id="${nameId}"${rename}>${esc(o.name)}</span></span>${o.locked?'<small>锁定</small>':''}</button>
      <button type="button" data-object-visibility="${id}" data-edit aria-labelledby="${actionId} ${nameId}"><span id="${actionId}">${o.visible?'隐藏':'显示'}</span></button>
    </div>`;
  });
  return heading+`<div class="object-list">${rows.join('')}</div>`;
}
function renderLibrary(){const body=$('#library-content');$('#panel-title').textContent={scene:'搭建场景',environment:'环境与时间',actor:'角色与走位',scenes:'场次与剧本',shoot:'镜头与剪辑',assets:'片场素材',timeline:'多轨时间轴',collaboration:'版本与分享'}[mode];document.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));
  if(['scene','actor','environment'].includes(mode)){
    const kinds=Object.entries(catalog).filter(([k,v])=>mode==='actor'?k==='person':mode==='environment'?v[1]==='环境':v[1]!=='角色');
    const objects=project.objects.filter(o=>mode==='actor'?o.kind==='person':mode==='environment'?catalog[o.kind][1]==='环境':o.kind!=='person');
    body.innerHTML=(mode==='environment'?`<div class="section-label">光、天气和白模</div><label class="field">世界时间 <output>${$('#world-time').textContent}</output><input data-env="hour" data-edit type="range" min="0" max="24" step="0.25" value="${project.environment.hour}"></label><label class="field">天气<select data-env="weather" data-edit>${[['clear','晴天'],['cloudy','阴天'],['fog','雾'],['rain','雨天光照'],['snow','雪景地面']].map(([k,n])=>option(k,project.environment.weather,n)).join('')}</select></label><label class="check"><input data-env="whitebox" data-edit type="checkbox" ${project.environment.whitebox?'checked':''}>统一白模材质</label><label class="check"><input data-env="shadows" data-edit type="checkbox" ${project.environment.shadows?'checked':''}>太阳阴影</label><label class="field">雾浓度<input data-env="fog" data-edit type="range" min="0" max="0.04" step="0.001" value="${project.environment.fog}"></label><label class="field">地面颜色<input data-env="ground" data-edit type="color" value="${project.environment.ground}"></label><div class="section-label">自然构件</div>`:'')+
      `<button class="wide ${placement==='select'?'active':''}" data-place="select">↖ 选择与拖动</button><p class="muted construction-help">拖动卡片到三维区，松手落地；也可点击后在地面连续放置。</p><input id="construction-search" aria-label="搜索搭建构件" placeholder="搜索建筑、道具、家具…"><div class="catalog">${kinds.map(([k,[n,c]])=>`<button data-place="${k}" data-construction-kind="${k}" draggable="false" title="拖入三维区放置，或点击后在地面放置" class="${placement===k?'active':''}">${k!=='model'?`<img data-kind-preview="${k}" alt="" draggable="false">`:''}<span>${k==='person'?'♙':c==='建筑'?'⌂':c==='环境'?'♧':'◇'}</span>${k==='model'?'导入 GLB 模型':n}</button>`).join('')}</div>`+
      (mode==='actor'?'<p class="muted">点击地面放置角色。选中角色后可绘制动线、设定速度、开始时间和姿势。</p><button class="wide" data-action="crowd">＋ 在视线中心添加 8 人</button>':'')+
      renderSceneObjects(objects);
    if(mode==='actor'){
      const checkbox=$('#show-actor-names');
      checkbox.disabled=!objects.length||busy||!!draft;
      checkbox.checked=objects.length>0&&objects.every(o=>o.showName);
      checkbox.indeterminate=!checkbox.checked&&objects.some(o=>o.showName);
    }
  }else if(mode==='shoot'){
    body.innerHTML=`<p class="muted">世界视角可查阅机位模型。新增摄影机轨道可重叠拍摄；旧机位仍支持按顺序切镜。下方轨道选择镜头和时间，调整取景后按 K；也可设置起终点或跟拍。</p><button data-action="add-camera-track" class="wide primary">＋ 摄影机轨道（并行拍摄）</button><button data-action="add-shot" class="wide">＋ 记录当前机位</button><div class="shot-list">${project.shots.map((s,i)=>`<article><div class="shot-number">${String(i+1).padStart(2,'0')}</div><div class="shot-info"><input aria-label="镜头名称" data-shot-name="${i}" data-edit value="${esc(s.name)}"><label>时长 <input data-shot-duration="${i}" data-edit type="number" min="0.1" max="300" step="0.1" value="${s.duration}"> s</label><div><button data-shot-view="${i}">取景</button><button data-shot-start="${i}">设起点</button><button data-shot-end="${i}">设终点</button><button data-shot-up="${i}">↑</button><button data-shot-delete="${i}" aria-label="删除镜头">×</button></div><select aria-label="跟拍对象" data-shot-follow="${i}" data-edit>${option('',s.follow||'','自定义运镜（无跟拍）')}${project.objects.map(o=>option(o.id,s.follow,o.name)).join('')}</select><textarea data-shot-prompt="${i}" aria-label="镜头生成提示词" data-edit rows="2" placeholder="后续AI生成的镜头描述">${esc(s.prompt||'')}</textarea></div></article>`).join('')}</div><button data-action="match-duration" class="wide">片长对齐机位最晚结束</button>`;
  }else if(mode==='scenes'){
    body.innerHTML=`<p class="muted">每场保存环境、角色走位、对白与镜头。切换场次前自动保存当前场的最新编辑。</p><button class="wide primary" data-action="save-scene">＋ 保存当前场次</button><div class="scene-list">${project.scenes.map((s,i)=>`<article><button data-scene="${i}" class="${s.id===currentScene?'active':''}">${esc(s.name)}</button><button data-scene-delete="${i}" aria-label="删除场次">×</button></article>`).join('')}</div><div class="section-label">对白与时序</div><p class="muted">格式：秒 | 人名 | 台词。预演显示对白，不包含配音。</p><textarea id="script-input" aria-label="场次剧本" data-edit rows="9" placeholder="0 | 导演 | 准备，开始！">${esc(project.script.map(l=>`${l.time} | ${l.who} | ${l.text}`).join('\n'))}</textarea><button class="wide" data-action="save-script">更新对白</button><button class="wide" data-action="download-script">导出分镜与剧本</button>`;
  }else {body.innerHTML=`<div class="section-label">连入画布的参考素材</div><p class="muted">文本、图片和视频可作为AI编排参考。生成结果通过下方按钮回传画布，可继续连接图片和视频生成节点。</p>${(session?.references||[]).map(r=>r.kind==='image'?`<img class="reference-image" src="${esc(r.url)}" alt="${esc(r.name||'参考图')}">`:`<div class="reference-text">${esc(r.name||r.text?.slice(0,120)||'参考素材')}</div>`).join('')||'<div class="empty">连接文字、图片或视频节点后重新打开片场。</div>'}<button data-action="snapshot" class="wide">当前画面 → 画布</button><button data-action="storyboard" class="wide">全部机位 → 分镜图组</button><button data-action="generation-nodes" class="wide primary">创建镜头生成节点</button><p class="muted">按机位回传白模参考图和镜头提示词，接入已有图片生成节点；点击节点内生成后调用你配置的图片接口。</p>`;}
  extensions?.renderLibrary(mode);construction?.refresh();
}
function saveMotionEdit(id,motion){
  assertEditable();const o=project.objects.find(o=>o.id===id);if(!o||o.locked)throw new Error('对象不存在或已锁定');
  const finish=motion.start+motionGeometry({...o,motion}).total/motion.speed*(motion.loop?2:1);
  const end=Math.min(finish,motion.end??Infinity);
  commit(transaction(project,[{type:'duration',value:Math.max(project.duration,Math.min(300,Math.ceil(end*10)/10))},{type:'update',id,changes:{motion}}]));
  if(end>300)status(motion.loop?'动线往返超过300秒片长，请提高移动速度。':'动线超过300秒片长，请提高移动速度以抵达终点。',true);
}
function deleteMotionAnchor(){
  const choice=viewport.motionPaths.anchorSelection;if(!choice&&viewport.drag?.motionEdit){viewport.cancelMotionEdit();status('请先选择方形动线锚点再删除。');return true;}if(!choice||choice.id!==selected||cameraSelected)return false;
  try{assertEditable();viewport.cancelMotionEdit();const o=project.objects.find(o=>o.id===choice.id);if(!o||o.locked)throw new Error('对象不存在或已锁定');if(choice.index<0){status('动线锚点已全部删除，模型保留。');return true;}
    const motion=removeMotionAnchor(o,choice.index);viewport.motionPaths.selectAnchor(o.id,Math.min(choice.index,motion.path.length-1));saveMotionEdit(o.id,motion);status('已删除动线锚点；Ctrl+Z撤销。');
  }catch(error){status(error.message,true);}return true;
}
function setObjectSelection(id,{additive=false}={}){
  if(busy||draft)return;cameraSelected=false;cameraEditor?.disarm();if(!additive)selectedIds.clear();if(id){if(additive&&selectedIds.has(id))selectedIds.delete(id);else selectedIds.add(id);}selected=selectedIds.has(id)?id:[...selectedIds].at(-1)||'';viewport.select(selected);syncAssistantSelection();renderInspector();
}
function editActorName(button){
  const id=button.dataset.select,actor=project.objects.find(o=>o.id===id);
  if(mode!=='actor'||busy||draft||actor?.kind!=='person'||actor.locked)return;
  const field=document.createElement('input');
  field.type='text';
  field.className='actor-name-editor';
  field.dataset.edit='';
  field.setAttribute('aria-label','角色名称');
  field.maxLength=200;
  field.value=actor.name;
  button.replaceWith(field);
  field.focus({preventScroll:true});
  field.select();
  let finished=false;
  function finish(save,restoreFocus=false){
    if(finished||!field.isConnected)return;
    finished=true;
    const name=field.value.trim();
    field.replaceWith(button);
    if(save&&name&&name!==actor.name){
      try{
        assertEditable();
        commit(transaction(project,[{type:'update',id,changes:{name}}]),{preserveLibrary:true});
        button.querySelector('[data-actor-name]').textContent=name;
      }catch(error){status(error.message,true);}
    }
    if(restoreFocus)button.focus({preventScroll:true});
  }
  field.addEventListener('keydown',event=>{
    if(event.isComposing||!['Enter','Escape'].includes(event.key))return;
    event.preventDefault();
    event.stopPropagation();
    finish(event.key==='Enter',true);
  });
  field.addEventListener('blur',()=>finish(true),{once:true});
}
function setActorNames(visible){
  const next=clone(project);
  for(const actor of next.objects)if(actor.kind==='person')actor.showName=visible;
  commit(next);
}
function setObjectVisibility(id,visible){
  const next=clone(project),object=next.objects.find(o=>o.id===id);
  if(!object)return;
  object.visible=visible??!object.visible;
  commit(next);
}
function syncAssistantSelection(){
  selectedIds=new Set([...selectedIds].filter(id=>project.objects.some(o=>o.id===id)));if(selected&&!project.objects.some(o=>o.id===selected)){selected=[...selectedIds].at(-1)||'';viewport.select(selected,{preserveAnchor:true});}if(cameraSelected){selectedIds.clear();viewport.selectMany?.([]);const shot=currentCameraShot()?.shot;assistant?.setSelection(shot?[{id:shot.id,name:shot.name,kind:'camera'}]:[]);return;}
  if(selected&&project.objects.some(o=>o.id===selected)&&!selectedIds.has(selected)){selectedIds.clear();selectedIds.add(selected);}viewport.selectMany?.([...selectedIds]);assistant?.setSelection([...selectedIds].map(id=>{const o=project.objects.find(o=>o.id===id);return {id,name:o.name||catalog[o.kind][0],kind:o.kind};}));
}
function renderInspector(){colorGesture=null;syncAssistantSelection();if(!cameraSelected)cameraInspectorOnly=false;if(cameraSelected&&cameraEditor){viewport.motionPaths.selectAnchor(null);cameraEditor.renderPanel(true);return;}const body=$('#inspector-content'),o=project.objects.find(x=>x.id===selected),motion=o?.motion||defaultMotion();if(!o){body.innerHTML='<div class="empty"><div class="empty-icon">⌖</div><h3>选择一个对象</h3><p>点击场景或左侧列表，调整位置、尺寸、朝向和走位。</p></div><div class="inspector-tip"><b>摄影提示</b><p>右键转向寻找机位，点击“记录机位”，再移动视角设定运镜终点。</p></div>';return;}
  const transformOpen=body.querySelector('[data-object-section="transform"]');
  const keepTransformOpen=transformOpen?.dataset.objectId===o.id&&transformOpen.open;
  body.innerHTML=`<div class="object-path-actions" role="group" aria-label="动线操作"><button data-action="draw-path" class="wide ${placement==='path'?'active':''}">绘制动线 · ${motion.path.length} 个点</button><button data-action="clear-path" class="wide">清空动线</button></div>${input('名称','name',o.name,'text','maxlength="200"')}${input('材质颜色','color',o.color,'color')}<div class="section-label">构件参数</div>${Object.entries(parameterDefaults[o.kind]||{}).map(([k,v])=>input({width:'宽度',height:'高度',depth:'深度',floors:'层数'}[k],`params.${k}`,o.params[k]??v,'number',k==='floors'?'min="1" max="14" step="1"':'min="0.1" max="100" step="0.5"')).join('')}<label class="check"><input data-field="showName" data-edit type="checkbox" ${o.showName?'checked':''}>显示名称</label><label class="check"><input data-field="visible" data-edit type="checkbox" ${o.visible?'checked':''}>显示对象</label><label class="check"><input data-field="locked" data-edit type="checkbox" ${o.locked?'checked':''}>锁定对象</label>`+
    `<div class="section-label">${o.kind==='person'?'表演与走位':'移动与动线'}</div>`+(o.kind==='person'?`<label class="field">姿势<select data-field="motion.pose" data-edit>${[['stand','站立'],['walk','原地步行'],['sit','坐姿'],['wave','挥手'],['run','跑步'],['dance','跳舞'],['point','指向'],['talk','交谈']].map(([k,n])=>option(k,motion.pose,n)).join('')}</select></label>`:'')+`${input('速度 m/s','motion.speed',motion.speed,'number','min="0.1" max="10" step="0.1"')}${input('开始时间 s','motion.start',motion.start,'number','min="0" max="300" step="0.5"')}<label class="check"><input data-field="motion.loop" data-edit type="checkbox" title="沿原动线在起点和终点之间往返" ${motion.loop?'checked':''}>循环移动</label>${motion.path.length?`<button data-action="straighten-path" class="wide">恢复直线动线</button><button data-action="delete-motion-anchor" class="wide" ${viewport.motionPaths.anchorSelection?.id===o.id&&viewport.motionPaths.anchorSelection.index>=0?'':'disabled'}>删除所选锚点</button><p class="muted">选中后只显示当前模型动线。Alt+单击动线插入锚点；Alt拖动仍环绕。按Esc结束绘制，拖动圆形控制柄调整曲率，方形点调整落点；单击方形点选中后按Delete/Backspace删除；Esc取消拖拽，Ctrl+Z撤销。</p>`:''}`+`<div class="button-row"><button data-action="focus">聚焦 F</button><button data-action="duplicate">复制</button><button data-action="delete" class="danger">删除</button></div><small class="muted">${esc(o.id)}</small>`;
  extensions?.renderInspector();
  body.insertAdjacentHTML('beforeend',`<details class="object-transform camera-settings-section" data-object-section="transform" data-object-id="${esc(o.id)}" ${keepTransformOpen?'open':''}><summary>变换 · 米 / 度</summary><div class="camera-settings-content"><div class="vectors">${o.position.map((v,i)=>input(['X','Y','Z'][i],`position.${i}`,v,'number','step="0.25"')).join('')}</div>${input('朝向','rotation',o.rotation,'number','step="15"')}<div class="vectors" style="grid-template-columns:repeat(2,1fr)">${input('俯仰 °','rotationX',o.rotationX||0,'number','step="15"')}${input('侧倾 °','rotationZ',o.rotationZ||0,'number','step="15"')}</div><div class="vectors">${o.scale.map((v,i)=>input(['宽缩放','高缩放','深缩放'][i],`scale.${i}`,v,'number','min="0.05" max="100" step="0.1"')).join('')}</div></div></details>`);
}
function setCameraImmersive(value){
  if(cameraPreviewImmersive===value)return;
  if(!value&&cameraViewLocked)setCameraViewLocked(false);
  if(value){previewReturnFocus=document.activeElement;cameraEditor?.disarm();viewport.cancelMotionEdit();}
  cameraPreviewImmersive=value;viewport.previewOnly=value;viewport.keys.clear();document.documentElement.classList.toggle('camera-preview-immersive',value);viewport.resize();
  if(value)viewport.renderer.domElement.focus({preventScroll:true});
  else{const target=previewReturnFocus;previewReturnFocus=null;if(target?.isConnected)target.focus({preventScroll:true});}
}
function exitCameraPreview(){
  if(!cameraPreviewImmersive)return false;playing=false;setPreviewCamera(false);status('已返回世界视角。');return true;
}
function currentCameraShot(){const active=draft?.project||project,id=cameraShotId||(previewCamera?monitorId:'');return cameraSlots(active).find(s=>s.shot.id===id)||cameraShotAt(active,time);}
function cameraPropertyView(){return cameraInspectorOnly&&cameraSelected&&!cameraLive?(viewport.cameraSample(time,cameraShotId)?.view||viewport.view()):viewport.view();}
function selectCameraProperties(id){
  if(busy||draft||!cameraEnabled(project,id))return;cameraEditor?.flushAuto();cameraEditor?.disarm();cameraEditor?.clearSelection();playing=false;viewport.playing=false;cameraShotId=id;monitorId=id;cameraSelected=true;cameraInspectorOnly=true;cameraLive=false;selected='';viewport.select('');lastMonitorDraw=-Infinity;
  if(document.documentElement.dataset.inspectorCollapsed==='true')appearance.toggle('inspector');renderInspector();updateClock();status('已选中该摄影机，可在右侧调整对应属性；点击监视画面进入该机位视角。');
}
function editCameraView(){cameraInspectorOnly=false;cameraEditor?.cancelFocusPick();if(cameraViewLocked){cameraLive=true;playing=false;viewport.playing=false;cameraSelected=true;updateClock();return;}setCameraImmersive(false);cameraLive=false;playing=false;previewCamera=false;worldView=viewport.view();updateClock();}
function editCameraProperties(){const view=cameraInspectorOnly?cameraPropertyView():null;cameraInspectorOnly=false;if(!cameraViewLocked)setCameraImmersive(false);playing=false;if(!previewCamera)worldView=viewport.view();previewCamera=true;cameraLive=true;cameraSelected=true;if(view)viewport.setView(view);updateClock();}
function setCameraViewLocked(value){
  if(value===cameraViewLocked)return;
  if(value){assertEditable();cameraEditor?.flushAuto();if(!previewCamera)return;setCameraImmersive(true);const slot=currentCameraShot();if(slot){cameraShotId=slot.shot.id;monitorId=slot.shot.id;}playing=false;cameraSelected=true;selected='';viewport.select('');}
  else{cameraEditor?.flushAuto();cameraEditor?.disarm();}
  cameraViewLocked=value;viewport.cameraViewLocked=value;viewport.previewOnly=cameraPreviewImmersive&&!value;viewport.keys.clear();viewport.cancelMotionEdit();document.documentElement.classList.toggle('camera-view-locked',value);appearance?.setCameraDesign(value);viewport.resize();viewport.render(time,{shot:previewCamera&&!cameraLive});renderInspector();updateClock();
  if(value)viewport.renderer.domElement.focus({preventScroll:true});
}
function setPreviewCamera(value){if(value===previewCamera)return;cameraInspectorOnly=false;cameraEditor?.flushAuto();cameraLive=false;if(value){worldView=viewport.view();cameraShotId=monitorId;cameraSelected=true;}else{cameraEditor?.disarm();cameraSelected=false;if(worldView)viewport.setView(worldView);}previewCamera=value;setCameraImmersive(value);syncCameraView();viewport.render(time,{shot:previewCamera&&!cameraLive});renderInspector();updateClock();}
function applyLiveColor(el){
  assertEditable();const o=project.objects.find(x=>x.id===selected);if(!o)return;if(o.locked)throw new Error('对象已锁定');const value=el.value;if(o.color===value&&o.colorOverride===true)return;
  const next=transaction(project,[{type:'update',id:o.id,changes:{color:value}}]);if(colorGesture!==o.id){pushUndo();colorGesture=o.id;}project=next;playing=false;viewport.playing=false;viewport.project=project;viewport.previewColor(o.id,value);persist();updateClock();
}
function seekCamera(value,shotId='',{edit=false}={}){
  cameraEditor?.cancelFocusPick();
  cameraEditor?.flushAuto();cameraLive=false;playing=false;time=Math.max(0,Math.min((draft?.project||project).duration,value));cameraShotId=shotId;
  if(!shotId&&previewCamera)monitorId='';const current=currentCameraShot();cameraShotId=shotId?(current?.shot.id||''):'';
  if(edit&&shotId)monitorId=shotId;
  if(current&&(edit||previewCamera)){const sample=viewport.cameraSample(time,current.shot.id);viewport.setView(sample.view);}
  if(!previewCamera)worldView=viewport.view();syncCameraView();viewport.render(time,{shot:previewCamera&&!cameraLive});updateClock();extensions?.refreshTime?.();
}
function recordCameraKey(interpolation=$('#camera-interpolation').value,providedView){
  assertEditable();if(playing)throw new Error('请先暂停预演，再录制关键帧');cameraEditor?.cancelFocusPick();cameraSelected=true;time=Math.min(project.duration,Math.round(time*30)/30);const view=providedView||cameraPropertyView();if(time<(currentCameraShot()?.start||0)-.00001)throw new Error('播放头在该机位开始前，请先调整时间');if(currentCameraShot()&&time>cameraClipLimit(project,currentCameraShot().shot.id)+.00001)throw new Error('播放头已进入同轨的下一个镜头，请选择对应摄影机再录帧');if(previewCamera)cameraLive=true;else if(!cameraInspectorOnly)editCameraView();let current=currentCameraShot();
  if(!current){const shot={id:uid(),name:'运镜 1',duration:project.duration,from:clone(view),to:clone(view),follow:'',prompt:''};cameraShotId=shot.id;commit(transaction(project,[{type:'shot',shot:putCameraKey(shot,time,view,interpolation)}]));}
  else{cameraShotId=current.shot.id;commit(transaction(project,[{type:'shot',shot:putCameraKey(current.shot,time-current.start,view,interpolation)}]));}
  current=currentCameraShot();cameraEditor?.selectKey(current.shot.id,time-current.start);status(`已记录「${current.shot.name}」${(time-current.start).toFixed(2)}s 关键帧；移动时间后调整取景，再按 K。`);
}
function monitoredSlot(){const active=draft?.project||project,slots=enabledCameraSlots(active);return slots.find(s=>s.shot.id===monitorId)||(previewCamera&&slots.find(s=>s.shot.id===cameraShotId))||cameraShotAt(active,time);}
function syncCameraView(){viewport.showCameras=!previewCamera;viewport.cameraId=previewCamera&&cameraEnabled(draft?.project||project,monitorId||cameraShotId)?(monitorId||cameraShotId):'';viewport.monitorId=monitoredSlot()?.shot.id||'';viewport.outputAspect=dimensions()[0]/dimensions()[1];}
function updateMonitorControls(){
  if(!draft&&monitorId&&!cameraEnabled(project,monitorId))monitorId='';const enabled=enabledCameraSlots(draft?.project||project),signature=JSON.stringify(enabled.map(({shot:s})=>[s.id,s.name,s.start,s.duration]));
  if(signature!==monitorSignature){monitorSignature=signature;$('#monitor-camera').innerHTML=option('',monitorId,'自动切镜')+enabled.map(({shot:s})=>option(s.id,monitorId,s.name)).join('');lastMonitorDraw=-Infinity;}
  const slot=monitoredSlot();if(document.activeElement!==$('#monitor-camera'))$('#monitor-camera').value=monitorId;
  $('#monitor-canvas').hidden=!slot;$('#monitor-empty').hidden=!!slot;$('#monitor-state').textContent=slot?`${slot.shot.name} · ${time<slot.start?'待开始':time<slot.end?'运动中':'已结束'}`:'未添加机位';
  document.querySelector('[data-action=monitor-view]').disabled=!slot||busy||!!draft;$('#monitor-camera').disabled=busy||!!draft;document.querySelector('[data-action=export-monitor]').disabled=!slot||busy||!!draft;document.querySelector('[data-action=export-cameras]').disabled=enabled.length<2||busy||!!draft;
}
function drawMonitor(now){if(document.documentElement.dataset.monitorCollapsed==='true'||cameraPreviewImmersive||busy||now-lastMonitorDraw<(playing?1000/60-1:125))return;const slot=monitoredSlot();if(!slot)return;lastMonitorDraw=now;const live=previewCamera&&cameraLive&&currentCameraShot()?.shot.id===slot.shot.id?viewport.view():undefined;viewport.renderMonitor($('#monitor-canvas'),slot.shot.id,time,live);}
function watchCamera(id=monitoredSlot()?.shot.id,{explicit=true}={}){
  viewAction(()=>{cameraInspectorOnly=false;const slot=enabledCameraSlots(project).find(s=>s.shot.id===id);if(!slot)return;cameraEditor?.flushAuto();if(!previewCamera)worldView=viewport.view();monitorId=explicit?id:'';cameraShotId=explicit?id:'';previewCamera=true;cameraLive=false;cameraSelected=true;setCameraImmersive(true);syncCameraView();viewport.render(time,{shot:true});renderInspector();updateClock();});
}
function addCameraTrack(){
  assertEditable();cameraEditor?.flushAuto();const view=viewport.view(),next=materializeCameraStarts(project),start=Math.max(0,Math.min(Math.round(time*30),Math.floor((project.duration-.1)*30+.000001)))/30,duration=Math.max(.1,Math.min(5,project.duration-start)),id=uid();
  if(duration<.1-.00001)throw new Error('片长不足，请先增加片长');next.shots.push({id,name:`摄影机 ${next.shots.length+1}`,start,duration,from:clone(view),to:clone(view),follow:'',prompt:''});cameraSelected=true;cameraShotId=id;monitorId=id;cameraLive=true;playing=false;commit(next);status('已新增独立摄影机轨道，可与其他机位重叠；拖动首尾调整运动区间。');
}
function addCameraClip(trackId){
  assertEditable();cameraEditor?.flushAuto();const id=uid(),next=appendCameraClip(project,trackId,id,viewport.view()),shot=next.shots.at(-1);cameraSelected=true;cameraShotId=id;monitorId=next.shots.at(-1).trackDisabled?'':id;cameraLive=true;time=shot.start;commit(next);status('已在当前轨道末尾追加独立摄影机镜头，可分别取景和录制关键帧。');
}
function toggleCameraTrack(trackId){
  assertEditable();cameraEditor?.flushAuto();const track=cameraTracks(project).find(t=>t.id===trackId);if(!track)return;const next=setCameraTrackEnabled(project,trackId,!track.enabled);
  if(track.enabled){if(track.slots.some(s=>s.shot.id===monitorId))monitorId='';if(track.slots.some(s=>s.shot.id===cameraShotId))cameraShotId='';}cameraEditor?.disarm();commit(next);status(track.enabled?'已暂时禁用该摄影机轨道；再次点击眼睛恢复。':'已启用该摄影机轨道。');
}
function removeCamera(id=currentCameraShot()?.shot.id){
  assertEditable();const shot=project.shots.find(s=>s.id===id);if(!shot)return;cameraEditor?.flushAuto();cameraEditor?.disarm();cameraEditor?.clearSelection();
  const next=materializeCameraStarts(project);next.shots=next.shots.filter(s=>s.id!==id);
  if((cameraSelected&&currentCameraShot()?.shot.id===id)||(previewCamera&&(cameraShotId===id||monitorId===id))){if(previewCamera)setPreviewCamera(false);cameraSelected=false;cameraInspectorOnly=false;cameraShotId='';}
  if(cameraShotId===id)cameraShotId='';if(monitorId===id)monitorId='';lastMonitorDraw=-Infinity;commit(next);status(`已删除「${shot.name}」摄影机；Ctrl+Z可撤销。`);
}
function changeCameraInterval(id,start,end){assertEditable();cameraEditor?.flushAuto();const view=viewport.view();cameraShotId=id;monitorId=id;cameraLive=false;commit(retimeCameraInterval(project,id,start,end));if(previewCamera)seekCamera(time,id,{edit:true});else{viewport.setView(view);viewport.render(time);renderInspector();updateClock();}}
function updateCameraTrack(){
  const current=currentCameraShot(),shot=current?.shot,keys=shot?cameraKeys(shot):[];
  const active=draft?.project||project,signature=JSON.stringify([active.shots.map(s=>[s.id,s.name,s.duration,s.start]),shot?.id,keys.map(k=>[k.time,k.interpolation])]);
  if(signature!==cameraTrackSignature){cameraTrackSignature=signature;$('#camera-shot').innerHTML=active.shots.length?active.shots.map(s=>option(s.id,shot?.id,s.name)).join(''):'<option value="">按 K 创建首个运镜</option>';$('#camera-key-strip').innerHTML=keys.map((k,i)=>`<button data-camera-track-key="${i}" title="跳到关键帧并编辑">◆ ${k.time.toFixed(2)}s</button>`).join('');}
  $('#camera-time').max=current?cameraClipLimit(active,current.shot.id)-current.start:active.duration;if(document.activeElement!==$('#camera-time'))$('#camera-time').value=Math.max(0,time-(current?.start||0)).toFixed(2);
  $('#camera-state').textContent=playing?'运镜预演':previewCamera?'摄影机预览':'自由取景 · K录帧';
  const lockButton=document.querySelector('[data-action="camera-view-lock"]');lockButton.hidden=!previewCamera;lockButton.setAttribute('aria-pressed',String(cameraViewLocked));lockButton.setAttribute('aria-label',cameraViewLocked?'解除摄影机视角锁定':'锁定摄影机视角');lockButton.title=cameraViewLocked?'已锁定摄影机视角 · 自由移动后在右侧更新关键帧 · Esc返回世界':'锁定摄影机视角，专注设计镜头';if(lockButton.dataset.locked!==String(cameraViewLocked)){lockButton.dataset.locked=String(cameraViewLocked);lockButton.innerHTML=cameraViewLocked?cameraLockIcon:cameraUnlockIcon;lockButton.querySelector('svg').setAttribute('aria-hidden','true');lockButton.querySelector('svg').setAttribute('focusable','false');}
  const viewButton=document.querySelector('[data-action="camera"]');viewButton.textContent=previewCamera?'摄影机视角':'世界视角';viewButton.setAttribute('aria-pressed',String(previewCamera));viewButton.title=previewCamera?'预演按摄影机轨道取景':'预演保持世界视角，仅播放场景动作';
  if(document.activeElement!==$('#fov'))$('#fov').value=Math.round(viewport.camera.fov*10)/10;
  document.querySelectorAll('[data-camera-track-key]').forEach((b,i)=>b.classList.toggle('active',Math.abs(keys[i].time-(time-(current?.start||0)))<.005));
}
function updateClock(){syncCameraView();viewport.playing=playing;updateCameraTrack();updateMonitorControls();cameraEditor?.refresh();const active=draft?.project||project;if(document.activeElement!==$('#duration'))$('#duration').value=active.duration;$('#timeline').max=active.duration;$('#timeline').value=time;$('#clock').textContent=`${time.toFixed(1)} / ${active.duration.toFixed(1)}s`;$('#play').textContent=playing?'Ⅱ 暂停':'▶ 预演';const p=draft?.project||project;const line=p.script.filter(l=>time>=l.time&&time<l.time+l.duration);$('#subtitle').textContent=line.map(l=>`${l.who}：${l.text}`).join('\n');}
function setPlacement(kind,{preserveLibrary=false}={}){
  placement=kind;viewport.tool=kind;$('#placement-hint').textContent=kind==='select'?'右键转向 · Alt 拖动环绕 · 中键或 Shift 平移 · 滚轮缩放 · 双击聚焦':kind.startsWith('terrain:')?'按住左键绘制地形 · 松开完成 · Esc返回选择':kind.startsWith('draw:')?'点击地面逐点绘线 · Enter完成 · Esc取消':kind==='path'?'点击地面逐点绘动线 · Esc 结束 · 预演沿线移动':`点击地面放置「${catalog[kind]?.[0]}」 · Esc 返回选择`;
  if(preserveLibrary){
    // 双击改名需要两次点击命中同一个列表节点。
    for(const button of $('#library-content').querySelectorAll('[data-place], [data-select]')){
      button.classList.toggle('active',button.dataset.place===kind||button.dataset.select===selected);
    }
  }else{
    renderLibrary();renderInspector();
  }
}
function saveCurrentScene(p){if(currentScene){const s=p.scenes.find(s=>s.id===currentScene);if(s)s.snapshot=sceneSnapshot(p);}}
function viewAction(fn){if(busy)throw new Error('当前正在处理，请稍候');fn();}
function requestHost(type,payload){if(parent===window)return Promise.reject(new Error('请从 MiniMax H3 工作台打开 AI片场'));const requestId=uid();return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{pending.delete(requestId);reject(new Error('工作台响应超时，请重试'));},180000);pending.set(requestId,{resolve,reject,timer});parent.postMessage({type,payload,requestId},location.origin);});}
function download(blob,name){if(globalThis.MinimaxLite){globalThis.MinimaxLite.saveBlob(blob,name).catch(error=>status(error.message,true));return;}const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}
const dimensions=()=>$('#resolution').value.split('x').map(Number);
async function sendMedia(blob,name,{signal,...extra}={}){
  if(globalThis.MinimaxLite)await globalThis.MinimaxLite.saveBlob(blob,name);
  if(blob.type==='video/mp4'&&parent!==window){
    const metadata=new URLSearchParams({name,width:extra.width,height:extra.height,duration:extra.duration});
    const response=await studioFetch('/api/ai-set/whitebox?'+metadata,{method:'POST',body:blob,signal});
    const work=await response.json();
    if(!response.ok)throw new Error(work.detail||'白模保存失败');
    if(extra.attachReference){
      return requestHost('storyai:ai-set-reference',{work,blob}).catch(error=>{
        status('白模已保存到作品管理，可以在那里设为参考。'+error.message,true);return false;
      });
    }
    return;
  }
  download(blob,name);
}
async function captureShot(s,index){let t=cameraSlots(project)[index]?.start||0;const [width,height]=dimensions();const blob=globalThis.MinimaxLite ? await globalThis.MinimaxLite.renderScene({projects:[project],width,height,frame:t,cameraId:s?.id||''}) : await viewport.capture({width,height,time:t,shot:!!s,cameraId:s?.id||''});return {blob,fileName:`${project.name}-${s?.name||'当前机位'}.png`,prompt:s?.prompt||'',shotId:s?.id||'',width,height};}
async function exportFrames(generation=false){
  assertEditable();
  const slots=enabledCameraSlots(project);
  if(!slots.length)throw new Error('请先启用至少一个摄影机机位');
  playing=false;setBusy(true);
  try{
    const items=[];
    for(let i=0;i<slots.length;i++){
      status(`正在导出机位 ${i+1}/${slots.length}`);
      const item=await captureShot(slots[i].shot,slots[i].index);
      if(generation)items.push(item);
      else download(item.blob,item.fileName);
    }
    if(generation)await requestHost('storyai:ai-set-media',{items,generation});
    status(`已准备 ${slots.length} 个机位`);
  }finally{setBusy(false);}
}
async function renderSceneMedia(projects,{width,height,cameraId='',burn=false,frame=null},{signal=new AbortController().signal}={}){
  const controller={signal},originalProject=projects[0],allScenes=projects.length>1,duration=projects.reduce((n,p)=>n+p.duration,0);
  if(frame!==null){viewport.setProject(projects[0]);return viewport.capture({width,height,cameraId,time:frame,shot:true});}
    for(const scene of projects){viewport.setProject(scene);await viewport.settled();controller.signal.throwIfAborted();}viewport.setProject(originalProject);
    return await viewport.capture({width,height,cameraId,video:async()=>{const output=document.createElement('canvas');output.width=width;output.height=height;const ctx=output.getContext('2d',{alpha:false});let active=-1;
      return recordVideo({canvas:output,durationSeconds:duration,renderFrame:t=>{let offset=0,index=projects.length-1;for(let i=0;i<projects.length;i++){if(t<offset+projects[i].duration){index=i;break;}offset+=projects[i].duration;}const scene=projects[index],local=t-offset;if(index!==active){viewport.setProject(scene);active=index;}viewport.render(local,{shot:true,clean:true});ctx.drawImage(viewport.renderer.domElement,0,0,width,height);
        if(burn){const lines=scene.script.filter(l=>local>=l.time&&local<l.time+l.duration);ctx.font=`500 ${Math.round(height*.033)}px Microsoft YaHei, sans-serif`;ctx.textAlign='center';ctx.lineWidth=4;ctx.strokeStyle='rgba(0,0,0,.85)';ctx.fillStyle='#fff';lines.forEach((line,i)=>{const text=`${line.who}：${line.text}`,y=height*.9-i*height*.05;ctx.strokeText(text,width/2,y,width*.9);ctx.fillText(text,width/2,y,width*.9);});}
      }},{signal:controller.signal,onProgress:p=>status(`正在导出${allScenes?'全片':'白模视频'} ${p}%`)});
    }});
}
async function exportVideo(allScenes=false,cameraId='',attachReference=true){
  assertEditable();if(cameraId&&!cameraEnabled(project,cameraId))throw new Error('该摄影机轨道已禁用');const projects=allScenes?project.scenes.map(s=>({...clone(s.snapshot),scenes:[]})):[project];if(!projects.length||projects.some(p=>!enabledCameraSlots(p).length))throw new Error('请为每个待导出场次记录至少一个机位');const duration=projects.reduce((n,p)=>n+p.duration,0);if(duration>300)throw new Error('全片超过300秒，请分段导出');
  playing=false;const controller=new AbortController();job=controller;setBusy(true);const [width,height]=dimensions(),originalProject=project,originalView=viewport.view(),burn=$('#burn-subtitles').checked;
  try{
    const payload={projects,width,height,cameraId,burn};
    const blob=globalThis.MinimaxLite ? await globalThis.MinimaxLite.renderScene(payload,{signal:controller.signal}) : await renderSceneMedia(projects,payload,{signal:controller.signal});controller.signal.throwIfAborted();status('视频编码完成，正在保存…');const sent=await sendMedia(blob,`${originalProject.name}${cameraId?'-'+(originalProject.shots.find(s=>s.id===cameraId)?.name||'机位')+'-全时段':allScenes?'-全片':''}.mp4`,{width,height,duration,attachReference,signal:controller.signal});if(sent!==false)status(`${allScenes?'全片':'白模视频'}已保存 · ${duration.toFixed(1)}秒`);
  }finally{viewport.setProject(originalProject);viewport.setView(originalView);viewport.render(time);job=null;setBusy(false);}
}
async function exportAllCameras(){assertEditable();const ids=enabledCameraSlots(project).map(s=>s.shot.id);if(!ids.length)throw new Error('请先启用至少一个摄影机轨道');for(const id of ids)await exportVideo(false,id,false);status(`已导出${ids.length}个机位，均使用同一全局场景时间。`);}
async function generate(){
  assertEditable();const instruction=$('#instruction').value.trim();if(!instruction||!instruction.replace(/^【选中：[^\n]*】/,'').trim())throw new Error('请输入希望讨论或调整的内容');if(!$('#provider').value||!$('#model').value)throw new Error('请先在设置 › AI 助手配置平台与模型');playing=false;
  const images=assistant.referenceImages(instruction);
  const providerId=$('#provider').value,modelName=$('#model').value,base=JSON.stringify(project),controller=new AbortController(),run=assistant.begin(instruction,images);job=controller;setBusy(true);
  try{const result=await runAgent({project,instruction,selection:selected,selectionIds:cameraSelected?[currentCameraShot()?.shot.id].filter(Boolean):[...selectedIds],workbenchSettings:readWorkbenchSettings(),assistantChoices:providers.map(p=>({id:p.id,name:p.name,models:p.chat_models})),conversation:run.conversation,allowChat:true,programExecutor,references:[...(session?.references||[]).filter(item=>item.kind!=='image'),...images],signal:AbortSignal.any([controller.signal,AbortSignal.timeout(600000)]),onProgress:(text,detail)=>assistant.progress(run,text,detail),request:(body,signal,onSummary)=>requestAgent({...body,provider:providerId,model:modelName,ms_model:providerId==='modelscope'?modelName:'',retry_524:0},signal,onSummary,{fetcher:studioFetch})});
    if(base!==JSON.stringify(project))throw new Error('片场已变化，请重新提出本轮请求');const token=assistant.answer(run,result.summary,result.changed?'pending':result.blocked?'failed':'reply',{programs:result.programs,verification:result.verification});
    if(result.changed){draft={...result,assistantToken:token};viewport.setProject(draft.project);time=0;updateClock();$('#draft-actions').hidden=false;}
  }catch(error){assistant.answer(run,error.name==='AbortError'?'本轮已取消，未应用任何修改。':error.message,error.name==='AbortError'?'cancelled':'failed');throw error;}finally{job=null;setBusy(false);}
}
const chatChoiceKey=()=>`minimax.ai-set.chat-model.v1:${session?.accountId||'local'}`;
function savedChatChoice(){try{return JSON.parse(localStorage.getItem(chatChoiceKey())||'{}');}catch{return {};}}
function saveChatChoice(){try{localStorage.setItem(chatChoiceKey(),JSON.stringify({provider:$('#provider').value,model:$('#model').value}));}catch{}}
async function loadProviders(){try{const r=await studioFetch('/api/ai-set/assistant/providers');if(!r.ok)throw new Error();const data=await r.json();providers=(data.providers||[]).filter(p=>p.enabled!==false&&p.chat_models?.length);const saved=savedChatChoice(),preferred=providers.find(p=>p.id===saved.provider)||providers.find(p=>p.id===data.default_provider_ids?.chat)||providers.find(p=>/codex|编程|代码/i.test(p.name||''))||providers.find(p=>p.chat_models.some(m=>/gpt-[56]|claude.*(?:sonnet|opus)|coder/i.test(m)))||providers[0];$('#provider').innerHTML=providers.map(p=>option(p.id,preferred?.id,p.name||p.id)).join('');models(preferred?.id===saved.provider&&preferred.chat_models.includes(saved.model)?saved.model:preferred?.default_model);if(project.settings?.assistantChoice&&!previousWorkbenchValues.assistantChoice?.provider)previousWorkbenchValues.assistantChoice=currentAssistantChoice();selectAssistantChoice(project.settings?.assistantChoice);}catch{$('#provider').innerHTML='<option value="">未配置AI助手</option>';}}
function models(preferred=''){const p=providers.find(p=>p.id===$('#provider').value);$('#model').innerHTML=(p?.chat_models||[]).map(m=>option(m,preferred,m)).join('');}

function scriptReport(){return `# ${project.name}\n\n片长 ${project.duration} 秒，世界时间 ${project.environment.hour} 点。\n\n`+project.shots.map((s,i)=>`${i+1}. ${s.name} · ${s.duration}s\n   ${s.prompt||'白模预演'}\n   相机 ${JSON.stringify(s.from)} → ${JSON.stringify(s.to)}\n`).join('\n')+'\n## 对白\n\n'+project.script.map(l=>`${l.time}s | ${l.who} | ${l.text}`).join('\n');}
const actions={
  'toggle-paths'(){viewport.motionPaths.visible=!viewport.motionPaths.visible;try{localStorage.setItem(pathVisibilityKey,String(viewport.motionPaths.visible));}catch{}updatePathToggle();viewport.render(time,{shot:previewCamera&&!cameraLive});},
  'toggle-assistant'(){assistant.toggle();},'open-assistant'(){assistant.open();},
  'toggle-monitor'(){appearance.toggleMonitor();},
  'toggle-tools'(){appearance.toggleTools();},
  'toggle-timeline'(){appearance.toggle('timeline');},'toggle-inspector'(){appearance.toggle('inspector');},
  templates(){assertEditable();$('#template-dialog').showModal();},'dismiss-template'(){$('#template-dialog').close();},home(){editCameraView();viewport.home();},focus(){editCameraView();viewport.focus(selected);},
  undo(){assertEditable();if(!history.length)return;future.push(clone(project));project=history.pop();currentScene='';update();if(cameraSelected)seekCamera(time,cameraShotId,{edit:true});persist();},redo(){assertEditable();if(!future.length)return;history.push(clone(project));project=future.pop();currentScene='';update();if(cameraSelected)seekCamera(time,cameraShotId,{edit:true});persist();},
  async close(){if(busy)throw new Error('请等待当前操作结束或取消后返回工作台');if(draft)throw new Error('请先应用或放弃AI方案');await assistant.flush();parent.postMessage({type:'storyai:ai-set-close'},location.origin);},
  duplicate(){const o=project.objects.find(x=>x.id===selected);if(o)edit([{...clone(o),type:'add',id:uid(),position:o.position.map((v,i)=>v+(i===0?2:0)),name:o.name+' 副本'}]);},
  delete(){if(cameraSelected&&currentCameraShot())return removeCamera();if(selected)edit([{type:'remove',id:selected}]);},
  'draw-path'(){assertEditable();const o=project.objects.find(x=>x.id===selected);if(!o)throw new Error('请先选择对象');if(o.locked)throw new Error('对象已锁定');playing=false;previewCamera=false;time=Math.min((o.motion||defaultMotion()).start,project.duration);setPlacement(placement==='path'?'select':'path');updateClock();viewport.render(time);status('逐点点击地面规划动线，对象保持在起点；按 Esc 结束，点击预演沿线移动。');},'delete-motion-anchor'(){deleteMotionAnchor();},'straighten-path'(){const o=project.objects.find(x=>x.id===selected);if(o?.motion)saveMotionEdit(o.id,{...o.motion,curves:undefined});},'clear-path'(){const o=project.objects.find(x=>x.id===selected);if(o?.motion)edit([{type:'update',id:o.id,changes:{motion:{...o.motion,path:[],curves:undefined}}}]);},
  crowd(){const c=viewport.target.toArray();edit(Array.from({length:8},(_,i)=>({type:'add',kind:'person',name:`路人 ${i+1}`,position:[c[0]+(i%4-1.5)*1.5,0,c[2]+Math.floor(i/4)*2]})));},
  'add-camera-track'(){addCameraTrack();},'monitor-view'(){watchCamera(monitoredSlot()?.shot.id,{explicit:!!monitorId});},'export-monitor'(){return exportVideo(false,monitoredSlot()?.shot.id||'');},'export-cameras':exportAllCameras,
  'camera-key'(){recordCameraKey();},
  'camera-view-lock'(){setCameraViewLocked(!cameraViewLocked);},
  'camera-edit'(){assertEditable();setCameraImmersive(false);if(!previewCamera)worldView=viewport.view();previewCamera=true;cameraSelected=true;seekCamera(time,cameraShotId,{edit:true});mode='shoot';renderLibrary();status('已进入运镜编辑：定位时间，调整取景，按 K 录帧。');},
  'add-shot'(){if(parallelCameras(project))return addCameraTrack();assertEditable();cameraSelected=true;editCameraView();const view=viewport.view();cameraShotId=uid();time=cameraTimelineEnd(project);edit([{type:'duration',value:Math.max(project.duration,time+5)},{type:'shot',shot:{id:cameraShotId,name:`机位 ${project.shots.length+1}`,duration:5,from:view,to:clone(view),follow:'',prompt:''}}]);mode='shoot';renderLibrary();status('机位已记录。定位镜头内时间，移动取景后按 K 添加运镜关键帧。');},
  'match-duration'(){edit([{type:'duration',value:cameraTimelineEnd(project)}]);},
  camera(){if(previewCamera&&!cameraPreviewImmersive){setCameraImmersive(true);return;}setPreviewCamera(!previewCamera);},
  play(){if(busy)return;cameraEditor?.flushAuto();playing=!playing;if(playing){cameraLive=false;if(placement==='path')setPlacement('select');cameraEditor?.disarm();if(!cameraPreviewImmersive||!monitorId){cameraShotId='';monitorId='';}lastMonitorDraw=-Infinity;if(time>=(draft?.project||project).duration)time=0;}updateClock();},
  async snapshot(){assertEditable();playing=false;setBusy(true);try{const [width,height]=dimensions();const blob=await viewport.capture({width,height,time,shot:previewCamera&&!cameraLive});await sendMedia(blob,`${project.name}-画面.png`,{width,height});status('画面已保存');}finally{setBusy(false);}},
  storyboard:()=>exportFrames(false),'generation-nodes':()=>exportFrames(true),'export-video':()=>exportVideo(false),'export-all-scenes':()=>exportVideo(true),'run-ai':generate,
  cancel(){job?.abort();status('正在取消，请稍候…');},
  'apply-draft'(){if(!draft)return;const result=draft;draft=null;commit(result.project);assistant.resolve(result.assistantToken,'applied');$('#draft-actions').hidden=true;status('AI方案已应用，可撤销');},
  'discard-draft'(){assistant.resolve(draft?.assistantToken,'discarded');draft=null;playing=false;time=Math.min(time,project.duration);$('#draft-actions').hidden=true;viewport.setProject(project);viewport.select(selected,{preserveAnchor:true});syncAssistantSelection();updateClock();setBusy(false);status('已放弃AI方案，原场景保留');},
  'open-assistant-settings'(){parent.postMessage({type:'storyai:ai-set-settings'},location.origin);},
  'ai-settings'(){$('#ai-settings').hidden=!$('#ai-settings').hidden;},
  'save-scene'(){assertEditable();if(project.scenes.length>=12)throw new Error('最多12个场次');const p=clone(project);saveCurrentScene(p);const s={id:uid(),name:`第 ${p.scenes.length+1} 场 · ${p.name}`,snapshot:sceneSnapshot(p)};p.scenes.push(s);currentScene=s.id;commit(p);},
  'save-script'(){const lines=$('#script-input').value.split('\n').filter(x=>x.trim()).map(line=>{const parts=line.split('|');if(parts.length<3)throw new Error('对白格式：秒 | 人名 | 台词');return {time:Number(parts.shift()),who:parts.shift().trim(),text:parts.join('|').trim(),duration:4};});edit([{type:'script',lines}]);},
  'download-script'(){download(new Blob([scriptReport()],{type:'text/markdown;charset=utf-8'}),`${project.name}-分镜剧本.md`);},
  'export-project'(){download(new Blob([JSON.stringify(project,null,2)],{type:'application/json'}),`${project.name}.ai-set.json`);},
  'import-project'(){assertEditable();$('#project-file').click();},
  help(){status('右键转向；Alt拖动环绕；中键/Shift拖动平移；滚轮缩放；双击/F聚焦；左键拖动物体；Esc结束放置；K记录镜头运动关键帧；空格预演；Ctrl+Z撤销。白模视频不含声音。');},

};
document.addEventListener('click',async event=>{const button=event.target.closest('button');if(!button)return;try{
  if(button.dataset.action){await actions[button.dataset.action]?.();return;}
  if(button.dataset.cameraTrackKey!==undefined){const s=currentCameraShot();if(s){const t=cameraKeys(s.shot)[Number(button.dataset.cameraTrackKey)].time;seekCamera(s.start+t,s.shot.id,{edit:true});cameraEditor?.selectKey(s.shot.id,t);}return;}
  if(button.dataset.mode){mode=button.dataset.mode;if(mode==='shoot'||cameraViewLocked)cameraSelected=true;else{cameraSelected=false;cameraEditor?.disarm();}renderLibrary();renderInspector();setBusy(busy);return;}
  assertEditable();if(button.dataset.place){if(button.dataset.place==='model'){extensions?.importModel();return;}setPlacement(button.dataset.place);return;}
  if(button.dataset.objectVisibility){
    const id=button.dataset.objectVisibility;
    setObjectVisibility(id);
    $(`[data-object-visibility="${CSS.escape(id)}"]`)?.focus({preventScroll:true});
    return;
  }
  if(button.dataset.select){
    setObjectSelection(button.dataset.select,{additive:event.ctrlKey||event.metaKey});
    setPlacement('select',{preserveLibrary:mode==='actor'});
    if(!event.ctrlKey&&!event.metaKey&&event.detail<=1)viewport.focus(selected);
    return;
  }
  if(button.dataset.template){const name=button.dataset.template;commit(template(name));currentScene='';selected='';viewport.home();$('#template-dialog').close();return;}
  for(const key of ['shotView','shotStart','shotEnd','shotUp','shotDelete'])if(button.dataset[key]!==undefined){const i=Number(button.dataset[key]);if(key==='shotDelete'){removeCamera(project.shots[i]?.id);return;}if(key==='shotView'){seekCamera(cameraSlots(project)[i].start,project.shots[i].id,{edit:true});return;}const p=clone(project);if(key==='shotStart'||key==='shotEnd'){editCameraView();const s=p.shots[i],end=key==='shotEnd';if(s.keys)p.shots[i]=putCameraKey(s,end?s.duration:0,viewport.view());else s[end?'to':'from']=viewport.view();}if(key==='shotUp'&&i>0)[p.shots[i-1],p.shots[i]]=[p.shots[i],p.shots[i-1]];commit(p);return;}
  if(button.dataset.scene!==undefined){const p=clone(project);saveCurrentScene(p);const s=p.scenes[Number(button.dataset.scene)];commit({...clone(s.snapshot),scenes:p.scenes});currentScene=s.id;selected='';time=0;update();viewport.home();return;}
  if(button.dataset.sceneDelete!==undefined){const p=clone(project),[removed]=p.scenes.splice(Number(button.dataset.sceneDelete),1);if(removed.id===currentScene)currentScene='';commit(p);}
}catch(e){status(e.name==='AbortError'?'已取消，原场景保留':e.message,true);}});
$('#library-content').addEventListener('dblclick',event=>{
  const label=event.target.closest('[data-actor-name]');
  if(label)editActorName(label.closest('button'));
});
$('#library-content').addEventListener('keydown',event=>{
  if(event.code==='Space'&&event.target.matches('[data-object-visibility]'))event.stopPropagation();
});
document.addEventListener('change',event=>{const el=event.target;try{
  if(el.id==='assistant-dock'||el.id==='assistant-history')return;if(el.id==='camera-shot'){const s=project.shots.find(s=>s.id===el.value);if(s)seekCamera(cameraSlots(project).find(v=>v.shot.id===s.id).start,s.id,{edit:true});return;}if(el.id==='camera-time'){const s=currentCameraShot(),v=Number(el.value);if(!Number.isFinite(v))throw new Error('镜头时间无效');seekCamera((s?.start||0)+Math.max(0,Math.min(s&&!parallelCameras(project)&&s.index<project.shots.length-1?s.shot.duration:project.duration-(s?.start||0),v)),s?.shot.id,{edit:true});return;}if(el.id==='camera-interpolation')return;
  if(el.id==='monitor-camera'){if(busy||draft)return;cameraEditor?.flushAuto();monitorId=el.value;lastMonitorDraw=-Infinity;if(previewCamera){cameraShotId=monitorId;cameraLive=false;syncCameraView();viewport.render(time,{shot:true});renderInspector();}updateClock();return;}
  if(el.id==='navigation-mode'){editCameraView();viewport.setNavigation(el.value);status(el.value==='orbit'?'已返回环绕取景':'WASD移动，右键自由转向，Shift加速；飞行模式Q/E升降');return;}if(el.id==='fov'){const fov=Number(el.value);editCameraView();if(!Number.isFinite(fov)||fov<1||fov>140)throw new Error('视角范围1～140度');const v=viewport.view();v.fov=fov;viewport.setView(v);viewport.render();cameraEditor?.manual(viewport.view());return;}if(el.id==='provider'||el.id==='model'){if(el.id==='provider')models();saveChatChoice();if(project.settings?.assistantChoice&&!busy&&!draft)edit([{type:'settings',changes:{assistantChoice:currentAssistantChoice()}}]);return;}if(el.id==='project-file')return;if(el.id==='timeline')return;if(el.id==='resolution'||el.id==='burn-subtitles'){const key=el.id==='resolution'?'resolution':'burnSubtitles';if(Object.hasOwn(project.settings||{},key))edit([{type:'settings',changes:{[key]:el.id==='resolution'?el.value:el.checked}}]);return;}
  assertEditable();if(el.id==='project-name'){const p=clone(project);p.name=el.value;commit(p);return;}if(el.id==='duration'){edit([{type:'duration',value:Number(el.value)}]);return;}
  if(el.id==='show-actor-names'){setActorNames(el.checked);return;}
  if(el.id==='hide-actors'){viewport.hideActors=el.checked;viewport.render();return;}
  if(el.dataset.env){edit([{type:'environment',changes:{[el.dataset.env]:el.type==='checkbox'?el.checked:el.type==='range'?Number(el.value):el.value}}]);return;}
  if(el.dataset.field==='color'){applyLiveColor(el);return;}
  if(el.dataset.field==='visible'){setObjectVisibility(selected,el.checked);return;}
  if(el.dataset.field){const o=project.objects.find(x=>x.id===selected);if(!o)return;const keys=el.dataset.field.split('.'),value=el.type==='checkbox'?el.checked:el.type==='number'?Number(el.value):el.value,changes={};if(keys.length===1)changes[keys[0]]=value;else{changes[keys[0]]=clone(o[keys[0]]??(keys[0]==='motion'?defaultMotion():{}));changes[keys[0]][keys[1]]=value;}if(o.locked&&el.dataset.field==='locked'&&!el.checked){const p=clone(project);p.objects.find(x=>x.id===o.id).locked=false;commit(p);}else if(changes.motion?.loop&&changes.motion.path.length&&['loop','start','speed'].includes(keys[1]))saveMotionEdit(o.id,changes.motion);else edit([{type:'update',id:o.id,changes}]);return;}
  for(const [key,field]of [['shotName','name'],['shotDuration','duration'],['shotFollow','follow'],['shotPrompt','prompt']])if(el.dataset[key]!==undefined){const p=clone(project);const shot=p.shots[Number(el.dataset[key])];if(field==='duration'&&shot.keys)shot.keys=shot.keys.map(k=>({...k,time:k.time/shot.duration*Number(el.value)}));shot[field]=field==='duration'?Number(el.value):el.value;commit(p);return;}
}catch(e){status(e.message,true);}});
document.addEventListener('input',event=>{if(event.target.dataset.field==='color'){try{applyLiveColor(event.target);}catch(e){status(e.message,true);}return;}if(event.target.id==='construction-search'){const q=event.target.value.trim().toLowerCase();document.querySelectorAll('.catalog [data-construction-kind]').forEach(b=>b.hidden=!(catalog[b.dataset.constructionKind].join(' ')+b.dataset.constructionKind).toLowerCase().includes(q));}});
document.addEventListener('focusout',event=>{if(event.target.dataset.field==='color')colorGesture=null;});
$('#timeline').addEventListener('input',()=>seekCamera(Number($('#timeline').value)));
$('#project-file').addEventListener('change',async event=>{try{assertEditable();const file=event.target.files[0];if(!file)return;if(file.size>8_000_000)throw new Error('工程超过8MB');const p=validate(JSON.parse(await file.text()));commit(p);currentScene='';selected='';viewport.home();status('工程已导入');}catch(e){status(e.message,true);}finally{event.target.value='';}});
document.addEventListener('keydown',event=>{if(cameraPreviewImmersive&&!cameraViewLocked){if(event.key==='Escape'){event.preventDefault();exitCameraPreview();}else if(event.code==='Space'&&!/INPUT|TEXTAREA|SELECT/.test(event.target.tagName)&&!event.target.isContentEditable){event.preventDefault();actions.play();}return;}if(/INPUT|TEXTAREA|SELECT/.test(event.target.tagName)||event.target.isContentEditable||event.target.getAttribute('role')==='separator'||document.querySelector('dialog[open]'))return;if(event.code==='KeyK'&&!event.altKey&&!event.shiftKey&&!event.repeat){event.preventDefault();try{recordCameraKey();}catch(e){status(e.message,true);}return;}if(event.key==='Escape'){if(cameraViewLocked){event.preventDefault();exitCameraPreview();return;}if(!busy&&!draft)setPlacement('select');playing=false;return;}if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='z'){event.preventDefault();try{actions[event.shiftKey?'redo':'undo']();}catch(e){status(e.message,true);}}if(event.key.toLowerCase()==='f'){editCameraView();viewport.focus(selected);}if(['Delete','Backspace'].includes(event.key)&&!busy&&!draft){if(deleteMotionAnchor()){event.preventDefault();return;}if(cameraEditor?.deleteSelected()){event.preventDefault();return;}if(event.key==='Delete'){event.preventDefault();actions.delete();}}if(event.code==='Space'){event.preventDefault();actions.play();}});
window.addEventListener('message',event=>{if(event.origin!==location.origin||event.source!==parent)return;const {type,payload,requestId}=event.data||{};
  if(type==='storyai:ai-set-result'&&pending.has(requestId)){const p=pending.get(requestId);pending.delete(requestId);clearTimeout(p.timer);payload?.ok?p.resolve(payload.result):p.reject(new Error(payload?.error||'保存失败'));}
  if(type==='storyai:ai-set-session'&&!session){
    setServiceBase(payload.apiBase);
    session=payload;
    assistant.bind(payload);
    try{
      if(payload.project)project=validate(clone(payload.project));
      appearance.applyTheme(payload);
      update();
      if(!payload.project)$('#template-dialog').showModal();
      void extensions.load();void loadProviders();
    }catch(error){status(`工程载入失败：${error.message}`,true);setBusy(true);}
  }
  if(type==='storyai:ai-set-theme')appearance.applyTheme(payload);
  if(type==='storyai:ai-set-active'){
    hostVisible=payload.active;
    if(payload.apiBase)setServiceBase(payload.apiBase);
    if(hostVisible&&session){void loadProviders();if(!busy)void extensions.load();}
    if(!hostVisible){void assistant.flush();if(changed){clearTimeout(saveTimer);flushProject();}}
    refreshActivity();
  }
});
window.AISet={get project(){return project;},get draft(){return draft;},get busy(){return busy;},get hasDraft(){return !!draft;},viewport,programExecutor,validate};
function tick(now){if(disposed || !routeActive()){frameId=0;return;}extensions?.tick(now);const active=draft?.project||project;const dt=Math.min(.1,(now-last)/1000);last=now;viewport.navigate(dt);if(!busy&&!viewport.drag){viewport.playing=playing;if(playing){time=Math.min(active.duration,time+dt);if(time>=active.duration)playing=false;updateClock();}syncCameraView();viewport.render(time,{shot:previewCamera&&!cameraLive,beforeDraw:()=>drawMonitor(now)});cameraEditor?.refresh();}frameId=requestAnimationFrame(tick);}
window.addEventListener('pagehide',()=>{disposed=true;assistant?.dispose();appearance?.dispose();cameraEditor?.dispose();construction?.dispose();job?.abort();cancelAnimationFrame(frameId);clearTimeout(saveTimer);if(changed)flushProject();for(const p of pending.values()){clearTimeout(p.timer);p.reject(new Error('片场已关闭'));}pending.clear();viewport.dispose();});
if(parent===window){assistant.bind(null);try{const saved=localStorage.getItem('minimax.ai-set.standalone.v1');if(saved)project=validate(JSON.parse(saved));}catch{}update();}else{update();parent.postMessage({type:'storyai:ai-set-ready'},location.origin);}
extensions=mountPanels({project:()=>project,selection:()=>selected,session:()=>session,time:()=>time,currentShot:currentCameraShot,watchCamera,recordCameraKey,editCameraView,seekCamera,playing:()=>playing,busy:()=>busy||!!draft,assertEditable,commit,edit,status,viewport,download,exportFrames,refresh:update,saved:()=>{$('#saved').textContent='已保存到本机';},refreshConstruction:()=>construction?.refresh(),setPlacement,setMode:value=>{mode=value;renderLibrary();},select:id=>{cameraSelected=false;cameraEditor?.disarm();selected=id;viewport.select(id);renderInspector();},seek:value=>seekCamera(value,cameraShotId),play:value=>{if(playing!==value)actions.play();},openTemplates:()=>$('#template-dialog').showModal()});
cameraEditor=mountCameraEditor({project:()=>draft?.project||project,viewport,cameraPropertyView,time:()=>time,currentShot:currentCameraShot,cameraSelected:()=>cameraSelected,selectCamera(){cameraSelected=true;selected='';viewport.select('');renderInspector();},selectObject(id){cameraSelected=false;cameraEditor?.disarm();selected=id;viewport.select(id);renderInspector();},playing:()=>playing,busy:()=>busy||!!draft,assertEditable,status,editCameraView,editCameraProperties,removeCamera,addCameraTrack,addCameraClip,toggleCameraTrack,setTimelineHeight:value=>appearance.setTimelineHeight(value),watchCamera,changeInterval:changeCameraInterval,seekTimeline:value=>seekCamera(value),seek:(value,id)=>seekCamera(value,id,{edit:true}),record:view=>recordCameraKey(undefined,view),changeShot:shot=>{assertEditable();commit(transaction(project,[{type:'shot',shot}]));},recordAt(id,t,view){cameraEditor?.flushAuto();cameraShotId=id||cameraShotAt(project,t)?.shot.id||'';time=t;recordCameraKey(undefined,view);},retimeObject(id,index,t){assertEditable();const o=project.objects.find(o=>o.id===id);if(!o?.keyframes?.[index]||t<0||t>project.duration)throw new Error('对象帧越界');if(o.keyframes.some((k,i)=>i!==index&&Math.abs(k.time-t)<.001))throw new Error('该帧已有对象关键帧');const keys=clone(o.keyframes);keys[index].time=t;keys.sort((a,b)=>a.time-b.time);edit([{type:'update',id,changes:{keyframes:keys}}]);},removeObjectKey(id,index){const o=project.objects.find(o=>o.id===id);edit([{type:'update',id,changes:{keyframes:o.keyframes.filter((_,i)=>i!==index)}}]);}});
construction=mountConstruction({project:()=>project,viewport,assertEditable,status,editCameraView,drop(kind,position){assertEditable();const id=uid();const next=transaction(project,[{type:'add',id,kind,position}]);selected=id;commit(next);setPlacement('select');viewport.renderer.domElement.focus();status(`已放置「${catalog[kind][0]}」，可拖动、旋转或调整尺寸；Ctrl+Z撤销。`);}});
document.addEventListener('visibilitychange',refreshActivity);
update();
if(parent===window){void extensions.load();void loadProviders();refreshActivity();}

if(new URLSearchParams(location.search).has('liteRender'))window.LiteSceneRenderer=async options=>{
 setBusy(true);
 try{if(options.operation==='program'){viewport.setProject(options.project);await viewport.settled();return await programExecutor.run(options.project,options.code,options.selectionIds||[],undefined,options.story);}
 const blob=await renderSceneMedia(options.projects,options);return await new Promise(resolve=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.readAsDataURL(blob);});}
 finally{setBusy(false);}
};
