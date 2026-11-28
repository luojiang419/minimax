import {storyObjectState} from './action-timeline.mjs';
import {collides,findPath,footprint,terrainHeight} from './world.mjs';

const roomKinds=new Set(['floor','house','shop','warehouse']);
const radians=angle=>angle*Math.PI/180;
const distance=(a,b)=>Math.hypot(...a.map((v,i)=>v-b[i]));
const point=value=>Array.isArray(value)&&value.length===3&&value.every(Number.isFinite);
const offset=([x,y,z],rotation,dx,dz)=>[x+dx*Math.cos(rotation)+dz*Math.sin(rotation),y,z-dx*Math.sin(rotation)+dz*Math.cos(rotation)];

function contains(room,position,margin=0){
  const x=position[0]-room.x,z=position[2]-room.z,c=Math.cos(room.rotation),s=Math.sin(room.rotation);
  return Math.abs(x*c-z*s)<=room.w/2-margin&&Math.abs(x*s+z*c)<=room.d/2-margin;
}

function roomAt(project,origin){
  return project.objects.filter(object=>object.visible&&roomKinds.has(object.kind))
    .map(object=>({object,...footprint(object)}))
    .filter(room=>contains(room,origin))
    .sort((a,b)=>a.w*a.d-b.w*b.d)[0];
}

function clearRoute(start,path,objects,within){
  let from=start;
  for(const to of path){
    const steps=Math.max(1,Math.ceil(distance(from,to)/.15));
    for(let i=1;i<=steps;i++){
      const at=from.map((v,axis)=>v+(to[axis]-v)*i/steps);
      if(!within(at)||collides(at,objects,.24))return false;
    }
    from=to;
  }
  return true;
}

function groundRoute(project,origin,waypoints,destination,obstacles,within){
  let from=origin;const route=[];
  for(const target of [...waypoints,destination]){
    if(distance(from,target)<.01)continue;
    const through=clearRoute(from,[target],obstacles,within)?[target]:
      findPath(from,target,obstacles,project.terrain,{cell:.35,maxVisited:2200,within});
    if(!through.length||!clearRoute(from,through,obstacles,within))return null;
    route.push(...through);from=target;
  }
  return route;
}

function optionsNear(project,origin,room){
  const candidates=[];
  const center=room?[room.x,origin[1],room.z]:origin,width=room?.w??10,depth=room?.d??10,angle=room?.rotation??0;
  const [x0,,z0]=offset([0,0,0],-angle,origin[0]-center[0],origin[2]-center[2]);
  for(let x=Math.max(-width/2+.55,x0-12);x<=Math.min(width/2-.55,x0+12);x+=.8)
  for(let z=Math.max(-depth/2+.55,z0-12);z<=Math.min(depth/2-.55,z0+12);z+=.8){
    const position=offset(center,angle,x,z);position[1]=room?.object.position[1]??terrainHeight(project.terrain,position[0],position[2]);
    const edges=[{gap:z+depth/2,yaw:0},{gap:width/2-x,yaw:-90},{gap:depth/2-z,yaw:180},{gap:x+width/2,yaw:90}];
    for(const {gap,yaw} of edges)candidates.push({position,rotation:yaw+angle*180/Math.PI,score:gap*1.25+distance(origin,position)*.3});
  }
  return candidates.sort((a,b)=>a.score-b.score).slice(0,140);
}

function fitsSofa(sofa,obstacles,within){
  const angle=radians(sofa.rotation),w=1.22*sofa.scale[0],d=.43*sofa.scale[2];
  for(const x of [-w,-w/2,0,w/2,w])for(const z of [-d,0,d]){
    const p=offset(sofa.position,angle,x,z);if(!within(p)||collides(p,obstacles,.13))return false;
  }
  return true;
}

function walkingSegment(origin,path){
  const keyframes=[];let from=origin,time=0;
  for(const position of path){
    const step=distance(from,position);if(step<.001)continue;
    time+=step/1.25;
    keyframes.push({time,value:{position,rotation:Math.atan2(position[0]-from[0],position[2]-from[2])*180/Math.PI}});
    from=position;
  }
  return keyframes.length?{duration:Math.max(.1,time),pose:'walk',name:'走到沙发',keyframes}:null;
}

export function planSofaRest(project,actor,{start,sofaId,position,rotation,waypoints=[],restSeconds=2},makeObject){
  if(actor.kind!=='person'||!Number.isFinite(start)||start<0||start>project.duration)throw new Error('沙发躺卧需要有效演员和起始时间');
  if(position!==undefined&&!point(position)||rotation!==undefined&&!Number.isFinite(rotation)||!Array.isArray(waypoints)||waypoints.length>30||!waypoints.every(point))throw new Error('沙发坐标、朝向或指定途经点无效');
  if(!Number.isFinite(restSeconds)||restSeconds<.1||restSeconds>60)throw new Error('休息时间需为0.1～60秒');
  const initial=storyObjectState(project,actor,start,{atCut:true}),origin=initial.position;
  const room=roomAt(project,origin),within=p=>!room||contains(room,p,.08)||distance(p,origin)<.15;
  const obstacles=project.objects.filter(o=>!roomKinds.has(o.kind)||!contains(footprint(o),origin));
  const existing=project.objects.find(o=>o.id===sofaId&&o.kind==='sofa'&&o.visible);
  if(sofaId&&!existing)throw new Error('指定沙发不存在或不可见');
  if(existing&&position)throw new Error('请指定已有沙发，或提供新沙发位置二者之一');
  const sofa=makeObject('sofa');sofa.name='休息沙发';sofa.scale[0]=Math.max(1.15,initial.scale[1]*1.15);
  const reusable=existing?[existing]:position?[]:obstacles.filter(o=>o.kind==='sofa'&&o.visible&&within(o.position)).sort((a,b)=>distance(a.position,origin)-distance(b.position,origin));
  const choices=existing?reusable:[...reusable,...(position?[{...sofa,position,rotation:rotation??0}]:optionsNear(project,origin,room).map(option=>({...sofa,position:option.position,rotation:option.rotation})))];
  for(const choice of choices){
    const reused=project.objects.some(o=>o.id===choice.id);
    if(!reused&&!fitsSofa(choice,obstacles,within))continue;
    const yaw=radians(choice.rotation),approach=offset(choice.position,yaw,0,.72*choice.scale[2]+.42);
    approach[1]=origin[1];
    const blockers=reused?obstacles:[...obstacles,choice];
    const route=groundRoute(project,origin,waypoints,approach,blockers,within);
    if(!route)continue;
    const settle=offset(choice.position,yaw,.96*initial.scale[1],.08*choice.scale[2]);
    settle[1]+=.64*choice.scale[1]+.435*initial.scale[0];
    const walk=walkingSegment(origin,route);
    const lay={duration:1.8,pose:'stand',name:'转身躺到沙发',keyframes:[
      {time:.4,interpolation:'smooth',value:{rotation:choice.rotation}},
      {time:1.8,value:{position:settle,rotation:choice.rotation,rotationZ:90}},
    ]};
    return {sofa:choice,added:!reused,segments:[...(walk?[walk]:[]),lay,{duration:restSeconds,pose:'stand',name:'躺在沙发休息'}]};
  }
  throw new Error('没有无碰撞的沙发位置与通路，请指定室内空地、已有沙发或途经点');
}
