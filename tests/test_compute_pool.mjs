import test from 'node:test';
import assert from 'node:assert/strict';
import {ComputePool,normalizedNodes,POOL_KEY} from '../desktop-workbench/src/compute-pool.js';
import {NODE_STORAGE_KEY} from '../desktop-workbench/src/compute-node.js';

const storage=()=>{const data=new Map();return {getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v)};};
const reply=data=>({ok:true,json:async()=>data});
function fixture(initial={}){
  const config=new Map(Object.entries(initial));
  const fetcher=async url=>{
    const u=new URL(url),value=config.get(u.origin)||{};
    if(value.offline)throw new Error('offline');
    if(u.pathname==='/api/node-info')return reply({api:'minimax-compute-node',version:1});
    if(u.pathname==='/api/status')return reply({ready:value.ready!==false,queue:{running_count:value.running||0,queued_count:value.queued||0}});
    if(u.pathname==='/api/jobs')return reply({items:value.active||[]});
    throw new Error('unexpected '+url);
  };
  const pool=new ComputePool({storage:storage(),fetcher});
  return {pool,config};
}

test('旧单节点迁移到原生多节点配置，HTTPS默认端口不改成7890',async()=>{
  const saved=storage();saved.setItem(NODE_STORAGE_KEY,'https://gpu.example');let disk;
  const pool=new ComputePool({storage:saved,persist:async nodes=>{disk=nodes;}});
  await pool.restore([]);
  assert.equal(disk[0].address,'https://gpu.example');
  assert.equal(pool.nodes[0].sequence,1);
});
test('批量规范化、去重、编辑与删除保留其余序号',async()=>{
  const {pool}=fixture();await pool.add('10.0.0.1\n10.0.0.2:7891\n10.0.0.1');
  assert.equal(pool.nodes.length,2);assert.equal(pool.nodes[0].address,'http://10.0.0.1:7890');
  await pool.save(pool.nodes.map(n=>n.sequence===2?{...n,name:'GPU B',enabled:false}:n));
  await pool.save(pool.nodes.filter(n=>n.sequence!==1));
  await pool.add('https://third.example');
  assert.equal(pool.nodes[0].sequence,2);assert.equal(pool.nodes[1].sequence,3);assert.equal(pool.nodes[0].enabled,false);
});
test('负载优先选择空闲节点，离线或禁用节点不接收新任务',async()=>{
  const {pool}=fixture({'https://busy.example':{running:1,queued:4},'https://offline.example':{offline:true}});
  await pool.add('https://busy.example\nhttps://idle.example\nhttps://offline.example\nhttps://disabled.example');
  await pool.save(pool.nodes.map(n=>n.address.includes('disabled')?{...n,enabled:false}:n));
  assert.equal(await pool.select('request1'),'https://idle.example');
});
test('十个同时提交的任务按预留负载分布在两个节点',async()=>{
  const {pool}=fixture();await pool.add('https://one.example\nhttps://two.example');
  const picks=await Promise.all(Array.from({length:10},(_,i)=>pool.select('request'+i)));
  assert.equal(picks.filter(v=>v==='https://one.example').length,5);
  assert.equal(picks.filter(v=>v==='https://two.example').length,5);
});
test('上传后的未知结果以及重启都不会把相同ID改派到另一台',async()=>{
  const {pool,config}=fixture();await pool.add('https://one.example\nhttps://two.example');
  const picked=await pool.select('persisted');config.set(picked,{offline:true});await pool.refresh(true);
  assert.equal(await pool.select('persisted'),picked);
  const restarted=new ComputePool({storage:pool.storage,fetcher:pool.fetcher});
  assert.equal(await restarted.select('persisted'),picked);
  assert.notEqual(await restarted.primary(picked),picked);
});
test('等待阶段失败未投递的任务可以显式解除预留',async()=>{
  const {pool}=fixture();await pool.add('https://one.example\nhttps://two.example');
  const selected=await pool.select('r');pool.release('r');
  assert.equal(pool.assignments.r,undefined);assert.equal(pool.states.get(selected).reservations,0);
});
test('观察到相同请求ID时不重复计入预留负载',async()=>{
  const {pool,config}=fixture();await pool.add('https://one.example');await pool.select('r');
  config.set('https://one.example',{running:1,active:[{id:'r',status:'running'}]});await pool.refresh(true);
  assert.equal(pool.snapshot()[0].reservations,0);
});
test('保存失败保留原节点，非法地址不进入配置',async()=>{
  const {pool}=fixture();await pool.add('https://one.example');const original=pool.nodes;
  pool.persist=async()=>{throw new Error('write failed');};
  await assert.rejects(pool.add('https://two.example'),/write failed/);assert.equal(pool.nodes,original);
  for(const address of ['https://u:p@host','https://host/path','https://host?token=secret'])assert.throws(()=>normalizedNodes([{address}]));
});
test('节点不就绪时报告状态，不向随机机器提交',async()=>{
  const {pool}=fixture({'https://notready.example':{ready:false}});await pool.add('https://notready.example');
  await assert.rejects(pool.select('r'),/没有可用/);assert.deepEqual(pool.assignments,{});
});
test('已清空列表不被遗留单节点配置复活，损坏缓存不阻断界面',async()=>{
  const saved=storage();saved.setItem(POOL_KEY,'{"bad":"data"}');saved.setItem(NODE_STORAGE_KEY,'https://old.example');
  const pool=new ComputePool({storage:saved});await pool.restore([],'',true);assert.equal(pool.nodes.length,0);
});
test('等待空闲节点：忙碌节点不分配，空闲后按序分配，预留在提交前不过期',async()=>{
  const {pool,config}=fixture({'https://one.example':{running:1},'https://two.example':{queued:1}});
  await pool.add('https://one.example\nhttps://two.example');
  let waited=0;
  const picking=pool.acquireIdle('a',{interval:10,waiting:()=>{waited++;}});
  await new Promise(resolve=>setTimeout(resolve,30));
  config.set('https://two.example',{});pool.states.clear();
  assert.equal(await picking,'https://two.example');assert.equal(waited,1);
  // 节点助手优化可能超过 30 秒：持有预留期间同一节点不再分配给其他任务。
  pool.assignments.a.at=Date.now()-60000;await pool.refresh(true);
  assert.equal(pool.states.get('https://two.example').reservations,1);
  let second=false;const other=pool.acquireIdle('b',{interval:10}).then(value=>{second=value;});
  await new Promise(resolve=>setTimeout(resolve,40));assert.equal(second,false);
  // 提交后改为按原规则短时预留，节点开始执行后由运行计数接管。
  pool.settle('a');config.set('https://one.example',{});pool.states.clear();
  await other;assert.equal(second,'https://one.example');
  assert.equal(await pool.acquireIdle('a'),'https://two.example');
});
test('等待空闲节点时取消或全部离线会停止等待',async()=>{
  const {pool,config}=fixture({'https://one.example':{running:1}});
  await pool.add('https://one.example');
  let canceled=false;
  const waiting=pool.acquireIdle('c',{interval:10,check:()=>{if(canceled)throw new Error('任务已取消');}});
  canceled=true;await assert.rejects(waiting,/任务已取消/);
  config.set('https://one.example',{offline:true});pool.states.clear();
  await assert.rejects(pool.acquireIdle('d',{interval:10}),/没有可用的算力节点/);
});