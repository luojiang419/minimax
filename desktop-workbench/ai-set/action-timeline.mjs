import {cameraTimelineEnd} from './camera-track.mjs';
import {motionGeometry,sampleMotion} from './motion-curves.mjs';
import {actionPoses,buildWorldLife,findPath,sampleLife,samplePolyline,sampleTrack} from './world.mjs';

const movingEvents = ['walk','run','gather','scatter'];
const transforms = ['position','rotation','rotationX','rotationZ','scale'];
const epsilon = 1e-7;

export function motionEnd(object,duration){
  const motion = object.motion;
  if(!motion?.path?.length)return 0;
  const end=motion.loop ? Math.max(duration,motion.start) : motion.start+motionGeometry(object).total/motion.speed;
  return Math.min(end,motion.end??Infinity);
}

export function storyEnd(project){
  return Math.max(cameraTimelineEnd(project),
    ...project.objects.map(o=>Math.max(motionEnd(o,project.duration),o.keyframes?.at(-1)?.time||0,actionEnd(o))),
    ...(project.events||[]).map(e=>e.time+e.duration),...project.script.map(line=>line.time+line.duration));
}

export function actionEnd(object){
  return Math.max(object.actionClips?.at(-1)?.end||0,...(object.actionEdits||[]).map(edit=>edit.end));
}

export function buildEventPaths(project,objects=project.objects){
  const paths = new Map();
  for(const event of project.events||[]){
    if(!event.target||!movingEvents.includes(event.action))continue;
    for(const object of objects){
      if(object.kind!=='person'||(event.actorId&&event.actorId!==object.id))continue;
      const [x,,z]=object.position;
      const target=event.action==='scatter'?[x+Math.sin(z+1)*10,0,z+Math.cos(x+1)*10]:event.target;
      paths.set(event.id+object.id,findPath(object.position,target,project.objects,project.terrain,{maxVisited:2000}));
    }
  }
  return paths;
}

function sampleBase(project,object,time,{life,eventPaths,drawing}){
  const manual=!!object.motion?.path?.length;
  let sample=object.kind==='person'&&sampleLife(life?.get(object.id),time)||sampleMotion(object,time);
  if(drawing)sample={position:object.position,rotation:object.rotation,moving:false};
  let pose=object.motion?.pose||'stand';
  const event=object.kind==='person'&&!drawing&&(project.events||[]).findLast(e=>
    (e.actorId===object.id||!e.actorId&&!object.motion?.stationary&&!object.rotationX&&!object.rotationZ)&&time>=e.time&&time<e.time+e.duration);
  if(event){
    pose=event.action;
    if(!manual&&movingEvents.includes(event.action)&&event.target){
      const target=event.action==='scatter'?[object.position[0]*1.8,0,object.position[2]*1.8]:event.target;
      const path=eventPaths?.get(event.id+object.id);
      sample={...sample,...samplePolyline([object.position,...(path?.length?path:[target])],(time-event.time)*(event.action==='run'?3:1.2)),moving:true};
    }
    if(!manual&&(event.action==='look'||event.action==='talk'))sample.rotation=Math.atan2((event.target?.[0]??0)-sample.position[0],(event.target?.[2]??0)-sample.position[2])*180/Math.PI;
  }
  const track=sampleTrack(object.keyframes,time);
  return {position:drawing||manual?sample.position:track?.position||sample.position,
    rotation:drawing||manual&&object.kind==='person'?sample.rotation:track?.rotation??sample.rotation,
    rotationX:track?.rotationX??object.rotationX??0,rotationZ:track?.rotationZ??object.rotationZ??0,
    scale:track?.scale||object.scale,pose:sample.pose||pose,jointPose:track?.pose||{},moving:sample.moving,manual};
}

function sampleClip(clip,time){
  const local=time-clip.start;
  const {pose:jointPose,...value}=sampleTrack(clip.keys,local);
  const moving=local<clip.end-clip.start&&['walk','run'].includes(clip.pose);
  const pose=!moving&&['walk','run'].includes(clip.pose)?'stand':clip.pose;
  return {...value,pose,jointPose:jointPose||{},moving,manual:false,animationTime:Math.min(time,clip.end)};
}

