// 沿用原克隆页的播放、I/O入出点、拖动时间轴和区间循环。
export function bindClipTimeline({video,onChange,onError,onSourceEdit,root=document,isActive=()=>true,getFrameStep=()=>1/24,minLength=()=>2,maxLength=()=>Infinity}){
  const $=id=>root.querySelector(`#${id}`);
  const ids=['play','seek','inTime','outTime','inHandle','outHandle','setInPoint','setOutPoint','trim'];
  let duration=0,start=0,end=0,dragging=false;
  const frame=1/24;
  const fmt=value=>{const seconds=Math.max(0,Number(value)||0);return `${String(Math.floor(seconds/60)).padStart(2,'0')}:${(seconds%60).toFixed(2).padStart(5,'0')}`;};
  function paint(){
    for(const id of ids)$(id).disabled=!duration;
    $('seek').max=duration||1;$('seek').value=video.currentTime||0;
    $('inTime').max=duration;$('outTime').max=duration;
    if(document.activeElement!==$('inTime'))$('inTime').value=start.toFixed(2);
    if(document.activeElement!==$('outTime'))$('outTime').value=end.toFixed(2);
    for(const [id,value] of [['inHandle',start],['outHandle',end]]){const element=$(id);element.style.left=`${duration?value/duration*100:0}%`;element.setAttribute('aria-valuemax',String(duration));element.setAttribute('aria-valuenow',String(value));}
    $('selectedRange').style.left=`${duration?start/duration*100:0}%`;
    $('selectedRange').style.width=`${duration?(end-start)/duration*100:0}%`;
    $('playhead').style.left=`${duration?Math.min(duration,video.currentTime||0)/duration*100:0}%`;
    $('midtick').textContent=fmt(duration/2);$('endtick').textContent=fmt(duration);
    $('playtime').textContent=`${fmt(video.currentTime)} / ${fmt(duration)}`;
    $('durationBadge').textContent=duration?`${(end-start).toFixed(2)} 秒`:'选取区间';
    const invalid=end-start<minLength()-.001||end-start>maxLength()+.001;
    $('durationBadge').classList.toggle('error',duration>0&&invalid);
    $('durationBadge').title=invalid?(Number.isFinite(maxLength())?`请选择 ${minLength()}–${maxLength()} 秒区间`:`片段至少需要${minLength()}秒`):'所选片段长度';
  }
  function seek(value){if(!duration)return;try{video.currentTime=Math.max(0,Math.min(duration,value));}catch{}paint();}
  function setRange(which,value){
    if(!duration||!Number.isFinite(value))return;
    video.pause();onSourceEdit();const step=getFrameStep();value=Math.round(Math.max(0,Math.min(duration,value))/step)*step;
    if(which==='in')start=Math.max(0,Math.min(value,end-step));
    else end=Math.min(duration,Math.max(value,start+step));
    onChange({start,end,length:end-start});seek(which==='in'?start:Math.max(start,end-frame));
  }
  function configure(info={}){
    duration=Number(info.duration)||0;start=Math.max(0,Math.min(Number(info.start)||0,duration));
    end=duration?Math.min(duration,Number(info.length)>0?start+Number(info.length):duration):0;
    if(end<=start){start=0;end=duration;}
    paint();
  }
  video.addEventListener('loadedmetadata',()=>{
    if(!Number.isFinite(video.duration)||video.duration<=0)return;
    const previousDuration=duration;duration=video.duration;
    if(!previousDuration||end>duration)end=duration;
    start=Math.max(0,Math.min(start,Math.max(0,end-frame)));paint();
  });
  video.addEventListener('timeupdate',()=>{
    if(!video.paused&&duration&&video.currentTime>=end){
      if($('loop').getAttribute('aria-pressed')==='true')seek(start);else video.pause();
    }paint();
  });
  video.addEventListener('play',()=>{$('play').textContent='暂停';});
  video.addEventListener('pause',()=>{$('play').textContent='播放';});
  $('play').onclick=async()=>{if(!duration)return;onSourceEdit();if(!video.paused){video.pause();return;}if(video.currentTime<start||video.currentTime>=end)seek(start);try{await video.play();}catch{onError('播放失败，请检查视频格式。');}};
  $('seek').oninput=()=>{onSourceEdit();seek(Number($('seek').value));};
  $('loop').onclick=()=>{const on=$('loop').getAttribute('aria-pressed')!=='true';$('loop').setAttribute('aria-pressed',String(on));$('loop').classList.toggle('selected',on);};
  $('setInPoint').onclick=()=>setRange('in',video.currentTime);
  $('setOutPoint').onclick=()=>setRange('out',video.currentTime);
  for(const [id,which] of [['inTime','in'],['outTime','out']]){
    $(id).oninput=()=>{if($(id).value!=='')setRange(which,Number($(id).value));};
    $(id).onchange=()=>{if($(id).value!=='')setRange(which,Number($(id).value));};
    $(id).onblur=paint;
  }
  for(const [id,which] of [['inHandle','in'],['outHandle','out']]){
    const handle=$(id);handle.onpointerdown=event=>{if(!duration)return;event.preventDefault();event.stopPropagation();dragging=true;video.pause();handle.setPointerCapture(event.pointerId);};
    handle.onpointermove=event=>{if(!dragging||!handle.hasPointerCapture(event.pointerId))return;const rect=$('timeline').getBoundingClientRect();setRange(which,(event.clientX-rect.left)/rect.width*duration);};
    handle.onpointerup=handle.onlostpointercapture=()=>{dragging=false;};
    handle.onkeydown=event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();event.stopPropagation();const value=event.key==='Home'?0:event.key==='End'?duration:(which==='in'?start:end)+(event.key==='ArrowLeft'?-getFrameStep():getFrameStep());setRange(which,value);};
  }
  $('timeline').onpointerdown=event=>{if(event.target.closest('.handle')||!duration)return;onSourceEdit();const rect=$('timeline').getBoundingClientRect();seek((event.clientX-rect.left)/rect.width*duration);};
  $('trim').onclick=()=>{if(end-start<minLength()-.001||end-start>maxLength()+.001){onError(Number.isFinite(maxLength())?`所选片段须为 ${minLength()}–${maxLength()} 秒，请调整I/O入出点。`:`所选片段至少需要${minLength()}秒，请调整I/O入出点。`);return;}onSourceEdit();seek(start);onChange({start,end,length:end-start});};
  window.addEventListener('keydown',event=>{
    if(!isActive()||event.defaultPrevented||event.repeat||event.ctrlKey||event.metaKey||event.altKey||event.target.closest('input,textarea,select,[contenteditable=true]')||document.querySelector('dialog[open]')||$('sourceEditor').hidden||!duration)return;
    if(event.key.toLowerCase()==='i'||event.key.toLowerCase()==='o'){event.preventDefault();setRange(event.key.toLowerCase()==='i'?'in':'out',video.currentTime);}
    else if(event.code==='Space'){event.preventDefault();$('play').click();}
  });
  configure();return {configure,getRange:()=>({start,end,length:end-start,duration}),reset:()=>configure(),seek};
}
