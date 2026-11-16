import {bindClipTimeline} from './clone-center/clip-timeline.js';
import {transcodeCloudVideo} from './clone-center/cloud-video.js';
import {fileDataUrl} from './cloud-h3.js';
import {uploadJson} from './media-upload.js';

// 源片使用独立播放器，任务轮询可以更新成片而不打断选区。
export function bindVideoSourceEditor({root,getSource,isAdvanced,isCloud,isActive,onChange,onError,onResult}) {
  const wrap=root.querySelector('.preview-wrap'),result=wrap.querySelector('.preview'),durationInput=root.querySelector('.duration-input');
  const tabs=document.createElement('nav');tabs.className='video-preview-tabs';tabs.setAttribute('aria-label','视频预览');tabs.setAttribute('role','tablist');
  tabs.innerHTML='<button type="button" role="tab" aria-selected="false" data-video-preview="source">选择参考视频范围</button><button type="button" role="tab" aria-selected="true" data-video-preview="result">生成结果</button>';
  const pane=document.createElement('section');pane.className='video-source-pane';pane.hidden=true;pane.setAttribute('aria-label','源视频裁切');
  pane.innerHTML=`<div class="video-source-stage"><video class="video-source-media" playsinline preload="metadata"></video><p class="video-source-empty">请先添加参考视频</p></div>
    <div id="sourceEditor" class="video-source-timeline" hidden>
      <div class="transport"><button type="button" id="play" disabled>播放</button><span id="playtime">00:00.00 / 00:00.00</span><button type="button" id="loop" class="selected" aria-pressed="true">区间循环</button></div>
      <input id="seek" type="range" aria-label="源视频播放进度" min="0" max="1" value="0" step="0.01" disabled>
      <div class="timelinewrap"><div id="timeline" class="timeline"><div class="trackticks"></div><div id="selectedRange"></div>
        <button type="button" id="inHandle" class="handle" role="slider" aria-label="裁切入点 I" aria-valuemin="0" aria-valuemax="0" aria-valuenow="0" disabled>I</button>
        <button type="button" id="outHandle" class="handle" role="slider" aria-label="裁切出点 O" aria-valuemin="0" aria-valuemax="0" aria-valuenow="0" disabled>O</button><div id="playhead"></div></div>
        <div class="ticklabels"><span>00:00</span><span id="midtick">00:00</span><span id="endtick">00:00</span></div></div>
      <div class="timefields"><label>I 入点 <input type="number" id="inTime" min="0" step="0.01" value="0" disabled></label><label>O 出点 <input type="number" id="outTime" min="0" step="0.01" value="0" disabled></label><span id="durationBadge">选取区间</span></div>
      <div class="video-source-actions"><button type="button" id="setInPoint" disabled>设为入点 I</button><button type="button" id="setOutPoint" disabled>设为出点 O</button><button type="button" id="trim" disabled>截取区间</button><span class="video-source-hint"></span></div>
    </div>`;
  result.classList.add('video-preview-result');wrap.classList.add('has-video-source-editor');wrap.prepend(tabs,pane);
  const style=document.createElement('link');style.rel='stylesheet';style.href=new URL('./video-source-editor.css',import.meta.url).href;document.head.append(style);
  const video=pane.querySelector('video'),empty=pane.querySelector('.video-source-empty'),editor=pane.querySelector('#sourceEditor');
  let source=null,url='',seconds=0,showingSource=false,durationBefore=null,cloudMode=isCloud();
  const step=()=>isCloud()?1:1/24;
  function lockDuration() {
    if(isAdvanced())return;
    const range=source?.clipRange;
    if(range){
      durationBefore??=durationInput.value;
      durationInput.value=String(Number((range.end-range.start).toFixed(2)));
      durationInput.disabled=true;durationInput.step='any';
      durationInput.title='已锁定为源视频 I/O 选区时长';
    }else if(durationBefore!==null){
      durationInput.value=durationBefore;durationInput.disabled=false;durationInput.step=isCloud()?'1':'0.5';durationInput.title='';durationBefore=null;
    }
  }
  function saveRange(range) {
    if(!source||!seconds||isAdvanced())return;
    source.clipRange={start:range.start,end:range.end};lockDuration();onChange();
  }
  const timeline=bindClipTimeline({video,root:pane,isActive:()=>showingSource&&!isAdvanced()&&isActive(),getFrameStep:step,minLength:()=>isCloud()?4:2,maxLength:()=>15,
    onChange:saveRange,onError,onSourceEdit:()=>{}});
  function configure() {
    const range=source?.clipRange;
    timeline.configure({duration:seconds,start:range?.start||0,length:range?range.end-range.start:Math.min(isCloud()?Math.floor(seconds):seconds,15)});
  }
  function paint() {
    const advanced=isAdvanced();tabs.hidden=advanced;pane.hidden=advanced||!showingSource;result.hidden=!advanced&&showingSource;
    editor.hidden=pane.hidden||!source||!seconds;video.hidden=!source||!seconds;empty.hidden=!video.hidden;
    tabs.querySelector('[data-video-preview=source]').setAttribute('aria-selected',String(showingSource));
    tabs.querySelector('[data-video-preview=result]').setAttribute('aria-selected',String(!showingSource));
    pane.querySelector('.video-source-hint').textContent=isCloud()?'选取 4–15 秒整数区间':'选取 2–15 秒 · I/O 设置入出点';
    lockDuration();
  }
  function showResult() {showingSource=false;video.pause();paint();}
  tabs.onclick=event=>{
    const button=event.target.closest('[data-video-preview]');if(!button)return;
    if(button.dataset.videoPreview==='result'){showResult();onResult();return;}
    showingSource=true;root.querySelector('.preview-media').pause();
    if(source&&seconds&&!source.clipRange)saveRange(timeline.getRange());paint();
  };
  video.addEventListener('loadedmetadata',()=>{
    if(video.getAttribute('src')!==url||!Number.isFinite(video.duration)||video.duration<=0)return;
    seconds=video.duration;configure();
    if(showingSource&&!isAdvanced()&&!source.clipRange)saveRange(timeline.getRange());paint();
  });
  video.addEventListener('error',()=>{if(source){seconds=0;empty.textContent='源视频无法播放，请更换视频';paint();}});
  root.addEventListener('click',event=>{if(event.target.closest('.task-card'))showResult();});
  function sync() {
    const next=getSource();
    if(next!==source){
      video.pause();video.removeAttribute('src');video.load();if(url)URL.revokeObjectURL(url);
      source=next;seconds=0;timeline.reset();url=source?URL.createObjectURL(source.file):'';empty.textContent='请先添加参考视频';
      if(url)video.src=url;
    }
    if(cloudMode!==isCloud()){
      cloudMode=isCloud();
      if(source?.clipRange&&cloudMode){const start=Math.floor(source.clipRange.start),end=Math.min(Math.floor(seconds),start+Math.max(1,Math.round(source.clipRange.end-source.clipRange.start)));source.clipRange={start,end};configure();}
    }
    if(isAdvanced())video.pause();
    paint();
  }
  return {sync,showResult,lockDuration,get active(){return showingSource&&!isAdvanced();},
    snapshot(){return !isAdvanced()&&source?.clipRange?{id:source.id,...source.clipRange}:null;},
    validate(){
      if(isAdvanced()||!source?.clipRange)return;
      const {start,end}=source.clipRange,length=end-start;
      if(!seconds||!Number.isFinite(start)||!Number.isFinite(end)||start<0||end>seconds+.001||length<(isCloud()?4:2)-.001||length>15.001)
        throw new Error(`请在源视频中选择 ${isCloud()?4:2}–15 秒的有效 I/O 区间`);
      if(isCloud()&&!Number.isInteger(length))throw new Error('云端生成需要选择整数秒区间');
    }};
}

