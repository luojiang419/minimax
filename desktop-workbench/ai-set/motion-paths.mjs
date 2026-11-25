import * as THREE from '/static/vendor/js/three-0.160.0.module.js';
import {motionGeometry,motionControls,motionColorIndices,motionColor,motionPointAtDistance} from './motion-curves.mjs';
const dispose=group=>{const geometries=new Set(),materials=new Set();group.traverse(o=>{if(o.geometry)geometries.add(o.geometry);for(const m of Array.isArray(o.material)?o.material:[o.material])if(m)materials.add(m);});geometries.forEach(g=>g.dispose());materials.forEach(m=>m.dispose());};
// 辅助层不进入拾取模型列表、截图、视频或GLB；仅选中路线显示可拖拽控制柄。
export class MotionPaths{
  constructor(){this.root=new THREE.Group();this.root.name='actor-motion-paths';this.routes=new Map();this.visible=true;this.anchorSelection=null;this.editor=new THREE.Group();this.root.add(this.editor);this.editorId='';}
  clear(){dispose(this.root);this.root.clear();this.routes.clear();this.editor=new THREE.Group();this.root.add(this.editor);this.editorId='';}
  rebuild(project){this.clear();const colors=motionColorIndices(project.objects);for(const o of project.objects)if(o.motion?.path?.length)this.add(o,colors.get(o.id));}
  add(o,index){
    const group=new THREE.Group(),color=new THREE.Color(motionColor(index)),core=new THREE.MeshBasicMaterial({color,toneMapped:false}),glow=new THREE.MeshBasicMaterial({color:color.clone().lerp(new THREE.Color('#ffffff'),.55),transparent:true,opacity:.16,depthWrite:false,toneMapped:false}),geometry=motionGeometry(o);
    if(geometry.total>.0001){
      const points=geometry.points.map(p=>new THREE.Vector3(p[0],p[1]+.10,p[2])).filter((p,i,a)=>!i||p.distanceToSquared(a[i-1])>1e-12),curve=new THREE.Curve();
      // TubeGeometry默认按等弧长重采样，会跳过长度不等的折线拐点；这里逐个保留共享采样点。
      curve.getPoint=curve.getPointAt=(t,target=new THREE.Vector3())=>{const at=t*(points.length-1),i=Math.min(points.length-2,Math.floor(at));return target.lerpVectors(points[i],points[i+1],at-i);};
      curve.getTangentAt=(t,target=new THREE.Vector3())=>{target.subVectors(curve.getPoint(Math.min(1,t+.0001)),curve.getPoint(Math.max(0,t-.0001)));if(target.lengthSq()<1e-12){const i=Math.min(points.length-2,Math.floor(t*(points.length-1)));target.subVectors(points[i+1],points[i]);}return target.normalize();};
      for(const [radius,material]of [[.035,core],[.085,glow]]){const mesh=new THREE.Mesh(new THREE.TubeGeometry(curve,Math.max(2,points.length-1),radius,6,false),material);mesh.renderOrder=3;group.add(mesh);}
      const spacing=Math.max(2.8,geometry.total/180),arrows=[];for(let d=1.4;d<geometry.total;d+=spacing)arrows.push(d);if(!arrows.length||geometry.total-arrows.at(-1)>.55)arrows.push(Math.max(0,geometry.total-.2));
      for(const at of arrows){const sample=motionPointAtDistance(geometry,at),a=motionPointAtDistance(geometry,Math.max(0,at-.03)).position,b=motionPointAtDistance(geometry,Math.min(geometry.total,at+.03)).position,direction=new THREE.Vector3(...b).sub(new THREE.Vector3(...a)).normalize(),arrow=new THREE.Mesh(new THREE.ConeGeometry(.15,.42,3),core);arrow.position.fromArray(sample.position);arrow.position.y+=.10;arrow.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),direction);arrow.renderOrder=4;group.add(arrow);}
    }
    this.root.add(group);this.routes.set(o.id,{group,core,glow,actor:o,index});
  }
  preview(id,motion){const route=this.routes.get(id);if(!route)return;this.root.remove(route.group);dispose(route.group);this.add({...route.actor,motion},route.index);this.editorId='';}
  buildEditor(route){
    dispose(this.editor);this.editor.clear();this.editorId=route?.actor.id||'';if(!route)return;
    const o=route.actor,round=new THREE.SphereGeometry(1,12,8),square=new THREE.BoxGeometry(1.6,1.6,1.6),material=new THREE.MeshBasicMaterial({color:route.core.color,depthTest:false,depthWrite:false,toneMapped:false}),guides=[];
    const add=(point,handle,geometry)=>{const mesh=new THREE.Mesh(geometry,handle.anchor!==undefined?material.clone():material);mesh.position.fromArray(point);mesh.position.y+=.10;mesh.renderOrder=20;mesh.userData.motionHandle={id:o.id,point:[...point],...handle};this.editor.add(mesh);};
    for(let i=0;i<o.motion.path.length;i++){const a=i?o.motion.path[i-1]:o.position,b=o.motion.path[i],[c,d]=motionControls(o,i);add(c,{segment:i,control:0},round);add(d,{segment:i,control:1},round);add(b,{anchor:i},square);for(const p of [a,c,d,b])guides.push(p[0],p[1]+.10,p[2]);}
    const lines=new THREE.LineSegments(new THREE.BufferGeometry().setAttribute('position',new THREE.Float32BufferAttribute(guides,3)),new THREE.LineBasicMaterial({color:route.core.color,transparent:true,opacity:.6,depthTest:false,depthWrite:false,toneMapped:false}));lines.renderOrder=19;this.editor.add(lines);
  }
  selectAnchor(id,index){this.anchorSelection=id?{id,index}:null;}
  hitRoute(ray,camera,height){
    if(!this.root.visible)return null;let best=null;
    for(const route of this.routes.values()){
      if(!route.group.visible||route.actor.locked)continue;const geometry=motionGeometry(route.actor);
      for(let i=1;i<geometry.points.length;i++){
        const a=new THREE.Vector3(...geometry.points[i-1]),b=new THREE.Vector3(...geometry.points[i]);a.y+=.10;b.y+=.10;
        const hit=new THREE.Vector3(),distance=ray.ray.distanceSqToSegment(a,b,new THREE.Vector3(),hit),radius=camera.position.distanceTo(hit)*2*Math.tan(camera.fov*Math.PI/360)/Math.max(1,height)*7,score=distance/Math.max(1e-12,radius*radius);
        if(score>1||best&&score>=best.score)continue;const span=geometry.spans[i-1],length=a.distanceTo(b),fraction=length?a.distanceTo(hit)/length:0;
        best={id:route.actor.id,segment:span.segment,t:span.from+(span.to-span.from)*fraction,point:[hit.x,hit.y-.10,hit.z],score};
      }
    }
    return best;
  }
  pick(ray){if(!this.root.visible||!this.editor.visible)return null;this.editor.updateMatrixWorld(true);return ray.intersectObjects(this.editor.children).find(hit=>hit.object.userData.motionHandle)?.object.userData.motionHandle||null;}
  update({playing=false,moving=new Set(),selected='',editable=true,hideActors=false,camera,height=720,now=performance.now()}={}){
    if(this.anchorSelection&&this.anchorSelection.id!==selected)this.anchorSelection=null;
    if(this.anchorSelection){const count=this.routes.get(selected)?.actor.motion.path.length||0;this.anchorSelection.index=count?Math.max(0,Math.min(this.anchorSelection.index,count-1)):-1;}
    this.root.visible=this.visible;const breath=(Math.sin(now/900)+1)/2;
    for(const [id,route]of this.routes){route.group.visible=route.actor.visible&&!(hideActors&&route.actor.kind==='person')&&(!selected||selected===id)&&!(playing&&moving.has(id));route.glow.opacity=.10+breath*.14;}
    const route=this.routes.get(selected);if(this.editorId!==(route?.actor.id||''))this.buildEditor(route);
    this.editor.visible=!!route?.group.visible&&!playing&&editable&&!route.actor.locked;
    if(this.editor.visible&&camera)for(const mesh of this.editor.children)if(mesh.userData.motionHandle){const h=mesh.userData.motionHandle,chosen=this.anchorSelection?.id===h.id&&this.anchorSelection.index===h.anchor&&h.anchor!==undefined;if(h.anchor!==undefined)mesh.material.color.copy(chosen?new THREE.Color('#e4a83c'):route.core.color);mesh.scale.setScalar(Math.max(.035,camera.position.distanceTo(mesh.position)*2*Math.tan(camera.fov*Math.PI/360)/Math.max(1,height)*7)*(chosen?1.25:1));}
  }
  dispose(){this.clear();}
}
