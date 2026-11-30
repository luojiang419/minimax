import test from 'node:test';
import assert from 'node:assert/strict';
import {createNativeLanBridge} from '../desktop-workbench/src/lan-native.js';

test('免Python客户机的服务检查和只读配置经原生转发，不触发本机安装启动',async()=>{
  globalThis.window={};
  const calls=[],requests=[];
  const native=async name=>{calls.push(name);return name==='lan_client_state'
    ?{native_client:true,server:{device_id:'server'}}:{web_url:'http://native-gateway',native_client:true};};
  const bridge=createNativeLanBridge(native,{fetcher:async(url,options)=>{
    requests.push([url,JSON.parse(options.body)]);return {ok:true,json:async()=>({ready:true})};
  }});
  await bridge.ready;
  for(const name of ['service_status','service_endpoint','start_aux_service','service_runtime_available','aux_runtime_available','workflow_center','get_upscale_settings','get_external_models','companion_integration']){
    assert(bridge.handles(name));await bridge.invoke(name,{request:{action:'state'}});
  }
  assert(calls.every(name=>['lan_client_state','lan_client_endpoint'].includes(name)));
  assert.equal(requests.length,4);assert.equal(requests[0][1].request.desktop,false);
  assert.equal(bridge.handles('local_assistant'),false);
  window.MinimaxLan={native_client:true,server:null};assert.equal(bridge.handles('start_aux_service'),false);
});

test('完整后端和浏览器保持原有入口；服务器读取错误明确回报',async()=>{
  globalThis.window={};let calls=0;
  const full=createNativeLanBridge(async()=>({native_client:false}));await full.ready;assert.equal(full.active(),false);
  const browser=createNativeLanBridge(async()=>{calls++;},{browser:true});await browser.ready;assert.equal(calls,0);
  const remote=createNativeLanBridge(async name=>name==='lan_client_state'?{native_client:true,server:{}}:{web_url:'http://native'},
    {fetcher:async()=>({ok:false,json:async()=>({detail:'服务器离线'})})});
  await remote.ready;await assert.rejects(remote.invoke('workflow_center'),/服务器离线/);
});
