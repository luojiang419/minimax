import * as THREE from '/static/vendor/js/three-0.160.0.module.js';
import {cameraSlots,cameraEnabled} from './camera-track.mjs';
import {optics} from './camera-optics.mjs';
import {DepthOfField} from './depth-of-field.mjs';

const dispose=group=>{const geometries=new Set(),materials=new Set(),textures=new Set();group.traverse(o=>{if(o.geometry)geometries.add(o.geometry);for(const m of Array.isArray(o.material)?o.material:[o.material])if(m){materials.add(m);if(m.map)textures.add(m.map);}});geometries.forEach(g=>g.dispose());materials.forEach(m=>m.dispose());textures.forEach(t=>t.dispose());};
export class CameraRigs{
  constructor(){this.root=new THREE.Group();this.root.name='camera-position-markers';this.rigs=new Map();}
  rebuild(project){
    dispose(this.root);this.root.clear();this.rigs.clear();
    for(const {shot,index}of cameraSlots(project)){
      if(!cameraEnabled(project,shot.id))continue;
      const group=new THREE.Group(),body=new THREE.MeshBasicMaterial({color:'#526b79',toneMapped:false}),dark=new THREE.MeshBasicMaterial({color:'#263139',toneMapped:false});
      const add=(geometry,material,position)=>{const mesh=new THREE.Mesh(geometry,material);mesh.position.fromArray(position);mesh.userData.cameraId=shot.id;group.add(mesh);return mesh;};
      add(new THREE.BoxGeometry(.66,.42,.75),body,[0,0,0]);const lens=add(new THREE.CylinderGeometry(.19,.25,.42,14),dark,[0,0,.54]);lens.rotation.x=Math.PI/2;
      for(const x of [-.22,.22]){const reel=add(new THREE.CylinderGeometry(.23,.23,.12,18),body,[x,.38,0]);reel.rotation.x=Math.PI/2;}
      for(const x of [-.38,.38]){const leg=add(new THREE.BoxGeometry(.045,.65,.045),dark,[x/2,-.48,0]);leg.rotation.z=x;}
      const canvas=document.createElement('canvas');canvas.width=256;canvas.height=40;const ctx=canvas.getContext('2d');ctx.fillStyle='rgba(27,33,38,.85)';ctx.fillRect(0,0,256,40);ctx.font='26px Microsoft YaHei,sans-serif';ctx.fillStyle='#fff';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(`摄影机 ${index+1}`,128,20,240);
      const label=new THREE.Sprite(new THREE.SpriteMaterial({map:new THREE.CanvasTexture(canvas),depthTest:false,depthWrite:false,toneMapped:false}));label.position.y=.95;label.scale.set(2,.325,1);label.userData.cameraId=shot.id;group.add(label);
      const frustum=new THREE.LineSegments(new THREE.BufferGeometry(),new THREE.LineBasicMaterial({color:'#6b97ac',transparent:true,opacity:.42,depthWrite:false,toneMapped:false}));group.add(frustum);this.root.add(group);this.rigs.set(shot.id,{group,body,frustum,label,shot});
    }
  }
  update({time=0,sample,visible=true,activeId='',observer,height=720,aspect=16/9}){
    this.root.visible=visible;if(!visible)return;
    for(const [id,rig]of this.rigs){const result=sample(id);if(!result)continue;const view=result.view;rig.group.position.fromArray(view.position);rig.group.lookAt(new THREE.Vector3(...view.target));rig.group.visible=!observer||observer.position.distanceTo(rig.group.position)>.75;rig.body.color.set(id===activeId?'#d7a149':'#526b79');if(observer){const pixel=observer.position.distanceTo(rig.group.position)*2*Math.tan(observer.fov*Math.PI/360)/Math.max(1,height);rig.label.scale.set(pixel*112,pixel*17.5,1);rig.label.position.y=.95+pixel*8;}
      if(rig.fov!==view.fov||rig.aspect!==aspect){rig.fov=view.fov;rig.aspect=aspect;const z=2.5,h=z*Math.tan(view.fov*Math.PI/360),w=h*aspect,corners=[[-w,-h,z],[w,-h,z],[w,h,z],[-w,h,z]],points=[];for(let i=0;i<4;i++)points.push(0,0,0,...corners[i],...corners[i],...corners[(i+1)%4]);rig.frustum.geometry.dispose();rig.frustum.geometry=new THREE.BufferGeometry().setAttribute('position',new THREE.Float32BufferAttribute(points,3));}
      rig.frustum.material.opacity=id===activeId?.7:.3;
    }
  }
  pick(ray){if(!this.root.visible)return null;this.root.updateMatrixWorld(true);return ray.intersectObjects(this.root.children,true).find(hit=>hit.object.userData.cameraId&&hit.object.parent?.visible!==false)||null;}
  dispose(){dispose(this.root);this.root.clear();this.rigs.clear();}
}

