import test from 'node:test';
import assert from 'node:assert/strict';
import {RemoteTaskArchive, ResultSaveQueue, nodeSource} from '../desktop-workbench/src/remote-tasks.js';
import {CLOUD_ERROR_CATALOG,cloudErrorText} from '../desktop-workbench/src/cloud-error-zh.js';
import {abnormalTask} from '../desktop-workbench/src/task-cleanup.js';
const tick=()=>new Promise(setImmediate);
function storage(){const rows=new Map();globalThis.localStorage={getItem:k=>rows.get(k)||null,setItem:(k,v)=>rows.set(k,v)};}

test('清理远程异常记录，重复同步、旧快照和重启不复活，保留活动任务和有效作品',async()=>{
  storage();const disk=new Map(), base='http://node:7890';
  const raw=[{id:'bad',status:'unexpected'},{id:'empty',status:'done'},{id:'failed',status:'failed'},
    {id:'queued',status:'queued'},{id:'running',status:'running'},
    {id:'valid',status:'done',output:'/outputs/valid.mp4'}];
  const invoke=async(command,args)=>{if(command==='upsert_workbench_task')disk.set(args.task.archiveKey,args.task);return args.task;};
  const archive=new RemoteTaskArchive(invoke,async()=>({items:raw}),()=>{}, {add(){}});
  await archive.watch(base);
  for(const row of raw)await archive.remember(base,'video',row);
  assert.equal((await archive.clearAbnormal(base)).length,3);
  await archive.sync();
  archive.restore({remoteTasks:raw.map(row=>({...row,archiveKey:`${base}|video|${row.id}`}))});
  assert.deepEqual(archive.rows().map(row=>row.id).sort(),['queued','running','valid']);
  const restarted=new RemoteTaskArchive(invoke,async()=>({items:raw}),()=>{}, {add(){}});
  restarted.restore({remoteTasks:[...disk.values()]});await restarted.sync();
  assert.deepEqual(restarted.rows().map(row=>row.id).sort(),['queued','running','valid']);
  assert.equal((await restarted.clearAbnormal(base)).length,0);
  assert.equal(abnormalTask({status:'done',output:'/outputs/video.mp4',archiveError:'下载失败'}),false);
  assert.equal(abnormalTask({status:'done',localPath:'C:/saved.mp4'}),false);
});
test('公开错误码、未知英文、审核理由均为内置中文，不依赖网络',()=>{
  assert.equal(CLOUD_ERROR_CATALOG.length,30);
  for(const row of CLOUD_ERROR_CATALOG){assert.match(cloudErrorText({code:row.code}),/[\u3400-\u9fff]/);assert(!cloudErrorText({code:row.code}).includes('undefined'));}
  assert.match(cloudErrorText('A previously unseen failure with dynamic details'),/未收录/);
  assert.doesNotMatch(cloudErrorText('未通过审核：An unknown dynamic upstream reason'),/unknown/);
  const translated=cloudErrorText('sexualized non-consensual intimate imagery of a real person Picture 2');
  assert.equal(cloudErrorText(translated,{code:'generation_failed'}),translated);
  assert.match(cloudErrorText('sexualized non-consensual intimate imagery of a real person Picture 2'),/参考图片 2.*非自愿亲密影像/);
});
test('节点来源隔离、重启恢复、离线保留与限并发下载不阻塞任务状态',async()=>{
  storage();const calls=[];let finish;
  const invoke=async(command,args)=>{calls.push({command,args});if(command==='archive_node_work')return new Promise(resolve=>{finish=()=>resolve({...args.task,localPath:'C:/outputs/node.mp4',filename:'node.mp4'});});return args.task;};
  const queue=new ResultSaveQueue(1);
  const archive=new RemoteTaskArchive(invoke,async()=>{throw Error('offline')},()=>{},queue);
  await archive.watch('http://node-a:7890');await archive.watch('http://node-b:7890');
  await archive.remember('http://node-a:7890','video',{id:'same-id',status:'done',output:'/outputs/a.mp4'});
  await archive.remember('http://node-b:7890','video',{id:'same-id',status:'queued'});
  await tick();assert.equal(archive.rows().length,2);assert.equal(queue.active,1);
  // 不等下载完成即可读取终态，也可恢复另一个客户端窗口的任务快照。
  const restarted=new RemoteTaskArchive(async(_c,args)=>args.task,async()=>{throw Error('offline')});
  assert.equal(restarted.rows().length,2);assert.equal(restarted.sources.size,2);
  assert.equal(restarted.rows().find(row=>row.sourceBase.includes('node-a')).status,'done');
  finish();await tick();await tick();await archive.sync();
  assert.equal(archive.rows().find(row=>row.sourceBase.includes('node-a')).localPath,'C:/outputs/node.mp4');
  assert.equal(calls.filter(row=>row.command==='archive_node_work').length,1);
  assert.throws(()=>nodeSource('http://name:pass@node-a:7890'),/地址/);
});
test('图片和克隆结果自动保存，辅助预览不归档，失败不删记录',async()=>{
  storage();const saves=[];
  const invoke=async(command,args)=>{if(command==='archive_node_work'){saves.push(args.task);return {...args.task,localPath:'C:/saved/'+args.task.id};}return args.task;};
  const archive=new RemoteTaskArchive(invoke,async()=>({items:[]}));
  await archive.watch('http://node:7890');
  await archive.remember('http://node:7890','clone',{id:'clone',kind:'generate',status:'done',result:{video:'/outputs/clone.mp4'}});
  await archive.remember('http://node:7890','clone',{id:'preview',status:'done',result:{video:'/api/clone/tasks/preview/media'}});
  await archive.remember('http://node:7890','image',{id:'a'.repeat(32),width:512,height:512});
  await tick();await tick();
  assert.equal(saves.length,2);assert(saves.some(row=>row.media_type==='image'));assert(saves.some(row=>row.kind==='clone'));
  assert.equal(archive.rows().length,3);assert.equal(archive.rows().find(row=>row.id==='preview').output,'');
});
test('跨节点轮询保留活动任务，已完成图片批次独立保存每一张',async()=>{
  storage();const archived=[];
  const archive=new RemoteTaskArchive(async(command,args)=>{if(command==='archive_node_work'){archived.push(args.task);return {...args.task,localPath:'C:/saved/'+args.task.id};}return args.task;},async(_base,path)=>{
    if(path==='/api/image-studio/jobs')return {jobs:[{id:'batch',status:'completed',created_at:Date.now()/1000,images:[{id:'a'.repeat(32)},{id:'b'.repeat(32)}]}]};
    return {items:[]};
  });
  await archive.watch('http://node:7890');await archive.sync();await tick();await tick();
  assert.equal(archived.length,2);assert.equal(archive.rows().find(row=>row.id==='batch').status,'done');
});
