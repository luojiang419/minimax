// 时间轴只改变浏览比例与视口，不修改区间或 15 秒生成窗口。
const clamp=(value,min,max)=>Math.min(max,Math.max(min,value));
export function timelineLayout(duration,width,{scale='auto',start=0}={}){
  duration=Number.isFinite(duration)&&duration>0?duration:1;
  width=Math.max(1,Number.isFinite(width)?width:1);
  const fit=width/duration,max=Math.max(240,fit*16);
  const pixelsPerSecond=clamp(scale==='fit'?fit:Number.isFinite(scale)&&scale>0?scale:Math.max(fit,8),fit,max);
  const contentWidth=Math.max(width,duration*pixelsPerSecond),scrollLeft=clamp((Number.isFinite(start)?start:0)*pixelsPerSecond,0,contentWidth-width);
  return {duration,width,fit,max,pixelsPerSecond,contentWidth,scrollLeft,start:scrollLeft/pixelsPerSecond,end:Math.min(duration,(scrollLeft+width)/pixelsPerSecond),
    percent:max>fit?100*Math.log(pixelsPerSecond/fit)/Math.log(max/fit):0};
}
export function timelineScaleAt(layout,percent){return layout.fit*Math.pow(layout.max/layout.fit,clamp(percent,0,100)/100);}
export function zoomTimeline(layout,scale,anchorX=layout.width/2){
  const next=timelineLayout(layout.duration,layout.width,{scale});
  const time=(layout.scrollLeft+clamp(anchorX,0,layout.width))/layout.pixelsPerSecond;
  const scrollLeft=clamp(time*next.pixelsPerSecond-anchorX,0,next.contentWidth-layout.width);
  return {scale:next.pixelsPerSecond,start:scrollLeft/next.pixelsPerSecond};
}
export function timelinePointerTime(clientX,left,scrollLeft,pixelsPerSecond){return (clientX-left+scrollLeft)/pixelsPerSecond;}
export function timelineTicks(layout){
  const target=80/layout.pixelsPerSecond;
  const steps=[1/24,1/12,.25,.5,1,2,5,10,15,30,60,120,300,600,1800,3600];
  const step=steps.find(value=>value>=target)||7200;
  const ticks=[];
  for(let value=Math.max(0,Math.floor(layout.start/step)*step);value<=Math.min(layout.duration,layout.end+step)+1e-6;value+=step){
    const seconds=Math.round(value*1000)/1000;
    let label;
    if(seconds<60)label=`${step<1?seconds.toFixed(2):Math.round(seconds)}s`;
    else{
      const minutes=Math.floor(seconds/60),whole=Math.floor(seconds%60);
      label=`${minutes>=60?Math.floor(minutes/60)+':'+String(minutes%60).padStart(2,'0'):minutes}:${String(whole).padStart(2,'0')}${step<1?'.'+String(Math.round((seconds%1)*100)).padStart(2,'0'):''}`;
    }
    ticks.push({time:seconds,left:seconds*layout.pixelsPerSecond,label});
  }
  return ticks;
}

export function moveTimelineInterval(interval, start, segments, limit, pixelsPerSecond, snapTime){
  const length=interval.end-interval.start, lastStart=Math.max(0,limit-length);
  start=clamp(start,0,lastStart);
  const tolerance=Math.min(.35,8/pixelsPerSecond);
  let snapped=null,distance=tolerance;
  for(const other of segments){
    if(other.id===interval.id)continue;
    for(const boundary of [other.end,other.start-length]){
      const gap=Math.abs(boundary-start);
      if(boundary>=0&&boundary<=lastStart&&gap<=distance){
        snapped=boundary;
        distance=gap;
      }
    }
  }
  const moved=snapped??clamp(snapTime(start),0,lastStart);
  return {start:moved,end:moved+length};
}

export function timelineOverlaps(segments,duration){
  const edges=[];
  for(const {start,end} of segments){
    if(!Number.isFinite(start)||!Number.isFinite(end))continue;
    const from=clamp(start,0,duration),to=clamp(end,0,duration);
    if(to>from)edges.push([from,1],[to,-1]);
  }
  edges.sort((a,b)=>a[0]-b[0]||b[1]-a[1]);
  const overlaps=[];
  let count=0,start=0;
  for(const [at,change] of edges){
    count+=change;
    if(count===2&&change===1)start=at;
    if(count===1&&change===-1&&at-start>1e-7)overlaps.push({start,end:at});
  }
  return overlaps;
}
