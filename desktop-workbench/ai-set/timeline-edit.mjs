import {actionPoses,sampleTrack} from './world.mjs';
import {cameraKeys,cameraSlots,cameraTracks,materializeCameraStarts} from './camera-track.mjs';
import {motionEnd} from './action-timeline.mjs';

const validIntervalLength=value=>Number.isFinite(value)&&value>=.1-1e-8&&value<=300;

function trimKeys(keys,end){
  if(!keys?.length||keys.at(-1).time<=end)return keys;
  const kept=keys.filter(key=>key.time<end);
  const previous=kept.at(-1),next=keys[kept.length];
  // 裁掉平滑段的后半截时，保留尾点前原有的缓动曲线。
  if(previous&&next.time>end&&!['linear','hold'].includes(previous.interpolation)){
    kept[kept.length-1]={...previous,easeSpan:(previous.easeSpan??1)*(end-previous.time)/(next.time-previous.time)};
  }
  return [...kept,{
    time:end,value:sampleTrack(keys,end),interpolation:'hold'
  }];
}

function trimInterval(start,end,limit){
  if(end<=limit)return end;
  if(limit-start>=.1-1e-8)return limit;
  return null;
}

function trimActionClips(clips,limit){
  return clips.flatMap(clip=>{
    const end=trimInterval(clip.start,clip.end,limit);
    if(end===null)return [];
    return [end===clip.end?clip:{...clip,end,keys:trimKeys(clip.keys,end-clip.start)}];
  });
}

export function setTimelineDuration(project,duration){
  if(!validIntervalLength(duration)||duration<.1)throw new Error('片长必须在0.1～300秒之间');
  const previous=project.duration;
  if(duration<previous){
    const trimTimed=entries=>entries.flatMap(entry=>{
      const end=trimInterval(entry.time,entry.time+entry.duration,duration);
      return end===null?[]:[{...entry,duration:Math.max(.1,Math.min(entry.duration,end-entry.time))}];
    });
    project.script=trimTimed(project.script);
    if(project.events)project.events=trimTimed(project.events);
    if(cameraSlots(project).some(slot=>slot.end>duration)){
      project.shots=materializeCameraStarts(project).shots.flatMap(shot=>{
        const end=trimInterval(shot.start,shot.start+shot.duration,duration);
        if(end===null)return [];
        if(end===shot.start+shot.duration)return [shot];
        const length=Math.max(.1,end-shot.start),keys=cameraKeys(shot);
        if(!keys.length)return [{...shot,duration:length,keys:undefined}];
        const clipped=trimKeys(keys,length);
        return [{...shot,duration:length,keys:clipped,to:clipped.at(-1).value}];
      });
    }
    for(const object of project.objects){
      if(object.keyframes)object.keyframes=trimKeys(object.keyframes,duration);
      if(object.actionClips)object.actionClips=trimActionClips(object.actionClips,duration);
      if(object.actionEdits)object.actionEdits=object.actionEdits.flatMap(edit=>{
        const clips=trimActionClips(edit.clips,duration);
        return clips.length?[{...edit,clips,end:Math.min(edit.end,duration)}]:[];
      });
      if(motionEnd(object,previous)>duration){
        if(object.motion.start>=duration){
          object.motion.path=[];
          delete object.motion.curves;
          delete object.motion.end;
        }else object.motion.end=duration;
      }
    }
  }
  if(duration!==previous&&project.world?.enabled)project.world.lifeDuration??=previous;
  project.duration=duration;
}

