// 播放控件独立于 video，画面缩放和平移不会改变控制栏的位置或尺寸。
const bound=new WeakMap();
const time=value=>{
  const seconds=Number.isFinite(value)?Math.max(0,Math.floor(value)):0;
  return `${String(Math.floor(seconds/60)).padStart(2,'0')}:${String(seconds%60).padStart(2,'0')}`;
};

export function bindPreviewVideoControls(viewport,media,{resetView=()=>{}}={}) {
  if(bound.has(media))return bound.get(media);
  const controls=document.createElement('div');
  controls.className='preview-video-controls';controls.dataset.previewControls='';
  controls.setAttribute('role','group');controls.setAttribute('aria-label','视频播放控制');
  controls.innerHTML=`<button type="button" data-preview-play aria-label="播放">▶</button>
    <span class="preview-playback-time">00:00 / 00:00</span>
    <input class="preview-playback-progress" type="range" min="0" max="100" step="0.1" value="0" aria-label="视频播放进度">
    <button type="button" data-preview-mute aria-label="静音">🔊</button>
    <input class="preview-playback-volume" type="range" min="0" max="1" step="0.05" value="1" aria-label="音量">
    <button type="button" data-preview-reset aria-label="还原画面" title="还原画面">↺</button>
    <button type="button" data-preview-fullscreen aria-label="全屏播放" title="全屏播放">⛶</button>
    <span class="preview-playback-error" role="status" hidden></span>`;
  viewport.append(controls);media.controls=false;
  const play=controls.querySelector('[data-preview-play]'),mute=controls.querySelector('[data-preview-mute]');
  const progress=controls.querySelector('.preview-playback-progress'),volume=controls.querySelector('.preview-playback-volume');
  const fullscreen=controls.querySelector('[data-preview-fullscreen]'),message=controls.querySelector('.preview-playback-error');
  let dragging=false;
  const report=error=>{message.hidden=false;message.textContent=error?.message||String(error);};
  function sync() {
    controls.hidden=media.hidden||!Boolean(media.currentSrc||media.getAttribute('src'));
    viewport.classList.toggle('has-video-controls',!controls.hidden);
    const duration=Number.isFinite(media.duration)?media.duration:0;
    progress.disabled=duration<=0;
    if(!dragging)progress.value=duration?String(Math.max(0,Math.min(100,media.currentTime/duration*100))):'0';
    controls.querySelector('.preview-playback-time').textContent=`${time(media.currentTime)} / ${time(duration)}`;
    play.textContent=media.paused?'▶':'Ⅱ';play.setAttribute('aria-label',media.paused?'播放':'暂停');
    const silent=media.muted||media.volume===0;
    mute.textContent=silent?'🔇':'🔊';mute.setAttribute('aria-label',silent?'取消静音':'静音');
    volume.value=String(media.muted?0:media.volume);
    fullscreen.setAttribute('aria-label',document.fullscreenElement===viewport?'退出全屏':'全屏播放');
  }
  play.onclick=async()=>{
    message.hidden=true;
    try{if(media.paused)await media.play();else media.pause();}catch(error){report(error);}
    sync();
  };
  progress.onpointerdown=()=>{dragging=true;};
  const finishSeek=()=>{dragging=false;sync();};
  progress.onpointerup=finishSeek;progress.onchange=finishSeek;progress.onblur=finishSeek;
  progress.oninput=()=>{
    if(Number.isFinite(media.duration)&&media.duration>0)media.currentTime=media.duration*Number(progress.value)/100;
  };
  mute.onclick=()=>{
    if(media.muted||media.volume===0){media.muted=false;if(media.volume===0)media.volume=1;}
    else media.muted=true;
    sync();
  };
  volume.oninput=()=>{media.volume=Math.max(0,Math.min(1,Number(volume.value)));media.muted=media.volume===0;sync();};
  controls.querySelector('[data-preview-reset]').onclick=()=>resetView();
  fullscreen.onclick=async()=>{
    message.hidden=true;
    try{
      if(document.fullscreenElement===viewport)await document.exitFullscreen();
      else if(viewport.requestFullscreen)await viewport.requestFullscreen();
      else throw new Error('当前窗口不支持全屏播放');
    }catch(error){report(error);}
    sync();
  };
  // 避免空格触发控件默认动作后，又被工作台全局播放快捷键处理一次。
  controls.addEventListener('keydown',event=>event.stopPropagation());
  for(const event of ['loadedmetadata','durationchange','timeupdate','play','pause','ended','volumechange','emptied'])media.addEventListener(event,sync);
  document.addEventListener('fullscreenchange',sync);
  const observer=new MutationObserver(sync);observer.observe(media,{attributes:true,attributeFilter:['hidden','src']});
  const result={controls,sync};bound.set(media,result);sync();return result;
}
