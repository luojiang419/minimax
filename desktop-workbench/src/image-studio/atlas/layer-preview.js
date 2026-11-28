/* 原尺寸补丁纹理只上传一次；透明度和顺序通过浏览器本地合成实时预览。 */
(()=>{
  'use strict';
  window.createAtlasLayerPreview=art=>{
    const canvas=document.createElement('canvas');canvas.className='atlas-layer-preview';canvas.id='atlasLayerPreview';canvas.hidden=true;art.append(canvas);
    let gl=null,ctx=null,program=null,position=null,uv=null,opacity=null,buffer=null,mode='unavailable';
    let signature='',epoch=0,frame=0,draws=0,ready=false,current=[],drawn=null,base=null,patches=new Map(),assets=new Map();
    const textures=new Set();
    try{
      gl=canvas.getContext('webgl',{alpha:false,antialias:false,depth:false,stencil:false,preserveDrawingBuffer:true});
      if(gl){
        const shader=(type,source)=>{const item=gl.createShader(type);gl.shaderSource(item,source);gl.compileShader(item);if(!gl.getShaderParameter(item,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(item));return item;};
        const vertex=shader(gl.VERTEX_SHADER,'attribute vec2 position;attribute vec2 uv;varying vec2 tex;void main(){tex=uv;gl_Position=vec4(position,0.,1.);}');
        const fragment=shader(gl.FRAGMENT_SHADER,'precision mediump float;varying vec2 tex;uniform sampler2D picture;uniform float opacity;void main(){vec4 c=texture2D(picture,tex);gl_FragColor=vec4(c.rgb,c.a*opacity);}');
        program=gl.createProgram();gl.attachShader(program,vertex);gl.attachShader(program,fragment);gl.linkProgram(program);gl.deleteShader(vertex);gl.deleteShader(fragment);
        if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
        position=gl.getAttribLocation(program,'position');uv=gl.getAttribLocation(program,'uv');opacity=gl.getUniformLocation(program,'opacity');buffer=gl.createBuffer();
        gl.useProgram(program);gl.uniform1i(gl.getUniformLocation(program,'picture'),0);gl.enable(gl.BLEND);gl.blendFuncSeparate(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA,gl.ONE,gl.ONE_MINUS_SRC_ALPHA);mode='webgl';
      }else{ctx=canvas.getContext('2d');if(ctx)mode='canvas2d';}
    }catch{gl=null;mode='unavailable';}
    function clearAssets(){for(const texture of textures)gl?.deleteTexture(texture);textures.clear();assets.clear();patches.clear();base=null;}
    function reset(){epoch++;signature='';ready=false;drawn=null;canvas.hidden=true;cancelAnimationFrame(frame);frame=0;clearAssets();}
    async function asset(url,token){
      if(assets.has(url))return assets.get(url);
      const promise=(async()=>{
        const image=new Image();image.crossOrigin='use-credentials';image.src=url;await image.decode();if(token!==epoch)throw Error('预览已切换');
        if(!gl)return image;
        const maximum=gl.getParameter(gl.MAX_TEXTURE_SIZE);let source=image;
        if(image.width>maximum||image.height>maximum){source=document.createElement('canvas');const ratio=maximum/Math.max(image.width,image.height);source.width=Math.round(image.width*ratio);source.height=Math.round(image.height*ratio);source.getContext('2d').drawImage(image,0,0,source.width,source.height);}
        const texture=gl.createTexture();textures.add(texture);gl.bindTexture(gl.TEXTURE_2D,texture);
        gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);return texture;
      })();assets.set(url,promise);return promise;
    }
    function quad(picture,box,alpha){
      if(ctx){ctx.globalAlpha=alpha;ctx.drawImage(picture,...box);return;}
      const [x,y,w,h]=box,l=x/canvas.width*2-1,r=(x+w)/canvas.width*2-1,t=1-y/canvas.height*2,b=1-(y+h)/canvas.height*2;
      gl.bindTexture(gl.TEXTURE_2D,picture);gl.uniform1f(opacity,alpha);gl.bindBuffer(gl.ARRAY_BUFFER,buffer);
      gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([l,t,0,0,l,b,0,1,r,t,1,0,r,b,1,1]),gl.STREAM_DRAW);
      gl.enableVertexAttribArray(position);gl.enableVertexAttribArray(uv);gl.vertexAttribPointer(position,2,gl.FLOAT,false,16,0);gl.vertexAttribPointer(uv,2,gl.FLOAT,false,16,8);gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
    }
    function draw(){
      frame=0;if(!ready)return;
      let region=[0,0,canvas.width,canvas.height];
      if(drawn&&drawn.map(c=>c.slot_id).join()===current.map(c=>c.slot_id).join()){
        const changed=current.filter((c,i)=>c.visible!==drawn[i].visible||c.opacity!==drawn[i].opacity).map(c=>patches.get(c.slot_id)?.context).filter(Boolean);
        if(!changed.length)return;
        const x=Math.max(0,Math.min(...changed.map(c=>c[0]))),y=Math.max(0,Math.min(...changed.map(c=>c[1])));
        region=[x,y,Math.min(canvas.width,Math.max(...changed.map(c=>c[0]+c[2])))-x,Math.min(canvas.height,Math.max(...changed.map(c=>c[1]+c[3])))-y];
      }
      // 保留未变化像素；调透明度只重绘目标范围及与它相交的图层。
      const [x,y,w,h]=region;
      if(gl){gl.useProgram(program);gl.viewport(0,0,canvas.width,canvas.height);gl.enable(gl.SCISSOR_TEST);gl.scissor(x,canvas.height-y-h,w,h);gl.clearColor(0,0,0,1);gl.clear(gl.COLOR_BUFFER_BIT);}
      else{ctx.save();ctx.beginPath();ctx.rect(x,y,w,h);ctx.clip();ctx.clearRect(0,0,canvas.width,canvas.height);}
      quad(base,[0,0,canvas.width,canvas.height],1);
      for(const config of current){const patch=patches.get(config.slot_id);if(patch&&config.visible&&config.opacity>0){const [px,py,pw,ph]=patch.context;if(px<x+w&&py<y+h&&px+pw>x&&py+ph>y)quad(patch.picture,patch.context,config.opacity/100);}}
      if(gl)gl.disable(gl.SCISSOR_TEST);else ctx.restore();drawn=current;
      canvas.hidden=false;draws++;
    }
    function paint(configs){current=configs.map(c=>({...c}));if(ready&&!frame)frame=requestAnimationFrame(draw);}
    async function update(doc,state,configs){
      paint(configs);
      const entries=Object.entries(state.layer_previews||{}),next=JSON.stringify([doc.document_id,doc.base_url,doc.width,doc.height,entries]);
      if(next===signature)return;
      reset();signature=next;if(mode==='unavailable'||!entries.length)return;
      const token=epoch;
      try{
        const loaded=await Promise.all([asset(doc.base_url,token),...entries.map(async([sid,patch])=>[sid,{picture:await asset(patch.url,token),context:patch.context}])]);
        if(token!==epoch)return;
        canvas.width=doc.width;canvas.height=doc.height;base=loaded[0];patches=new Map(loaded.slice(1));ready=true;paint(current);
      }catch{if(token===epoch){reset();canvas.dataset.failed='true';}}
    }
    canvas.addEventListener('webglcontextlost',event=>{event.preventDefault();reset();mode='unavailable';});
    return {update,paint,reset,snapshot:()=>({mode,ready,draws,signature})};
  };
})();