function clipAt(object,time){
  const base=object.actionClips?.findLast(clip=>clip.start<=time);
  const edit=object.actionEdits?.findLast(edit=>edit.start<=time&&(time<edit.end||!edit.resume&&(!base||base.start<edit.end)));
  return edit?edit.clips.findLast(clip=>clip.start<=time):base;
}

export function hasActionAt(object,time){return !!clipAt(object,time);}

export function sampleSceneObject(project,object,time,context={}){
  const clip=!context.drawing&&clipAt(object,time);
  if(!clip)return sampleBase(project,object,time,context);
  const value=sampleClip(clip,time);
  const blend=Math.min(1,(time-clip.start)/Math.min(.35,(clip.end-clip.start)/2));
  if(blend<1){
    const before=Math.max(0,clip.start-epsilon);
    const previous=clipAt(object,before);
    value.transition={from:previous?sampleClip(previous,before):sampleBase(project,object,before,context),time:before,blend};
  }
  return value;
}

export function storySamplingContext(project,objects){
  return {life:buildWorldLife(project),eventPaths:buildEventPaths(project,objects)};
}

export function storyObjectState(project,object,time,{atCut=false,context}={}){
  const endedEvent=object.kind==='person'&&(project.events||[]).some(e=>(!e.actorId||e.actorId===object.id)&&Math.abs(e.time+e.duration-time)<epsilon);
  if(atCut&&!clipAt(object,time)&&(object.motion?.loop||endedEvent))time=Math.max(0,time-epsilon);
  return sampleSceneObject(project,object,time,context||storySamplingContext(project,[object]));
}

function makeActionClip(object,{start,duration,pose,keyframes=[],name=''},initial){
  if(typeof start!=='number'||!Number.isFinite(start)||start<0||typeof duration!=='number'||!Number.isFinite(duration)||duration<.1||start+duration>300)throw new Error('续写动作需明确开始时间和时长，结束时间不得超过300秒');
  if(!Array.isArray(keyframes)||keyframes.length>299||typeof name!=='string'||name.length>200)throw new Error('续写动作参数无效');
  const initialPose=actionPoses.includes(initial.pose)?initial.pose:'stand';
  if(pose!==undefined&&(!actionPoses.includes(pose)||object.kind!=='person'))throw new Error('只有角色支持续写动作姿势');
  if(!keyframes.length&&pose===undefined)throw new Error('续写动作需要关键帧或角色姿势');
  const base=Object.fromEntries(transforms.map(field=>[field,initial[field]]));
  const jointNames=new Set(pose===undefined?Object.keys(initial.jointPose):[]);
  for(const frame of keyframes){
    if(!frame?.value||typeof frame.value!=='object'||Array.isArray(frame.value)||!Object.keys(frame.value).length||Object.keys(frame.value).some(k=>!transforms.includes(k)&&k!=='pose'))throw new Error('续写关键帧需要位置、转向、缩放或关节姿态');
    if(frame.value.pose!==undefined&&(object.kind!=='person'||!frame.value.pose||typeof frame.value.pose!=='object'||Array.isArray(frame.value.pose)))throw new Error('续写关节姿态无效');
    for(const joint of Object.keys(frame.value.pose||{}))jointNames.add(joint);
  }
  const joints=Object.fromEntries([...jointNames].map(joint=>[joint,initial.jointPose[joint]||[0,0,0]]));
  let value={...base,...(jointNames.size?{pose:joints}:{})};
  const keys=[{time:0,interpolation:keyframes[0]?.interpolation||'linear',value}];
  for(const frame of keyframes){
    if(typeof frame.time!=='number'||!Number.isFinite(frame.time)||frame.time<=keys.at(-1).time||frame.time>duration)throw new Error('续写关键帧用片段相对秒数，从大于0开始并递增至片段时长');
    value={...value,...frame.value,...(jointNames.size?{pose:{...value.pose,...frame.value.pose}}:{})};
    keys.push({time:frame.time,interpolation:frame.interpolation||'linear',value});
  }
  return {start,end:start+duration,name,pose:pose??initialPose,keys};
}