// 小尺寸离屏监视器复用当前场景，不创建第二个WebGL上下文或重复加载模型。
export class CameraMonitor{
  constructor(){
    this.camera=new THREE.PerspectiveCamera(45,16/9,.01,3000);this.linear=new THREE.WebGLRenderTarget(1,1,{type:THREE.HalfFloatType});this.scene=new THREE.Scene();this.screen=new THREE.OrthographicCamera(-1,1,1,-1,0,1);
    this.material=new THREE.ShaderMaterial({toneMapped:false,depthTest:false,depthWrite:false,uniforms:{image:{value:this.linear.texture},toneMappingExposure:{value:1}},vertexShader:'varying vec2 screenUV;void main(){screenUV=uv;gl_Position=vec4(position.xy,0.,1.);}',fragmentShader:'varying vec2 screenUV;uniform sampler2D image;\n#include <tonemapping_pars_fragment>\nvoid main(){gl_FragColor=sRGBTransferOETF(vec4(ACESFilmicToneMapping(texture2D(image,screenUV).rgb),1.));}'});
    this.quad=new THREE.Mesh(new THREE.PlaneGeometry(2,2),this.material);this.scene.add(this.quad);this.focusById=new Map();this.savedViewport=new THREE.Vector4();this.savedScissor=new THREE.Vector4();
  }
  render(renderer,scene,helpers,meshes,view,id,canvas,width=216,height=122){
    if(this.linear.width!==width||this.linear.height!==height){this.linear.setSize(width,height);canvas.width=width;canvas.height=height;}
    this.camera.position.fromArray(view.position);this.camera.fov=view.fov;this.camera.aspect=width/height;this.camera.far=Math.max(3000,this.camera.position.length()+4000);this.camera.updateProjectionMatrix();this.camera.lookAt(new THREE.Vector3(...view.target));this.camera.updateMatrixWorld(true);
    const settings=optics(view);let focus=settings.focusDistance;
    if(settings.focusTarget){const key=id+':'+settings.focusTarget;focus=this.focusById.get(key)??focus;const model=meshes.get(settings.focusTarget);if(model?.visible){model.updateWorldMatrix(true,true);const box=new THREE.Box3().setFromObject(model),frustum=new THREE.Frustum().setFromProjectionMatrix(new THREE.Matrix4().multiplyMatrices(this.camera.projectionMatrix,this.camera.matrixWorldInverse));if(!box.isEmpty()&&frustum.intersectsBox(box)){const center=box.getCenter(new THREE.Vector3()).applyMatrix4(this.camera.matrixWorldInverse);if(-center.z>.01){focus=-center.z;this.focusById.set(key,focus);}}}}
    const target=renderer.getRenderTarget(),helpersVisible=helpers.visible,scissorTest=renderer.getScissorTest(),shadowAutoUpdate=renderer.shadowMap.autoUpdate;
    renderer.getViewport(this.savedViewport);renderer.getScissor(this.savedScissor);
    try{helpers.visible=false;renderer.shadowMap.autoUpdate=false;renderer.setRenderTarget(this.linear);if(settings.dof){this.depth??=new DepthOfField();this.depth.render(renderer,scene,this.camera,settings,focus);}else renderer.render(scene,this.camera);this.material.uniforms.toneMappingExposure.value=renderer.toneMappingExposure;
      // 在主视口正式绘制前，借用画布左上小区域做色调映射与直接拷贝。
      // drawImage交给浏览器传输，避免readPixels同步回读和CPU逐行翻转。
      const source=renderer.domElement,ratio=renderer.getPixelRatio(),scale=Math.min(1,source.width/width,source.height/height),w=Math.max(1,Math.floor(width*scale)),h=Math.max(1,Math.floor(height*scale));
      renderer.setRenderTarget(null);renderer.setViewport(0,(source.height-h)/ratio,w/ratio,h/ratio);renderer.setScissor(0,(source.height-h)/ratio,w/ratio,h/ratio);renderer.setScissorTest(true);renderer.render(this.scene,this.screen);
      canvas.getContext('2d').drawImage(source,0,0,w,h,0,0,width,height);
    }finally{helpers.visible=helpersVisible;renderer.shadowMap.autoUpdate=shadowAutoUpdate;renderer.setRenderTarget(target);renderer.setViewport(this.savedViewport);renderer.setScissor(this.savedScissor);renderer.setScissorTest(scissorTest);}
    this.lastView=structuredClone(view);this.lastCameraId=id;this.lastFocus=focus;
  }
  dispose(){this.depth?.dispose();this.linear.dispose();this.quad.geometry.dispose();this.material.dispose();this.focusById.clear();}
}
