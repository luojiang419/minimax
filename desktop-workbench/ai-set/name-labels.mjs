import * as THREE from '/static/vendor/js/three-0.160.0.module.js';

// 名称是用户主动开启的参考标记：跟随模型，并保留在PNG和视频中。
export class NameLabels{
  constructor(){this.root=new THREE.Group();this.root.name='object-name-labels';this.items=new Map();this.box=new THREE.Box3();this.center=new THREE.Vector3();}
  clear(){for(const {sprite}of this.items.values()){sprite.material.map.dispose();sprite.material.dispose();}this.root.clear();this.items.clear();}
  rebuild(project){
    this.clear();for(const o of project.objects){if(!o.showName)continue;
      const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');ctx.font='600 42px "Microsoft YaHei",sans-serif';
      let text=o.name||'未命名';const characters=[...text];while(ctx.measureText(text).width>940&&characters.length>1){characters.pop();text=characters.join('')+'…';}
      canvas.width=Math.max(112,Math.ceil(ctx.measureText(text).width)+48);canvas.height=84;ctx.font='600 42px "Microsoft YaHei",sans-serif';ctx.fillStyle='#26343bed';ctx.beginPath();ctx.roundRect(1,1,canvas.width-2,82,13);ctx.fill();ctx.strokeStyle='#e8f0f499';ctx.lineWidth=2;ctx.stroke();ctx.fillStyle='#fff';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(text,canvas.width/2,43);
      const texture=new THREE.CanvasTexture(canvas);texture.colorSpace=THREE.SRGBColorSpace;const sprite=new THREE.Sprite(new THREE.SpriteMaterial({map:texture,transparent:true,depthTest:false,depthWrite:false,toneMapped:false,fog:false}));sprite.renderOrder=100;sprite.userData.labelText=o.name;sprite.center.set(.5,0);this.root.add(sprite);this.items.set(o.id,{sprite,aspect:canvas.width/canvas.height});
    }
  }
  update(meshes,camera,size){
    camera.updateMatrixWorld();for(const [id,{sprite,aspect}]of this.items){const model=meshes.get(id);sprite.visible=!!model?.visible;if(!sprite.visible)continue;
      this.box.setFromObject(model);if(this.box.isEmpty()){sprite.visible=false;continue;}this.box.getCenter(this.center);sprite.position.set(this.center.x,this.box.max.y+Math.max(.12,(this.box.max.y-this.box.min.y)*.06),this.center.z);
      const depth=-this.center.copy(sprite.position).applyMatrix4(camera.matrixWorldInverse).z;sprite.visible=depth>camera.near;if(!sprite.visible)continue;const height=2*depth*Math.tan(THREE.MathUtils.degToRad(camera.fov/2))*28/Math.max(1,size.y);sprite.scale.set(height*aspect,height,1);
    }
  }
  dispose(){this.clear();}
}
