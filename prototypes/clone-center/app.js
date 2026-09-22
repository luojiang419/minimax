const $ = (id) => document.getElementById(id);
const video = $('video');
// 处理状态叠加在视频画面中央，不占用底部编辑空间。
const processing = document.querySelector('.processing');
$('dropzone').append(processing);
processing.hidden = true;
const state = { name:'', url:'', duration:0, start:0, end:0, mode:null, people:[], depth:false, analyzed:false, busy:false, epoch:0, jobs:[], paused:false, autoPrompt:true, sample:false, nextId:1 };
const positionNames = ['左侧','中间','右侧'];
const positionEn = {'左侧':'left','中间':'center','右侧':'right'};
let activeSlot = 0, toastTimer, processTimer;
const fmt = (n) => `${String(Math.floor(n/60)).padStart(2,'0')}:${(n%60).toFixed(1).padStart(4,'0')}`;
const validRange = () => state.duration>0 && state.end-state.start>=1 && state.end-state.start<=15.001;
const escape = (s) => String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function toast(message){ $('toast').textContent=message; $('toast').hidden=false; clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('toast').hidden=true,3600); }
function progress(title,detail,value){ $('progressTitle').textContent=title; $('progressDetail').textContent=detail; $('percent').textContent=`${Math.round(value)}%`; $('progress').value=value; processing.hidden=value<=0; }
function stopProcessing(){ state.epoch++; clearInterval(processTimer); state.busy=false; }
function invalidate(){ stopProcessing(); state.depth=false; state.analyzed=false; if(state.mode==='multi')state.people=[]; $('depthHint').textContent='复用 SHIYIN 深度视频模块 · 当前配置待提取'; $('pipeDepth').classList.remove('done'); $('pipeVlm').classList.remove('done'); sourceView(); renderPeople(); progress('区间配置已更新','请重新提取当前区间的深度视频，已入队任务不受影响。',0); }
function update(){
  const length=state.end-state.start;
  $('filename').textContent=state.name||'尚未添加视频';
  $('peopleMode').disabled=!state.duration;
  $('peopleMode').textContent=state.mode==='single'?'单人复刻 · 切换':state.mode==='multi'?'多人复刻 · 切换':'选择单人 / 多人';
  $('length').textContent=`${length.toFixed(1)} s`;
  $('durationBadge').textContent=`${length.toFixed(1)} s / 15 s`;
  $('durationBadge').classList.toggle('error',state.duration>0&&!validRange());
  $('rangeHint').textContent=state.duration&&!validRange()?'请选择 1–15 秒区间，当前无法生成':'本演示按工作台 1–15 秒限制';
  $('rangeHint').classList.toggle('error',state.duration>0&&!validRange());
  if(document.activeElement!==$('inTime'))$('inTime').value=state.start.toFixed(1);
  if(document.activeElement!==$('outTime'))$('outTime').value=state.end.toFixed(1);
  const left=state.duration?state.start/state.duration*100:0,right=state.duration?state.end/state.duration*100:100;
  $('selectedRange').style.left=`${left}%`; $('selectedRange').style.width=`${right-left}%`;
  for(const [id,value] of [['inHandle',state.start],['outHandle',state.end]]){
    $(id).style.left=`${id==='inHandle'?left:right}%`; $(id).disabled=!state.duration;
    $(id).setAttribute('aria-valuemax',state.duration); $(id).setAttribute('aria-valuenow',value.toFixed(1)); $(id).setAttribute('aria-valuetext',`${value.toFixed(1)} 秒，选中 ${length.toFixed(1)} 秒`);
  }
  $('extract').disabled=!validRange()||!state.mode||state.busy;
  $('extract').textContent=state.depth?'重新提取深度视频':'提取深度视频';
  $('analyze').hidden=state.mode!=='multi'; $('analyze').disabled=!state.depth||state.busy;
  $('analyze').textContent=state.analyzed?'重新解析视频人数':'解析视频人数';
  const allImages=state.people.length>0&&state.people.every(p=>p.images.length);
  const ready=validRange()&&state.depth&&allImages&&(state.mode==='single'||state.analyzed)&&!state.busy;
  $('generate').disabled=!ready;
  $('readyTitle').textContent=ready?'一切就绪，开始复刻':!state.name?'准备开始你的第一次复刻':!state.mode?'选择单人或多人复刻':!validRange()?'调整复刻区间':!state.depth?'先提取选中区间的深度视频':state.mode==='multi'&&!state.analyzed?'下一步：解析视频人数':'为每个人物添加参考图';
  $('readyDetail').textContent=ready?`${state.people.length} 位人物 · ${length.toFixed(1)} 秒 · ${$('upscale').checked?'2× 超分':'原始分辨率'} · 可连续点击入队`:'演示仅模拟模型处理；本地文件不会上传';
  if(state.autoPrompt) $('prompt').value=makePrompt();
  $('promptState').textContent=state.autoPrompt?'自动模式 · 素材与位置变化时同步更新':'手动模式 · 素材变化后请核对引用，或恢复自动模板';
}
function makePrompt(){
  if(!state.people.length)return '';
  let picture=1;
  const subjects=state.people.map((p,i)=>{const refs=p.images.map(()=>`<Picture ${picture++}>`);return {id:i+1,position:positionEn[p.position],refs:refs.length?refs.join(', '):'[reference images pending]'};});
  const length=(state.end-state.start).toFixed(2);
  return `subject_definitions\n${subjects.map(p=>`<Subject ${p.id}> is the character whose identity, clothing and appearance come from ${p.refs}; their initial screen position is ${p.position}.`).join('\n')}\n<Video 1> is the trimmed depth reference, rebased to 0.00 seconds, providing motion and temporal structure for the ${length}-second target.\n\nsummary\n[reference generation] Recreate the reference movement with ${subjects.length} mapped character${subjects.length>1?'s':''} over ${length} seconds.\n\nretention_analysis\n${subjects.map(p=>`<Subject ${p.id}>: fully_preserved — preserve identity and clothing from the assigned reference images throughout the shot.`).join('\n')}\n<Video 1>: attribute_transfer — transfer pose, movement timing, interactions and camera structure${$('depthMode').value==='professional'?', including scene geometry':'; use depth only for character motion'}.\n\ndetailed_description\n[Shot 1] At 00:00.000, establish ${subjects.map(p=>`<Subject ${p.id}> at the ${p.position} of the frame`).join(' and ')}. Match each subject to the corresponding reference track at the beginning of <Video 1>. From 0.00 to ${length} seconds, reproduce the visible action timing, body orientation, limb movement and physical interactions from that track. Keep the assigned identity consistent when subjects move across the frame, overlap or exchange positions; initial left/right placement is not a rule for swapping identities. Preserve natural body proportions and coherent contacts. ${$('depthMode').value==='professional'?'Preserve the spatial layout and camera movement represented in the depth reference; infer plausible surface appearance without treating depth values as colors.':'Use the reference for character movement; render a coherent background without copying source-person appearance.'} End at the corresponding final pose of the selected interval.\n\noverall_soundscape\nNatural ambient sound and subtle physical movement sounds appropriate to the visible action. No added dialogue.\n\nnon_diegetic_music\nN/A`;
}
function makePeople(count){state.people=Array.from({length:count},(_,i)=>state.people[i]||{id:i+1,position:count===1?'中间':i===0?'左侧':i===count-1?'右侧':'中间',images:[]});renderPeople();update();}
function renderPeople(){
  $('assetCount').textContent=`${state.people.length} 位人物`;
  $('peopleTools').hidden=!state.people.length;
  $('personCount').disabled=state.mode==='single'; $('personCount').value=String(state.people.length||2);
  if(!state.people.length){$('slots').innerHTML='<div class="slotempty">单人：直接配置人物<br><br>多人：解析完成后生成槽位<br><br>位置以区间起始画面为准</div>';return;}
  $('slots').innerHTML=state.people.map((p,i)=>`<div class="slot"><div class="slotheader"><strong>人物 ${i+1}</strong><select aria-label="人物 ${i+1} 空间位置" data-position="${i}">${positionNames.map(x=>`<option${x===p.position?' selected':''}>${x}</option>`).join('')}</select></div><p>Subject ${i+1} · 起始位置，身份持续绑定</p><div class="slotimages">${p.images.map((img,j)=>`<div class="thumb"><img src="${escape(img.url)}" alt="${escape(img.name)}"><button data-remove="${i}:${j}" aria-label="移除人物 ${i+1} 第 ${j+1} 张图片">×</button></div>`).join('')}</div><button data-upload="${i}">${p.images.length?'继续添加参考图':'添加人物资产图'}</button><small>${p.images.length?`${p.images.length} 张图已绑定`:'支持多张 · 正面 / 侧面 / 全身'}</small></div>`).join('');
  $('slots').querySelectorAll('[data-upload]').forEach(b=>b.onclick=()=>{activeSlot=Number(b.dataset.upload);$('imageFiles').click();});
  $('slots').querySelectorAll('[data-position]').forEach(s=>s.onchange=()=>{state.people[Number(s.dataset.position)].position=s.value;update();});
  $('slots').querySelectorAll('[data-remove]').forEach(b=>b.onclick=()=>{const [i,j]=b.dataset.remove.split(':').map(Number);state.people[i].images.splice(j,1);renderPeople();update();});
}
function loadVideo(url,name,sample=false){
  stopProcessing();video.pause();Object.assign(state,{url,name,sample,duration:0,start:0,end:0,mode:null,people:[],depth:false,analyzed:false,autoPrompt:true});
  video.src=url;video.load();$('videoEmpty').hidden=true;$('videoLabel').hidden=false;sourceView();renderPeople();update();
  progress('正在读取视频','读取时长与画面尺寸，随后选择单人或多人。',0);
}
video.addEventListener('loadedmetadata',()=>{
  if(!Number.isFinite(video.duration)||video.duration<=0){toast('无法读取视频时长，请换用 MP4 或 WebM。');return;}
  state.duration=video.duration;state.start=0;state.end=Math.min(8,video.duration);$('seek').max=video.duration;$('seek').value=0;
  for(const id of ['play','seek','inTime','outTime'])$(id).disabled=false;
  $('inTime').max=video.duration;$('outTime').max=video.duration;
  $('sourceMeta').textContent=`${video.videoWidth} × ${video.videoHeight} · ${video.duration.toFixed(1)} s`;
  $('playtime').textContent=`${fmt(0)} / ${fmt(video.duration)}`;
  $('midtick').textContent=fmt(video.duration/2);$('endtick').textContent=fmt(video.duration);
  progress('视频已就绪','选择单人或多人，再调整复刻区间。',0);update();
  if(!$('modeDialog').open)$('modeDialog').showModal();
});
video.addEventListener('error',()=>{state.duration=0;state.depth=false;state.people=[];state.mode=null;for(const id of ['play','seek','inTime','outTime'])$(id).disabled=true;renderPeople();update();toast('浏览器无法解码该视频，请使用 H.264 MP4 或 WebM。');});
video.addEventListener('timeupdate',()=>{$('seek').value=video.currentTime;$('playtime').textContent=`${fmt(video.currentTime)} / ${fmt(state.duration)}`;if(!video.paused&&$('loop').getAttribute('aria-pressed')==='true'&&video.currentTime>=state.end)video.currentTime=state.start;});
video.onplay=()=>{$('play').textContent='暂停';if(!state.busy&&!state.jobs.some(j=>['生成中','超分中'].includes(j.status)))processing.hidden=true;};video.onpause=()=>$('play').textContent='播放';
$('play').onclick=async()=>{if(video.paused){if(video.currentTime<state.start||video.currentTime>=state.end)video.currentTime=state.start;try{await video.play();}catch{toast('播放失败，请检查视频格式。');}}else video.pause();};
$('seek').oninput=()=>video.currentTime=Number($('seek').value);
$('loop').onclick=()=>{const on=$('loop').getAttribute('aria-pressed')!=='true';$('loop').setAttribute('aria-pressed',String(on));$('loop').classList.toggle('selected',on);};
function setRange(which,value){if(!Number.isFinite(value))return;const v=Math.max(0,Math.min(state.duration,value));if(which==='in')state.start=Math.min(v,state.end-.1);else state.end=Math.max(v,state.start+.1);invalidate();video.currentTime=which==='in'?state.start:Math.max(state.start,state.end-.04);update();}
for(const [id,which] of [['inHandle','in'],['outHandle','out']]){
  const el=$(id);el.onpointerdown=e=>{if(!state.duration)return;video.pause();el.setPointerCapture(e.pointerId);const move=ev=>{const r=$('timeline').getBoundingClientRect();setRange(which,(ev.clientX-r.left)/r.width*state.duration);};el.onpointermove=move;el.onpointerup=()=>{el.onpointermove=null;};el.onlostpointercapture=()=>el.onpointermove=null;};
  el.onkeydown=e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();setRange(which,(which==='in'?state.start:state.end)+(e.key==='ArrowRight'?.1:-.1));}};
}
for(const [id,which] of [['inTime','in'],['outTime','out']]){
  $(id).oninput=()=>{if($(id).value!=='')setRange(which,Number($(id).value));};
  $(id).onchange=()=>{if($(id).value!=='')setRange(which,Number($(id).value));};
  $(id).onblur=()=>$(id).value=(which==='in'?state.start:state.end).toFixed(1);
}
function importVideo(file){if(!file)return;if(!file.type.startsWith('video/')&&!/\.(mp4|webm|mov|m4v)$/i.test(file.name)){toast('请选择视频文件。');return;}loadVideo(URL.createObjectURL(file),file.name);}
$('uploadVideo').onclick=()=>$('videoFile').click();$('videoFile').onchange=e=>{importVideo(e.target.files[0]);e.target.value='';};
for(const id of ['dropzone','uploadVideo']){const el=$(id);el.ondragover=e=>{e.preventDefault();el.classList.add('dragover');};el.ondragleave=()=>el.classList.remove('dragover');el.ondrop=e=>{e.preventDefault();el.classList.remove('dragover');importVideo(e.dataTransfer.files[0]);};}
$('sample').onclick=()=>loadVideo('assets/sample.mp4','双人互动 · 花园搭帐篷.mp4',true);
$('peopleMode').onclick=()=>$('modeDialog').showModal();
function chooseMode(mode){invalidate();state.mode=mode;state.analyzed=false;state.people=[];if(mode==='single')makePeople(1);else renderPeople();$('modeDialog').close();progress('选择复刻区间','拖动 I / O 手柄后，点击「提取深度视频」。',0);update();}
$('single').onclick=()=>chooseMode('single');$('multi').onclick=()=>chooseMode('multi');
$('depthMode').onchange=()=>{if(state.duration)invalidate();update();};
function simulate(kind){
  if(kind==='depth'&&(!validRange()||!state.mode)||kind==='vlm'&&!state.depth)return;
  stopProcessing();state.busy=true;const token=state.epoch;let frame=0;const total=kind==='depth'?24:12;
  if(kind==='depth'){state.depth=false;state.analyzed=false;if(state.mode==='multi'){state.people=[];renderPeople();}}
  else{state.analyzed=false;state.people=[];renderPeople();}
  update();
  const tick=()=>{if(token!==state.epoch)return;frame++;const pct=frame/total*100;
    progress(kind==='depth'?'深度视频提取 · 演示':'Qwen 人物解析 · 演示',kind==='depth'?`模拟处理帧 ${frame} / ${total} · ${$('depthMode').value==='portrait'?'人物分割 + 深度提取':'全画面深度提取'} · 正式版复用现有模块`:`模拟分析关键帧 ${frame} / ${total} · 示例结果为 2 人 · 原图解析 + 深度辅助`,pct);
    if(frame>=total){clearInterval(processTimer);state.busy=false;if(kind==='depth'){state.depth=true;$('pipeDepth').classList.add('done');$('depthHint').textContent='深度提取演示完成 · 未产生真实深度文件';progress('深度提取演示完成',state.mode==='multi'?'接下来解析视频人数，创建人物资产槽位。':'添加人物参考图后即可加入复刻队列。',100);}else{state.analyzed=true;makePeople(2);$('pipeVlm').classList.add('done');progress('人物解析演示完成 · 2 人','这是预设演示结果，并非模型识别。请核对人数与起始位置，可手动修正。',100);}update();}
  };tick();processTimer=setInterval(tick,180);
}
$('extract').onclick=()=>simulate('depth');$('analyze').onclick=()=>simulate('vlm');
$('personCount').onchange=()=>{makePeople(Number($('personCount').value));toast('人数已修正，请检查各人物位置与参考图。');};
$('imageFiles').onchange=e=>{const p=state.people[activeSlot];if(!p)return;const images=Array.from(e.target.files).filter(f=>f.type.startsWith('image/'));for(const f of images)p.images.push({name:f.name,url:URL.createObjectURL(f)});e.target.value='';renderPeople();update();};
$('fillSample').onclick=()=>{state.people.forEach((p,i)=>{if(!p.images.length)p.images.push({name:`示例占位参考图 ${i+1}（源视频帧）`,url:'assets/poster.jpg'});});renderPeople();update();toast('已使用源视频帧演示资产绑定；正式复刻时请上传各自人物图。');};
$('prompt').oninput=()=>{state.autoPrompt=false;update();};$('restorePrompt').onclick=()=>{state.autoPrompt=true;update();};$('upscale').onchange=update;
function sourceView(){$('depthOverlay').hidden=true;$('sourceTab').classList.add('active');$('depthTab').classList.remove('active');}
$('sourceTab').onclick=sourceView;$('depthTab').onclick=()=>{if(!state.depth){toast('请先提取深度视频。');return;}video.pause();$('depthOverlay').hidden=false;$('sourceTab').classList.remove('active');$('depthTab').classList.add('active');};
function addJob(){if($('generate').disabled)return;if(!$('prompt').value.trim()){toast('提示词为空，请恢复自动模板。');return;}
  const job={id:state.nextId++,name:state.name,range:[state.start,state.end],depthMode:$('depthMode').value,mode:state.mode,people:state.people.map(p=>({id:p.id,position:p.position,images:p.images.map(img=>({...img}))})),prompt:$('prompt').value,upscale:$('upscale').checked,status:'等待中',value:0};state.jobs.push(job);renderQueue();toast(`任务 #${String(job.id).padStart(3,'0')} 已入队，可继续点击添加任务。`);
}
$('generate').onclick=addJob;
function renderQueue(){
  $('queueCount').textContent=state.jobs.length;
  if(!state.jobs.length){$('queue').innerHTML='<div class="queueempty"><strong>你的下一支作品<br>从这里诞生</strong><p>可连续添加多个复刻任务<br>任务会保存当时的素材与参数</p></div>';return;}
  $('queue').innerHTML=state.jobs.map(j=>`<article class="job"><div class="jobhead"><strong>复刻 #${String(j.id).padStart(3,'0')}</strong><span>${j.status}</span></div><p>${escape(j.name)}</p><small>${j.people.length} 人 · ${(j.range[1]-j.range[0]).toFixed(1)} 秒 · ${j.depthMode==='portrait'?'人像':'专业'} · ${j.upscale?'2× 超分':'原分辨率'}</small><progress value="${j.value}" max="100"></progress><small>${j.status==='演示完成'?'流程演示完成 · 未生成视频':`${Math.floor(j.value)}% · 模型进度为模拟`}</small><div class="jobactions"><button data-inspect="${j.id}">查看参数</button>${['等待中','生成中','超分中'].includes(j.status)?`<button data-cancel="${j.id}">取消</button>`:`<button data-retry="${j.id}">再次入队</button>`}</div></article>`).join('');
  $('queue').querySelectorAll('[data-inspect]').forEach(b=>b.onclick=()=>{const j=state.jobs.find(j=>j.id===Number(b.dataset.inspect));let picture=1;$('taskSnapshot').textContent=JSON.stringify({任务:j.id,源视频:j.name,裁切:j.range,深度模式:j.depthMode,超分:j.upscale,资产映射:j.people.map(p=>({主体:`Subject ${p.id}`,起始位置:p.position,图片:p.images.map(img=>({标签:`Picture ${picture++}`,文件:img.name}))})),深度引用:'Video 1 — 裁切后深度视频（演示占位）',提示词:j.prompt},null,2);$('taskDialog').showModal();});
  $('queue').querySelectorAll('[data-cancel]').forEach(b=>b.onclick=()=>{state.jobs.find(j=>j.id===Number(b.dataset.cancel)).status='已取消';renderQueue();});
  $('queue').querySelectorAll('[data-retry]').forEach(b=>b.onclick=()=>{const old=state.jobs.find(j=>j.id===Number(b.dataset.retry));state.jobs.push({...structuredClone(old),id:state.nextId++,status:'等待中',value:0});renderQueue();});
}
$('pauseQueue').onclick=()=>{state.paused=!state.paused;$('pauseQueue').textContent=state.paused?'恢复队列':'暂停队列';toast(state.paused?'演示队列已暂停，当前进度保留。':'演示队列已恢复。');};
setInterval(()=>{
  if(state.paused)return;const job=state.jobs.find(j=>['等待中','生成中','超分中'].includes(j.status));if(!job)return;
  job.value=Math.min(100,job.value+2);job.status=job.value>=100?'演示完成':job.value>=78&&job.upscale?'超分中':'生成中';
  if(!state.busy){progress(`${job.status} · 任务 #${String(job.id).padStart(3,'0')} · 演示`,job.status==='超分中'?'模拟逐帧分块超分，完成后释放显存。':job.status==='演示完成'?'流程演示完成，未调用 H3，也未输出视频文件。':`H3 模拟生成 ${Math.floor(job.value)}% · 队列保存独立参数快照`,job.value);$('pipeH3').classList.toggle('done',job.value>=78);$('pipeSr').classList.toggle('done',job.value===100&&job.upscale);}
  renderQueue();
},350);
function openSettings(){$('defaultMode').value=localStorage.getItem('clone-demo-default-mode')||'portrait';$('srSetting').value=$('upscale').checked?'2':'0';$('settingsDialog').showModal();}
$('settingsOpen').onclick=openSettings;$('dockSettings').onclick=openSettings;
$('saveSettings').onclick=()=>{localStorage.setItem('clone-demo-default-mode',$('defaultMode').value);if($('depthMode').value!==$('defaultMode').value){$('depthMode').value=$('defaultMode').value;if(state.duration)invalidate();}$('upscale').checked=$('srSetting').value==='2';$('settingsDialog').close();update();toast('演示设置已保存。');};
$('closeTask').onclick=()=>$('taskDialog').close();
document.querySelectorAll('[data-nav]').forEach(b=>b.onclick=()=>{if(b.dataset.nav==='clone')return;if(b.dataset.nav==='works'){toast('演示任务可在右侧查看；真实作品管理将在正式接入后使用。');return;}toast('当前仅演示克隆中心，现有工作台功能保持原样。');});
$('reset').onclick=()=>{stopProcessing();video.pause();video.removeAttribute('src');video.load();Object.assign(state,{name:'',url:'',duration:0,start:0,end:0,mode:null,people:[],depth:false,analyzed:false,autoPrompt:true});$('videoEmpty').hidden=false;$('videoLabel').hidden=true;$('sourceMeta').textContent='等待素材';$('playtime').textContent='00:00.0 / 00:00.0';$('seek').value=0;for(const id of ['play','seek','inTime','outTime'])$(id).disabled=true;sourceView();renderPeople();update();progress('等待参考视频','配置已清空，已提交队列保留。',0);};
$('depthMode').value=localStorage.getItem('clone-demo-default-mode')||'portrait';renderPeople();update();
