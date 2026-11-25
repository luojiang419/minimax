import * as THREE from '/static/vendor/js/three-0.160.0.module.js';
import {catalog,object} from './core.mjs';
import {buildObject} from './viewport.mjs';
import {terrainHeight} from './world.mjs';

// 一个离屏渲染器服务所有构件缩略图，不为每张卡片占用WebGL上下文。
export function mountConstruction(api){
  const cache=new Map();let renderer=null,drag=null,suppressClick=0,disposed=false,scheduled=false;
  const label=document.createElement('div');label.className='construction-drag-label';label.hidden=true;document.body.append(label);
  const source=e=>e.target.closest('[data-construction-kind]');
  function thumbnail(kind){
    if(cache.has(kind))return cache.get(kind);
    if(!renderer){renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});renderer.setSize(160,112);renderer.setPixelRatio(1);renderer.outputColorSpace=THREE.SRGBColorSpace;}
    const scene=new THREE.Scene(),mesh=buildObject(object(kind),false);scene.add(mesh,new THREE.HemisphereLight('#ffffff','#8a8072',2.6));
    const sun=new THREE.DirectionalLight('#fff5e8',3);sun.position.set(5,9,7);scene.add(sun);
    const bounds=new THREE.Box3().setFromObject(mesh),center=bounds.getCenter(new THREE.Vector3()),size=bounds.getSize(new THREE.Vector3());
    const radius=Math.max(.2,size.length()/2),camera=new THREE.OrthographicCamera(-1,1,1,-1,.01,2000);camera.position.copy(center).add(new THREE.Vector3(1,.8,1.2).normalize().multiplyScalar(radius*4));camera.lookAt(center);camera.updateMatrixWorld();const projected=bounds.clone().applyMatrix4(camera.matrixWorldInverse).getSize(new THREE.Vector3()),width=Math.max(projected.x,projected.y*160/112)*1.15,height=width*112/160;camera.left=-width/2;camera.right=width/2;camera.top=height/2;camera.bottom=-height/2;camera.updateProjectionMatrix();
    renderer.render(scene,camera);const url=renderer.domElement.toDataURL('image/png');api.viewport.disposeGroup(mesh);cache.set(kind,url);return url;
  }
  function refresh(){if(scheduled||disposed)return;scheduled=true;requestAnimationFrame(()=>{scheduled=false;if(disposed)return;const images=[...document.querySelectorAll('img[data-kind-preview]')].filter(e=>!e.getAttribute('src'));let uncached=0;for(const img of images){const kind=img.dataset.kindPreview;if(!catalog[kind]||kind==='model')continue;if(!cache.has(kind)&&uncached++>=3){refresh();break;}try{img.src=thumbnail(kind);}catch{img.remove();}}});}
  function point(e){const canvas=api.viewport.renderer.domElement,r=canvas.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)return null;
    // 顶部工具、AI面板等覆盖区域不是放置目标。
    const hit=document.elementFromPoint(e.clientX,e.clientY);if(hit!==canvas)return null;
    const p=api.viewport.point(e);if(!p||!Number.isFinite(p.x+p.y+p.z)||Math.abs(p.x)>1999||Math.abs(p.z)>1999)return null;
    const x=Math.round(p.x*2)/2,z=Math.round(p.z*2)/2;return [x,terrainHeight(api.project().terrain,x,z),z];
  }
  function cancel(){const old=drag;drag=null;label.hidden=true;api.viewport.clearPlacementPreview();if(old?.button.hasPointerCapture?.(old.pointerId))old.button.releasePointerCapture(old.pointerId);document.body.classList.remove('construction-dragging');}
  function down(e){const button=source(e);if(!button||e.button!==0||!catalog[button.dataset.constructionKind]||button.dataset.constructionKind==='model')return;try{api.assertEditable();}catch(error){api.status(error.message,true);return;}drag={button,kind:button.dataset.constructionKind,x:e.clientX,y:e.clientY,pointerId:e.pointerId,moved:false,position:null};}
  function move(e){if(!drag||e.pointerId!==drag.pointerId)return;if(!drag.moved&&Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<6)return;
    e.preventDefault();if(!drag.moved){drag.moved=true;api.editCameraView();drag.button.setPointerCapture(e.pointerId);document.body.classList.add('construction-dragging');}
    drag.position=point(e);api.viewport.previewPlacement(drag.kind,drag.position);label.hidden=false;label.textContent=`${catalog[drag.kind][0]} · ${drag.position?'松手放置':'移入三维操作区'}`;label.style.left=`${Math.min(innerWidth-180,e.clientX+14)}px`;label.style.top=`${e.clientY+14}px`;
  }
  function up(e){if(!drag||e.pointerId!==drag.pointerId)return;const current=drag;if(current.moved){e.preventDefault();suppressClick=performance.now()+400;current.position=point(e);}cancel();if(current.moved&&current.position){try{api.drop(current.kind,current.position);}catch(error){api.status(error.message,true);}}}
  function click(e){if(source(e)&&performance.now()<suppressClick){e.preventDefault();e.stopImmediatePropagation();}}
  function key(e){if(e.key==='Escape'&&drag?.moved){e.preventDefault();e.stopImmediatePropagation();suppressClick=performance.now()+400;cancel();}}
  function lost(e){if(drag?.pointerId===e.pointerId)cancel();}
  function nativeDrag(e){if(source(e))e.preventDefault();}
  document.addEventListener('pointerdown',down);document.addEventListener('pointermove',move,{passive:false});document.addEventListener('pointerup',up);document.addEventListener('pointercancel',cancel);document.addEventListener('lostpointercapture',lost);document.addEventListener('click',click,true);document.addEventListener('keydown',key,true);document.addEventListener('dragstart',nativeDrag);
  return {refresh,dispose(){disposed=true;cancel();renderer?.dispose();renderer?.forceContextLoss();label.remove();document.removeEventListener('pointerdown',down);document.removeEventListener('pointermove',move);document.removeEventListener('pointerup',up);document.removeEventListener('pointercancel',cancel);document.removeEventListener('lostpointercapture',lost);document.removeEventListener('click',click,true);document.removeEventListener('keydown',key,true);document.removeEventListener('dragstart',nativeDrag);}};
}
