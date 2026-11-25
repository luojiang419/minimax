import {cameraSlots,cameraTimelineEnd} from './camera-track.mjs';
import {actionEnd,storyEnd} from './action-timeline.mjs';
import {transaction} from './core.mjs';

const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const later=/接下来|接着|继续|续写|延续|随后|之后|以后的|后(?:来|再|走|坐|去|转身|休息|进入)|\b(?:continue|next|then|afterwards)\b/i;
const rewrite=/重来|重排|重做|重写|重编|覆盖|从头|清空|新建.{0,12}(?:世界|场景|片场)|重新(?:排|编排|搭建|剪辑)|(?:改|删|替换|移除|去掉).{0,12}(?:原有|之前|前面|已有|现有|先前|旧的|第.{1,3}段)|(?:原有|之前|前面|已有|现有|先前|旧的|第.{1,3}段).{0,12}(?:改为|改成|删掉|替换|移除|去掉)|\b(?:replace|rewrite|start over|retime)\b/i;
const editExisting=/删除|删掉|删去|移除|去掉|剪掉|剪短|裁掉|裁剪|缩短|压缩|拉长|延长|挪到|往前|往后|提前|推迟|加快|减慢|改快|改慢|调换|对调|重定时|重设|清除|解锁|锁定|关闭|开启|隐藏|显示|收起|展开|关掉|打开.{0,8}(?:面板|字幕|设置|阴影)|调整|修改|改一下|设置|设为|改为|改成|调到|调成|改到|改短|改长|换成|替换|\b(?:delete|remove|shorten|lengthen|trim|adjust|edit|move|change|settings)\b/i;
const rangeText=/(\d+(?:\.\d+)?)\s*(?:秒)?\s*(?:到|至|[-–—~～])\s*(\d+(?:\.\d+)?)\s*秒/;
const replacePerformance=/(?:改为|改成|换成|替换(?:为|成)).{0,40}(?:走(?:到|向|路)|来到|跑(?:到|向|步)|坐(?:下|着)|躺|起身|休息|挥手|跳舞|下蹲|蹲下|跪下|转身|站立)|(?:动作|走位|表演|姿势).{0,18}(?:重写|重做|替换)/;
const namedPerformance=/(?:进(?:门|屋)|书桌|沙发|坐下|休息|躺|转身|表演|动作|走位).{0,50}(?:改为|改成|换成|替换)/;
const broaderEdit=/镜头|机位|摄影机|时长|片长|变速|节奏|延长|缩短|删除|移除|剪掉|清空|对白|字幕|环境|设置|灯光|分辨率|同时|并且|并把|另外|顺便|再把|还要|也把|[；;\n]/;
const animatedFields=['position','scale','rotation','rotationX','rotationZ','keyframes','visible'];

export function continuationPolicy(project,instruction,{cameraCorrection=false}={}){
  const requested=instruction.replace(/(?:不要|不能|不可|不许|禁止|别)(?:再)?(?:覆盖|替换|重做|重排|删除|删掉|改动|修改|调整|缩短|延长|改变)(?:原有|之前|前面|已有|现有|先前|旧的|第.{1,3}段)?/g,'');
  const start=Math.min(300,storyEnd(project)),intent=later.test(instruction);
  const times=requested.match(rangeText);
  if(start>0&&!broaderEdit.test(requested)&&replacePerformance.test(requested)&&(times||namedPerformance.test(requested))){
    return {mode:'range',start,intent,window:times?{start:Number(times[1]),end:Number(times[2])}:null};
  }
  const editing=cameraCorrection||rewrite.test(requested)||editExisting.test(requested)||
    /(?:片长|总长|总时长|(?:镜头|动作|片段)(?:的)?时长).{0,12}\d+(?:\.\d+)?\s*秒/.test(requested);
  return {mode:intent&&!editing&&start>0?'append':'edit',start,intent,editsExisting:editing};
}

function assertPrefix(previous,next,label){
  if(!previous.every((entry,index)=>same(entry,next[index])))throw new Error(`已有${label}必须保留；请把新增内容追加到原列表末尾。`);
}

