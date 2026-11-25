import * as THREE from '/static/vendor/js/three-0.160.0.module.js';
import {fovToFocal} from './camera-optics.mjs';

// 只在开启景深时分配离屏缓冲；预览、PNG、MP4共用同一物理弥散圈采样。
export class DepthOfField{
  constructor(){
    this.target=new THREE.WebGLRenderTarget(1,1,{depthTexture:new THREE.DepthTexture(1,1),type:THREE.HalfFloatType});
    this.scene=new THREE.Scene();this.camera=new THREE.OrthographicCamera(-1,1,1,-1,0,1);
    this.material=new THREE.ShaderMaterial({depthTest:false,depthWrite:false,toneMapped:true,uniforms:{colorMap:{value:this.target.texture},depthMap:{value:this.target.depthTexture},size:{value:new THREE.Vector2()},near:{value:.01},far:{value:3000},focus:{value:10},focal:{value:50},aperture:{value:2.8}},
      vertexShader:'varying vec2 uvScreen;void main(){uvScreen=uv;gl_Position=vec4(position.xy,0.,1.);}',
      fragmentShader:`
        varying vec2 uvScreen;
        uniform sampler2D colorMap,depthMap;
        uniform vec2 size;
        uniform float near,far,focus,focal,aperture;
        float distanceAt(vec2 uv){float d=texture2D(depthMap,uv).x;return near*far/(far-d*(far-near));}
        float radius(float z){float s=max(focus*1000.,focal+1.);return clamp(abs(focal*focal*(z*1000.-s)/(aperture*z*1000.*(s-focal)))*size.y/48.,0.,24.);}
        void main(){
          float z=distanceAt(uvScreen),r=radius(z);
          vec3 color=texture2D(colorMap,uvScreen).rgb;float weight=1.;
          for(int i=0;i<40;i++){
            float a=float(i)*2.39996323,ring=sqrt((float(i)+.5)/40.);
            vec2 uv=clamp(uvScreen+vec2(cos(a),sin(a))*ring*r/size,vec2(0.),vec2(1.));
            float sampleZ=distanceAt(uv);
            // 保持清晰主体轮廓，避免远景颜色泄漏到前景。
            float w=sampleZ>=z*.98?1.:smoothstep(r*ring-1.,r*ring+1.,radius(sampleZ));
            color+=texture2D(colorMap,uv).rgb*w;weight+=w;
          }
          gl_FragColor=vec4(color/weight,1.);
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
        }`});
    this.quad=new THREE.Mesh(new THREE.PlaneGeometry(2,2),this.material);this.scene.add(this.quad);
  }
  render(renderer,scene,camera,optics,focus){
    const current=renderer.getRenderTarget(),size=current?new THREE.Vector2(current.width,current.height):renderer.getDrawingBufferSize(new THREE.Vector2());if(this.target.width!==size.x||this.target.height!==size.y)this.target.setSize(size.x,size.y);
    const u=this.material.uniforms;u.size.value.copy(size);u.near.value=camera.near;u.far.value=camera.far;u.focus.value=focus;u.focal.value=fovToFocal(camera.fov);u.aperture.value=optics.aperture;
    const before=renderer.getRenderTarget();
    try{renderer.setRenderTarget(this.target);renderer.render(scene,camera);renderer.setRenderTarget(before);renderer.render(this.scene,this.camera);}
    finally{renderer.setRenderTarget(before);}
  }
  dispose(){this.target.dispose();this.target.depthTexture.dispose();this.quad.geometry.dispose();this.material.dispose();}
}
