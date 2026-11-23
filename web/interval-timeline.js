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