function assertContinuation(previous,next,policy){
  if(policy.mode!=='append')return;
  const {start,intent}=policy;
  const afterStart=(time,label)=>{if(time<start-1e-7)throw new Error(`新增${label}需要从 ${start.toFixed(2)} 秒或之后开始。`);};
  for(const [field,label] of [['events','事件'],['script','对白']]){
    const prior=previous[field]||[];
    assertPrefix(prior,next[field]||[],label);
    for(const entry of (next[field]||[]).slice(prior.length)){
      afterStart(entry.time,label);
      if(entry.time+entry.duration>300)throw new Error(`新增${label}的结束时间超过300秒。`);
    }
  }
  if(next.duration<previous.duration)throw new Error('续写需要保留原片长');
  assertPrefix(previous.shots,next.shots,'镜头及机位');
  const ids=new Set(previous.shots.map(shot=>shot.id));
  for(const slot of cameraSlots(next))if(!ids.has(slot.shot.id))afterStart(slot.start,'镜头');
  const objects=new Map(next.objects.map(o=>[o.id,o]));
  for(const before of previous.objects){
    const after=objects.get(before.id);
    const animated=intent||before.kind==='person'||before.motion?.path?.length||before.keyframes?.length||actionEnd(before)>0||
      after?.motion?.path?.length||after?.keyframes?.length;
    if(!after){
      if(animated)throw new Error(`续写需要保留原对象「${before.name}」，请使用其现有 ID 追加动作。`);
      continue;
    }
    const {colorIndex:beforeColor,...oldMotion}=before.motion||{};
    const {colorIndex:afterColor,...newMotion}=after.motion||{};
    if(animated&&(!same(oldMotion,newMotion)||animatedFields.some(key=>!same(before[key],after[key]))))
      throw new Error(`请保留「${before.name}」的起点、原动线和关键帧，使用 append-action 在后面接续。`);
    assertPrefix(before.actionClips||[],after.actionClips||[],`「${before.name}」的动作片段`);
    if(!same(before.actionEdits,after.actionEdits))throw new Error('续写需保留已生效的局部动作修改');
    for(const clip of (after.actionClips||[]).slice(before.actionClips?.length||0))afterStart(clip.start,'动作');
  }
  const oldIds=new Set(previous.objects.map(o=>o.id));
  for(const object of next.objects)if(!oldIds.has(object.id)){
    if(object.motion?.path?.length)afterStart(object.motion.start,'走位');
    if(object.keyframes?.length)afterStart(object.keyframes[0].time,'动作');
    for(const clip of object.actionClips||[])afterStart(clip.start,'动作');
  }
}

export function storyTransaction(project,operations,policy){
  if(!Array.isArray(operations))return transaction(project,operations);
  const append=policy?.mode==='append';
  const range=policy?.mode==='range';
  const start=policy?.start??Math.min(300,storyEnd(project));
  const actionEnds=new Map(project.objects.map(o=>[o.id,actionEnd(o)]));
  const shotIds=new Set(project.shots.map(s=>s.id));
  let shotEnd=cameraTimelineEnd(project);
  const prepared=operations.map(op=>{
    if(policy?.mode==='edit'&&op.type==='duration')return {...op,type:'timeline-duration'};
    if(append&&op.type==='insert-action')throw new Error('续写请使用 append-action 在已有剧情末尾开始');
    if(append&&['duration','timeline-duration'].includes(op.type)&&op.value<project.duration)throw new Error('续写需要保留原片长');
    if(append&&['actionClips','actionEdits'].some(field=>op.type==='update'&&Object.hasOwn(op.changes||{},field)||op.type==='add'&&op[field]!==undefined))
      throw new Error('续写片段需使用 append-action，以实际上一段画面作为起点。');
    if(range){
      if(op.type==='add'&&!op.keyframes?.length&&!op.motion?.path?.length&&!op.actionClips&&!op.actionEdits)return op;
      if(!['replace-action-range','plan-sofa-rest'].includes(op.type))throw new Error('局部修改请使用 replace-action-range 或 plan-sofa-rest，保留范围外的原编排。');
      const at=op.start??policy.window?.start,end=op.end??policy.window?.end;
      if(!Number.isFinite(at)||!Number.isFinite(end))throw new Error('请先读取并指定要替换的起止秒数。');
      if(policy.window&&(at<policy.window.start||end>policy.window.end))throw new Error('替换动作超出用户指定的时间范围。');
      return {...op,start:at,end,extendTail:!policy.window&&op.extendTail!==false};
    }
    if(append&&(op.type==='replace-action-range'||op.type==='plan-sofa-rest'&&op.end!==undefined))throw new Error('当前请求是续写，请把新动作放在剧情末尾。');
    if(op.type==='plan-sofa-rest')return {...op,start:op.start??Math.max(start,actionEnds.get(op.id)||0)};
    if(op.type==='append-action'){
      const at=op.start??Math.max(start,actionEnds.get(op.id)||0);
      actionEnds.set(op.id,at+op.duration);
      return {...op,start:at};
    }
    if(append&&op.type==='shot'&&op.shot&&!shotIds.has(op.shot.id)){
      const at=op.shot.start??Math.max(start,shotEnd);
      shotEnd=Math.max(shotEnd,at+op.shot.duration);
      shotIds.add(op.shot.id);
      return {...op,shot:{...op.shot,start:at}};
    }
    return op;
  });
  const next=transaction(project,prepared,{extendDuration:append});
  if(append)assertContinuation(project,next,policy);
  return next;
}
