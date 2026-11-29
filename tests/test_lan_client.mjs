import test from 'node:test';
import assert from 'node:assert/strict';
import {lanMyWorks,lanAssistantProviders,lanAssistantCommand,connectedLan,assertLanTarget} from '../desktop-workbench/src/lan-client.js';
import {RemoteTaskArchive,ResultSaveQueue} from '../desktop-workbench/src/remote-tasks.js';

test('连接后仅提供服务器助手，不读取本地模型或允许本地管理',async()=>{
  globalThis.window={MinimaxLan:{server:{device_name:'服务器 A'},assistant:{enabled:true}}};
  const providers=lanAssistantProviders('http://127.0.0.1:7860');
  assert.equal(providers.length,1);assert.equal(providers[0].serverManaged,true);
  await assert.rejects(lanAssistantCommand('http://unused','local_assistant'),/本地 AI 助手不可选/);
  window.MinimaxLan=null;
  assert.equal(lanAssistantProviders('http://127.0.0.1:7860'),null);
});

test('我的作品合并服务器与连接前本机作品，去重后统一排序分页',async()=>{
  const api=async path=>path.startsWith('/api/lan/local/works')?{items:[{id:'local',filename:'local.mp4',created_at:4,clientLocalPath:'D:/saved/local.mp4'}]}
    :{items:[{id:'remote',filename:'remote.mp4',created_at:3}],total:1};
  const invoke=async()=>({items:[{id:'native-copy',filename:'local.mp4',created_at:4,localPath:'D:/saved/local.mp4'},
    {id:'before-connect',filename:'old.mp4',created_at:1,localPath:'D:/saved/old.mp4'}],total:2});
  const params=new URLSearchParams({offset:0,limit:2,order:'desc',media_type:'all'});
  let page=await lanMyWorks(params,{api,invoke});
  assert.equal(page.total,3);assert.deepEqual(page.items.map(item=>item.id),['local','remote']);
  assert.equal(page.items[0].clientLocal,true);
  params.set('offset',2);page=await lanMyWorks(params,{api,invoke});
  assert.equal(page.items[0].id,'before-connect');assert.equal(page.items[0].clientLocalPath,'D:/saved/old.mp4');
});

test('已落盘但云端清理未确认时保留本地作品，后续继续确认并保持下载路径',async()=>{
  const data=new Map();globalThis.localStorage={getItem:key=>data.get(key)||null,setItem:(key,value)=>data.set(key,value)};
  let calls=0;
  const queue=new ResultSaveQueue(1);
  const invoke=async(command,args)=>command==='archive_node_work'?{...args.task,localPath:'D:/internal/file.mp4',downloadPath:'E:/saved/file.mp4',remoteCleanupPending:++calls===1,remoteCleaned:calls>1,remoteCleanupError:'等待确认'}:args.task;
  const archive=new RemoteTaskArchive(invoke,async()=>({items:[]}),()=>{},queue);
  await archive.remember('http://node','video',{id:'one',status:'done',output:'/outputs/one.mp4'});
  await new Promise(resolve=>setTimeout(resolve,20));
  assert.equal(archive.rows()[0].localPath,'D:/internal/file.mp4');assert.equal(archive.rows()[0].remoteCleanupPending,true);
  queue.retry.clear();await archive.sync();await new Promise(resolve=>setTimeout(resolve,20));
  assert.equal(calls,2);assert.equal(archive.rows()[0].downloadPath,'E:/saved/file.mp4');
  assert.equal(archive.rows()[0].remoteCleaned,true);
});

test('跨域嵌入页不直接读取父窗口；服务端变化时阻止向错误设备提交',async()=>{
  const previousFetch=globalThis.fetch;
  globalThis.window={MinimaxLan:null,parent:new Proxy({},{get(){throw new Error('cross origin');}})};
  assert.equal(connectedLan(),null);
  window.MinimaxLan={server:{device_id:'A'}};
  globalThis.fetch=async()=>({ok:true,json:async()=>({server:{device_id:'B'}})});
  await assert.rejects(assertLanTarget('A','http://local'),/服务器连接已变化/);
  globalThis.fetch=previousFetch;
  window.MinimaxLan=null;
});

test('本机调度服务的旧归档来源不复制或清理新共享作品，其他节点继续同步',async()=>{
  const data=new Map();globalThis.localStorage={getItem:key=>data.get(key)||null,setItem:(key,value)=>data.set(key,value)};
  const calls=[];
  const archive=new RemoteTaskArchive(async(_command,args)=>args.task,async(base,path)=>{
    calls.push([base,path]);return path==='/api/lan/info'?{device_id:base==='http://self'?'self-id':'remote-id'}:{items:[]};
  });
  await archive.watch('http://self');await archive.watch('http://remote');
  await archive.sync({selfDeviceId:'self-id'});
  assert.deepEqual(calls.filter(([base])=>base==='http://self').map(([,path])=>path),['/api/lan/info']);
  assert(calls.some(([base,path])=>base==='http://remote'&&path==='/api/jobs'));
});
