// 原ObjectPlacement的画笔/RLE蒙版与放置框，帧号相对当前I/O片段。
export function bindRegionEditor({getContext,onChange,onError}){
  const $=id=>document.getElementById(id),dialog=$('regionDialog'),canvas=$('regionCanvas'),video=$('regionVideo');
  const mask=document.createElement('canvas');
  let paint=[],placement=[],undo=[],redo=[],frame=0,origin=null,box=null,erasing=false,context=null,ready=false;
  const clone=value=>JSON.parse(JSON.stringify(value));
  const isPaint=()=>context?.editMode!=='add';
  const points=()=>isPaint()?paint:placement;
  function changed(){onChange();renderKeys();}
  function checkpoint(){undo.push(clone({paint,placement}));if(undo.length>30)undo.shift();redo=[];}
  function history(from,to){if(!from.length)return;to.push(clone({paint,placement}));({paint,placement}=from.pop());loadMask();draw();changed();}
  function loadMask(){
    const ctx=mask.getContext('2d');ctx.globalCompositeOperation='source-over';ctx.clearRect(0,0,mask.width,mask.height);
    const point=paint.find(p=>p.frame===frame);if(!point)return;
    const stored=document.createElement('canvas');stored.width=point.width;stored.height=point.height;
    const sc=stored.getContext('2d'),data=sc.createImageData(point.width,point.height);
    for(let i=0;i<point.runs.length;i+=2)for(let j=point.runs[i];j<point.runs[i]+point.runs[i+1];j++)data.data.set([121,201,158,255],j*4);
    sc.putImageData(data,0,0);ctx.drawImage(stored,0,0,mask.width,mask.height);
  }
  function boxAt(){
    if(box)return box;if(!placement.length)return null;
    const next=placement.findIndex(p=>p.frame>frame),a=placement[Math.max(0,next<0?placement.length-1:next-1)],b=placement[next<0?placement.length-1:next];
    const t=a.frame===b.frame?0:Math.max(0,Math.min(1,(frame-a.frame)/(b.frame-a.frame)));
    return Object.fromEntries(['x','y','width','height'].map(k=>[k,a[k]+(b[k]-a[k])*t]));
  }
  function draw(){
    const ctx=canvas.getContext('2d');ctx.clearRect(0,0,canvas.width,canvas.height);
    if(ready&&video.readyState>=2){const scale=Math.max(canvas.width/video.videoWidth,canvas.height/video.videoHeight),sw=canvas.width/scale,sh=canvas.height/scale;ctx.drawImage(video,(video.videoWidth-sw)/2,(video.videoHeight-sh)/2,sw,sh,0,0,canvas.width,canvas.height);}
    if(isPaint()){
      if($('regionOverlay').checked){ctx.globalAlpha=.5;ctx.drawImage(mask,0,0,canvas.width,canvas.height);ctx.globalAlpha=1;}
    }else{const area=boxAt();if(area){ctx.fillStyle='#79c99e55';ctx.strokeStyle='#79c99e';ctx.lineWidth=2;ctx.fillRect(area.x*canvas.width,area.y*canvas.height,area.width*canvas.width,area.height*canvas.height);ctx.strokeRect(area.x*canvas.width,area.y*canvas.height,area.width*canvas.width,area.height*canvas.height);}}
  }
  function renderKeys(){
    $('regionTime').textContent=`${((context?.start||0)+frame/24).toFixed(2)} 秒 · ${points().length} 个关键帧`;
    $('regionUndo').disabled=!undo.length;$('regionRedo').disabled=!redo.length;
    $('regionDelete').disabled=!points().some(p=>p.frame===frame);$('regionClear').disabled=!points().length;
    const root=$('regionKeys');root.replaceChildren();for(const p of points()){const b=document.createElement('button');b.type='button';b.textContent=((context?.start||0)+p.frame/24).toFixed(2)+' 秒';b.classList.toggle('active',p.frame===frame);b.onclick=()=>seek(p.frame);root.append(b);}
    $('regionSummary').textContent=paint.length||placement.length?`${paint.length} 个涂画关键帧 · ${placement.length} 个放置框`:'尚未绘制区域';
  }
  function seek(value){
    origin=null;box=null;ready=false;frame=Math.max(0,Math.min(Number($('regionSeek').max),Math.round(value)));$('regionSeek').value=frame;
    loadMask();video.currentTime=(context?.start||0)+frame/24;renderKeys();draw();
  }
  video.addEventListener('seeked',()=>{ready=true;draw();});
  video.addEventListener('loadeddata',()=>{ready=true;draw();});
  video.addEventListener('error',()=>{ready=false;if(dialog.open)onError('区域编辑器无法读取视频，请检查源视频格式。');});
  video.addEventListener('loadedmetadata',()=>{
    const custom=context.resolution==='custom',scale=parseInt(context.resolution)/Math.min(video.videoWidth,video.videoHeight);
    const w=custom?context.width:Math.max(32,Math.round(video.videoWidth*scale/32)*32),h=custom?context.height:Math.max(32,Math.round(video.videoHeight*scale/32)*32);
    const display=Math.min(1,1024/Math.max(w,h));canvas.width=Math.round(w*display);canvas.height=Math.round(h*display);
    mask.width=Math.max(1,Math.round(w*256/Math.max(w,h)));mask.height=Math.max(1,Math.round(h*256/Math.max(w,h)));
    seek(frame);
  });
  function position(event){const rect=canvas.getBoundingClientRect();return {x:Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width)),y:Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height))};}
  function stroke(event){
    if(!origin)return;const p=position(event);
    if(!isPaint()){box={x:Math.min(p.x,origin.x),y:Math.min(p.y,origin.y),width:Math.abs(p.x-origin.x),height:Math.abs(p.y-origin.y)};draw();return;}
    const ctx=mask.getContext('2d');ctx.globalCompositeOperation=erasing?'destination-out':'source-over';ctx.fillStyle=ctx.strokeStyle='#79c99e';
    ctx.lineWidth=Number($('regionSize').value)*mask.width/canvas.width;ctx.lineCap=ctx.lineJoin='round';
    ctx.beginPath();ctx.moveTo(origin.x*mask.width,origin.y*mask.height);ctx.lineTo(p.x*mask.width,p.y*mask.height);ctx.stroke();
    ctx.beginPath();ctx.arc(p.x*mask.width,p.y*mask.height,ctx.lineWidth/2,0,Math.PI*2);ctx.fill();origin=p;draw();
  }
  function finish(){
    if(!origin)return;
    if(isPaint()){
      const data=mask.getContext('2d').getImageData(0,0,mask.width,mask.height).data,runs=[];
      for(let i=0;i<mask.width*mask.height;){if(data[i*4+3]<128){i++;continue;}const start=i++;while(i<mask.width*mask.height&&data[i*4+3]>=128)i++;runs.push(start,i-start);}
      paint=paint.filter(p=>p.frame!==frame);if(runs.length)paint.push({frame,width:mask.width,height:mask.height,runs});paint.sort((a,b)=>a.frame-b.frame);
    }else if(box?.width>0&&box?.height>0){placement=[...placement.filter(p=>p.frame!==frame),{frame,...box}].sort((a,b)=>a.frame-b.frame);}
    origin=null;box=null;
    if(paint.length>64||placement.length>64||JSON.stringify({paint,placement}).length>512*1024){history(undo,redo);onError('区域关键帧最多64个，总量不能超过512KB。');}
    draw();changed();
  }
  canvas.onpointerdown=event=>{if(!ready||video.seeking||event.button!==0)return;event.preventDefault();checkpoint();canvas.setPointerCapture(event.pointerId);origin=position(event);stroke(event);};
  canvas.onpointermove=event=>stroke(event);
  canvas.onpointerup=event=>{stroke(event);finish();};canvas.onpointercancel=canvas.onlostpointercapture=finish;
  $('regionSeek').oninput=()=>seek($('regionSeek').value);
  $('regionBrush').onclick=()=>{erasing=false;$('regionBrush').setAttribute('aria-pressed','true');$('regionEraser').setAttribute('aria-pressed','false');};
  $('regionEraser').onclick=()=>{erasing=true;$('regionBrush').setAttribute('aria-pressed','false');$('regionEraser').setAttribute('aria-pressed','true');};
  $('regionSize').oninput=()=>{$('regionSizeValue').textContent=$('regionSize').value;};
  $('regionOverlay').onchange=draw;$('regionUndo').onclick=()=>history(undo,redo);$('regionRedo').onclick=()=>history(redo,undo);
  function remove(all){checkpoint();if(isPaint())paint=all?[]:paint.filter(p=>p.frame!==frame);else placement=all?[]:placement.filter(p=>p.frame!==frame);loadMask();draw();changed();}
  $('regionDelete').onclick=()=>remove(false);$('regionClear').onclick=()=>remove(true);
  $('closeRegion').onclick=()=>dialog.close();dialog.addEventListener('close',()=>{finish();video.pause();});
  return {
    open(){context=getContext();if(!context?.url){onError('请先上传源视频');return;}
      $('regionTitle').textContent=isPaint()?'涂画编辑区域':'框选新物体位置';$('regionPaintTools').hidden=!isPaint();
      $('regionHint').textContent=isPaint()?'涂画区域会随跟踪对象移动和缩放，并与跟踪区域一起编辑；橡皮擦仅擦除手绘部分。':'拖动框选物体与阴影所需空间；多个关键帧之间自动插值移动。';
      frame=0;ready=false;origin=null;box=null;$('regionSeek').max=Math.max(0,Math.round(context.length*24)-1);dialog.showModal();
      video.src=context.url;video.load();renderKeys();draw();
    },
    reset(){paint=[];placement=[];undo=[];redo=[];if(dialog.open)dialog.close();renderKeys();},
    restore(data){paint=clone(data.paint||[]);placement=clone(data.placement||[]);undo=[];redo=[];renderKeys();},
    payload(editMode){return editMode==='change'?{paint:clone(paint)}:editMode==='add'?{placement:clone(placement)}:{};}
  };
}
