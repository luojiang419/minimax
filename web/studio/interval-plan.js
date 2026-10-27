// 原片绝对时间按 24 FPS 对齐；每个限位段最多 15 秒，末段保留实际长度。
export const INTERVAL_FPS=24;
export const H3_LIMIT_SECONDS=15;
export function intervalExecutionPlan(segments,duration) {
  if(!Number.isFinite(duration)||duration<=0)throw new Error('请先读取源视频时长');
  const fps=INTERVAL_FPS,total=Math.floor(duration*fps+1e-6),limit=H3_LIMIT_SECONDS*fps;
  if(total<1)throw new Error('源视频没有有效帧');
  const windows=[];
  for(let start=0;start<total;start+=limit)windows.push({index:windows.length,start_frame:start,end_frame:Math.min(total,start+limit),start:start/fps,end:Math.min(total,start+limit)/fps});
  const jobs=[];
  for(const segment of segments){
    const first=Math.round(segment.start*fps),last=Math.min(total,Math.round(segment.end*fps));
    if(!Number.isFinite(first)||!Number.isFinite(last)||segment.start<0||segment.end>duration+1e-6||first<0||last<=first)throw new Error(`${segment.name || '编辑'}区间无效`);
    for(const window of windows){
      const start=Math.max(first,window.start_frame),end=Math.min(last,window.end_frame);
      if(end<=start)continue;
      let contextStart=start,contextEnd=end;
      if(end-start<2*fps){
        contextStart=Math.max(window.start_frame,Math.min(start,window.end_frame-2*fps));
        contextEnd=Math.min(window.end_frame,Math.max(end,contextStart+2*fps));
      }
      const generationFrames=Math.max(2*fps,contextEnd-contextStart);
      jobs.push({segment_id:segment.id,segment_name:segment.name,window_index:window.index,
        start_frame:start,end_frame:end,start:start/fps,end:end/fps,
        clip_start_frame:contextStart,clip_end_frame:contextEnd,clip_start:contextStart/fps,clip_end:contextEnd/fps,
        generation_frames:generationFrames,generation_duration:generationFrames/fps,
        pad_frames:generationFrames-(contextEnd-contextStart),trim_start_frame:start-contextStart,trim_frames:end-start});
    }
  }
  jobs.sort((a,b)=>a.start_frame-b.start_frame);
  for(let index=1;index<jobs.length;index++)if(jobs[index].start_frame<jobs[index-1].end_frame)throw new Error('编辑区间不能重叠');
  return {fps,total_frames:total,duration:total/fps,limit_seconds:H3_LIMIT_SECONDS,windows,jobs};
}
