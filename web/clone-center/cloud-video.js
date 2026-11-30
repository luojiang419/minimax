import {readNativeMaterial} from './native-materials.js';

// 原视频和解码帧只留在用户设备，Worker避免转码阻塞创作界面。
export async function transcodeCloudVideo(file,{start=0,end,progress=()=>{},check=()=>{},signal,maxBytes=40*1024*1024}={}){
  if(globalThis.MinimaxLite?.processVideo)return globalThis.MinimaxLite.processVideo(file,{start,end,progress,check,signal,maxBytes});
  if(!globalThis.Worker||!globalThis.VideoEncoder||!globalThis.isSecureContext)
    throw new Error('当前浏览器不支持本机视频裁切转码，请通过 HTTPS 使用最新版 Chrome 或 Edge');
  check();
  const report=detail=>window.dispatchEvent(new CustomEvent('cloud-video-progress',{detail}));
  if(end==null){
    const {Input,BlobSource,ALL_FORMATS}=await import('./vendor/mediabunny.js');
    const input=new Input({source:new BlobSource(file),formats:ALL_FORMATS});
    try{end=await input.computeDuration();}finally{input.dispose();}
  }
  check();
  return new Promise((resolve,reject)=>{
    const worker=new Worker(new URL('./browser-clip-worker.js',import.meta.url),{type:'module'});
    let timer,settled=false;
    const finish=(error,result)=>{if(settled)return;settled=true;clearInterval(timer);signal?.removeEventListener('abort',abort);worker.terminate();report({phase:error?'failed':'done',message:error?.message});error?reject(error):resolve(result);};
    const abort=()=>finish(new DOMException('浏览器转码已取消','AbortError'));
    const verify=()=>{try{check();if(signal?.aborted)abort();}catch(error){finish(error);}};
    worker.onerror=event=>finish(new Error(event.message||'浏览器转码组件加载失败，请刷新网页后重试'));
    worker.onmessage=({data})=>{
      verify();if(settled)return;
      if(data.error)return finish(new Error(data.error));
      if(data.file)return finish(null,data.file);
      if(Number.isFinite(data.progress))try{progress(data.progress);report({phase:'running',percent:data.progress});}catch(error){finish(error);}
    };
    signal?.addEventListener('abort',abort,{once:true});timer=setInterval(verify,250);verify();
    if(!settled){report({phase:'running',percent:0});worker.postMessage({file,start,end,options:{format:'auto',maxDimension:1280,frameRate:30,maxBytes}});}
  });
}

export async function prepareCloudReferenceVideo(id,start,end,options={}){
  options.check?.();
  const asset=await readNativeMaterial(id,'video');
  options.check?.();
  return transcodeCloudVideo(asset.file,{...options,start,end});
}
