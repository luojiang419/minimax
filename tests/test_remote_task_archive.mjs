import test from 'node:test';
import assert from 'node:assert/strict';
import {hideArchivedVideoFiles, hideLanExecutions, RemoteTaskArchive, ResultSaveQueue, nodeSource} from '../desktop-workbench/src/remote-tasks.js';
import {CLOUD_ERROR_CATALOG,cloudErrorText,taskFailureText} from '../desktop-workbench/src/cloud-error-zh.js';
import {abnormalTask} from '../desktop-workbench/src/task-cleanup.js';
const tick=()=>new Promise(setImmediate);

test('集群多个入口返回同一任务时只保留一条归档并保留来源代号',async()=>{
  storage();
  const invoke=async(command,args)=>args.task;
  const archive=new RemoteTaskArchive(invoke,async()=>({items:[]}),()=>{},{add(){}});
  await archive.remember('https://one.example','video',{id:'request-id',requestId:'request-id',status:'queued'});
  await archive.remember('https://two.example','video',{id:'request-id',cluster:true,origin_node:'A',source_node:'B',source_name:'GPU B',source_code:'S002',status:'running'});
  assert.equal(archive.rows().length,1);assert.equal(archive.rows()[0].source_code,'S002');
  assert.equal(archive.rows()[0].sourceBase,'https://one.example');assert.equal(archive.rows()[0].status,'running');
});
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
test('错误保留内置中文说明及完整原文，不依赖网络',()=>{
  assert.equal(CLOUD_ERROR_CATALOG.length,30);
  for(const row of CLOUD_ERROR_CATALOG){assert.match(cloudErrorText({code:row.code}),/[\u3400-\u9fff]/);assert(!cloudErrorText({code:row.code}).includes('undefined'));}
  assert.match(cloudErrorText('A previously unseen failure with dynamic details'),/原始错误：\nA previously unseen failure with dynamic details/);
  assert.match(cloudErrorText('未通过审核：An unknown dynamic upstream reason'),/An unknown dynamic upstream reason/);
  const translated=cloudErrorText('sexualized non-consensual intimate imagery of a real person Picture 2');
  assert.equal(cloudErrorText(translated,{code:'generation_failed'}),translated);
  assert.match(cloudErrorText('sexualized non-consensual intimate imagery of a real person Picture 2'),/参考图片 2.*非自愿亲密影像/);
});

