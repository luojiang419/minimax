// 可选模型/推理运行时只下载到浏览器缓存，不进入工作台升级包。
export const SHOT_ASSETS={
  model:{name:'TransNet V2',size:31250929,sha256:'c4d54a682bace32f25136ef83ca2c9d403e8f8193775efeb995172a0d95a8e0c',
    urls:['https://huggingface.co/elya5/transnetv2/resolve/e1cfcb717af91e41ffb84b5fd851505682c576ee/transnetv2.onnx','https://hf-mirror.com/elya5/transnetv2/resolve/e1cfcb717af91e41ffb84b5fd851505682c576ee/transnetv2.onnx']},
  wasm:{name:'ONNX Runtime 1.22',size:11210254,sha256:'71aef04959c5c1b6de461b6538e2058e306610034a85aad2742d0c7fd4533fe4',
    urls:['https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/ort-wasm-simd-threaded.wasm','https://unpkg.com/onnxruntime-web@1.22.0/dist/ort-wasm-simd-threaded.wasm']},
};
const abortError=()=>new DOMException('已取消精准探测','AbortError');
export async function verifyShotAsset(buffer,spec){
  if(buffer.byteLength!==spec.size)throw new Error(`${spec.name} 文件大小不符`);
  if(!crypto.subtle)throw new Error('精准探测需要 HTTPS 或本机安全页面，以校验模型完整性');
  const hash=[...new Uint8Array(await crypto.subtle.digest('SHA-256',buffer))].map(v=>v.toString(16).padStart(2,'0')).join('');
  if(hash!==spec.sha256)throw new Error(`${spec.name} 校验失败`);
  return buffer;
}
async function assetCache(mode,key,value){
  return new Promise((resolve,reject)=>{
    const open=indexedDB.open('minimax-shot-models-v1',1);
    open.onupgradeneeded=()=>open.result.createObjectStore('assets');open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
      const db=open.result,tx=db.transaction('assets',mode==='get'?'readonly':'readwrite'),store=tx.objectStore('assets');
      const request=mode==='get'?store.get(key):mode==='put'?store.put(value,key):store.delete(key);
      let result;request.onsuccess=()=>{result=request.result;};
      tx.oncomplete=()=>{db.close();resolve(result);};tx.onerror=tx.onabort=()=>{db.close();reject(tx.error);};
    };
  });
}
export async function loadShotAsset(spec,{signal,onStatus=()=>{}}={}){
  if(signal?.aborted)throw abortError();
  try{
    const cached=await assetCache('get',spec.sha256);
    if(cached){try{return await verifyShotAsset(cached,spec);}catch{await assetCache('delete',spec.sha256);}}
  }catch{ /* 缓存不可用时仍校验下载文件，本次推理可继续。 */ }
  for(const url of spec.urls){
    const controller=new AbortController(),cancel=()=>controller.abort();signal?.addEventListener('abort',cancel,{once:true});
    const timeout=setTimeout(()=>controller.abort(),90000);
    try{
      onStatus(`下载 ${spec.name}…`);const response=await fetch(url,{signal:controller.signal});
      if(!response.ok)throw new Error(`HTTP ${response.status}`);
      let buffer;
      if(response.body){
        const reader=response.body.getReader(),chunks=[];let size=0;
        while(true){const {value,done}=await reader.read();if(done)break;size+=value.byteLength;if(size>spec.size){await reader.cancel();throw new Error('下载大小超过清单');}chunks.push(value);onStatus(`下载 ${spec.name} ${Math.floor(size/spec.size*100)}%`);}
        const bytes=new Uint8Array(size);let offset=0;for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.byteLength;}buffer=bytes.buffer;
      }else buffer=await response.arrayBuffer();
      await verifyShotAsset(buffer,spec);if(signal?.aborted)throw abortError();
      try{await assetCache('put',spec.sha256,buffer);}catch{onStatus('缓存空间不足，本次仍可精准探测');}
      return buffer;
    }catch(error){if(signal?.aborted)throw abortError();if(url===spec.urls.at(-1))throw new Error(`精准检测依赖下载失败：${error.message}。可重试或选择快速检测，未降级结果。`);}
    finally{clearTimeout(timeout);signal?.removeEventListener('abort',cancel);}
  }
}
export async function createShotModel({signal,onStatus=()=>{}}={}){
  const model=await loadShotAsset(SHOT_ASSETS.model,{signal,onStatus}),wasm=await loadShotAsset(SHOT_ASSETS.wasm,{signal,onStatus});
  if(signal?.aborted)throw abortError();
  const worker=new Worker(new URL('./shot-model-worker.js',import.meta.url),{type:'module'});
  let pending=null,closed=false,sequence=0;
  const stop=(reason)=>{closed=true;worker.terminate();if(pending){clearTimeout(pending.timer);pending.reject(reason instanceof Error?reason:abortError());pending=null;}};
  const request=(data,transfer=[],timeout=90000)=>new Promise((resolve,reject)=>{
    if(closed||signal?.aborted)return reject(abortError());
    const id=++sequence;
    pending={id,resolve,reject,timer:setTimeout(()=>stop(new Error('精准模型处理超时，请重试或使用快速检测')),timeout)};
    worker.postMessage({...data,id},transfer);
  });
  worker.onmessage=({data})=>{if(!pending||data.id!==pending.id)return;const current=pending;pending=null;clearTimeout(current.timer);data.error?current.reject(new Error(data.error)):current.resolve(data);};
  worker.onerror=error=>{if(pending){clearTimeout(pending.timer);pending.reject(new Error(error.message||'精准模型加载失败'));pending=null;}};
  signal?.addEventListener('abort',stop,{once:true});
  try{
    onStatus('初始化 TransNet V2…');
    const vendor=new URL('./shot-detection.js',import.meta.url).pathname.includes('/studio/')?'../clone-center/vendor/ort/':'./clone-center/vendor/ort/';
    const info=await request({type:'init',model,wasm,vendor:new URL(vendor,import.meta.url).href},[model,wasm]);
    return {info,async predict(frames){return request({type:'predict',frames},[frames.buffer]);},close(){signal?.removeEventListener('abort',stop);stop();}};
  }catch(error){signal?.removeEventListener('abort',stop);stop();throw error;}
}
