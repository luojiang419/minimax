// 世界坐标三次贝塞尔控制柄；旧路径未设置curves时保持逐段直线和原有速度。
const cache=new WeakMap(),lerp=(a,b,t)=>a.map((v,i)=>v+(b[i]-v)*t),distance=(a,b)=>Math.hypot(...a.map((v,i)=>v-b[i]));
export const MOTION_COLORS=['#454a50','#357d9a','#ad7043','#718a40','#8b62a1','#af5265','#348b7b','#716aba'];
export const motionColor=index=>MOTION_COLORS[index]||`hsl(${Math.round(index*137.508)%360},48%,38%)`;
export function motionColorIndices(objects){
  const active=objects.filter(o=>o.motion?.path?.length),used=new Set(active.map(o=>o.motion.colorIndex).filter(Number.isInteger)),result=new Map();let next=Math.max(-1,...used)+1;const claimed=new Set();
  for(const o of active){let n=o.motion.colorIndex;if(!Number.isInteger(n)||claimed.has(n)){while(used.has(next))next++;n=next++;}used.add(n);claimed.add(n);result.set(o.id,n);}return result;
}
export function assignMotionColors(project){for(const o of project.objects)if(o.motion?.colorIndex!==undefined&&(!Number.isInteger(o.motion.colorIndex)||o.motion.colorIndex<0||o.motion.colorIndex>1000000000))throw new Error('动线颜色序号无效');const indices=motionColorIndices(project.objects);for(const o of project.objects)if(indices.has(o.id))o.motion.colorIndex=indices.get(o.id);}
export function motionControls(o,index){const a=index?o.motion.path[index-1]:o.position,b=o.motion.path[index];return o.motion.curves?.[index]||[lerp(a,b,1/3),lerp(a,b,2/3)];}
function bezier(a,c,d,b,t){const u=1-t;return a.map((v,i)=>u*u*u*v+3*u*u*t*c[i]+3*u*t*t*d[i]+t*t*t*b[i]);}
export function motionGeometry(o){
  const m=o.motion,path=m?.path||[],origin=o.position.join(','),prior=m&&cache.get(m);
  if(prior&&prior.origin===origin&&prior.path===path&&prior.curves===m.curves&&prior.count===path.length)return prior;
  const points=[[...o.position]],lengths=[0],spans=[];let total=0;
  for(let i=0;i<path.length;i++){const a=i?path[i-1]:o.position,b=path[i],controls=m.curves?.[i],steps=controls?32:1;for(let step=1;step<=steps;step++){const point=step===steps?[...b]:bezier(a,...controls,b,step/steps);total+=distance(points.at(-1),point);points.push(point);lengths.push(total);spans.push({segment:i,from:(step-1)/steps,to:step/steps});}}
  const data={origin,path,curves:m?.curves,count:path.length,points,lengths,spans,total};if(m)cache.set(m,data);return data;
}
export function motionPointAtDistance(geometry,at){
  const {points,lengths,total}=geometry;if(points.length<2||total<1e-9)return {position:[...points[0]],rotation:0};
  const d=Math.max(0,Math.min(at,total));let low=1,high=points.length-1;while(low<high){const mid=(low+high)>>1;if(lengths[mid]<d)low=mid+1;else high=mid;}
  let i=low;while(i<points.length-1&&lengths[i]-lengths[i-1]<1e-9)i++;const a=points[i-1],b=points[i],span=lengths[i]-lengths[i-1];return {position:lerp(a,b,span?(d-lengths[i-1])/span:1),rotation:Math.atan2(b[0]-a[0],b[2]-a[2])*180/Math.PI};
}
export function sampleMotion(o,time){
  const m=o.motion;if(!m?.path?.length||time<m.start)return {position:[...o.position],rotation:o.rotation,moving:false};
  const geometry=motionGeometry(o),length=geometry.total;
  if(length<.0001)return {position:[...o.position],rotation:o.rotation,moving:false};
  const travel=(Math.min(time,m.end??Infinity)-m.start)*m.speed;
  const cycle=m.loop?travel%(2*length):Math.min(travel,length);
  const returning=m.loop&&cycle>=length;
  const sample=motionPointAtDistance(geometry,returning?2*length-cycle:cycle);
  const heading=returning?(sample.rotation+360)%360-180:sample.rotation;
  return {...sample,rotation:o.kind==='person'?heading:o.rotation,moving:time<(m.end??Infinity)&&(m.loop||travel<length)};
}
export function moveMotionHandle(o,handle,point){
  const next=structuredClone(o.motion);next.curves=next.path.map((_,i)=>next.curves?.[i]||null);
  if(handle.control!==undefined){next.curves[handle.segment]=structuredClone(motionControls(o,handle.segment));next.curves[handle.segment][handle.control]=[...point];}
  else {const i=handle.anchor,delta=point.map((v,k)=>v-next.path[i][k]);next.path[i]=[...point];if(next.curves[i])next.curves[i][1]=next.curves[i][1].map((v,k)=>v+delta[k]);if(next.curves[i+1])next.curves[i+1][0]=next.curves[i+1][0].map((v,k)=>v+delta[k]);}
  return next;
}
// de Casteljau拆分三次曲线，新增锚点不改变原轨迹。
export function insertMotionAnchor(o,segment,t){
  if(!o?.motion?.path?.[segment]||!Number.isInteger(segment)||!Number.isFinite(t)||t<=.0001||t>=.9999)throw new Error('请在两个现有锚点之间单击动线');
  if(o.motion.path.length>=100)throw new Error('动线最多100个落点');
  const next=structuredClone(o.motion),a=segment?next.path[segment-1]:o.position,b=next.path[segment],controls=next.curves?.[segment];let point=lerp(a,b,t);
  if(controls){const q=lerp(a,controls[0],t),r=lerp(controls[0],controls[1],t),s=lerp(controls[1],b,t),u=lerp(q,r,t),v=lerp(r,s,t);point=lerp(u,v,t);next.curves.splice(segment,1,[q,u],[v,s]);}
  else if(next.curves)next.curves.splice(segment,1,null,null);
  next.path.splice(segment,0,point);return next;
}
export function removeMotionAnchor(o,index){
  if(!Number.isInteger(index)||index<0||index>=o.motion.path.length)throw new Error('请先选择一个动线锚点');
  const next=structuredClone(o.motion);
  if(index<next.path.length-1&&next.curves){
    const left=motionControls(o,index),right=motionControls(o,index+1),a=index?next.path[index-1]:o.position,p=next.path[index],b=next.path[index+1];let merged=next.curves[index]||next.curves[index+1]?[left[0],right[1]]:null;
    // 若是同一三次曲线拆出的两半，恢复拆分前的控制柄；一般删点保留两端切线。
    const before=distance(p,left[1]),after=distance(right[0],p),t=before/(before+after);
    if(next.curves[index]&&next.curves[index+1]&&t>.0001&&t<.9999){
      const c=a.map((v,k)=>v+(left[0][k]-v)/t),d=b.map((v,k)=>v+(right[1][k]-v)/(1-t)),q=lerp(a,c,t),r=lerp(c,d,t),s=lerp(d,b,t),u=lerp(q,r,t),v=lerp(r,s,t),point=lerp(u,v,t);
      if([distance(q,left[0]),distance(u,left[1]),distance(point,p),distance(v,right[0]),distance(s,right[1])].every(d=>d<.00001))merged=[c,d];
    }
    next.curves.splice(index,2,merged);
  }else if(next.curves)next.curves.splice(index,1);
  next.path.splice(index,1);return next;
}
export function validateMotionCurves(m,num,vec){
  if(m.colorIndex!==undefined){num(m.colorIndex,0,1000000000,'动线颜色序号');if(!Number.isInteger(m.colorIndex))throw new Error('动线颜色序号必须是整数');}
  if(m.curves!==undefined){if(!Array.isArray(m.curves)||m.curves.length!==m.path.length)throw new Error('贝塞尔曲线需与动线段数一致');for(const pair of m.curves){if(pair===null)continue;if(!Array.isArray(pair)||pair.length!==2)throw new Error('每段贝塞尔曲线需要两个控制柄');pair.forEach(p=>vec(p,-2000,2000,'贝塞尔控制柄'));}}
}