test('结构化错误、HTTP 响应和历史原文提供可复制诊断，重复读取不丢失',()=>{
  const value={RetCode:220,Message:'Params [Duration], should be in [1, 86400]',request_uuid:'request-fixture',api_key:'must-not-copy'};
  const text=cloudErrorText(Object.assign(new Error('请求失败'),{raw:value}),{status:400});
  assert.match(text,/Params \[Duration\].*\nRetCode: 220\nrequest_uuid: request-fixture/);
  assert.doesNotMatch(text,/must-not-copy|\[object Object\]/);
  assert.equal(cloudErrorText(text),text);
  assert.match(cloudErrorText({detail:[{loc:['body','duration'],msg:'Input should be greater than 0'}]}),/body.duration：Input should be greater than 0/);
  const detail=taskFailureText({id:'failed-fixture',error:'旧泛化提示',error_raw:'CUDA out of memory. Tried to allocate 2.00 GiB',error_code:'oom',request_id:'request-fixture'});
  assert.match(detail,/CUDA out of memory/);assert.match(detail,/错误码：oom/);assert.match(detail,/请求标识：request-fixture/);assert.match(detail,/任务编号：failed-fixture/);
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

test('节点任务保留采样阶段百分比和步数，模型准备结束可清空旧状态',async()=>{
  storage();const archive=new RemoteTaskArchive(async(_c,args)=>args.task,async()=>({items:[]}),()=>{},{add(){}});
  await archive.remember('https://node:8443','video',{id:'live',status:'running',steps:8,model_preparation:{phase:'verify',percent:25}});
  const timing={stage:'sample',completed_steps:7,total_steps:8,estimated_completion_at:123};
  const row=await archive.remember('https://node:8443','video',{id:'live',status:'running',message:'H3当前阶段 7/8',progress:88,steps:8,seed:17,model_preparation:null,sampling_timing:timing,elapsed_seconds:107,started_at:1});
  assert.equal(row.message,'H3当前阶段 7/8');assert.equal(row.progress,88);assert.equal(row.steps,8);
  assert.deepEqual(row.sampling_timing,timing);assert.equal(row.model_preparation,null);assert.equal(row.elapsed_seconds,107);
});

test('任务完成先更新UI，不等待落盘或下载',async()=>{
  storage();let persist,changed=0;
  const archive=new RemoteTaskArchive(()=>new Promise(resolve=>{persist=resolve}),async()=>({items:[]}),()=>{changed++;},{add(){}});
  const waiting=archive.remember('https://node:8443','video',{id:'done',status:'done',output:'/outputs/result.mp4'});
  assert.equal(archive.rows()[0].status,'done');assert.equal(changed,1);
  persist({});await waiting;
});

test('并行旧历史响应不能把完成任务退回生成中，较旧阶段快照不回退进度',async()=>{
  storage();const archive=new RemoteTaskArchive(async(_c,args)=>args.task,async()=>({items:[]}),()=>{},{add(){}});
  await archive.remember('https://node:8443','video',{id:'a',status:'running',updated_at:2,progress:88});
  await archive.remember('https://node:8443','video',{id:'a',status:'running',updated_at:1,progress:12});
  assert.equal(archive.rows()[0].progress,88);
  await archive.remember('https://node:8443','video',{id:'a',status:'done',updated_at:3,output:'/outputs/a.mp4'});
  await archive.remember('https://node:8443','video',{id:'a',status:'running',updated_at:4,progress:12});
  assert.equal(archive.rows()[0].status,'done');assert.equal(archive.rows()[0].output,'/outputs/a.mp4');
});

test('下载完成的旧快照只补充文件，不覆盖最新任务状态，并记录下载目录',async()=>{
  storage();let finish;
  const archive=new RemoteTaskArchive(async(command,args)=>command==='archive_node_work'
    ? new Promise(resolve=>{finish=()=>resolve({...args.task,status:'running',message:'旧消息',localPath:'C:/internal/node.mp4',downloadPath:'D:/downloads/node.mp4'});})
    : args.task,async()=>({items:[]}));
  await archive.remember('https://node:8443','video',{id:'a',status:'done',message:'完成',updated_at:2,output:'/outputs/a.mp4'});
  await tick();await archive.remember('https://node:8443','video',{id:'a',status:'done',message:'完成并已保存',updated_at:3,output:'/outputs/a.mp4'});
  finish();await tick();await tick();
  assert.equal(archive.rows()[0].status,'done');assert.equal(archive.rows()[0].message,'完成并已保存');
  assert.equal(archive.rows()[0].downloadPath,'D:/downloads/node.mp4');
});

test('cluster-only uses coordinator cards and still polls individually tracked jobs', async () => {
  storage();
  const base = 'http://node:7890';
  const paths = [];
  const archive = new RemoteTaskArchive(async (_command, args) => args.task, async (_base, path) => {
    paths.push(path);
    if (path === '/api/jobs/tracked') return {id:'tracked', status:'running'};
    return {items:[]};
  }, () => {}, {add(){}});
  await archive.watch(base);
  await archive.remember(base, 'video', {id:'tracked', status:'queued'});
  await archive.remember(base, 'video', {id:'worker-copy', status:'running'});
  await archive.sync({coordinatedVideo:true});
  const job = {id:'lan-task', lan:true, device_name:'workbench', execution_task_id:'worker-copy', status:'running'};
  assert.deepEqual(hideLanExecutions([...archive.rows(), job]).map(row => row.id).sort(), ['lan-task', 'tracked']);
  assert.equal(archive.rows().find(row => row.id === 'tracked').status, 'running');
  assert(paths.includes('/api/jobs/tracked'));
  assert(!paths.includes('/api/jobs'));
  assert(!paths.some(path => path.startsWith('/api/job-history')));
});


test('服务器同步已配置节点的历史并保留节点原件，排除协调任务',async()=>{
  storage();
  const base='https://node.example', other='https://other.example';
  const items=[{id:'execution',status:'done',output:'/outputs/duplicate.mp4'},
    {id:'independent',status:'done',created_at:1,output:'/outputs/existing.mp4'}];
  const archived=[];
  const archive=new RemoteTaskArchive(async(command,args)=>{
    if(command==='archive_node_work'){
      archived.push(args.task);
      return {localPath:'C:/saved.mp4'};
    }
    return args.task;
  },async(source,path)=>({items:source===base&&path.startsWith('/api/job-history')?items:[]}));
  archive.getRetainRemote=()=>true;
  await archive.watch(base);await archive.watch(other);
  await archive.sync({coordinatedIds:new Set(['execution']),configuredHistory:new Map([[base,'N005']])});
  await tick();
  assert.deepEqual(archive.rows().map(row=>row.id),['independent']);
  assert.equal(archived.length,1);
  assert.equal(archived[0].retainRemote,true);
  assert.equal(archive.rows()[0].source_name,'N005');
  assert.equal(archive.rows()[0].localPath,'C:/saved.mp4');
});


test('节点确认记录缺失时退出活动状态，恢复结果后仍可回收', async()=>{
  storage();
  const base='https://node.example', saved=[];
  let status=404, active=[], online=true;
  const archive=new RemoteTaskArchive(async(command,args)=>{saved.push(args.task);return args.task;},
    async(_base,path)=>{
      if(path==='/api/jobs'){
        if(!online)throw new Error('offline');
        return {items:active};
      }
      if(path==='/api/jobs/a'){
        if(status!==200)throw Object.assign(new Error('HTTP '+status),{status});
        return {id:'a',status:'done',updated_at:1,output:'/outputs/done.mp4'};
      }
      return {items:[]};
    },()=>{},{add(){}});
  await archive.watch(base);
  await archive.remember(base,'video',{id:'a',status:'running',updated_at:5});
  online=false;
  await archive.sync();
  assert.equal(archive.rows()[0].status,'running');
  online=true;status=503;
  await archive.sync();
  assert.equal(archive.rows()[0].status,'running');
  status=404;active=[{id:'a',status:'running',updated_at:5}];
  await archive.sync();
  assert.equal(archive.rows()[0].status,'running');
  active=[];
  await archive.sync();
  assert.equal(archive.rows()[0].status,'unavailable');
  assert.equal(saved.at(-1).status,'unavailable');
  status=200;
  await archive.sync();
  assert.equal(archive.rows()[0].status,'done');
  assert.equal(archive.rows()[0].output,'/outputs/done.mp4');
});


test('失联成片停止显示为可播放，移除本机记录后不会被节点快照恢复',async()=>{
  storage();
  const base='https://node.example', saved=[];
  const raw={id:'missing',status:'done',output:'/outputs/missing.mp4',output_available:true};
  const archive=new RemoteTaskArchive(async(command,args)=>{
    if(command==='archive_node_work')throw '节点成片已不存在';
    saved.push(args.task);return args.task;
  },async()=>({items:[]}));
  await archive.remember(base,'video',raw);
  await tick();await tick();
  assert.equal(archive.rows()[0].mediaMissing,true);
  assert.equal(archive.rows()[0].output_available,false);
  await archive.remember(base,'video',raw);
  assert.equal(archive.rows()[0].output_available,false);
  await archive.hideRecord(archive.rows()[0].archiveKey);
  await archive.remember(base,'video',raw);
  assert.equal(archive.rows().length,0);
  assert.equal(saved.at(-1).historyHidden,true);
});


test('已删除的本机归档不会因缓存和旧任务快照再次可播放', async()=>{
  storage();
  const base='https://node.example',archiveKey=base+'|video|deleted';
  const archive=new RemoteTaskArchive(async(_command,args)=>args.task,async()=>({items:[]}),()=>{},{add(){}});
  const row={id:'deleted',kind:'video',status:'done',archiveKey,sourceBase:base,output:'/outputs/old.mp4',output_available:true};
  archive.restore({remoteTasks:[{...row,localPath:'C:/old.mp4'}]});
  archive.restore({remoteTasks:[{...row,archivedDeleted:true,localPath:''}]});
  assert.equal(archive.rows()[0].localPath,'');
  assert.equal(archive.rows()[0].output_available,false);
  await archive.remember(base,'video',row);
  assert.equal(archive.rows()[0].output_available,false);
  await archive.hideRecord(archiveKey);
  assert.equal(archive.rows().length,0);
});


test('本机文件扫描只隐藏已配对的节点占位卡，保留生成数据和普通本机视频',()=>{
  const path='node-archive.mp4';
  const archive={id:'node-job',remoteNode:true,kind:'video',status:'done',filename:path,
    localPath:'F:/app/outputs/'+path,steps:20,duration:4.5,resolution:'544x960',elapsed_seconds:251};
  const placeholder={id:'file:'+path,status:'done',steps:0,elapsed_seconds:null};
  const unrelated={id:'file:node-orphan.mp4',status:'done'};
  assert.deepEqual(hideArchivedVideoFiles([archive,placeholder,unrelated]),[archive,unrelated]);
  assert.deepEqual(hideArchivedVideoFiles([placeholder,unrelated]),[placeholder,unrelated]);
});

test('服务器在同步原片后完成超分，客户端增量同步本机成片并保留状态', async()=>{
  storage();
  const base='https://server.example', proxy='http://127.0.0.1:7861';
  const writes=[];
  const archive=new RemoteTaskArchive(async(command,args)=>{
    if(command!=='archive_node_work')return args.task;
    writes.push(args);
    const task=args.task;
    const upscale=task.upscale?.status==='done'
      ? {...task.upscale,localPath:'C:/local/variant-2x.mp4',localOutput:task.upscale.output} : task.upscale;
    return {...task,localPath:'C:/local/original.mp4',downloadPath:'C:/local/original.mp4',upscale};
  },async()=>({items:[]}));
  archive.getTransferBase=()=>proxy;
  await archive.watch(base);
  const original={id:'video',status:'done',output:'/outputs/original.mp4',updated_at:1};
  await archive.remember(base,'video',original);
  await tick();
  await archive.remember(base,'video',{...original,updated_at:2,upscale:{status:'running'}});
  assert.equal(archive.rows()[0].upscale.status,'running');
  await archive.remember(base,'video',{...original,updated_at:3,upscale:{status:'done',output:'/outputs/new-2x.mp4'}});
  await tick();
  assert.equal(writes.length,2);
  assert(writes.every(args=>args.transferBase===proxy&&args.task.retainRemote));
  assert.equal(archive.rows()[0].upscale.localPath,'C:/local/variant-2x.mp4');
  const reopened=new RemoteTaskArchive(async()=>{},async()=>{},()=>{},{add(){}});
  assert.equal(reopened.rows()[0].upscale.localPath,'C:/local/variant-2x.mp4');
  assert.equal(reopened.rows()[0].upscale.status,'done');
});

test('多路历史按原片、节点和执行任务折叠，独立节点同名文件保留', () => {
  const server='http://server', worker='http://worker';
  const job={id:'submitted',lan:true,mode:'references',execution_task_id:'execution',works:[
    {filename:'archive.mp4',source_filename:'render.mp4',source_node:worker}
  ]};
  const execution={id:'execution',status:'running'};
  const file=(name,sourceBase)=>({id:'file:'+name,mode:'keyframes',sourceBase,status:'done',output_available:false});
  const other=file('render.mp4','http://independent');
  const rows=[file('render.mp4',worker),other,execution,file('archive.mp4',server),job];
  for (const order of [rows,rows.toReversed()]) {
    assert.deepEqual(new Set(hideLanExecutions(hideArchivedVideoFiles(order,server))),new Set([job,other]));
  }
});
test('旧缓存不能复活原生端已确认失效的路径', () => {
  storage();
  const row={id:'video',archiveKey:'base|video|video',localPath:'old/movie.mp4'};
  const archive=new RemoteTaskArchive(async()=>{},async()=>({}));
  archive.restore({remoteTasks:[row]});
  archive.restore({remoteTasks:[{...row,localPath:'',output_available:false,mediaMissing:true}]});
  assert.equal(archive.rows()[0].localPath,'');
});