// 先裁切冻结快照，再交给助手抽帧、云端载荷或本地上传，避免使用区间外画面。
export async function prepareVideoSourceDraft(draft,{invoke,context,browser=Boolean(window.MinimaxBrowser)}) {
  const range=draft.sourceClip;if(!range)return draft;
  const item=draft.references.find(item=>item.id===range.id&&item.video),length=range.end-range.start;
  if(!item||![range.start,range.end,length].every(Number.isFinite)||range.start<0||length<2-.001||length>15.001||Math.abs(Number(draft.duration)-length)>.001)
    throw new Error('源视频选区与生成时长不一致，请重新选择 I/O 区间');
  if(draft.engine!=='local'&&(!Number.isInteger(length)||length<4))throw new Error('云端生成需要选择 4–15 秒整数区间');
  context.check();await context.stage?.('prompt','正在裁切源视频选区');
  let file;
  if(!browser){
    const result=await invoke('cloud_h3_clip_video',{dataUrl:await fileDataUrl(item.file),start:range.start,end:range.end});context.check();
    const response=await fetch(result.data_url);file=new File([await response.blob()],`${item.file.name.replace(/\.[^.]+$/,'')}-clip.mp4`,{type:'video/mp4'});
  }else if(globalThis.VideoEncoder&&globalThis.isSecureContext){
    file=await transcodeCloudVideo(item.file,{start:range.start,end:range.end,check:context.check,signal:context.signal});
  }else{
    // 普通 HTTP 沿用现有克隆裁切接口，不要求浏览器 WebCodecs。
    const body=new FormData();body.append('file',item.file);body.append('kind','video');
    const asset=await uploadJson(`${draft.apiBase}/api/clone/assets`,{body,signal:context.signal,onProgress:context.progress});context.check();
    const response=await fetch(`${draft.apiBase}/api/clone/assets/${encodeURIComponent(asset.id)}/clip?start=${range.start}&end=${range.end}&cloud=${draft.engine!=='local'}&audio=true`,{signal:context.signal});
    if(!response.ok)throw new Error('源视频选区裁切失败，请检查服务后重试');
    file=new File([await response.blob()],`${item.file.name.replace(/\.[^.]+$/,'')}-clip.mp4`,{type:'video/mp4'});
  }
  context.check();
  return {...draft,references:draft.references.map(entry=>entry===item?{...entry,file,clipRange:undefined}:entry)};
}
