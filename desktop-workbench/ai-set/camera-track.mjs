import {optics} from './camera-optics.mjs';
// 镜头局部时间与轨道编辑共用，避免剪辑边界把末帧写进下一镜。
export function cameraSlots(project){let cursor=0;return project.shots.map((shot,index)=>{const start=shot.start??cursor;cursor=start+shot.duration;return {shot,index,start,end:cursor};});}
export const parallelCameras=project=>project.shots.some(s=>s.start!==undefined||s.trackId!==undefined);
export function cameraTracks(project){
  const parallel=parallelCameras(project),fallback=project.shots[0]?.id,tracks=new Map();
  for(const slot of cameraSlots(project)){const id=slot.shot.trackId||(parallel?slot.shot.id:fallback);if(!tracks.has(id))tracks.set(id,{id,name:slot.shot.name,slots:[],enabled:true});const track=tracks.get(id);track.slots.push(slot);if(slot.shot.trackDisabled===true)track.enabled=false;}
  for(const track of tracks.values())track.slots.sort((a,b)=>a.start-b.start||a.index-b.index);
  return [...tracks.values()];
}
export const enabledCameraSlots=project=>cameraTracks(project).filter(t=>t.enabled).flatMap(t=>t.slots);
export const cameraEnabled=(project,id)=>enabledCameraSlots(project).some(s=>s.shot.id===id);
export const cameraTimelineEnd=project=>Math.max(0,...cameraSlots(project).map(s=>s.end));
export function cameraShotAt(project,time,preferredId=''){
  const slots=enabledCameraSlots(project),preferred=slots.find(s=>s.shot.id===preferredId&&time>=s.start-.00001&&time<=s.end+.00001);if(preferred)return preferred;
  const active=slots.find(s=>time>=s.start&&time<s.end);if(active)return active;
  const completed=slots.filter(s=>s.end<=time);return completed.length?completed.reduce((a,b)=>b.end>a.end?b:a):slots[0]||null;
}
export function materializeCameraStarts(project){const next=structuredClone(project),slots=cameraSlots(project),legacy=!parallelCameras(project);next.shots.forEach((s,i)=>{s.start=slots[i].start;if(legacy)s.trackId=project.shots[0].id;});return next;}
export function setCameraTrackEnabled(project,id,enabled){
  const track=cameraTracks(project).find(t=>t.id===id);if(!track)throw new Error('摄影机轨道不存在');const next=structuredClone(project);
  for(const s of track.slots){if(enabled)delete next.shots[s.index].trackDisabled;else next.shots[s.index].trackDisabled=true;}return next;
}
export function appendCameraClip(project,trackId,id,view){
  const next=materializeCameraStarts(project),track=cameraTracks(next).find(t=>t.id===trackId);if(!track)throw new Error('摄影机轨道不存在');
  if(next.shots.length>=48)throw new Error('最多48个镜头');const start=Math.max(...track.slots.map(s=>s.end)),duration=Math.min(5,300-start);if(duration<.1-.00001)throw new Error('该轨道已到300秒上限');
  next.shots.push({id,name:`摄影机 ${next.shots.length+1}`,trackId,start,duration,from:structuredClone(view),to:structuredClone(view),follow:'',prompt:'',...(!track.enabled?{trackDisabled:true}:{})});next.duration=Math.max(next.duration,start+duration);return next;
}
export function cameraClipLimit(project,id){const track=cameraTracks(project).find(t=>t.slots.some(s=>s.shot.id===id)),slot=track?.slots.find(s=>s.shot.id===id);if(!slot)return project.duration;return track.slots.find(s=>s.start>=slot.end-.00001&&s.shot.id!==id)?.start??Math.max(slot.end,project.duration);}
export function retimeCameraInterval(project,id,start,end){
  if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end>project.duration+.00001||end-start<.1-.00001)throw new Error('机位区间需在片长内，且至少3帧');
  const track=cameraTracks(project).find(t=>t.slots.some(s=>s.shot.id===id));if(track?.slots.some(s=>s.shot.id!==id&&start<s.end-.00001&&end>s.start+.00001))throw new Error('同一轨道的摄影机镜头不能重叠，请先调整相邻镜头');
  const next=materializeCameraStarts(project),shot=next.shots.find(s=>s.id===id);if(!shot)throw new Error('机位不存在');const duration=Math.max(.1,end-start),ratio=duration/shot.duration;
  if(shot.keys)shot.keys=shot.keys.map(k=>({...k,time:k.time*ratio}));shot.start=start;shot.duration=duration;return next;
}
export function cameraKeys(shot){return shot.keys||(JSON.stringify([shot.from.position,shot.from.target,shot.from.fov,optics(shot.from)])!==JSON.stringify([shot.to.position,shot.to.target,shot.to.fov,optics(shot.to)])?[{time:0,value:structuredClone(shot.from),interpolation:'smooth'},{time:shot.duration,value:structuredClone(shot.to),interpolation:'smooth'}]:[]);}
export function putCameraKey(shot,time,view,interpolation='smooth'){
  if(!['smooth','linear','hold'].includes(interpolation))throw new Error('未知镜头插值');
  if(!Number.isFinite(time)||time<0||time>300)throw new Error('关键帧时间需在0～300秒内');
  const t=time,duration=Math.max(shot.duration,t);
  const keys=[...cameraKeys(shot).filter(k=>Math.abs(k.time-t)>.001),{time:t,value:structuredClone(view),interpolation}].sort((a,b)=>a.time-b.time);
  if(keys.length>9001)throw new Error('关键帧数量超过300秒、30fps的逐帧容量');
  return {...structuredClone(shot),duration,keys,from:structuredClone(keys[0].value),to:structuredClone(keys.at(-1).value)};
}
export const TIMELINE_FPS=30; // 与现有MP4编码时钟一致，工程继续以秒保存。
export function retimeCameraKey(shot,index,time){
  if(!Number.isFinite(time)||time<0||time>shot.duration)throw new Error('帧数必须在当前镜头范围内');
  if(!shot.keys?.[index])throw new Error('关键帧不存在');
  if(shot.keys.some((k,i)=>i!==index&&Math.abs(k.time-time)<.001))throw new Error('该帧已有关键帧');
  const next=structuredClone(shot);next.keys[index].time=time;next.keys.sort((a,b)=>a.time-b.time);next.from=structuredClone(next.keys[0].value);next.to=structuredClone(next.keys.at(-1).value);return next;
}
export function removeCameraKey(shot,index){
  if(!shot.keys?.[index])throw new Error('关键帧不存在');const next=structuredClone(shot);next.keys.splice(index,1);
  if(next.keys.length){next.from=structuredClone(next.keys[0].value);next.to=structuredClone(next.keys.at(-1).value);}
  else{next.from=structuredClone(shot.keys[index].value);next.to=structuredClone(next.from);delete next.keys;}
  return next;
}
