import {studioFetch} from './service.mjs';
import {buildScriptedShape} from './scripted-geometry.mjs';
import {applyRigPose} from './pose-rig.mjs';
import {CameraRigs,CameraMonitor} from './camera-visuals.mjs';
import {moveMotionHandle} from './motion-curves.mjs';
import {DepthOfField} from './depth-of-field.mjs';
import {optics,hasOptics} from './camera-optics.mjs';
import * as THREE from '/static/vendor/js/three-0.160.0.module.js';
import {sampleActor,sampleShot,parameterDefaults,catalog,object} from './core.mjs';
import {buildingShell,extraGeometry,lineGeometry} from './geometry.mjs';
import {terrainHeight,buildWorldLife,sampleTrack,separateCrowd,collides} from './world.mjs';
import {buildEventPaths,hasActionAt,sampleSceneObject} from './action-timeline.mjs';
import {createTerrain,createWater,createWeather,updateWeather} from './environment.mjs';
import {parseModel,duplicateModel,exportGLB} from './assets.mjs';
import {MotionPaths} from './motion-paths.mjs';
import {NameLabels} from './name-labels.mjs';
export function tintObject(group,color){const materials=new Set();group.traverse(c=>{for(const m of Array.isArray(c.material)?c.material:[c.material])if(m?.color)materials.add(m);});for(const m of materials)m.color.set(color);}

