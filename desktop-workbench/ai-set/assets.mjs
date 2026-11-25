import {sampleTrack} from './world.mjs';
import * as THREE from '/static/vendor/js/three-0.160.0.module.js';
import {GLTFLoader} from './third_party/three-r160-addons/examples/jsm/loaders/GLTFLoader.js';
import {GLTFExporter} from './third_party/three-r160-addons/examples/jsm/exporters/GLTFExporter.js';
import {clone as cloneRig} from './third_party/three-r160-addons/examples/jsm/utils/SkeletonUtils.js';
import {sampleActor} from './core.mjs';
export function inspectGLB(buffer){
  if(!(buffer instanceof ArrayBuffer)||buffer.byteLength<20||buffer.byteLength>50*1024**2)throw new Error('GLB大小需在20字节～50MB之间');const v=new DataView(buffer);if(v.getUint32(0,true)!==0x46546c67||v.getUint32(4,true)!==2||v.getUint32(8,true)!==buffer.byteLength)throw new Error('不是完整的GLB 2.0文件');
  let data=null,offset=12;while(offset+8<=buffer.byteLength){const size=v.getUint32(offset,true),type=v.getUint32(offset+4,true);offset+=8;if(offset+size>buffer.byteLength)throw new Error('GLB块长度错误');if(type===0x4e4f534a)data=JSON.parse(new TextDecoder().decode(buffer.slice(offset,offset+size)));offset+=size;}
  if(!data||offset!==buffer.byteLength)throw new Error('GLB缺少完整JSON块');for(const item of [...data.buffers||[],...data.images||[]])if(item.uri&&!/^data:(?:image\/(?:png|jpeg|webp)|application\/octet-stream);base64,/.test(item.uri))throw new Error('请使用内嵌纹理和缓冲区的GLB，不加载文件中声明的外部URL');
  if((data.accessors||[]).some(a=>!Number.isFinite(a.count)||a.count>2000000)||data.nodes?.length>20000)throw new Error('模型过于复杂，请先精简');return data;
}
export async function parseModel(buffer){inspectGLB(buffer);const manager=new THREE.LoadingManager();manager.setURLModifier(url=>{if(url.startsWith('data:')||url.startsWith('blob:'))return url;throw new Error('GLB包含外部资源');});const gltf=await new GLTFLoader(manager).parseAsync(buffer,'');return gltf;}
export function duplicateModel(gltf){const root=cloneRig(gltf.scene);root.traverse(o=>{if(o.geometry)o.geometry=o.geometry.clone();if(o.material)o.material=Array.isArray(o.material)?o.material.map(m=>m.clone()):o.material.clone();o.castShadow=o.receiveShadow=true;});const bounds=new THREE.Box3().setFromObject(root),center=bounds.getCenter(new THREE.Vector3());root.position.set(-center.x,-bounds.min.y,-center.z);const wrapper=new THREE.Group();wrapper.add(root);return {group:wrapper,mixer:gltf.animations?.length?new THREE.AnimationMixer(root):null,clips:gltf.animations||[]};}
export async function exportGLB(content,project){
  const clips=[],metadata=new Map();for(const child of content.children)if(child.userData.objectId)child.name=child.userData.objectId;content.traverse(o=>{metadata.set(o,o.userData);o.userData=o.userData.objectId?{objectId:o.userData.objectId}:o===content&&project.mapAttribution?{attribution:project.mapAttribution}:{};});
  for(const o of project.objects){
    const manual=!!o.motion?.path?.length,keys=o.keyframes||[];
    if(manual){
      // 与视频相同的30fps采样；避免旧位置关键帧与手工路径在导出中争用同一属性。
      const times=Array.from({length:Math.ceil(project.duration*30)+1},(_,i)=>Math.min(project.duration,i/30)),samples=times.map(t=>sampleActor(o,t));
      const tracks=[new THREE.VectorKeyframeTrack(`${o.id}.position`,times,samples.flatMap(s=>s.position))];
      if(o.kind==='person')tracks.push(new THREE.QuaternionKeyframeTrack(`${o.id}.quaternion`,times,samples.flatMap((s,i)=>{const k=sampleTrack(o.keyframes,times[i]);return new THREE.Quaternion().setFromEuler(new THREE.Euler((k?.rotationX??o.rotationX??0)*Math.PI/180,s.rotation*Math.PI/180,(k?.rotationZ??o.rotationZ??0)*Math.PI/180,'YXZ')).toArray();}),THREE.InterpolateDiscrete));
      clips.push(new THREE.AnimationClip(`${o.name}动线`,-1,tracks));
    }
    for(const property of ['position','scale','rotation']){
      if(manual&&(property==='position'||o.kind==='person'&&property==='rotation'))continue;
      const frames=keys.filter(k=>property==='rotation'?['rotation','rotationX','rotationZ'].some(axis=>k.value[axis]!==undefined):k.value[property]!==undefined);if(!frames.length)continue;const times=frames.map(k=>k.time);
      if(property==='rotation'){const values=frames.flatMap(k=>new THREE.Quaternion().setFromEuler(new THREE.Euler((k.value.rotationX??o.rotationX??0)*Math.PI/180,(k.value.rotation??o.rotation)*Math.PI/180,(k.value.rotationZ??o.rotationZ??0)*Math.PI/180,'YXZ')).toArray());clips.push(new THREE.AnimationClip(`${o.name}朝向`,-1,[new THREE.QuaternionKeyframeTrack(`${o.id}.quaternion`,times,values)]));}
      else clips.push(new THREE.AnimationClip(`${o.name}${property}`,-1,[new THREE.VectorKeyframeTrack(`${o.id}.${property}`,times,frames.flatMap(k=>k.value[property]))]));
    }
  }
  for(const o of project.objects){const root=content.children.find(g=>g.userData.objectId===o.id),joints=metadata.get(root)?.joints;if(!joints)continue;for(const [name,joint]of Object.entries(joints)){joint.name=`${o.id}__${name}`;const frames=(o.keyframes||[]).filter(k=>k.value.pose?.[name]);if(frames.length){const values=frames.flatMap(k=>new THREE.Quaternion().setFromEuler(new THREE.Euler(...k.value.pose[name])).toArray());clips.push(new THREE.AnimationClip(`${o.name}${name}`,-1,[new THREE.QuaternionKeyframeTrack(`${joint.name}.quaternion`,frames.map(k=>k.time),values)]));}}}
  try{const exporter=new GLTFExporter(),bytes=await exporter.parseAsync(content,{binary:true,onlyVisible:true,animations:clips,maxTextureSize:2048});return new Blob([bytes],{type:'model/gltf-binary'});}finally{for(const [o,data]of metadata)o.userData=data;}
}
