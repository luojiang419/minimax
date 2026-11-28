import {storyEnd,storyObjectState,storySamplingContext} from './action-timeline.mjs';
import {cameraSlots,cameraTracks} from './camera-track.mjs';

// 完整工程留在本地；模型先读目录，再按ID/字段/数组页取得所需数据。
const length=value=>JSON.stringify(value??null).length;
const integer=(value,fallback,max)=>Number.isInteger(value)&&value>=0?Math.min(value,max):fallback;
function summary(value){
  const out={};for(const key of ['id','name','kind','position','rotation','rotationX','rotationZ','scale','color','visible','locked','start','duration','trackId','follow','followAnchor','followDistance','time','who','text','actorId','action'])if(value[key]!==undefined)out[key]=value[key];
  if(value.keyframes)out.keyframeCount=value.keyframes.length;if(value.keys)out.cameraKeyCount=value.keys.length;
  if(value.motion)out.motion={...value.motion,path:undefined,curves:undefined,pathPoints:value.motion.path?.length||0};
  const clips=items=>items.map(({name,start,end,pose},index)=>({index,name,start,end,pose}));
  if(value.actionClips?.length)out.actionClips=clips(value.actionClips);
  if(value.actionEdits?.length)out.actionEdits=value.actionEdits.map(({start,end,resume,clips:items},rangeIndex)=>({rangeIndex,start,end,resume,actions:clips(items)}));
  if(value.shape)out.shapeType=value.shape.type;return out;
}
export function readScene(project,args={},selectionIds=[],workbenchSettings={}){
  const offset=integer(args.offset,0,600),limit=Math.max(1,integer(args.limit,40,100));
  if(args.ids){
    if(!Array.isArray(args.ids)||args.ids.length>100)throw new Error('read.ids需要不超过100个对象或机位ID');
    if(args.at!==undefined){
      const time=args.at==='end'?Math.min(300,storyEnd(project)):args.at;
      if(!Number.isFinite(time)||time<0||time>300||args.ids.length>12)throw new Error('按秒读取时需提供0～300秒和最多12个对象ID');
      const objects=project.objects.filter(o=>args.ids.includes(o.id)),context=storySamplingContext(project,objects);
      return {time,objects:objects.map(o=>{
        const {transition,...state}=storyObjectState(project,o,time,{atCut:args.at==='end',context});
        return {id:o.id,name:o.name,kind:o.kind,...state};
      })};
    }
    return [...project.objects.filter(o=>args.ids.includes(o.id)),...project.shots.filter(s=>args.ids.includes(s.id)).map(s=>({kind:'camera',...s}))].map(item=>{
      if(!args.fields)return item;if(!Array.isArray(args.fields)||args.fields.length>30)throw new Error('read.fields需要字段名数组');
      const out={id:item.id,name:item.name,kind:item.kind};for(const field of args.fields){if(['__proto__','constructor','prototype'].includes(field)||!Object.hasOwn(item,field))continue;const value=item[field];out[field]=Array.isArray(value)?{total:value.length,offset,items:value.slice(offset,offset+limit),nextOffset:offset+limit<value.length?offset+limit:null}:value;}return out;
    });
  }
  if(args.section){
    if(args.section==='settings')return {...project.settings,...workbenchSettings};
    if(args.section==='cameraTracks')return cameraTracks(project).map(({id,name,enabled,slots})=>({id,name,enabled,shots:slots.map(({shot,start,end})=>({id:shot.id,start,end}))}));
    if(!['objects','shots','events','script','scenes','world','environment','terrain'].includes(args.section))throw new Error('未知read.section');
    const value=project[args.section];if(!Array.isArray(value))return value;
    return {section:args.section,total:value.length,offset,items:value.slice(offset,offset+limit).map((item,index)=>({...(args.detail?item:summary(item)),index:offset+index})),nextOffset:offset+limit<value.length?offset+limit:null};
  }
  const selected=new Set(selectionIds),objects=[...project.objects.filter(o=>selected.has(o.id)),...project.objects.filter(o=>!selected.has(o.id))];
  return {version:project.version,name:project.name,duration:project.duration,environment:project.environment,
    objects:objects.slice(offset,offset+limit).map(summary),objectPage:{total:objects.length,offset,nextOffset:offset+limit<objects.length?offset+limit:null},
    shots:cameraSlots(project).map(({shot,start,end})=>({kind:'camera',...summary(shot),start,end})),
    storyEnd:Math.min(300,storyEnd(project)),events:(project.events||[]).map(e=>({id:e.id,name:e.name,time:e.time,duration:e.duration,actorId:e.actorId,action:e.action})),
    scenes:project.scenes.map(s=>({id:s.id,name:s.name})),scriptLines:project.script.length,
    terrain:project.terrain?{size:project.terrain.size,segments:project.terrain.segments,waterLevel:project.terrain.waterLevel}:null,
    readHelp:'完整数据保留在本地。read {ids:[ID]}读取详情；大数组用 {ids:[ID],fields:["keyframes"或"keys"或"shape"],offset,limit}，或 {section,offset,limit,detail:true}分批读取；scene.get可直接操作完整本地对象。'};
}
export class AgentContext{
  constructor(){this.results=new Map();this.sequence=0;this.bytes=0;}
  capture(value,budget=48000){
    value??=null;
    if(length(value)<=budget)return value;const id='result-'+(++this.sequence),size=length(value);this.results.set(id,{value,size});this.bytes+=size;
    while(this.results.size>8||this.bytes>16000000){const [key,entry]=this.results.entries().next().value;if(key===id)break;this.results.delete(key);this.bytes-=entry.size;}
    const project=(node,path=[],depth=0)=>{
      if(node===null||typeof node!=='object')return typeof node==='string'&&node.length>2000?{resultId:id,path,type:'string',length:node.length,read:'用read.resultId/path/offset/limit读取完整内容'}:node;
      if(depth>2||length(node)>budget/2&&path.length)return {resultId:id,path,type:Array.isArray(node)?'array':'object',count:Array.isArray(node)?node.length:Object.keys(node).length,read:'read {resultId,path,offset,limit}'};
      if(Array.isArray(node))return {total:node.length,items:node.slice(0,8).map((v,i)=>project(v,[...path,i],depth+1)),resultId:id,path,nextOffset:node.length>8?8:null};
      return Object.fromEntries(Object.entries(node).map(([key,v])=>[key,project(v,[...path,key],depth+1)]));
    };
    return {resultId:id,fullLength:size,preview:project(value),read:'完整结果在本地，可调用read {resultId,path:[字段或索引],offset,limit}，无需重建或丢弃场景。'};
  }
  read(args){
    const result=this.results.get(args.resultId);if(!result)throw new Error('读取结果引用已过期，请按对象ID重新read');let value=result.value;
    if(!Array.isArray(args.path||[])||(args.path||[]).length>16)throw new Error('read.path无效');
    for(const key of args.path||[]){if(['__proto__','constructor','prototype'].includes(String(key))||value===null||typeof value!=='object'||!Object.hasOwn(value,key))throw new Error('read.path不存在');value=value[key];}
    const offset=integer(args.offset,0,2000000),limit=Math.max(1,integer(args.limit,40,2000));
    if(typeof value==='string'||Array.isArray(value))return {resultId:args.resultId,path:args.path||[],total:value.length,offset,items:value.slice(offset,offset+limit),nextOffset:offset+limit<value.length?offset+limit:null};
    return value;
  }
}
export function compactHistory(history,budget=96000){
  const kept=[];let used=0;for(let i=history.length-1;i>=0;i--){const message=history[i];if(used+message.content.length>budget)break;kept.unshift(message);used+=message.content.length;}
  while(kept[0]?.role==='assistant')kept.shift();return kept;
}
export function requestFailure(error){
  const text=String(error?.message||error),status=error?.status;if([401,403].includes(status))return 'fatal';
  if(/context.{0,30}(?:length|window|limit)|maximum context|too many tokens|token.{0,15}(?:limit|exceed)|文本过长|内容超过后端|request.{0,15}too large|上下文.{0,15}(?:超|长)/i.test(text)||status===413)return 'context';
  if([408,425,429,500,502,503,504,524].includes(status)||/network|fetch|连接.*中断|超时|暂时|限流|empty|空回复/i.test(text))return 'transient';
  return 'fatal';
}
export function pause(ms,signal){return new Promise((resolve,reject)=>{signal?.throwIfAborted();const done=()=>{signal?.removeEventListener('abort',abort);resolve();},timer=setTimeout(done,ms),abort=()=>{clearTimeout(timer);reject(signal.reason||new DOMException('已取消','AbortError'));};signal?.addEventListener('abort',abort,{once:true});});}