function extend(project,end){
  if(end>project.duration&&project.world?.enabled)project.world.lifeDuration??=project.duration;
  project.duration=Math.max(project.duration,end);
}

export function appendAction(project,object,options){
  if(actionEnd(object)>options.start+epsilon)throw new Error('续写动作与该对象的上一段重叠');
  const clip=makeActionClip(object,options,storyObjectState(project,object,options.start,{atCut:true}));
  object.actionClips=[...(object.actionClips||[]),clip];
  extend(project,clip.end);
}

export function insertAction(project,object,options){
  const {start,duration}=options;
  if(!Number.isFinite(start)||!Number.isFinite(duration))throw new Error('插入动作需要开始时间和时长');
  const end=start+duration,clips=object.actionClips||[];
  if([...clips,...(object.actionEdits||[])].some(clip=>start<clip.end-epsilon&&end>clip.start+epsilon))throw new Error('插入动作与已有片段重叠，请先移动旧片段或执行局部替换');
  const clip=makeActionClip(object,options,storyObjectState(project,object,start,{atCut:true}));
  object.actionClips=[...clips,clip].sort((a,b)=>a.start-b.start);
  extend(project,clip.end);
}

export function replacementHasTail(project,object,end){
  return Math.max(actionEnd(object),object.keyframes?.at(-1)?.time||0,motionEnd(object,project.duration))>end+epsilon||
    object.kind==='person'&&(project.events||[]).some(e=>(!e.actorId||e.actorId===object.id)&&e.time+e.duration>end+epsilon);
}

export function replaceActionRange(project,object,{start,end,segments,extendTail=false}){
  if(!Number.isFinite(start)||!Number.isFinite(end)||start<0||end-start<.1||end>project.duration+epsilon)
    throw new Error('替换范围需在当前片长内，至少0.1秒');
  if(!Array.isArray(segments)||!segments.length||segments.length>20||segments.some(s=>!Number.isFinite(s?.duration)||s.duration<.1))
    throw new Error('替换动作需要1～20个有效动作片段');
  const resume=replacementHasTail(project,object,end);
  const duration=segments.reduce((sum,segment)=>sum+segment.duration,0);
  const actualEnd=!resume&&extendTail?Math.max(end,start+duration):end;
  const bridge=resume?Math.min(.6,(end-start)*.3):0;
  const available=actualEnd-start-bridge,ratio=Math.min(1,available/duration);
  const context=storySamplingContext(project,[object]);
  const sample=(time,atCut=false)=>storyObjectState(project,object,time,{atCut,context});
  const clips=[];
  let cursor=start,initial=sample(start,true);
  for(const segment of segments){
    const clip=makeActionClip(object,{...segment,start:cursor,duration:segment.duration*ratio,
      keyframes:segment.keyframes?.map(frame=>({...frame,time:frame.time*ratio}))},initial);
    clips.push(clip);cursor=clip.end;initial=sampleClip(clip,cursor);
  }
  if(resume){
    if(bridge<.1)throw new Error('替换范围太短，无法平滑接回后续动作');
    const at=end-bridge,target=sample(end);
    const value=Object.fromEntries(transforms.map(field=>[field,target[field]]));
    if(object.kind==='person'&&Object.keys(target.jointPose).length)value.pose=target.jointPose;
    const clip=makeActionClip(object,{start:at,duration:bridge,name:'接回后续动作',
      pose:object.kind==='person'&&actionPoses.includes(target.pose)?target.pose:undefined,
      keyframes:[{time:bridge,interpolation:'smooth',value}]},sampleClip(clips.at(-1),at));
    clips.push(clip);
  }
  object.actionEdits=[...(object.actionEdits||[]),{start,end:actualEnd,resume,clips}];
  extend(project,actualEnd);
}
