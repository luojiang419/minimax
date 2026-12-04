import test from 'node:test';
import assert from 'node:assert/strict';
import {cloudTaskVisible,workVisible} from '../desktop-workbench/src/cloud-scope.js';
test('账号任务、个人 Key 和归属未知的历史严格分离',()=>{
 const scope={ownerId:'alice',engine:'platform_h3',personalScope:'key-a'};
 assert(cloudTaskVisible({provider:'platform',ownerId:'alice'},scope));
 for(const task of [{provider:'platform',ownerId:'bob'},{provider:'platform'},{provider:'personal',personalScope:'key-a',localReceipt:true,ownerId:'alice'}])assert(!cloudTaskVisible(task,scope));
 assert(!workVisible({filename:'本地H3-node.mp4'},scope));
 const personal={engine:'compshare_h3',ownerId:'',personalScope:'key-a'};
 assert(cloudTaskVisible({provider:'personal',personalScope:'key-a',localReceipt:true},personal));
 assert(!cloudTaskVisible({provider:'personal',personalScope:'key-b',localReceipt:true},personal));
 assert(!cloudTaskVisible({provider:'personal',personalScope:'key-a',recovered:true},personal));
 assert(!cloudTaskVisible({provider:'personal',personalScope:'key-a',localReceipt:true,ownerId:'alice'},personal));
 assert(!workVisible({filename:'优云H3-old.mp4'},{engine:'local'}));
 assert(!workVisible({filename:'H3-20261130-234501-026-cloud-dlss5-2x.mp4'},{engine:'local'}));
 assert(workVisible({filename:'H3-20261130-234501-026.mp4'},{engine:'local'}));
});
test('切账号时丢弃旧列表和旧 401，不能刷新为另一个账号的凭据',async()=>{
 const values=new Map([['minimax-platform-user-id','alice'],['minimax-platform-access','alice-token']]);
 globalThis.sessionStorage={getItem:key=>values.get(key)||null,setItem:(key,value)=>values.set(key,value),removeItem:key=>values.delete(key)};
 globalThis.localStorage={getItem:()=>null,setItem:()=>{}};
 let release;let refresh=0;
 globalThis.window={CustomEvent:globalThis.CustomEvent,dispatchEvent(){},__TAURI__:{core:{invoke:async(name,args)=>{
  if(name==='platform_service_config')return {base_url:'https://fixture.test'};
  if(name==='platform_http'){if(args.path==='/auth/refresh')refresh++;return new Promise(resolve=>release=resolve);}
 }}}};window.parent=window;
 const {platformApi}=await import('../desktop-workbench/src/platform-api.js');
 for(const response of [{status:200,body:[{id:'alice-private'}]},{status:401,body:{detail:'登录已过期'}}]){
  values.set('minimax-platform-user-id','alice');values.set('minimax-platform-access','alice-token');
  const pending=platformApi.request('/jobs');await new Promise(setImmediate);
  values.set('minimax-platform-user-id','bob');values.set('minimax-platform-access','bob-token');values.set('minimax-platform-session-generation',crypto.randomUUID());
  release(response);await assert.rejects(pending,/登录账号已变化/);
  assert.equal(values.get('minimax-platform-access'),'bob-token');
 }
 assert.equal(refresh,0);
 const bootstrap=platformApi.bootstrap();await new Promise(setImmediate);
 values.set('minimax-platform-user-id','charlie');values.set('minimax-platform-access','charlie-token');values.set('minimax-platform-session-generation',crypto.randomUUID());
 release({status:200,body:{id:'alice'}});assert.equal(await bootstrap,null);
 assert.equal(values.get('minimax-platform-user-id'),'charlie');assert.equal(values.get('minimax-platform-access'),'charlie-token');
});
