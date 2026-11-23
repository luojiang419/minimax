import {cloudErrorText, cloudErrorRaw} from '../desktop-workbench/src/cloud-error-zh.js';
import assert from 'node:assert/strict';
import { CLOUD_SPEC, buildCloudPayload, cloudOptions, mapLocalResolution, cloudSourcePrompt, normalizeCloudTask, mergeCloudTasks, saveCloudTask, savedCloudTasks, cloudTaskNeedsRefresh } from '../desktop-workbench/src/cloud-h3.js';

globalThis.FileReader = class {
  readAsDataURL(file) {
    this.result = `data:${file.type};base64,AAAA`;
    queueMicrotask(() => this.onload());
  }
};
const file = (name, type, size = 4) => ({name,type,size});

assert.equal(mapLocalResolution('0.2MP 16:9 - 608x352'), '480P|16:9');
assert.equal(mapLocalResolution('0.98MP 3:4 - 768x1024'), '480P|3:4');
assert.deepEqual(CLOUD_SPEC, {resolution:'480P', ratio:'16:9', duration:5});
assert.equal(cloudOptions().length, 30);
await buildCloudPayload({prompt:'字'.repeat(7000),resolution:'480P|16:9',duration:5,mode:'keyframes'});
await assert.rejects(buildCloudPayload({prompt:'字'.repeat(7001),resolution:'480P|16:9',duration:5,mode:'keyframes'}),/7000 字符/);
const sourcePrompt = cloudSourcePrompt([{images:['first','second']}],8);
assert.match(sourcePrompt, /<Picture 1>.*<Picture 2>/);
assert.match(sourcePrompt, /trimmed source video/);
assert.doesNotMatch(sourcePrompt, /ControlNet|depth source/);

const references = await buildCloudPayload({prompt:'人物外观见 <Picture 1>，动作见 <Video 1>，声音见 <Audio 1>',
  resolution:'2K|9:16',duration:30,mode:'references',references:[
    {file:file('person.jpg','image/jpeg')},
    {file:file('motion.mp4','video/mp4'),video:true},
    {file:file('voice.mp3','audio/mpeg'),audio:true},
  ]});
assert.deepEqual(references.content.map(row => [row.type,row.role]), [
  ['text',undefined],['image_url','reference_image'],['video_url','reference_video'],['audio_url','reference_audio']]);
assert.equal(references.duration,30);
assert.equal(references.ratio,'9:16');
assert.equal(references.resolution,'2K');
for (const [resolution,duration] of [['4K|16:9',3],['4K|16:9',31],['4K|16:9',5.5],['4K|16:9',''],['4k|16:9',5],['2K|2:3',5]]) {
  await assert.rejects(buildCloudPayload({prompt:'hello',resolution,duration,mode:'keyframes'}));
}

let transcoded = 0;
globalThis.window = {__TAURI__:{core:{invoke:async (name, args) => {
  assert.equal(name, 'cloud_h3_transcode_video');
  assert.match(args.dataUrl, /^data:video\/mp4;base64,/);
  transcoded++;
  return {data_url:'data:video/mp4;base64,BBBB',size:8};
}}}};
const oversizedVideo = await buildCloudPayload({prompt:'动作见 <Video 1>',resolution:'480P|16:9',duration:5,mode:'references',references:[
  {file:file('large.mp4','video/mp4',51 * 1024 * 1024),video:true},
]});
assert.equal(transcoded,1);
assert.equal(oversizedVideo.content[1].video_url.url,'data:video/mp4;base64,BBBB');
transcoded=0;
await buildCloudPayload({prompt:'保留合规原片',resolution:'480P|16:9',duration:5,mode:'references',references:[
  {file:file('already-valid.mp4','video/mp4',20*1024*1024),video:true},
]});
assert.equal(transcoded,0,'20 MiB 合规视频不应再按旧 12 MiB 门槛压缩');
const budgets=[];
window.__TAURI__.core.invoke=async(name,args)=>{budgets.push(args.maxBytes);return {data_url:'data:video/mp4;base64,BBBB',size:8};};
await buildCloudPayload({prompt:'两段参考视频',resolution:'480P|16:9',duration:5,mode:'references',references:[
  {file:file('one.mp4','video/mp4',30*1024*1024),video:true},
  {file:file('two.mp4','video/mp4',30*1024*1024),video:true},
]});
assert.equal(budgets.length,2);
assert.ok(budgets.every(size=>size<30*1024*1024 && size>12*1024*1024));
assert.ok(budgets.reduce((a,b)=>a+b,0)*4/3<72*1024*1024);

const frames = await buildCloudPayload({prompt:'首尾自然衔接',resolution:'4K|9:16',duration:30,mode:'keyframes',
  frames:{first_frame:{file:file('first.jpg','image/jpeg')},last_frame:{file:file('last.png','image/png')}}});