// 所有构件由本地几何生成；不依赖 TapNow 引擎或在线素材。
export function buildObject(o,whitebox){
  const group=new THREE.Group(),p={...parameterDefaults[o.kind],...o.params},w=p.width||5,h=p.height||4,d=p.depth||5;
  const palette=whitebox?{body:'#e8e6df',dark:'#c4c3bf',glass:'#aab9c1',wood:'#d6cabb',green:'#dce3d5'}:{body:o.color,dark:'#626d77',glass:'#87b8c5',wood:'#a4805d',green:'#6d9666'};
  const materials=new Map();const material=c=>{if(!materials.has(c))materials.set(c,new THREE.MeshStandardMaterial({color:c,roughness:.82}));return materials.get(c);};
  const add=(geometry,x,y,z,color=palette.body)=>{const mesh=new THREE.Mesh(geometry,material(color));mesh.position.set(x,y,z);mesh.castShadow=mesh.receiveShadow=true;group.add(mesh);return mesh;};
  const box=(x,y,z,a,b,c,color)=>add(new THREE.BoxGeometry(a,b,c),x,y+b/2,z,color);
  const cyl=(x,y,z,r1,r2,height,color,segments=16)=>add(new THREE.CylinderGeometry(r1,r2,height,segments),x,y+height/2,z,color);
  const sphere=(x,y,z,r,color)=>add(new THREE.SphereGeometry(r,12,8),x,y,z,color);
  const helpers={w,h,d,group,material,box,cyl,sphere,add,palette};
  if(o.kind==='custom')group.add(buildScriptedShape(o.shape,{whitebox,color:o.color}));
  else if(lineGeometry(o,helpers)||extraGeometry(o,helpers)){}
  else if(['house','shop','warehouse','tower'].includes(o.kind)){
    buildingShell(o,helpers);
    if(!o.params.cutaway&&(o.kind==='house'||o.kind==='shop')){const roof=add(new THREE.CylinderGeometry(0,Math.hypot(w,d)/2+.5,1.7,4),0,h+.85,0,palette.dark);roof.rotation.y=Math.PI/4;roof.scale.z=d/w;}
    if(o.kind==='shop'){const awning=box(0,2.3,d/2+.6,w*.85,.15,1.6,palette.wood);awning.rotation.x=.18;box(0,2.8,d/2+.12,w*.6,.7,.15);}
  }else if(o.kind==='temple'){
    box(0,0,0,w,.4,d);for(let x of [-1,1])for(let z of [-1,1])cyl(x*(w/2-.5),.4,z*(d/2-.5),.18,.22,h-.5,palette.wood);
    const roof=add(new THREE.CylinderGeometry(.5,Math.max(w,d)*.8,2,4),0,h,0,palette.dark);roof.rotation.y=Math.PI/4;roof.scale.z=d/w;
  }else if(o.kind==='lighthouse'){
    cyl(0,0,0,1.2,2,h);for(let y=2;y<h;y+=3)box(0,y,1.2,.5,.8,.1,palette.glass);cyl(0,h,0,2,2,.3,palette.dark);cyl(0,h+.3,0,1.3,1.3,1.5,palette.glass);cyl(0,h+1.8,0,0,1.8,1,palette.dark);
  }else if(['road','wall','floor','water'].includes(o.kind)){
    box(0,o.kind==='water'?-.14:0,0,p.width||(o.kind==='wall'?6:12),o.kind==='wall'?(p.height||3):.12,p.depth||(o.kind==='wall'?.25:12),o.kind==='road'?palette.dark:o.kind==='water'?'#a9c9d4':palette.body);
    if(o.kind==='road')for(let z=-((p.depth||12)/2)+1;z<(p.depth||12)/2;z+=4)box(0,.13,z,.12,.015,1.8,'#eee9d9');
  }else if(['tree','pine','rock'].includes(o.kind)){
    if(o.kind==='rock'){const rock=add(new THREE.DodecahedronGeometry(1.5,0),0,1,0,palette.dark);rock.scale.set(w/5,h/3,d/5);}
    else {cyl(0,0,0,.2,.3,3,palette.wood);if(o.kind==='pine'){for(let i=0;i<3;i++)cyl(0,1.5+i,0,0,1.8-i*.4,2.6,palette.green);}else for(let [x,y,z,r]of [[0,4,0,1.8],[-1,3.5,0,1.4],[1,3.4,0,1.4]])sphere(x,y,z,r,palette.green);}
  }else if(o.kind==='person'){
    const joints={},limbs={};
    const torso=new THREE.Group();torso.position.y=.9;group.add(torso);const torsoMesh=cyl(0,.9,0,.24,.29,.65);group.remove(torsoMesh);torsoMesh.position.y=.3;torso.add(torsoMesh);joints.torso=torso;
    const head=new THREE.Group();head.position.y=.7;torso.add(head);const headMesh=new THREE.Mesh(new THREE.SphereGeometry(.23,16,12),material(palette.body));headMesh.position.y=.2;head.add(headMesh);joints.head=head;
    for(let side of [-1,1])for(let type of ['arm','leg']){const pivot=new THREE.Group();pivot.position.set(side*(type==='arm'?.36:.15),type==='arm'?.55:0,0);torso.add(pivot);const length=type==='arm'?.35:.42;const mesh=new THREE.Mesh(new THREE.CylinderGeometry(type==='arm'?.075:.1,type==='arm'?.075:.1,length,8),material(palette.body));mesh.position.y=-length/2;pivot.add(mesh);const lower=new THREE.Group();lower.position.y=-length;pivot.add(lower);const part=mesh.clone();part.geometry=mesh.geometry.clone();part.position.y=-length/2;lower.add(part);limbs[`${type}${side}`]=pivot;const prefix=side<0?'left':'right';joints[prefix+(type==='arm'?'Arm':'Leg')]=pivot;joints[prefix+(type==='arm'?'Elbow':'Knee')]=lower;}
    group.userData.limbs=limbs;group.userData.joints=joints;
  }else if(o.kind==='lamp'){
    cyl(0,0,0,.08,.16,4,palette.dark);box(.4,4,0,1,.1,.12,palette.dark);sphere(.8,3.9,0,.25,'#fff5cc');
  }else if(['table','chair','bench','sofa','bed'].includes(o.kind)){
    const width=o.kind==='table'?2:o.kind==='chair'?.65:o.kind==='bed'?2:2.4,depth=o.kind==='bed'?3:o.kind==='table'?1.3:.8,height=o.kind==='table'?.9:.48;
    box(0,height,0,width,.16,depth,palette.wood);for(let x of [-1,1])for(let z of [-1,1])box(x*(width/2-.12),0,z*(depth/2-.12),.1,height,.1,palette.wood);
    if(o.kind!=='table')box(0,height+.16,-depth/2+.08,width,.7,.16);if(o.kind==='sofa')for(let x of [-1,1])box(x*1.1,height,0,.22,.5,.8);if(o.kind==='bed')box(0,height+.16,.2,1.8,.22,2.3,'#faf9f3');group.userData.supportSurface=o.kind==='bed'?{center:[0,.86,.2],width:1.8,depth:2.3}:{center:[0,height+.16,o.kind==='table'?0:.08],width:o.kind==='sofa'?1.98:width,depth:o.kind==='table'?depth:.64};
  }else if(o.kind==='car'){
    box(0,.35,0,1.8,.65,4,palette.body);box(0,1,0,1.55,.6,2,palette.glass);for(let x of [-1,1])for(let z of [-1,1]){const wheel=cyl(x*.9,.2,z*1.2,.36,.36,.2,palette.dark);wheel.rotation.z=Math.PI/2;}
  }else if(o.kind==='boat'){
    const hull=add(new THREE.SphereGeometry(1,16,8),0,.2,0,palette.wood);hull.scale.set(1,.45,2.6);box(0,.4,0,1.6,.12,3);cyl(0,.5,0,.045,.06,4,palette.dark);const sail=box(.7,1,0,1.4,3,.05);sail.rotation.z=-.15;
  }
  group.userData.objectId=o.id;group.traverse(child=>{child.userData.objectId=o.id;});if(o.colorOverride&&!whitebox)tintObject(group,o.color);return group;
}
export class Viewport{
  constructor(container,callbacks={}){
    this.container=container;this.callbacks=callbacks;this.scene=new THREE.Scene();this.camera=new THREE.PerspectiveCamera(45,1,.01,3000);this.target=new THREE.Vector3(0,2,0);this.camera.position.set(36,32,46);
    this.renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});this.renderer.setPixelRatio(globalThis.MinimaxLite?1:Math.min(devicePixelRatio,1.5));this.renderer.shadowMap.enabled=true;this.renderer.shadowMap.type=THREE.PCFSoftShadowMap;this.renderer.outputColorSpace=THREE.SRGBColorSpace;this.renderer.toneMapping=THREE.ACESFilmicToneMapping;this.renderer.toneMappingExposure=1.1;
    container.append(this.renderer.domElement);this.renderer.domElement.setAttribute('aria-label','AI片场三维视口');this.renderer.domElement.tabIndex=0;
    this.ambient=new THREE.HemisphereLight('#eaf3ff','#9b9487',2);this.sun=new THREE.DirectionalLight('#fff3d8',3);this.sun.position.set(30,60,20);this.sun.castShadow=true;this.sun.shadow.mapSize.set(2048,2048);Object.assign(this.sun.shadow.camera,{left:-65,right:65,top:65,bottom:-65,far:220});this.sun.shadow.bias=-.0005;this.scene.add(this.ambient,this.sun,this.sun.target);
    this.content=new THREE.Group();this.helpers=new THREE.Group();this.scene.add(this.content,this.helpers);this.ground=new THREE.Mesh(new THREE.PlaneGeometry(1500,1500),new THREE.MeshStandardMaterial({color:'#b6b7a8',roughness:1}));this.ground.rotation.x=-Math.PI/2;this.ground.position.y=-.15;this.ground.receiveShadow=true;this.scene.add(this.ground);
    this.grid=new THREE.GridHelper(160,80,'#8c9189','#a4aaa2');this.grid.position.y=-.13;this.helpers.add(this.grid);this.ray=new THREE.Raycaster();this.plane=new THREE.Plane(new THREE.Vector3(0,1,0),0);this.meshes=new Map();this.multiSelection=new Map();this.selectionIds=[];this.selected='';this.tool='select';this.time=0;this.pathLine=null;this.assetCache=new Map();this.assetJobs=new Map();this.mixers=new Map();this.weather=createWeather();this.scene.add(this.weather);this.sceneVersion=0;this.navigationMode='orbit';this.keys=new Set();this.eventPaths=new Map();
    this.nameLabels=new NameLabels();this.scene.add(this.nameLabels.root);this.motionPaths=new MotionPaths();this.helpers.add(this.motionPaths.root);this.playing=false;this.cameraRigs=new CameraRigs();this.helpers.add(this.cameraRigs.root);this.showCameras=true;this.hideActors=false;this.cameraId='';this.monitorId='';this.outputAspect=16/9;
    this.resizeObserver=new ResizeObserver(()=>this.resize());this.resizeObserver.observe(container);this.bind();this.resize();
  }
  resize(){if(this.exporting)return;const w=this.container.clientWidth,h=this.container.clientHeight;this.renderer.setSize(w,h);this.camera.aspect=w/Math.max(1,h);this.camera.updateProjectionMatrix();this.render();}
  disposeGroup(g){const geometries=new Set(),materials=new Set();g.traverse(o=>{if(o.geometry)geometries.add(o.geometry);for(const m of Array.isArray(o.material)?o.material:[o.material])if(m)materials.add(m);});geometries.forEach(x=>x.dispose());materials.forEach(x=>x.dispose());}
  setProject(project){this.project=project;this.sceneVersion++;const version=this.sceneVersion;this.disposeGroup(this.content);this.content.clear();this.meshes.clear();this.mixers.clear();
    for(const o of project.objects){const g=buildObject(o,project.environment.whitebox);this.content.add(g);this.meshes.set(o.id,g);if(o.kind==='model'&&o.assetUrl)this.loadModel(o,version);}this.motionPaths.rebuild(project);this.nameLabels.rebuild(project);this.cameraRigs.rebuild(project);
    if(this.terrainMesh){this.scene.remove(this.terrainMesh);this.disposeGroup(this.terrainMesh);}if(this.water){this.scene.remove(this.water);this.water.material.uniforms.heightMap.value.dispose();this.disposeGroup(this.water);}this.terrainMesh=project.terrain?createTerrain(project.terrain,project.environment.weather==='snow'?'#e9eeef':project.environment.ground):null;if(this.terrainMesh)this.scene.add(this.terrainMesh);this.water=project.terrain?createWater(project.terrain):null;if(this.water)this.scene.add(this.water);
    this.ground.position.y=project.terrain?Math.min(-.2,...project.terrain.heights)-.2:-.15;this.life=buildWorldLife(project);this.eventPaths=buildEventPaths(project);this.environment();this.select(this.selected,{preserveAnchor:true});this.render(this.time);
  }
  async loadModel(o,version){try{let gltf=this.assetCache.get(o.assetUrl);if(!gltf){let pending=this.assetJobs.get(o.assetUrl);if(!pending){pending=studioFetch(o.assetUrl).then(r=>{if(!r.ok)throw new Error('模型读取失败');return r.arrayBuffer();}).then(parseModel);this.assetJobs.set(o.assetUrl,pending);}gltf=await pending;this.assetCache.set(o.assetUrl,gltf);this.assetJobs.delete(o.assetUrl);}if(version!==this.sceneVersion)return;const {group,mixer,clips}=duplicateModel(gltf),current=this.project.objects.find(x=>x.id===o.id)||o;if(current.colorOverride&&!this.project.environment.whitebox)tintObject(group,current.color);group.traverse(child=>child.userData.objectId=o.id);group.userData.objectId=o.id;const old=this.meshes.get(o.id);this.content.remove(old);this.disposeGroup(old);this.content.add(group);this.meshes.set(o.id,group);if(mixer){for(const clip of clips)mixer.clipAction(clip).play();this.mixers.set(o.id,mixer);}this.select(this.selected,{preserveAnchor:true});this.selectMany(this.selectionIds);this.render();}catch(e){this.callbacks.onError?.(e.message);}}
  measureProgramObject(o,{world=false,frameRotation=0}={}){
    let g;if(o.kind==='model'){const asset=this.assetCache.get(o.assetUrl);if(!asset)throw new Error('该GLB尚未载入，待模型加载完成后重试');const model=duplicateModel(asset);g=model.group;if(model.mixer){for(const clip of model.clips)model.mixer.clipAction(clip).play();model.mixer.setTime(0);}}else g=buildObject(o,false);
    try{const track=sampleTrack(o.keyframes,0),sample=sampleActor(o,0);applyRigPose(g,o.motion?.pose||'stand',0,{manual:!!o.motion?.path?.length,jointPose:track?.pose||{}});const rootOffset=g.position.toArray();if(world){const position=o.motion?.path?.length?sample.position:track?.position||sample.position;g.position.add(new THREE.Vector3(...position));g.scale.fromArray(track?.scale||o.scale);g.rotation.set((track?.rotationX??o.rotationX??0)*Math.PI/180,(track?.rotation??o.rotation)*Math.PI/180,(track?.rotationZ??o.rotationZ??0)*Math.PI/180,'YXZ');if(frameRotation){const q=new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0,1,0),-frameRotation*Math.PI/180);g.position.applyQuaternion(q);g.quaternion.premultiply(q);}}else g.position.set(0,0,0);
      g.updateMatrixWorld(true);const box=new THREE.Box3().setFromObject(g),bounds={min:box.min.toArray(),max:box.max.toArray(),size:box.getSize(new THREE.Vector3()).toArray(),center:box.getCenter(new THREE.Vector3()).toArray()},surfaces=[];g.traverse(node=>{if(node.userData.supportSurface){const surface=node.userData.supportSurface,center=node.localToWorld(new THREE.Vector3(...surface.center)),scale=node.getWorldScale(new THREE.Vector3()),q=node.getWorldQuaternion(new THREE.Quaternion());surfaces.push({center:center.toArray(),width:surface.width*Math.abs(scale.x),depth:surface.depth*Math.abs(scale.z),rotation:new THREE.Euler().setFromQuaternion(q,'YXZ').y*180/Math.PI,normal:new THREE.Vector3(0,1,0).applyQuaternion(q).toArray()});}});return {localBounds:bounds,bounds,support:surfaces[0]||null,surfaces,rootOffset};
    }finally{this.disposeGroup(g);}
  }
  async programSnapshot(project,selectionIds=[]){
    const profiles={};this.programProfileCache??=new Map();const profile=o=>{const key=JSON.stringify([o.kind,o.params,o.shape,o.assetUrl,o.motion?.pose,!!o.motion?.path?.length,o.keyframes?.[0]?.value?.pose]);if(!this.programProfileCache.has(key)){if(this.programProfileCache.size>1000)this.programProfileCache.clear();this.programProfileCache.set(key,this.measureProgramObject(o));}return this.programProfileCache.get(key);};
    for(const kind of Object.keys(catalog)){if(kind==='model')continue;profiles[kind]=profile(object(kind));}
    const measurements={};for(const o of project.objects){try{measurements[o.id]=profile(o);}catch(error){measurements[o.id]={error:error.message};}}
    return {project,selectionIds,profiles,measurements,templates:Object.fromEntries(Object.keys(catalog).map(kind=>[kind,object(kind)])),catalog,parameters:parameterDefaults};
  }
  async settled(){await Promise.all([...this.assetJobs.values()]);await new Promise(r=>setTimeout(r,0));}
  async exportModel(){await this.settled();return exportGLB(this.content,this.project);}
  previewTerrain(t){if(this.terrainMesh){this.scene.remove(this.terrainMesh);this.disposeGroup(this.terrainMesh);}this.terrainMesh=createTerrain(t,this.project.environment.ground);this.scene.add(this.terrainMesh);this.render();}
  environment(){const e=this.project.environment,a=(e.hour-6)/12*Math.PI,elevation=Math.sin(a),night=elevation<0;this.sun.position.set(Math.cos(a)*70,Math.max(2,elevation*85),30);this.sun.intensity=night?.15:e.weather==='cloudy'||e.weather==='rain'?1:3;this.sun.color.set(e.hour<8||e.hour>17?'#ffd0a0':'#fff5e8');this.ambient.intensity=night?.45:1.8;this.renderer.toneMappingExposure=e.exposure??1.1;this.renderer.shadowMap.enabled=e.shadows;this.scene.background=new THREE.Color(night?'#142433':e.weather==='rain'?'#8e9da6':e.weather==='snow'?'#d5dce1':'#d9e5ec');this.scene.fog=new THREE.FogExp2(this.scene.background,e.weather==='fog'?Math.max(e.fog,.018):e.fog);this.ground.material.color.set(e.weather==='snow'?'#e9eeef':e.ground);}
  setNavigation(mode){this.navigationMode=mode;this.keys.clear();if(mode==='walk'){this.camera.position.set(this.target.x,terrainHeight(this.project.terrain,this.target.x,this.target.z)+1.65,this.target.z+5);this.target.copy(this.camera.position).add(new THREE.Vector3(0,0,-5));}this.renderer.domElement.focus();}
  navigate(dt){if(this.previewOnly||this.disabled||this.exporting||this.navigationMode==='orbit'||!this.keys.size)return;this.callbacks.onCameraChange?.();const direction=this.target.clone().sub(this.camera.position).normalize(),right=new THREE.Vector3().crossVectors(direction,new THREE.Vector3(0,1,0)).normalize(),movement=new THREE.Vector3();if(this.keys.has('KeyW'))movement.add(direction);if(this.keys.has('KeyS'))movement.sub(direction);if(this.keys.has('KeyD'))movement.add(right);if(this.keys.has('KeyA'))movement.sub(right);if(this.navigationMode==='fly'){if(this.keys.has('KeyE'))movement.y+=1;if(this.keys.has('KeyQ'))movement.y-=1;}else movement.y=0;movement.normalize().multiplyScalar(dt*(this.keys.has('ShiftLeft')?9:3));const next=this.camera.position.clone().add(movement);if(this.navigationMode==='walk'){if(collides(next.toArray(),this.project.objects,.28))return;next.y=terrainHeight(this.project.terrain,next.x,next.z)+1.65;}const delta=next.clone().sub(this.camera.position);this.camera.position.copy(next);this.target.add(delta);}
  navigationDirection(){const direction=this.target.clone().sub(this.camera.position);return direction.lengthSq()>1e-12?direction.normalize():this.camera.getWorldDirection(new THREE.Vector3()).normalize();}
  panCamera(dx,dy){
    this.camera.updateMatrixWorld();const distance=Math.max(2,this.camera.position.distanceTo(this.target)),scale=2*distance*Math.tan(THREE.MathUtils.degToRad(this.camera.fov/2))/Math.max(1,this.container.clientHeight),right=new THREE.Vector3().setFromMatrixColumn(this.camera.matrixWorld,0),up=new THREE.Vector3().setFromMatrixColumn(this.camera.matrixWorld,1),delta=right.multiplyScalar(-dx*scale).add(up.multiplyScalar(dy*scale));
    this.camera.position.add(delta);this.target.add(delta);
  }
  dollyCamera(deltaY,deltaMode=0){
    const pixels=deltaY*(deltaMode===1?16:deltaMode===2?this.container.clientHeight:1),direction=this.navigationDirection(),distance=this.camera.position.distanceTo(this.target),travel=-Math.expm1(Math.max(-1,Math.min(1,pixels*.001)))*Math.max(2,distance);
    this.camera.position.addScaledVector(direction,travel);
    // 靠近或穿过旧目标后，将取景目标续到镜头前方；2米仅是操控参照，不限制镜头位置。
    if(this.target.clone().sub(this.camera.position).dot(direction)<2)this.target.copy(this.camera.position).addScaledVector(direction,2);
  }
  rotateCamera(dx,dy,{orbit=false}={}){
    const distance=this.camera.position.distanceTo(this.target);
    if(orbit&&this.navigationMode==='orbit'&&distance>1e-6){const s=new THREE.Spherical().setFromVector3(this.camera.position.clone().sub(this.target));s.theta-=dx*.006;s.phi+=dy*.006;s.makeSafe();this.camera.position.copy(this.target).add(new THREE.Vector3().setFromSpherical(s));return;}
    const direction=this.navigationDirection(),yaw=Math.atan2(direction.x,direction.z)-dx*.006,pitch=Math.max(-Math.PI/2+.0001,Math.min(Math.PI/2-.0001,Math.asin(THREE.MathUtils.clamp(direction.y,-1,1))-dy*.006));
    this.target.copy(this.camera.position).addScaledVector(new THREE.Vector3(Math.sin(yaw)*Math.cos(pitch),Math.sin(pitch),Math.cos(yaw)*Math.cos(pitch)),Math.max(2,distance));
  }
  previewColor(id,color){const model=this.meshes.get(id);if(model&&!this.project.environment.whitebox)tintObject(model,color);this.render();}
  updateLabels(){this.nameLabels.update(this.meshes,this.camera,this.renderer.getSize(new THREE.Vector2()));}
  updateCameraClipping(){const far=Math.max(3000,this.camera.position.length()+4000);if(this.camera.far!==far){this.camera.far=far;this.camera.updateProjectionMatrix();}}
  view(){return {position:this.camera.position.toArray(),target:this.target.toArray(),fov:this.camera.fov,...this.cameraOptics};}
  setView(v){this.cameraOptics=hasOptics(v)?optics(v):undefined;this.camera.position.fromArray(v.position);this.target.fromArray(v.target);this.camera.fov=v.fov;this.updateCameraClipping();this.camera.updateProjectionMatrix();this.camera.lookAt(this.target);}
  home(){this.setView({position:[36,32,46],target:[0,2,0],fov:45});this.render();}
  focus(id){const g=this.meshes.get(id);if(!g)return;const box=new THREE.Box3().setFromObject(g),center=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3()).length(),offset=this.camera.position.clone().sub(this.target).normalize().multiplyScalar(Math.max(6,size*1.8));this.target.copy(center);this.camera.position.copy(center).add(offset);this.render();}
  select(id,{preserveAnchor=false}={}){if(!preserveAnchor)this.motionPaths.selectAnchor(null);this.selected=this.meshes.has(id)?id:'';if(this.selection){this.helpers.remove(this.selection);this.disposeGroup(this.selection);this.selection=null;}const g=this.meshes.get(id);if(g){this.selection=new THREE.BoxHelper(g,'#4b9081');this.helpers.add(this.selection);}this.updateMotionPaths();}
  selectMany(ids){const signature=JSON.stringify([this.selected,ids]);if(this.multiSignature===signature)return;this.multiSignature=signature;for(const helper of this.multiSelection.values()){this.helpers.remove(helper);this.disposeGroup(helper);}this.multiSelection.clear();this.selectionIds=ids.filter(id=>this.meshes.has(id));for(const id of this.selectionIds){if(id===this.selected)continue;const helper=new THREE.BoxHelper(this.meshes.get(id),'#4b9081');this.multiSelection.set(id,helper);this.helpers.add(helper);}}

  point(event){const rect=this.renderer.domElement.getBoundingClientRect();this.camera.updateMatrixWorld();this.terrainMesh?.updateMatrixWorld();this.ray.setFromCamera(new THREE.Vector2((event.clientX-rect.left)/rect.width*2-1,-(event.clientY-rect.top)/rect.height*2+1),this.camera);const hit=this.terrainMesh?this.ray.intersectObject(this.terrainMesh)[0]:null;return hit?hit.point:this.ray.ray.intersectPlane(this.plane,new THREE.Vector3());}
  updateMotionPaths(moving=new Set()){this.motionPaths.update({playing:this.playing,moving,selected:this.selected,editable:this.tool==='select'&&!this.disabled&&!this.exporting,hideActors:this.hideActors,camera:this.camera,height:this.container.clientHeight});}
  cancelMotionEdit(){if(!this.drag?.motionEdit&&!this.drag?.motionInsert)return false;this.drag=null;this.renderer.domElement.style.removeProperty('cursor');this.motionPaths.rebuild(this.project);this.render();return true;}
  setFocusPicking(value){this.focusPicking=!!value;this.container.dataset.focusPicking=String(this.focusPicking);}
  visibleObjectHit(){return this.ray.intersectObjects(this.content.children,true).find(hit=>this.meshes.get(hit.object.userData.objectId)?.visible);}
  pick(event){this.point(event);return this.visibleObjectHit()?.object.userData.objectId;}
  bind(){const canvas=this.renderer.domElement;this.onKeyDown=e=>{if(e.key==='Escape'&&this.cancelMotionEdit()){e.preventDefault();return;}if(!this.previewOnly&&document.activeElement===canvas&&['KeyW','KeyA','KeyS','KeyD','KeyQ','KeyE','ShiftLeft'].includes(e.code)){e.preventDefault();this.keys.add(e.code);}};this.onKeyUp=e=>{const changed=this.keys.delete(e.code);if(changed&&this.navigationMode!=='orbit'&&!this.keys.size)this.callbacks.onCameraCommit?.('gesture');};window.addEventListener('keydown',this.onKeyDown);window.addEventListener('keyup',this.onKeyUp);canvas.addEventListener('blur',()=>this.keys.clear());canvas.addEventListener('contextmenu',e=>e.preventDefault());
    canvas.addEventListener('pointerdown',e=>{if(this.exporting||this.disabled||this.previewOnly)return;canvas.focus();canvas.setPointerCapture(e.pointerId);if(this.focusPicking&&e.button===0&&!e.altKey&&!e.shiftKey){this.drag={focusPick:true,x:e.clientX,y:e.clientY,changed:false};return;}if(this.cameraViewLocked){this.drag={x:e.clientX,y:e.clientY,px:e.clientX,py:e.clientY,button:e.button,shift:e.shiftKey,view:this.view(),changed:false};return;}if(e.button===0&&e.altKey&&!e.shiftKey&&this.tool==='select'&&!this.playing){this.point(e);const routeHit=this.motionPaths.hitRoute(this.ray,this.camera,this.container.clientHeight);if(routeHit){this.drag={motionInsert:true,routeHit,x:e.clientX,y:e.clientY,px:e.clientX,py:e.clientY,button:0,shift:false,hit:'',changed:false,view:this.view()};return;}}if(e.button===0&&!e.altKey&&!e.shiftKey&&this.tool==='select'&&!this.playing){this.point(e);const handle=this.motionPaths.pick(this.ray),o=handle&&this.project.objects.find(o=>o.id===handle.id);if(o&&!o.locked){this.motionPaths.selectAnchor(handle.anchor!==undefined?o.id:null,handle.anchor);this.callbacks.onMotionAnchorSelect?.();this.callbacks.onMotionEditStart?.(o.id);this.drag={motionEdit:true,handle,object:structuredClone(o),motion:structuredClone(o.motion),x:e.clientX,y:e.clientY,changed:false,plane:new THREE.Plane(new THREE.Vector3(0,1,0),-handle.point[1]-.10)};canvas.style.cursor='grabbing';return;}}if(e.button===0&&!e.altKey&&!e.shiftKey&&this.tool==='select'){const cameraPick=this.pickCamera(e);if(cameraPick){this.drag={cameraPick,x:e.clientX,y:e.clientY,changed:false};return;}}const hit=this.pick(e),point=this.point(e);this.drag={x:e.clientX,y:e.clientY,px:e.clientX,py:e.clientY,button:e.button,shift:e.shiftKey,view:this.view(),hit,point:point?.toArray(),changed:false};if(e.button===0&&this.tool.startsWith('terrain:')){this.callbacks.onSculpt?.(point?.toArray(),false);return;}if(e.button===0&&this.tool==='select'&&!e.altKey&&!e.shiftKey){this.select(hit||'');this.callbacks.onPick?.(hit||'',{additive:e.ctrlKey||e.metaKey});}this.render();});
    canvas.addEventListener('pointermove',e=>{if(!this.drag||this.exporting||this.disabled)return;const a=this.drag;if(a.cameraPick){a.changed||=Math.hypot(e.clientX-a.x,e.clientY-a.y)>4;return;}if(a.motionInsert){if(Math.hypot(e.clientX-a.x,e.clientY-a.y)<4)return;a.motionInsert=false;}if(a.motionEdit){if(Math.hypot(e.clientX-a.x,e.clientY-a.y)<3)return;this.point(e);const point=this.ray.ray.intersectPlane(a.plane,new THREE.Vector3());if(point){point.x=THREE.MathUtils.clamp(point.x,-2000,2000);point.z=THREE.MathUtils.clamp(point.z,-2000,2000);point.y=a.handle.point[1];a.changed=true;a.motion=moveMotionHandle(a.object,a.handle,point.toArray());this.motionPaths.preview(a.handle.id,a.motion);this.updateMotionPaths();this.draw();}return;}if(a.focusPick){a.changed||=Math.hypot(e.clientX-a.x,e.clientY-a.y)>4;return;}const dx=e.clientX-a.px,dy=e.clientY-a.py;a.px=e.clientX;a.py=e.clientY;if(Math.hypot(e.clientX-a.x,e.clientY-a.y)<4)return;a.changed=true;
      if(!this.cameraViewLocked&&a.button===0&&this.tool.startsWith('terrain:')){this.callbacks.onSculpt?.(this.point(e)?.toArray(),false);return;}
      if(!this.cameraViewLocked&&a.button===0&&!e.altKey&&!a.shift&&a.hit&&this.tool==='select'){const o=this.project.objects.find(o=>o.id===a.hit);if(!o||o.locked)return;const point=this.point(e);if(point){const g=this.meshes.get(a.hit);g.position.x=point.x;g.position.z=point.z;a.moved=[Math.round(point.x*2)/2,o.position[1],Math.round(point.z*2)/2];}}
      else if(a.button===2||e.altKey||((this.tool==='view'||this.cameraViewLocked)&&a.button===0&&!a.shift)){a.cameraChanged=true;this.callbacks.onCameraChange?.();this.rotateCamera(dx,dy,{orbit:a.button!==2});}
      else if(a.button===1||a.shift){a.cameraChanged=true;this.callbacks.onCameraChange?.();this.panCamera(dx,dy);}
      this.camera.lookAt(this.target);this.updateLabels();this.selection?.update();this.draw();
    });
    canvas.addEventListener('pointerup',e=>{const a=this.drag;this.drag=null;if(!a||this.disabled)return;if(a.cameraPick){if(!a.changed)this.callbacks.onCameraPick?.(a.cameraPick);return;}if(a.motionInsert){this.focusPickUntil=performance.now()+500;try{this.callbacks.onMotionInsert?.(a.routeHit);}catch(error){this.callbacks.onError?.(error.message);}return;}if(a.motionEdit){canvas.style.removeProperty('cursor');this.focusPickUntil=performance.now()+500;try{if(a.changed)this.callbacks.onMotionEdit?.(a.handle.id,a.motion);else this.motionPaths.rebuild(this.project);}catch(error){this.motionPaths.rebuild(this.project);this.callbacks.onError?.(error.message);}this.render();return;}if(a.focusPick){if(this.focusPicking&&!a.changed){this.focusPickUntil=performance.now()+500;this.callbacks.onFocusPick?.(this.pick(e)||'');}return;}if(this.cameraViewLocked){this.render();if(a.cameraChanged)this.callbacks.onCameraCommit?.('gesture');return;}if(this.tool.startsWith('terrain:')){this.callbacks.onSculpt?.(null,true);return;}if(a.moved)this.callbacks.onMove?.(a.hit,a.moved);else if(!a.changed&&a.button===0&&!e.altKey&&!a.shift){const point=this.point(e);if(point&&this.tool!=='select')this.callbacks.onPlace?.(this.tool,this.tool==='path'?point.toArray():[Math.round(point.x*2)/2,Math.round(point.y*100)/100,Math.round(point.z*2)/2]);}this.render();if(a.cameraChanged)this.callbacks.onCameraCommit?.('gesture');});
    canvas.addEventListener('pointercancel',()=>{if(this.cancelMotionEdit())return;this.drag=null;this.render();});
    canvas.addEventListener('wheel',e=>{e.preventDefault();if(this.callbacks.onPreviewExit?.())return;if(this.exporting||this.disabled)return;this.callbacks.onCameraChange?.();this.dollyCamera(e.deltaY,e.deltaMode);this.render();this.callbacks.onCameraCommit?.('wheel');},{passive:false});canvas.addEventListener('dblclick',e=>{if(this.previewOnly||this.cameraViewLocked||this.focusPicking||performance.now()<(this.focusPickUntil||0)||this.tool!=='select'||this.disabled||this.exporting)return;const id=this.pick(e);if(id)this.focus(id);});
  }
  render(time=this.time,{shot=false,clean=false,beforeDraw}={}){
    if(!this.project)return;
    clean||=!!this.previewOnly||!!this.cameraViewLocked;this.time=time;const moving=new Set();
    for(const object of this.project.objects){
      const group=this.meshes.get(object.id);if(!group)continue;
      const drawing=this.tool==='path'&&this.selected===object.id;
      const state=sampleSceneObject(this.project,object,time,{life:this.life,eventPaths:this.eventPaths,drawing});
      group.position.fromArray(state.position);
      group.rotation.set(state.rotationX*Math.PI/180,state.rotation*Math.PI/180,state.rotationZ*Math.PI/180,'YXZ');
      group.scale.fromArray(state.scale);group.visible=object.visible&&!(this.hideActors&&object.kind==='person');
      if(state.moving)moving.add(object.id);
      this.mixers.get(object.id)?.setTime(time);
      const jointPose=this.poseOverride?.id===object.id?{...state.jointPose,...this.poseOverride.pose}:state.jointPose;
      applyRigPose(group,state.pose,state.animationTime??time,{...state,drawing,jointPose});
    }
    if(this.project.world?.enabled){const actors=this.project.objects.filter(o=>o.kind==='person'&&o.visible),poses=new Map(actors.map(o=>[o.id,this.meshes.get(o.id).position.toArray()])),fixed=new Set(actors.filter(o=>o.motion?.path?.length||o.keyframes?.length||o.motion?.stationary||o.rotationX||o.rotationZ||hasActionAt(o,time)||this.tool==='path'&&o.id===this.selected).map(o=>o.id));for(const [id,v]of separateCrowd(poses,this.project.objects,this.project.terrain,fixed))this.meshes.get(id).position.fromArray(v);}
    if(shot){const s=this.cameraSample(time,this.cameraId);if(s)this.setView(s.view);}if(this.water)this.water.material.uniforms.clock.value=time;updateWeather(this.weather,this.project.environment,time,this.target);this.updateCameraClipping();this.camera.lookAt(this.target);this.updateMotionPaths(moving);this.cameraRigs.update({time,sample:id=>this.cameraSample(time,id),visible:this.showCameras&&!clean,activeId:this.monitorId,observer:this.camera,height:this.container.clientHeight,aspect:this.outputAspect});this.updateLabels();this.helpers.visible=!clean;
    if(this.placementPreview&&(clean||this.hideActors&&this.placementPreview.userData.previewKind==='person'))this.placementPreview.visible=false;
    if(this.selection){this.selection.visible=!!this.meshes.get(this.selected)?.visible;this.selection.update();}
    for(const [id,helper]of this.multiSelection){const model=this.meshes.get(id);helper.visible=!!model?.visible;if(model){helper.object=model;helper.update();}}beforeDraw?.();this.draw();
  }
  cameraSample(time,id=''){
    const sample=sampleShot(this.project,time,id);if(!sample)return null;
    if(sample.shot.follow){const actual=this.meshes.get(sample.shot.follow),o=this.project.objects.find(o=>o.id===sample.shot.follow);if(actual&&o){const prior=sampleActor(o,time).position,delta=actual.position.toArray().map((v,i)=>v-prior[i]);sample.view.position=sample.view.position.map((v,i)=>v+delta[i]);sample.view.target=sample.view.target.map((v,i)=>v+delta[i]);}}
    if(sample.shot.followAnchor==='face'){
      const actual=this.meshes.get(sample.shot.follow),head=actual?.userData.joints?.head;
      if(head){head.updateWorldMatrix(true,false);const target=head.localToWorld(new THREE.Vector3(0,.2,.08)),forward=new THREE.Vector3(0,0,1).applyQuaternion(head.getWorldQuaternion(new THREE.Quaternion())).normalize(),distance=sample.shot.followDistance??Math.max(.5,new THREE.Vector3(...sample.view.position).distanceTo(target));sample.view.target=target.toArray();sample.view.position=target.clone().addScaledVector(forward,distance).toArray();}
    }
    return sample;
  }
  renderMonitor(canvas,id,time=this.time,view){const sample=view?{view}:this.cameraSample(time,id);if(!sample)return;this.cameraMonitor??=new CameraMonitor();const height=122,width=Math.max(48,Math.round(height*this.outputAspect));this.cameraMonitor.render(this.renderer,this.scene,this.helpers,this.meshes,sample.view,id,canvas,width,height);}
  pickCamera(event){this.point(event);const camera=this.cameraRigs.pick(this.ray);if(!camera)return '';const object=this.visibleObjectHit();return !object||camera.distance<object.distance?camera.object.userData.cameraId:'';}
  updateFocus(){
    const settings=optics(this.view()),id=settings.focusTarget;
    if(!id){this.focusTargetId='';this.resolvedFocusDistance=settings.focusDistance;return;}
    if(this.focusTargetId!==id){this.focusTargetId=id;this.resolvedFocusDistance=settings.focusDistance;}
    const g=this.meshes.get(id);if(!g?.visible)return;
    this.scene.updateMatrixWorld(true);this.camera.updateMatrixWorld(true);
    const box=new THREE.Box3().setFromObject(g),frustum=new THREE.Frustum().setFromProjectionMatrix(new THREE.Matrix4().multiplyMatrices(this.camera.projectionMatrix,this.camera.matrixWorldInverse));
    if(box.isEmpty()||!frustum.intersectsBox(box))return;
    const point=box.getCenter(new THREE.Vector3()).applyMatrix4(this.camera.matrixWorldInverse);
    if(-point.z>.01)this.resolvedFocusDistance=-point.z;
  }
  draw(){
    this.updateFocus();const settings=optics(this.view());
    if(settings.dof){this.depthOfField??=new DepthOfField();this.depthOfField.render(this.renderer,this.scene,this.camera,settings,this.resolvedFocusDistance);}
    else this.renderer.render(this.scene,this.camera);
  }
  async capture({width=1280,height=720,time=0,shot=true,cameraId,video}={}){
    await this.settled();const before=this.view(),size=this.renderer.getSize(new THREE.Vector2()),ratio=this.renderer.getPixelRatio(),oldTime=this.time,oldCameraId=this.cameraId;if(cameraId!==undefined)this.cameraId=cameraId;this.exporting=true;this.renderer.setPixelRatio(1);this.renderer.setSize(width,height,false);this.camera.aspect=width/height;this.camera.updateProjectionMatrix();
    try{const renderFrame=t=>this.render(t,{shot,clean:true});renderFrame(time);if(video)return await video(this.renderer.domElement,renderFrame);let output=this.renderer.domElement;if(this.project.mapAttribution){output=document.createElement('canvas');output.width=width;output.height=height;const ctx=output.getContext('2d');ctx.drawImage(this.renderer.domElement,0,0);ctx.font='12px sans-serif';ctx.fillStyle='#fff';ctx.strokeStyle='#333';ctx.lineWidth=3;const attribution='© OpenStreetMap contributors · openstreetmap.org/copyright';ctx.strokeText(attribution,12,height-14);ctx.fillText(attribution,12,height-14);}return await new Promise((resolve,reject)=>output.toBlob(b=>b?resolve(b):reject(new Error('截图失败')),'image/png'));}
    finally{this.cameraId=oldCameraId;this.exporting=false;this.renderer.setPixelRatio(ratio);this.renderer.setSize(size.x,size.y);this.camera.aspect=size.x/size.y;this.setView(before);this.render(oldTime);}
  }
  clearPlacementPreview(){if(this.placementPreview){this.scene.remove(this.placementPreview);this.disposeGroup(this.placementPreview);this.placementPreview=null;}this.render();}
  previewPlacement(kind,position){
    if(!position){if(this.placementPreview)this.placementPreview.visible=false;this.render();return;}
    if(!this.placementPreview||this.placementPreview.userData.previewKind!==kind){this.clearPlacementPreview();this.placementPreview=buildObject({...object(kind),id:'placement-preview',color:'#92bba1',position:[0,0,0]},true);this.placementPreview.userData.previewKind=kind;this.placementPreview.traverse(c=>{if(c.material){c.material.transparent=true;c.material.opacity=.52;c.material.depthWrite=false;}c.castShadow=false;});this.scene.add(this.placementPreview);}
    this.placementPreview.visible=true;this.placementPreview.position.fromArray(position);this.render();
  }
  dispose(){this.clearPlacementPreview();window.removeEventListener('keydown',this.onKeyDown);window.removeEventListener('keyup',this.onKeyUp);this.resizeObserver.disconnect();this.motionPaths.dispose();this.nameLabels.dispose();this.cameraRigs.dispose();this.cameraMonitor?.dispose();this.disposeGroup(this.scene);for(const gltf of this.assetCache.values())this.disposeGroup(gltf.scene);this.depthOfField?.dispose();this.renderer.dispose();this.renderer.forceContextLoss();this.renderer.domElement.remove();}
}