export function editAction(project,object,{type,index,rangeIndex,changes={}}){
  const range=rangeIndex===undefined?null:object.actionEdits?.[rangeIndex];
  if(rangeIndex!==undefined&&(!Number.isInteger(rangeIndex)||!range))throw new Error('局部替换范围不存在');
  if(type==='remove-action-range'){
    if(!range)throw new Error('请指定要删除的 rangeIndex');
    object.actionEdits.splice(rangeIndex,1);
    return;
  }
  const clips=range?range.clips:object.actionClips;
  const clip=Number.isInteger(index)&&clips?.[index];
  if(!clip)throw new Error('动作片段不存在，请按读取结果指定 index');
  if(type==='remove-action')clips.splice(index,1);
  else{
    for(const key of Object.keys(changes))if(!['name','pose','start','duration','keys'].includes(key))throw new Error(`未知动作设置 ${key}`);
    const start=changes.start??clip.start,duration=changes.duration??clip.end-clip.start;
    if(!Number.isFinite(start)||start<0||!validIntervalLength(duration)||start+duration>300+1e-8)throw new Error('动作片段需在0～300秒内，且至少0.1秒');
    if(changes.pose!==undefined&&(object.kind!=='person'||!actionPoses.includes(changes.pose)))throw new Error('动作姿势需要角色及有效姿势');
    const ratio=duration/(clip.end-clip.start);
    const keys=changes.keys===undefined?clip.keys.map(key=>({...key,time:key.time*ratio})):structuredClone(changes.keys);
    clips[index]={...clip,start,end:start+duration,name:changes.name??clip.name,pose:changes.pose??clip.pose,keys};
    clips.sort((a,b)=>a.start-b.start);
    if(!range&&start+duration>project.duration)setTimelineDuration(project,Math.min(300,start+duration));
  }
  if(range){
    if(clips.some(c=>c.end>range.end+1e-8))throw new Error('动作超出局部替换的结束时间');
    if(clips.length)range.start=clips[0].start;
    else object.actionEdits.splice(rangeIndex,1);
  }
}

export function editCameraClip(project,{id,changes}){
  if(!changes||typeof changes!=='object'||Array.isArray(changes))throw new Error('请提供需要修改的镜头字段');
  for(const key of Object.keys(changes||{}))if(!['name','start','duration','trackId','from','to','follow','followAnchor','followDistance','prompt','keys','handheld'].includes(key))throw new Error(`未知镜头设置 ${key}`);
  const retiming=['start','duration','trackId'].some(key=>Object.hasOwn(changes,key));
  const shots=retiming?materializeCameraStarts(project).shots:project.shots;
  const slot=cameraSlots(project).find(s=>s.shot.id===id),shot=shots.find(s=>s.id===id);
  if(!shot)throw new Error('镜头不存在');
  const patched={...shot,...structuredClone(changes)};
  const start=patched.start??slot.start;
  if(!validIntervalLength(patched.duration)||patched.duration<.1||!Number.isFinite(start)||start<0||start+patched.duration>300+1e-8)throw new Error('镜头需在0～300秒内，且至少0.1秒');
  if(shot.keys&&changes?.duration!==undefined&&changes.keys===undefined){
    patched.keys=shot.keys.map(key=>({...key,time:key.time/shot.duration*patched.duration}));
  }
  if(changes?.trackId!==undefined&&changes.trackId!==shot.trackId){
    if(cameraTracks(project).find(track=>track.id===changes.trackId)?.enabled===false)patched.trackDisabled=true;
    else delete patched.trackDisabled;
  }
  project.shots=shots.map(s=>s.id===id?patched:s);
  if(retiming&&start+patched.duration>project.duration)setTimelineDuration(project,Math.min(300,start+patched.duration));
}

export function editTimedEntry(project,{section,index,id,changes,remove}){
  if(!['events','script'].includes(section))throw new Error('只能编辑事件或对白条目');
  const entries=project[section]||[];
  const at=section==='events'&&id!==undefined?entries.findIndex(entry=>entry.id===id):index;
  const entry=Number.isInteger(at)&&entries[at];
  if(!entry)throw new Error('事件或对白条目不存在');
  if(remove===true){entries.splice(at,1);return;}
  const fields=section==='events'?['name','time','duration','actorId','action','target']:['time','duration','who','text'];
  for(const key of Object.keys(changes||{}))if(!fields.includes(key))throw new Error(`未知条目设置 ${key}`);
  const next={...entry,...structuredClone(changes)},end=next.time+next.duration;
  if(!Number.isFinite(next.time)||next.time<0||!validIntervalLength(next.duration)||next.duration<.1||end>300+1e-8)throw new Error('事件或对白区间需在0～300秒内，且至少0.1秒');
  entries[at]=next;
  if(end>project.duration)setTimelineDuration(project,Math.min(300,end));
}
