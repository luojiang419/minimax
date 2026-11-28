import {shapeBounds,transformBounds} from './spatial-math.mjs';
const customBoundsCache=new WeakMap();
import {enabledCameraSlots} from './camera-track.mjs';
import {interpolateCamera,validateOptics} from './camera-optics.mjs';
// 地形、导航与事件均使用工程数据和片场时间，不依赖设备帧率。
export const TERRAIN_SEGMENTS=64;
// 正X一侧是人物右臂；正Z旋转使下垂手臂向身体外侧抬起。
export const waveAngle=time=>2.35+Math.sin(time*6)*.3;
export function newTerrain(size=160){const n=(TERRAIN_SEGMENTS+1)**2;return {size,segments:TERRAIN_SEGMENTS,heights:Array(n).fill(0),paint:Array(n).fill(0),waterLevel:-.5};}
export function terrainHeight(terrain,x,z){
  if(!terrain)return 0;const n=terrain.segments,u=Math.max(0,Math.min(n,(x/terrain.size+.5)*n)),v=Math.max(0,Math.min(n,(z/terrain.size+.5)*n)),i=Math.min(n-1,Math.floor(u)),j=Math.min(n-1,Math.floor(v)),a=u-i,b=v-j;
  const at=(x,y)=>terrain.heights[y*(n+1)+x];return at(i,j)*(1-a)*(1-b)+at(i+1,j)*a*(1-b)+at(i,j+1)*(1-a)*b+at(i+1,j+1)*a*b;
}
export function sculptTerrain(terrain,{x,z,radius=8,strength=1,mode='raise',height=0,paint=1}){
  if(!['raise','lower','flatten','smooth','paint','water'].includes(mode))throw new Error('未知地形笔刷');
  if(![x,z,radius,strength,height,paint].every(Number.isFinite)||radius<.5||radius>80||Math.abs(strength)>10)throw new Error('地形笔刷参数无效');
  const t=structuredClone(terrain||newTerrain()),n=t.segments,source=t.heights.slice();
  for(let j=0;j<=n;j++)for(let i=0;i<=n;i++){const dx=(i/n-.5)*t.size-x,dz=(j/n-.5)*t.size-z,dist=Math.hypot(dx,dz);if(dist>radius)continue;const k=j*(n+1)+i,f=(1-dist/radius)**2;
    if(mode==='paint')t.paint[k]=Math.round(Math.max(0,Math.min(4,paint)));
    else if(mode==='water')t.heights[k]=Math.min(t.heights[k],t.waterLevel-Math.max(.2,Math.abs(strength))*f);
    else if(mode==='smooth'){let sum=0,count=0;for(let y=Math.max(0,j-1);y<=Math.min(n,j+1);y++)for(let x=Math.max(0,i-1);x<=Math.min(n,i+1);x++){sum+=source[y*(n+1)+x];count++;}t.heights[k]+=((sum/count)-t.heights[k])*Math.min(1,Math.abs(strength))*f;}
    else if(mode==='flatten')t.heights[k]+=(height-t.heights[k])*Math.min(1,Math.abs(strength))*f;
    else t.heights[k]+=f*Math.abs(strength)*(mode==='lower'?-1:1);
    t.heights[k]=Math.max(-50,Math.min(100,t.heights[k]));
  }return t;
}
export const terrainColors=['#a0ad85','#c2b295','#8f9695','#657863','#ece8d9'];
export function footprint(o){if(o.kind==='custom'&&o.shape){let local=customBoundsCache.get(o.shape);if(!local){local=shapeBounds(o.shape);customBoundsCache.set(o.shape,local);}const b=transformBounds(local,{position:o.position,scale:o.scale,rotation:[o.rotationX||0,o.rotation,o.rotationZ||0]});return {x:b.center[0],z:b.center[2],w:b.size[0],d:b.size[2],rotation:0};}
  const p=o.params||{},k=o.kind,s=o.scale;let w=p.width||5,d=p.depth||5;
  if(['tree','pine','palm','bush','rock','lamp','person','fountain','statue'].includes(k))w=d=k==='person'?.6:k==='lamp'?.4:1.6;
  if(['car','truck','bus','boat','train'].includes(k)){w=2;d=k==='bus'?9:k==='truck'?6:4;}
  if(['chair','bench','table','sofa','bed','desk','shelf'].includes(k)){w=k==='chair'?.7:2;d=k==='bed'?3:1;}
  return {x:o.position[0],z:o.position[2],w:w*s[0],d:d*s[2],rotation:o.rotation*Math.PI/180};
}
export function collides(point,objects,clearance=.45){
  for(const o of objects){if(!o.visible||o.kind==='person'||['road','floor','water','bridge','flowers','grass'].includes(o.kind))continue;if(o.path&&['wall','fence','river'].includes(o.kind)){for(let i=1;i<o.path.length;i++){const a=o.path[i-1],b=o.path[i],dx=b[0]-a[0],dz=b[2]-a[2],den=dx*dx+dz*dz,t=den?Math.max(0,Math.min(1,((point[0]-a[0])*dx+(point[2]-a[2])*dz)/den)):0;if(Math.hypot(point[0]-a[0]-dx*t,point[2]-a[2]-dz*t)<(o.params.width||.2)/2+clearance)return true;}continue;}const f=footprint(o),dx=point[0]-f.x,dz=point[2]-f.z,c=Math.cos(f.rotation),s=Math.sin(f.rotation),x=dx*c-dz*s,z=dx*s+dz*c;
    if(Math.abs(x)<f.w/2+clearance&&Math.abs(z)<f.d/2+clearance)return true;
  }return false;
}
export function findPath(start,goal,objects,terrain,{cell=1.5,maxVisited=9000,within=()=>true}={}){
  const key=(x,z)=>`${x},${z}`,sx=Math.round(start[0]/cell),sz=Math.round(start[2]/cell),gx=Math.round(goal[0]/cell),gz=Math.round(goal[2]/cell);
  if(!within([gx*cell,0,gz*cell])||collides([gx*cell,0,gz*cell],objects))return [];
  const open=[{x:sx,z:sz,g:0,f:Math.hypot(gx-sx,gz-sz)}],seen=new Map([[key(sx,sz),{g:0,parent:null}]]),closed=new Set();let end=null;
  const limit=(terrain?.size||240)/2;let visits=0;
  while(open.length&&visits++<maxVisited){let best=0;for(let i=1;i<open.length;i++)if(open[i].f<open[best].f)best=i;const at=open.splice(best,1)[0],id=key(at.x,at.z);if(closed.has(id))continue;closed.add(id);if(at.x===gx&&at.z===gz){end=id;break;}
    for(let [dx,dz]of [[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]){const x=at.x+dx,z=at.z+dz,k=key(x,z);if(closed.has(k)||Math.abs(x*cell)>limit||Math.abs(z*cell)>limit)continue;
      const h=terrainHeight(terrain,x*cell,z*cell);if(Math.abs(h-terrainHeight(terrain,at.x*cell,at.z*cell))>cell*.8||h<(terrain?.waterLevel??-100))continue;
      if(!within([x*cell,h,z*cell])||collides([x*cell,h,z*cell],objects)||dx&&dz&&(collides([(at.x+dx)*cell,0,at.z*cell],objects)||collides([at.x*cell,0,(at.z+dz)*cell],objects)))continue;
      const g=at.g+Math.hypot(dx,dz);if(g>=(seen.get(k)?.g??Infinity))continue;seen.set(k,{g,parent:id});open.push({x,z,g,f:g+Math.hypot(gx-x,gz-z)});
    }
  }
  if(!end)return [];const result=[];for(let k=end;k;k=seen.get(k).parent){const [x,z]=k.split(',').map(Number);result.push([x*cell,terrainHeight(terrain,x*cell,z*cell),z*cell]);}result.reverse();result[0]=[...start];result[result.length-1]=[...goal];return result.slice(1);
}
export function seeded(seed){let n=seed>>>0;return ()=>((n=Math.imul(n,1664525)+1013904223>>>0)/4294967296);}
export function buildWorldLife(project){
  if(!project.world?.enabled)return new Map();const result=new Map(),actors=project.objects.filter(o=>o.kind==='person'&&o.visible),rand=seeded(project.world.seed||42),duration=project.world.lifeDuration??project.duration,speed=project.world.speed||1;
  const areas=project.world.places?.length?project.world.places:project.objects.filter(o=>['bench','shop','temple','fountain','cafe'].includes(o.kind)).map(o=>({position:[o.position[0],0,o.position[2]+4],name:o.name}));
  for(let i=0;i<actors.length;i++){const o=actors[i];if(o.motion?.path?.length||o.motion?.stationary||o.keyframes?.length||o.rotationX||o.rotationZ)continue;const clips=[];let at=[...o.position],t=i*.3;
    while(t<duration){const choice=rand(),place=areas.length?areas[Math.floor(rand()*areas.length)]:null,target=place?[...place.position]:[o.position[0]+(rand()-.5)*25,0,o.position[2]+(rand()-.5)*25];target[1]=terrainHeight(project.terrain,target[0],target[2]);const path=findPath(at,target,project.objects,project.terrain,{maxVisited:1800});
      if(path.length){const length=[at,...path].slice(1).reduce((n,v,j)=>n+Math.hypot(...v.map((x,k)=>x-[at,...path][j][k])),0),travel=length/(o.motion?.speed||1.2)/speed;clips.push({start:t,end:t+travel,position:[...at],path,speed:(o.motion?.speed||1.2)*speed,pose:'walk'});t+=travel;at=[...target];}
      const rest=3+rand()*6;clips.push({start:t,end:t+rest,position:[...at],path:[],speed:1,pose:choice<.3?'wave':choice<.5?'sit':'stand'});t+=rest;
    }result.set(o.id,clips);
  }return result;
}
export function samplePolyline(points,distance){if(points.length===1)return {position:[...points[0]],rotation:0,progress:1};for(let i=1;i<points.length;i++){const a=points[i-1],b=points[i],d=Math.hypot(...b.map((v,k)=>v-a[k]));if(distance<=d||i===points.length-1){const f=d?Math.min(1,distance/d):1;return {position:a.map((v,k)=>v+(b[k]-v)*f),rotation:Math.atan2(b[0]-a[0],b[2]-a[2])*180/Math.PI,progress:f};}distance-=d;}return {position:[...points.at(-1)],rotation:0,progress:1};}
export function sampleLife(clips,time){if(!clips?.length)return null;if(time<clips[0].start)return {position:[...clips[0].position],rotation:0,moving:false,pose:'stand'};const clip=clips.find(c=>time>=c.start&&time<c.end)||clips.at(-1),sample=samplePolyline([clip.position,...clip.path],Math.max(0,time-clip.start)*clip.speed);return {...sample,moving:clip.path.length>0&&time<clip.end,pose:clip.pose};}
export function separateCrowd(samples,objects,terrain,fixed=new Set()){
  const result=new Map([...samples].map(([id,p])=>[id,[...p]])),ids=[...result.keys()].sort();
  for(let round=0;round<6;round++)for(let i=0;i<ids.length;i++)for(let j=i+1;j<ids.length;j++){const a=result.get(ids[i]),b=result.get(ids[j]),fixedA=fixed.has(ids[i]),fixedB=fixed.has(ids[j]);if(fixedA&&fixedB)continue;let dx=b[0]-a[0],dz=b[2]-a[2],d=Math.hypot(dx,dz);if(d>=.8)continue;if(d<1e-5){const angle=(i*17+j*3)*2.4;dx=Math.cos(angle);dz=Math.sin(angle);d=1;}const step=(.82-Math.min(.8,Math.hypot(b[0]-a[0],b[2]-a[2])))/2,unit=[dx/d,dz/d];for(const [v,direction,pinned]of [[a,-1,fixedA],[b,1,fixedB]]){if(pinned)continue;const weight=fixedA||fixedB?2:1;const next=[v[0]+unit[0]*step*direction*weight,v[1],v[2]+unit[1]*step*direction*weight];if(!collides(next,objects,.28)){v[0]=next[0];v[2]=next[2];v[1]=Math.max(v[1],terrainHeight(terrain,v[0],v[2]));}}}
  return result;
}
export function sampleTrack(keys,time,{smooth=true}={}){
  if(!keys?.length)return null;if(time<=keys[0].time)return structuredClone(keys[0].value);if(time>=keys.at(-1).time)return structuredClone(keys.at(-1).value);
  const i=keys.findIndex((k,i)=>keys[i+1]&&time>=k.time&&time<keys[i+1].time),a=keys[i],b=keys[i+1];let t=(time-a.time)/(b.time-a.time);if(a.interpolation==='hold')t=0;else if(a.interpolation==='smooth'||smooth&&a.interpolation!=='linear'){const span=a.easeSpan??1;t=t*t*(3-2*t*span)/(3-2*span);}
  if(a.value?.target&&b.value?.target)return interpolateCamera(a.value,b.value,t);
  const mix=(a,b)=>Array.isArray(a)?a.map((v,k)=>mix(v,b[k])):typeof a==='object'?Object.fromEntries(Object.keys(a).map(k=>[k,mix(a[k],b[k])])):a+(b-a)*t;return mix(a.value,b.value);
}
export function automaticEdit(project,{shotLength=4}={}){
  const sources=enabledCameraSlots(project).map(s=>s.shot);if(!sources.length)throw new Error('先启用摄影机机位，再自动剪辑');const events=(project.events||[]).filter(e=>e.time>0&&e.time<project.duration),cuts=new Set([0,...events.map(e=>e.time)]);for(let t=shotLength;t<project.duration;t+=shotLength)cuts.add(t);const sorted=[...cuts].sort((a,b)=>a-b),shots=[];
  for(let i=0;i<sorted.length;i++){const t=sorted[i],event=events.find(e=>e.time===t),candidates=sources.filter(s=>event?.actorId?s.follow===event.actorId:true),s=(candidates.length?candidates:sources)[i%(candidates.length||sources.length)];const duration=(sorted[i+1]??project.duration)-t;const {start:unusedStart,trackId:unusedTrack,trackDisabled:unusedDisabled,...source}=structuredClone(s);shots.push({...source,id:crypto.randomUUID(),name:`${i+1} · ${s.name}`,duration,...(s.keys?{keys:s.keys.map(k=>({...structuredClone(k),time:k.time/s.duration*duration}))}:{})});if(shots.length>=48)break;}if(shots.length===48)shots.at(-1).duration+=project.duration-shots.reduce((n,s)=>n+s.duration,0);return shots;
}
export const actionPoses=['stand','walk','run','sit','wave','dance','point','talk','kneel'];
function validateObjectKeys(keys,duration,ensure,num,vec){
  ensure(Array.isArray(keys)&&keys.length<=300,'关键帧过多');
  const schema=value=>typeof value==='number'?'n':Array.isArray(value)?value.map(schema):Object.fromEntries(Object.keys(value||{}).sort().map(k=>[k,schema(value[k])]));
  let shape='',previous=-1;
  for(const key of keys){
    const value=key?.value;
    ensure(value&&typeof value==='object'&&!Array.isArray(value),'关键帧值无效');
    ensure(Object.keys(value).every(k=>['position','scale','rotation','rotationX','rotationZ','pose'].includes(k)),'未知关键帧属性');
    const current=JSON.stringify(schema(value));ensure(!shape||shape===current,'各关键帧需要相同的属性/关节结构');shape=current;
    num(key.time,0,duration,'动作帧时间');ensure(key.time>previous,'关键帧时间需递增');previous=key.time;
    if(key.easeSpan!==undefined)num(key.easeSpan,0,1,'关键帧缓动跨度');
    if(value.position!==undefined)vec(value.position,-2000,2000,'动作关键帧');
    if(value.scale!==undefined)vec(value.scale,.05,100,'动作关键帧');
    for(const axis of ['rotation','rotationX','rotationZ'])if(value[axis]!==undefined)num(value[axis],-3600,3600,'动作旋转');
    if(value.pose!==undefined){
      ensure(value.pose&&typeof value.pose==='object'&&!Array.isArray(value.pose),'关节姿态无效');
      ensure(Object.keys(value.pose).every(k=>['head','torso','leftArm','rightArm','leftLeg','rightLeg','leftElbow','rightElbow','leftKnee','rightKnee'].includes(k)),'未知动作关节');
      Object.values(value.pose).forEach(v=>vec(v,-Math.PI,Math.PI,'关节旋转'));
    }
  }
}

function validateClips(clips,start,end,ensure,num,vec,text){
  ensure(Array.isArray(clips)&&clips.length<=100,'每个对象最多100段补充动作');
  let previousEnd=start;
  for(const clip of clips){
    num(clip.start,start,end,'动作开始时间');num(clip.end,clip.start,end+.000001,'动作结束时间');
    ensure(clip.end-clip.start>=.1-.000001&&clip.start>=previousEnd-.000001,'动作时长无效或时间重叠');
    text(clip.name,'动作名称');ensure(actionPoses.includes(clip.pose),'未知动作姿势');
    validateObjectKeys(clip.keys,clip.end-clip.start+.000001,ensure,num,vec);
    ensure(clip.keys[0]?.time===0&&clip.keys.every(k=>['linear','smooth','hold'].includes(k.interpolation)&&['position','scale','rotation','rotationX','rotationZ'].every(field=>k.value[field]!==undefined)),'动作关键帧缺少位置或姿态');
    previousEnd=clip.end;
  }
}

export function validateExtended(p,ensure,num,vec,text){
  if(p.environment.wind!==undefined)num(p.environment.wind,0,5,'风力');if(p.environment.exposure!==undefined)num(p.environment.exposure,.1,4,'曝光');const t=p.terrain;if(t){num(t.size,20,1000,'地形大小');num(t.segments,8,128,'地形分段');ensure(Number.isInteger(t.segments),'地形分段需整数');const n=(t.segments+1)**2;ensure(Array.isArray(t.heights)&&t.heights.length===n&&Array.isArray(t.paint)&&t.paint.length===n,'地形数组长度错误');t.heights.forEach(h=>num(h,-50,100,'地形高度'));t.paint.forEach(c=>num(c,0,4,'地表材质'));num(t.waterLevel,-50,100,'水位');}
  if(p.world){if(p.world.lifeDuration!==undefined)num(p.world.lifeDuration,.1,300,'世界生活原始时长');ensure(typeof p.world.enabled==='boolean','世界生活开关无效');num(p.world.seed,0,4294967295,'随机种子');num(p.world.speed,.1,10,'世界速度');ensure(Array.isArray(p.world.places)&&p.world.places.length<=100,'生活地点过多');p.world.places.forEach(x=>{vec(x.position,-2000,2000,'生活地点');text(x.name,'地点名称');});}
  if(p.events){ensure(Array.isArray(p.events)&&p.events.length<=200,'事件过多');for(const e of p.events){text(e.id,'事件ID',100);num(e.time,0,p.duration,'事件时间');num(e.duration,.1,300,'事件时长');text(e.name,'事件名称');ensure(['walk','run','wave','sit','look','gather','scatter','talk','idle'].includes(e.action),'未知事件动作');if(e.actorId)ensure(p.objects.some(o=>o.id===e.actorId&&o.kind==='person'),'事件角色不存在');if(e.target)vec(e.target,-2000,2000,'事件目标');}}
  for(const o of p.objects){if(o.outline){ensure(Array.isArray(o.outline)&&o.outline.length>=3&&o.outline.length<=1000,'建筑轮廓需3～1000点');o.outline.forEach(v=>{ensure(Array.isArray(v)&&v.length===2,'轮廓坐标无效');v.forEach(n=>num(n,-100,100,'轮廓坐标'));});}if(o.path){ensure(['road','wall','fence','river'].includes(o.kind),'该构件不能绘线');ensure(Array.isArray(o.path)&&o.path.length>=2&&o.path.length<=200,'道路/墙线需要2～200点');o.path.forEach(v=>vec(v,-2000,2000,'构件路径'));}
    if(o.motion?.end!==undefined)num(o.motion.end,o.motion.start,300,'动线结束时间');
    if(o.groupId)text(o.groupId,'分组ID',100);if(o.assetUrl)ensure(o.kind==='model'&&typeof o.assetUrl==='string'&&(/^\/(?:assets|output|api\/(?:download-output|ai-set\/assets))[^\s]*$/.test(o.assetUrl)||/^data:application\/(?:octet-stream|gltf-buffer|gltf-binary);base64,[A-Za-z0-9+/=]+$/.test(o.assetUrl)),'模型地址需要本地素材或嵌入GLB');
    if(o.openings){ensure(Array.isArray(o.openings)&&o.openings.length<=40,'开洞过多');for(const a of o.openings){ensure(['front','back','left','right'].includes(a.side),'开洞墙面无效');for(const k of ['x','y','width','height'])num(a[k],k==='x'?-100:0,k==='x'?100:50,'开洞尺寸');ensure(a.width>.1&&a.height>.1,'开洞尺寸过小');}}
    if(o.keyframes)validateObjectKeys(o.keyframes,p.duration,ensure,num,vec);
    if(o.actionClips!==undefined)validateClips(o.actionClips,0,p.duration,ensure,num,vec,text);
    if(o.actionEdits!==undefined){
      ensure(Array.isArray(o.actionEdits)&&o.actionEdits.length<=60,'每个对象最多60个局部替换');
      for(const edit of o.actionEdits){
        num(edit.start,0,p.duration,'替换开始时间');num(edit.end,edit.start,p.duration,'替换结束时间');
        ensure(edit.end-edit.start>=.1-.000001&&typeof edit.resume==='boolean'&&edit.clips?.[0]?.start===edit.start,'局部替换范围无效');
        validateClips(edit.clips,edit.start,edit.end,ensure,num,vec,text);
      }
    }
  }
  for(const s of p.shots){for(const v of [s.from,s.to,...(s.keys||[]).map(k=>k.value)])validateOptics(v,ensure,num,text);if(s.keys){ensure(Array.isArray(s.keys)&&s.keys.length>=1&&s.keys.length<=9001,'运镜需要1～9001关键帧');let prev=-1;for(const k of s.keys){num(k.time,0,s.duration,'机位帧时间');ensure(k.time>prev,'运镜帧时间需递增');prev=k.time;if(k.easeSpan!==undefined)num(k.easeSpan,0,1,'运镜缓动跨度');vec(k.value.position,-1000000,1000000,'运镜位置');vec(k.value.target,-1000000,1000000,'运镜目标');num(k.value.fov,1,140,'镜头视野');}}if(s.handheld!==undefined)num(s.handheld,0,2,'手持强度');}
}
