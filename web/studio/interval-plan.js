// 原片绝对时间按 24 FPS 对齐；每个限位段最多 15 秒，末段保留实际长度。
export const INTERVAL_FPS=24;
export const H3_LIMIT_SECONDS=15;
export const INTERVAL_EXECUTION_SCHEMA='studio.interval-execution/v2';
export const intervalHasEdit = segment => segment.edit_enabled!==false && !!segment.instruction?.trim();
export function intervalExecutionPlan(segments,duration) {
  if(!Number.isFinite(duration)||duration<=0)throw new Error('请先读取源视频时长');
  const fps=INTERVAL_FPS,total=Math.floor(duration*fps+1e-6),limit=H3_LIMIT_SECONDS*fps;
  if(total<1)throw new Error('源视频没有有效帧');
  const windows=[];
  for(let start=0;start<total;start+=limit)windows.push({index:windows.length,start_frame:start,end_frame:Math.min(total,start+limit),start:start/fps,end:Math.min(total,start+limit)/fps});
  const edits=[];
  for(const segment of segments){
    if(!intervalHasEdit(segment))continue;
    const first=Math.round(segment.start*fps),last=Math.min(total,Math.round(segment.end*fps));
    if(!Number.isFinite(first)||!Number.isFinite(last)||segment.start<0||segment.end>duration+1e-6||first<0||last<=first)throw new Error(`${segment.name || '编辑'}区间无效`);
    for(const window of windows){
      const start=Math.max(first,window.start_frame),end=Math.min(last,window.end_frame);
      if(end<=start)continue;
      edits.push({segment_id:segment.id,segment_name:segment.name,window_index:window.index,
        start_frame:start,end_frame:end,start:start/fps,end:end/fps,
        source_start:Math.max(segment.start,window.start),source_end:Math.min(segment.end,window.end),
        alignment_start_ms:(start/fps-Math.max(segment.start,window.start))*1000,alignment_end_ms:(end/fps-Math.min(segment.end,window.end))*1000,
        local_start:(start-window.start_frame)/fps,local_end:(end-window.start_frame)/fps,
        trim_start_frame:start-window.start_frame,trim_frames:end-start});
    }
  }
  edits.sort((a,b)=>a.start_frame-b.start_frame);
  for(let index=1;index<edits.length;index++)if(edits[index].start_frame<edits[index-1].end_frame)throw new Error('编辑区间不能重叠');
  const jobs=windows.flatMap(window=>{
    const spans=edits.filter(edit=>edit.window_index===window.index);
    if(!spans.length)return [];
    const start=spans[0].start_frame,end=spans.at(-1).end_frame,frames=end-start,generationFrames=Math.max(2*fps,frames);
    return [{...window,start_frame:start,end_frame:end,start:start/fps,end:end/fps,window_index:window.index,segment_name:spans.map(edit=>edit.segment_name).join(' / '),
      clip_start_frame:start,clip_end_frame:end,clip_start:start/fps,clip_end:end/fps,
      generation_frames:generationFrames,generation_duration:generationFrames/fps,pad_frames:generationFrames-frames,
      edits:spans.map(edit=>({...edit,local_start:(edit.start_frame-start)/fps,local_end:(edit.end_frame-start)/fps,trim_start_frame:edit.start_frame-start}))}];
  });
  return {schema:INTERVAL_EXECUTION_SCHEMA,fps,total_frames:total,duration:total/fps,limit_seconds:H3_LIMIT_SECONDS,windows,jobs};
}