assert.deepEqual(frames.content.slice(1).map(row => row.role), ['first_frame','last_frame']);
assert.equal(normalizeCloudTask({task:{status:'succeeded',content:{url:'https://example.com/video.mp4'}}},{id:'a',status:'running'}).status,'done');
const moderating = normalizeCloudTask({task:{status:'moderating',created_at:100,estimated_remaining_seconds:50}},
  {id:'pending',status:'queued',cloud:true,created_at:100});
assert.equal(moderating.status,'running');
assert.equal(moderating.cloudStatus,'moderating');
assert.equal(cloudTaskNeedsRefresh({id:'legacy',status:'moderating'}),true);
assert.equal(cloudTaskNeedsRefresh(moderating),true);
const successful = normalizeCloudTask({task:{status:'succeeded',created_at:100,updated_at:400,
  content:{url:'https://example.com/finished.mp4'}}},moderating);
assert.equal(successful.status,'done');
assert.equal(successful.elapsed_seconds,300);
assert.equal(cloudTaskNeedsRefresh(successful),true);
assert.equal(cloudTaskNeedsRefresh({...successful,localPath:'C:/video.mp4'}),false);
const blocked=normalizeCloudTask({task:{status:'blocked',created_at:100,updated_at:125,
  error:{code:'generation_failed',message:'未通过平台内容审查，原因：full upstream reason'}}},moderating);
assert.equal(blocked.status,'failed');
assert.equal(blocked.error,cloudErrorText({message:'未通过平台内容审查，原因：full upstream reason',code:'generation_failed'}));
assert.equal(blocked.error_raw,cloudErrorRaw({message:'未通过平台内容审查，原因：full upstream reason',code:'generation_failed'}));
assert.equal(blocked.completed_at,125);
assert.equal(blocked.elapsed_seconds,25);
assert.equal(cloudTaskNeedsRefresh(blocked),false);
assert.equal(normalizeCloudTask({task:{status:'failed',error:'string reason'}},moderating).error,cloudErrorText('string reason'));
const cloneTask = normalizeCloudTask({task:{status:'succeeded',content:{url:'https://example.com/clone.mp4'}}},
  {id:'clone-a',status:'running',clone:true,cloneRequest:{depth_id:'depth-a',people:[]}});
assert.equal(cloneTask.clone,true);
assert.equal(cloneTask.cloneRequest.depth_id,'depth-a');
assert.equal(cloneTask.output,'https://example.com/clone.mp4');
const restored = mergeCloudTasks(
  [{id:'clone-a',clone:true,cloneRequest:{depth_id:'depth-a'},filename:'clone.mp4',status:'done'}],
  [{id:'clone-a',cloud:true,status:'done',output:'https://example.com/clone.mp4'}],
);
assert.equal(restored.length,1);
assert.equal(restored[0].clone,true);
assert.equal(restored[0].cloneRequest.depth_id,'depth-a');
assert.equal(restored[0].filename,'clone.mp4');
assert.equal(mergeCloudTasks(restored, {}).length,1);
const storage = new Map([['minimax-cloud-h3-tasks', JSON.stringify(restored)]]);
globalThis.localStorage = {getItem:key => storage.get(key) ?? null, setItem:(key,value) => storage.set(key,value)};
globalThis.window = {};
globalThis.sessionStorage={getItem:key=>key==='minimax-personal-cloud-scope'?'test-key':null};
saveCloudTask({id:'clone-a',cloud:true,provider:'personal',localReceipt:true,personalScope:'test-key',filename:'clone.mp4',localPath:'C:/works/clone.mp4'});
assert.equal(savedCloudTasks()[0].clone,true);
assert.equal(savedCloudTasks()[0].cloneRequest.depth_id,'depth-a');
saveCloudTask({id:'old-failure',cloud:true,provider:'personal',localReceipt:true,personalScope:'test-key',status:'failed',error:'平台返回了未收录的错误',error_raw:'CUDA out of memory. Tried to allocate 2.00 GiB'});
assert.match(savedCloudTasks().find(row=>row.id==='old-failure').error,/CUDA out of memory/);
const detailed=normalizeCloudTask({status:'failed',detail:{message:'Params [FileName] invalid',code:230},request_uuid:'fixture-request'},{id:'structured',status:'running'});
assert.match(detailed.error,/Params \[FileName\] invalid/);
assert.equal(detailed.request_id,'fixture-request');
assert.match(normalizeCloudTask({status:'failed'},detailed).error,/Params \[FileName\] invalid/);

const estimate=normalizeCloudTask({task:{status:'running',estimated_remaining_seconds:180,eta_updated_at:1000}},{id:'eta',cloud:true});
assert.equal(estimate.estimated_remaining_seconds,180);
assert.equal(estimate.eta_updated_at,1000);
assert.equal(normalizeCloudTask({task:{status:'running'}},estimate).estimated_remaining_seconds,null);
assert.equal(normalizeCloudTask({task:{status:'failed',estimated_remaining_seconds:999}},estimate).estimated_remaining_seconds,null);
