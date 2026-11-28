import {validateShape} from './scene-shapes.mjs';
import {transformPoint} from './spatial-math.mjs';
import {cameraSlots,cameraShotAt,cameraTracks,materializeCameraStarts,setCameraTrackEnabled} from './camera-track.mjs';
import {sampleMotion,assignMotionColors,validateMotionCurves} from './motion-curves.mjs';
// AI片场工程、事务和确定性预演；生成代码只在隔离VM执行，核心仅接收校验后的数据。
import {interpolateCamera} from './camera-optics.mjs';
import {extraCatalog,extraDefaults,extendedTemplates,extendTemplate} from './library.mjs';
import {newTerrain,validateExtended,sampleTrack} from './world.mjs';
import {appendAction,hasActionAt,insertAction,replaceActionRange,sampleSceneObject,storyEnd} from './action-timeline.mjs';
import {planSofaRest} from './sofa-layout.mjs';
import {editAction,editCameraClip,editTimedEntry,setTimelineDuration} from './timeline-edit.mjs';
import {validateSetSettings} from './set-settings.mjs';
export const clone = value => structuredClone(value);
export const catalog = Object.freeze({
  house:['坡顶住宅','建筑'],shop:['街角商店','建筑'],tower:['高层建筑','建筑'],lighthouse:['海边灯塔','建筑'],warehouse:['仓库','建筑'],temple:['中式亭台','建筑'],
  road:['道路','场景'],wall:['墙体','场景'],floor:['室内地板','场景'],water:['水面','环境'],tree:['乔木','环境'],pine:['松树','环境'],rock:['岩石','环境'],
  lamp:['路灯','道具'],bench:['长椅','道具'],table:['桌子','室内'],chair:['椅子','室内'],sofa:['沙发','室内'],bed:['床','室内'],car:['汽车','道具'],boat:['小船','道具'],person:['角色','角色'],custom:['程序模型','自定义'],...extraCatalog
});
export const parameterDefaults=Object.freeze({house:{width:5,height:4,depth:5,floors:2,cutaway:0},shop:{width:5,height:4,depth:5,floors:1,cutaway:0},tower:{width:5,height:12,depth:5,floors:5,cutaway:0},warehouse:{width:5,height:4,depth:5,floors:1,cutaway:0},temple:{width:5,height:4,depth:5},lighthouse:{height:12},road:{width:12,depth:12},wall:{width:6,height:3,depth:.25},floor:{width:12,depth:12},water:{width:12,depth:12},rock:{width:5,height:3,depth:5},...Object.fromEntries(Object.entries(extraDefaults).map(([k,v])=>[k,v.floors?{...v,cutaway:0}:v]))});
export const uid=()=>crypto.randomUUID();
export const defaultMotion=()=>({path:[],speed:1.2,start:0,loop:false,pose:'stand'});
export function object(kind,position=[0,0,0],params={}) {
  if(!catalog[kind])throw new Error('未知构件类型');
  return {...(kind==='custom'?{shape:{type:'box',size:[1,1,1],position:[0,.5,0]}}:{}),id:uid(),kind,name:catalog[kind][0],position,rotation:0,scale:[1,1,1],color:'#e8e5de',visible:true,locked:false,showName:false,colorOverride:false,params,
    motion:defaultMotion()};
}
export function freshProject(){return {version:1,name:'我的AI片场',environment:{hour:14,weather:'clear',ground:'#b6b7a8',whitebox:true,shadows:true,fog:0.002,wind:1,exposure:1.1},terrain:newTerrain(),world:{enabled:false,seed:42,speed:1,places:[]},events:[],objects:[],shots:[],scenes:[],duration:10,script:[]};}
function num(v,min,max,label){if(typeof v!=='number'||!Number.isFinite(v)||v<min||v>max)throw new Error(`${label} 必须在 ${min}～${max} 之间`);}
function vec(v,min,max,label){if(!Array.isArray(v)||v.length!==3)throw new Error(`${label} 必须为三维坐标`);v.forEach(n=>num(n,min,max,label));}
function text(v,label,max=200){if(typeof v!=='string'||v.length>max)throw new Error(`${label}过长或类型无效`);}
function safe(v,depth=0){if(depth>20)throw new Error('工程嵌套过深');if(v&&typeof v==='object')for(const [k,x]of Object.entries(v)){if(['__proto__','constructor','prototype'].includes(k))throw new Error('禁止原型字段');safe(x,depth+1);}else if(typeof v==='number'&&!Number.isFinite(v))throw new Error('工程包含无效数值');}
export function validate(p,{snapshot=false}={}){
  if(!p||p.version!==1)throw new Error('不支持的AI片场工程');safe(p);text(p.name,'工程名称');num(p.duration,0.1,300,'片长');
  if(p.settings!==undefined)validateSetSettings(p.settings);
  const e=p.environment;if(!e)throw new Error('缺少环境');num(e.hour,0,24,'时间');num(e.fog,0,0.05,'雾浓度');if(!['clear','cloudy','fog','rain','snow'].includes(e.weather))throw new Error('未知天气');
  for(const c of [e.ground,...(p.objects||[]).map(o=>o.color)])if(!/^#[0-9a-f]{6}$/i.test(c))throw new Error('颜色必须为 #RRGGBB');
  for(const k of ['whitebox','shadows'])if(typeof e[k]!=='boolean')throw new Error('环境开关无效');
  if(!Array.isArray(p.objects)||p.objects.length>600)throw new Error('场景最多600个对象');
  const geometryBudget={nodes:0,vertices:0};const ids=new Set();for(const o of p.objects){text(o.id,'对象ID',100);if(!o.id||ids.has(o.id))throw new Error('对象ID为空或重复');ids.add(o.id);if(!catalog[o.kind])throw new Error(`未知构件 ${o.kind}`);text(o.name,'对象名称');vec(o.position,-2000,2000,'位置');vec(o.scale,0.05,100,'缩放');num(o.rotation,-3600,3600,'旋转');for(const key of ['rotationX','rotationZ'])if(o[key]!==undefined)num(o[key],-3600,3600,key);if(o.kind==='custom'){const cost=validateShape(o.shape);geometryBudget.nodes+=cost.nodes;geometryBudget.vertices+=cost.vertices;if(geometryBudget.nodes>2048||geometryBudget.vertices>100000)throw new Error('程序模型总几何预算超限');}else if(o.shape!==undefined)throw new Error('只有程序模型可以设置shape');if(typeof o.visible!=='boolean'||typeof o.locked!=='boolean')throw new Error('对象开关无效');
    for(const flag of ['showName','colorOverride'])if(o[flag]!==undefined&&typeof o[flag]!=='boolean')throw new Error('对象显示开关无效');
    if(!o.params||typeof o.params!=='object'||Array.isArray(o.params))throw new Error('参数无效');for(const [k,v]of Object.entries(o.params)){if(!Object.hasOwn(parameterDefaults[o.kind]||{},k))throw new Error(`未知构件参数 ${k}`);num(v,k==='cutaway'?0:0.1,100,'构件参数');if(k==='floors'&&(!Number.isInteger(v)||v<1||v>14))throw new Error('层数需要1～14的整数');}
    if(o.kind==='person'||o.motion!==undefined){const m=o.motion;if(!m||!Array.isArray(m.path)||m.path.length>100)throw new Error('对象动线无效');m.path.forEach(v=>vec(v,-2000,2000,'动线'));validateMotionCurves(m,num,vec);if(m.stationary!==undefined&&typeof m.stationary!=='boolean')throw new Error('固定站位开关无效');num(m.speed,0.1,10,'速度');num(m.start,0,300,'开始时间');if((o.kind==='person'||m.pose!==undefined)&&!['stand','walk','run','sit','wave','dance','point','talk','kneel'].includes(m.pose))throw new Error('未知角色姿势');if(typeof m.loop!=='boolean')throw new Error('循环开关无效');}}
  if(!Array.isArray(p.shots)||p.shots.length>48)throw new Error('最多48个镜头');const shotIds=new Set();for(const s of p.shots){text(s.id,'镜头ID',100);if(!s.id||shotIds.has(s.id))throw new Error('镜头ID重复');shotIds.add(s.id);if(s.trackId!==undefined){text(s.trackId,'摄影机轨道ID',100);if(!s.trackId)throw new Error('摄影机轨道ID不能为空');}if(s.trackDisabled!==undefined&&typeof s.trackDisabled!=='boolean')throw new Error('摄影机轨道开关无效');text(s.name,'镜头名称');text(s.prompt||'','镜头提示词',4000);num(s.duration,0.1,300,'镜头时长');if(s.start!==undefined){num(s.start,0,299.9,'摄影机开始时间');if(s.start+s.duration>300.00001)throw new Error('摄影机结束时间超过300秒');}for(const view of [s.from,s.to]){if(JSON.stringify(view?.position)===JSON.stringify(view?.target))throw new Error('相机不能与取景目标重合');vec(view?.position,-1000000,1000000,'相机位置');vec(view?.target,-1000000,1000000,'相机目标');num(view?.fov,1,140,'视野');}if(s.follow&&!ids.has(s.follow))throw new Error('跟拍对象不存在');if(s.followAnchor!==undefined&&!['body','face'].includes(s.followAnchor))throw new Error('未知跟拍锚点');if(s.followDistance!==undefined)num(s.followDistance,.35,100,'跟拍距离');}
  for(const track of cameraTracks(p))for(let i=1;i<track.slots.length;i++)if(track.slots[i].start<track.slots[i-1].end-.00001)throw new Error('同一摄影机轨道的镜头区间不能重叠');
  if(!Array.isArray(p.script)||p.script.length>300)throw new Error('对白过多');for(const line of p.script){num(line.time,0,p.duration,'对白时间');num(line.duration,0.1,60,'对白时长');text(line.who,'说话人');text(line.text,'对白',1000);}
  if(!Array.isArray(p.scenes)||p.scenes.length>12)throw new Error('最多12个场次');const scenes=new Set();for(const s of p.scenes){text(s.id,'场次ID',100);if(!s.id||scenes.has(s.id))throw new Error('场次ID重复');scenes.add(s.id);text(s.name,'场次名称');if(snapshot||s.snapshot?.scenes?.length)throw new Error('场次快照不允许嵌套场次');validate({...s.snapshot,scenes:[]},{snapshot:true});}
  validateExtended(p,(condition,message)=>{if(!condition)throw new Error(message);},num,vec,text);
  if(JSON.stringify(p).length>8_000_000)throw new Error('工程超过8MB');return p;
}
export function transaction(project,operations,{extendDuration=false}={}){
  if(!Array.isArray(operations)||!operations.length||operations.length>120)throw new Error('一次需要1～120项操作');const p=clone(project);
  const colors=operations.some(op=>op.motion?.path?.length||op.changes?.motion?.path?.length);if(colors)assignMotionColors(p);
  for(const op of operations){
    if(op.type==='add'){const item=object(op.kind,op.position||[0,0,0],op.params||{});if(op.id)item.id=op.id;for(const key of ['name','visible','locked','rotation','rotationX','rotationZ','shape','scale','color','showName','colorOverride','motion','path','groupId','openings','assetUrl','keyframes','actionClips','actionEdits','outline'])if(op[key]!==undefined)item[key]=clone(op[key]);if(op.color!==undefined&&op.colorOverride===undefined)item.colorOverride=true;p.objects.push(item);}
    else if(op.type==='update'){const o=p.objects.find(x=>x.id===op.id);if(!o)throw new Error('对象不存在');if(o.locked&&op.changes?.locked!==false)throw new Error('对象已锁定');for(const [k,v]of Object.entries(op.changes||{})){if(!['name','position','rotation','rotationX','rotationZ','shape','scale','color','visible','locked','showName','colorOverride','params','motion','path','groupId','openings','assetUrl','keyframes','actionClips','actionEdits','outline'].includes(k))throw new Error(`不能修改 ${k}`);if(k==='position'&&o.path&&!op.changes.path){const delta=v.map((x,i)=>x-o.position[i]);o.path=o.path.map(p=>p.map((x,i)=>x+delta[i]));}o[k]=clone(v);}if(Object.hasOwn(op.changes||{},'color')&&!Object.hasOwn(op.changes||{},'colorOverride'))o.colorOverride=true;}
    else if(op.type==='unlock'){const o=p.objects.find(x=>x.id===op.id);if(!o)throw new Error('对象不存在');o.locked=false;}
    else if(['append-action','insert-action'].includes(op.type)){
      const o=p.objects.find(x=>x.id===op.id);if(!o||o.locked)throw new Error('对象不存在或已锁定');
      (op.type==='append-action'?appendAction:insertAction)(p,o,op);
    }
    else if(['edit-action','remove-action','remove-action-range'].includes(op.type)){
      const o=p.objects.find(x=>x.id===op.id);if(!o||o.locked)throw new Error('对象不存在或已锁定');
      editAction(p,o,op);
    }
    else if(op.type==='replace-action-range'||op.type==='plan-sofa-rest'){
      const o=p.objects.find(x=>x.id===op.id);if(!o||o.locked)throw new Error('对象不存在或已锁定');
      if(op.type==='replace-action-range')replaceActionRange(p,o,op);
      else{
        const plan=planSofaRest(p,o,op,object);
        if(plan.added)p.objects.push(plan.sofa);
        if(op.end!==undefined)replaceActionRange(p,o,{...op,segments:plan.segments});
        else{
          let start=op.start;
          for(const segment of plan.segments){appendAction(p,o,{...segment,start});start+=segment.duration;}
        }
      }
    }
    else if(op.type==='remove'){const o=p.objects.find(x=>x.id===op.id);if(!o||o.locked)throw new Error('对象不存在或已锁定');p.objects=p.objects.filter(x=>x.id!==op.id);if(p.events)p.events=p.events.filter(e=>e.actorId!==op.id);for(const s of p.shots)if(s.follow===op.id)s.follow='';}
    else if(op.type==='environment'){for(const [k,v]of Object.entries(op.changes||{})){if(!Object.hasOwn(p.environment,k)&&!['wind','exposure'].includes(k))throw new Error('未知环境参数');p.environment[k]=v;}}
    else if(op.type==='shot'){const existing=p.shots.findIndex(x=>x.id===op.shot?.id);if(existing<0)p.shots.push(clone(op.shot));else p.shots[existing]=clone(op.shot);}
    else if(op.type==='edit-shot')editCameraClip(p,op);
    else if(op.type==='camera-track'){
      if(typeof op.enabled!=='boolean')throw new Error('摄影机轨道开关无效');
      p.shots=setCameraTrackEnabled(p,op.id,op.enabled).shots;
    }
    else if(op.type==='remove-shot'){if(!p.shots.some(s=>s.id===op.id))throw new Error('摄影机不存在');p.shots=materializeCameraStarts(p).shots.filter(s=>s.id!==op.id);}
    else if(op.type==='name')p.name=op.value;
    else if(op.type==='scenes')p.scenes=clone(op.scenes);
    else if(op.type==='script')p.script=clone(op.lines);
    else if(op.type==='duration')p.duration=op.value;
    else if(op.type==='timeline-duration')setTimelineDuration(p,op.value);
    else if(op.type==='settings'){
      validateSetSettings(op.changes);
      p.settings={...p.settings,...clone(op.changes)};
    }
    else if(op.type==='terrain')p.terrain=clone(op.value);
    else if(op.type==='world')p.world={...p.world,...clone(op.changes)};
    else if(op.type==='events')p.events=clone(op.events);
    else if(op.type==='timed-entry')editTimedEntry(p,op);
    else throw new Error(`未知操作 ${op.type}`);
    if(colors)assignMotionColors(p);
  }
  if(extendDuration){
    p.duration=Math.max(project.duration,p.duration,Math.min(300,storyEnd(p)));
    if(p.duration>project.duration&&p.world?.enabled)p.world.lifeDuration??=project.duration;
  }
  return validate(p);
}
export function sampleActor(object,time){
  return hasActionAt(object,time)?sampleSceneObject({},object,time):sampleMotion(object,time);
}
export function sampleShot(p,time,preferredId=''){
  const slot=(preferredId&&cameraSlots(p).find(s=>s.shot.id===preferredId))||cameraShotAt(p,time);if(!slot)return null;const s=slot.shot,local=Math.max(0,Math.min(s.duration,time-slot.start));let f=local/s.duration;f=f*f*(3-2*f);
  const view=s.keys?sampleTrack(s.keys,local):interpolateCamera(s.from,s.to,f);
  if(s.follow){const o=p.objects.find(o=>o.id===s.follow);if(o){const actor=sampleActor(o,time),a=actor.position;view.target=a.map((v,k)=>v+(k===1?1.1:0));view.position=view.position.map((v,k)=>v+a[k]-o.position[k]);if(s.followAnchor==='face'&&o.kind==='person'){const track=hasActionAt(o,time)?actor:sampleTrack(o.keyframes,time),rotation=[track?.rotationX??o.rotationX??0,track?.rotation??actor.rotation,track?.rotationZ??o.rotationZ??0],target=transformPoint([0,1.8,.08],{position:a,scale:track?.scale||o.scale,rotation}),forward=transformPoint([0,0,1],{rotation}),distance=s.followDistance??Math.max(.5,Math.hypot(...view.position.map((v,i)=>v-target[i])));view.target=target;view.position=target.map((v,i)=>v+forward[i]*distance);}}}
  if(s.handheld){const n=time*7.17;view.position=view.position.map((v,k)=>v+Math.sin(n*(1+k*.31)+k)*s.handheld*.04);view.target=view.target.map((v,k)=>v+Math.sin(n*1.71+k)*s.handheld*.02);}
  return {shot:s,view,start:slot.start};
}
export const templates={blank:'空白片场',coast:'海边小镇',western:'西部街区',city:'城市街道',courtyard:'庭院',interior:'室内对话',...extendedTemplates};
export function template(name,seed=42){
  if(!templates[name])throw new Error('未知模板');const p=freshProject();p.name=templates[name];let n=seed>>>0;const rand=()=>((n=Math.imul(n,1664525)+1013904223>>>0)/4294967296);const add=(k,x,z,params={},rotation=0)=>{const o=object(k,[x,0,z],params);o.rotation=rotation;p.objects.push(o);return o;};
  if(extendedTemplates[name])return validate(extendTemplate(name,{fresh:freshProject,make:object,base:template},seed));
  if(name==='blank')return p;
  if(name==='interior'){add('floor',0,0,{width:12,depth:10});add('wall',0,-5,{width:12,height:3});add('wall',-6,0,{width:10,height:3},90);add('sofa',0,-3);add('table',0,0);add('chair',2,1,{},-90);add('lamp',-4,-3);add('person',-1,1);add('person',2,-1);return p;}
  if(name==='courtyard'){add('floor',0,0,{width:26,depth:26});add('temple',0,-6,{width:8,height:5,depth:6});for(let i=0;i<4;i++){add('tree',-9+i*6,9);add('wall',i<2?-13:13,(i%2)*13-6,{width:13,height:2.5},90);}add('water',5,1,{width:6,depth:6});add('bench',-3,3);}
  else {add('road',0,0,{width:9,depth:65});for(let side of [-1,1])for(let i=0;i<7;i++){const z=i*8-24;add(name==='city'?'tower':i%3===0?'shop':'house',side*10,z,{width:5+rand()*2,height:name==='city'?9+rand()*18:3+rand()*3,depth:6,floors:name==='city'?6:2},side===1?-90:90);add('lamp',side*5,z+2);if(i%2===0)add('tree',side*6,z-2);}
    if(name==='coast'){add('water',30,0,{width:28,depth:100});add('lighthouse',24,-28,{height:14});add('boat',30,-8);p.environment.ground='#c6c5b1';}
    if(name==='western'){p.environment.ground='#c9b99a';p.environment.hour=17;add('rock',18,20,{height:3});}
    add('car',1,15,{},180);add('bench',-6,-3);
  }
  for(let i=0;i<8;i++)add('person',(rand()-.5)*7,(rand()-.5)*24);return validate(p);
}
export function sceneSnapshot(p){const {scenes,...snapshot}=p;return clone(snapshot);}
