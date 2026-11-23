import test from 'node:test';
import assert from 'node:assert/strict';
import {StatusRefresh, boundedStatus, fetchStatusJson} from '../desktop-workbench/src/status-refresh.js';

test('同源自动轮询合并，手工刷新可抢占挂起的请求', async () => {
  const status = new StatusRefresh();
  const first=status.run('node-a',request=>boundedStatus(new Promise(()=>{}),request.signal));
  assert.equal(status.run('node-a',()=>assert.fail('不应重复请求')),first);
  const rejected=assert.rejects(first,{name:'AbortError'});
  assert.equal(await status.run('node-a',async()=> 'manual',{force:true}),'manual');
  await rejected;
});

test('切换节点不受旧本机IPC阻塞，旧响应失效', async () => {
  const status = new StatusRefresh();let release,oldRequest;
  const first=status.run('local',request=>{oldRequest=request;return boundedStatus(new Promise(resolve=>{release=resolve}),request.signal);});
  await Promise.resolve();
  const rejected=assert.rejects(first,{name:'AbortError'});
  assert.equal(await status.run('remote',async()=> 'node-ready'),'node-ready');
  release('old-local-stopped');await rejected;
  assert.equal(oldRequest.current(),false);
  assert.equal(status.pending,null);
});

test('本机状态超时后仍可继续刷新', async () => {
  const status = new StatusRefresh();
  await assert.rejects(status.run('local',request=>boundedStatus(new Promise(()=>{}),request.signal,5)),{name:'TimeoutError'});
  assert.equal(await status.run('local',async()=> 'recovered'),'recovered');
});

test('状态读取禁缓存，HTTP/无效JSON异常可见且携带取消信号', async () => {
  const original=globalThis.fetch;const controller=new AbortController();let call;
  try {
    globalThis.fetch=async(url,options)=>{call={url,options};return {ok:true,json:async()=>({ready:true})};};
    assert.deepEqual(await fetchStatusJson('https://node:8443','/api/status',controller.signal),{ready:true});
    assert.equal(call.url,'https://node:8443/api/status');assert.equal(call.options.cache,'no-store');
    controller.abort();assert.equal(call.options.signal.aborted,true);
    globalThis.fetch=async()=>({ok:false,status:503,json:async()=>({detail:'node unavailable'})});
    await assert.rejects(fetchStatusJson('https://node','/api/status'),/node unavailable/);
    globalThis.fetch=async()=>({ok:true,json:async()=>{throw new SyntaxError()}});
    await assert.rejects(fetchStatusJson('https://node','/api/status'),/无效 JSON/);
  } finally {globalThis.fetch=original;}
});

test('浏览器超时提示中文，来源切换取消仍保持 AbortError', async () => {
  const original=globalThis.fetch;
  try {
    globalThis.fetch=async()=>{throw new DOMException('signal timed out','TimeoutError');};
    await assert.rejects(fetchStatusJson('http://localhost','/api/status'),/状态读取超时/);
    globalThis.fetch=async()=>{throw new DOMException('aborted','AbortError');};
    await assert.rejects(fetchStatusJson('http://localhost','/api/status'),{name:'AbortError'});
  } finally {globalThis.fetch=original;}
});
