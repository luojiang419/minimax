import test from 'node:test';
import assert from 'node:assert/strict';
import {fetchApiResource} from '../desktop-workbench/src/generation-service.js';

const first='http://127.0.0.1:47231',second='http://127.0.0.1:47232';

for(const [method,mode,nextMode,retries] of [
  ['GET','local','local',1], ['POST','local','local',0],
  ['GET','node','node',0], ['GET','local','node',0],
])test(`${method} ${mode} → ${nextMode}: 自动重试 ${retries} 次`,async()=>{
  const previousWindow=globalThis.window,previousFetch=globalThis.fetch;
  const listeners=new Set(),attempts=[],applied=[],discoveries=[];
  const parent={postMessage(message){
    discoveries.push(message);
    const endpoint=discoveries.length>1&&message.force?{apiBase:second,endpointMode:nextMode}:{apiBase:first,endpointMode:mode};
    queueMicrotask(()=>{for(const receive of [...listeners])receive({source:parent,data:{type:'service-endpoint-result',nonce:message.nonce,...endpoint}});});
  }};
  globalThis.window={parent,addEventListener:(_,listener)=>listeners.add(listener),removeEventListener:(_,listener)=>listeners.delete(listener)};
  globalThis.fetch=async(url,options)=>{
    attempts.push([url,options.method]);
    if(url.startsWith(first))throw new TypeError('Failed to fetch');
    return new Response('{}');
  };
  try{
    const request=fetchApiResource(first,'/api/example',{method},true,endpoint=>applied.push(endpoint.apiBase));
    if(retries)assert.equal((await request).status,200);
    else await assert.rejects(request,/Failed to fetch/);
    assert.equal(attempts.length,1+retries);
    assert.equal(attempts[0][0],first+'/api/example');
    if(retries){assert.equal(attempts[1][0],second+'/api/example');assert.deepEqual(applied,[first,second]);}
    assert.equal(listeners.size,0);
  }finally{globalThis.window=previousWindow;globalThis.fetch=previousFetch;}
});
