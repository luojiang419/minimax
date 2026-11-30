// 完整工作台及嵌入页共用的服务端处理入口。
const lite=globalThis.MinimaxLite;
if(lite){
  lite.saveBlob ||= async(blob,filename)=>{
    try{if(parent.MinimaxLite?.saveBlob)return parent.MinimaxLite.saveBlob(blob,filename);}catch{}
    const nonce=crypto.randomUUID();
    return new Promise((resolve,reject)=>{
      const receive=event=>{if(event.source!==parent||event.data?.type!=='lite-save-result'||event.data.nonce!==nonce)return;window.removeEventListener('message',receive);event.data.error?reject(new Error(event.data.error)):resolve(event.data.saved);};
      window.addEventListener('message',receive);parent.postMessage({type:'lite-save-file',nonce,blob,filename},'*');
    });
  };

  async function media(path,file,options={},fields={}){
    options.check?.();options.signal?.throwIfAborted();
    const body=new FormData();
    if(file)body.append('file',file,file.name||'source.mp4');
    body.append('options',JSON.stringify(fields));
    options.onStatus?.('正在使用服务器处理…');options.progress?.(0);
    const response=await fetch(lite.apiBase+'/api/lan/client/'+path,{method:'POST',body,signal:options.signal});
    if(!response.ok){const error=await response.json();throw new Error(error.detail||'服务器处理失败');}
    options.signal?.throwIfAborted();options.check?.();options.progress?.(100);
    return response;
  }
  lite.processVideo=async(file,options={})=>{
    const response=await media('transcode',file,options,options);
    return new File([await response.blob()],'reference-clip.mp4',{type:'video/mp4'});
  };
  lite.detectShots=async({file,url,duration},options={})=>{
    file ||= new File([await (await fetch(url,{signal:options.signal})).blob()],'source.mp4',{type:'video/mp4'});
    const response=await media('shots',file,options,{mode:options.mode,duration});
    options.onProgress?.(100);return response.json();
  };
  async function sceneRequest(path,payload,options={}){
    const response=await fetch(lite.apiBase+'/api/lan/client/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:options.signal});
    if(!response.ok){const error=await response.json();throw new Error(error.detail||'服务器片场处理失败');}return response;
  }
  lite.renderScene=async(payload,options={})=>(await sceneRequest('scene-render',payload,options)).blob();
  lite.runProgram=async(project,code,selectionIds,signal,story)=>(await sceneRequest('scene-program',{project,code,selectionIds,story},{signal})).json();
}
