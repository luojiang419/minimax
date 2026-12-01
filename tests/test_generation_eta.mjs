import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const context = vm.createContext({});
vm.runInContext(readFileSync(new URL('../web/generation-eta.js', import.meta.url), 'utf8'), context);
const eta = context.GenerationEta;
const active = {status:'running', sampling_timing:{stage:'sample', completed_steps:4, total_steps:8, first_step_seconds:38, average_step_seconds:19, estimated_completion_at:1120, tail_source:'reserve'}};

test('首步无估计时显示估算中，缺失进度的云任务及排队和终态隐藏预估', () => {
  assert.match(eta.presentation({status:'running', sampling_timing:{stage:'sample'}},1000).remaining, /正在估算/);
  assert.match(eta.presentation({status:'running', cloud:true},1000).remaining,/正在获取云端/);
  assert.equal(eta.presentation({status:'running', sampling_timing:{stage:'decode'}},1000).remaining, '正在处理成片');
  for (const status of ['queued','done','error','canceled']) assert.equal(eta.presentation({...active,status}), null);
});
test('倒计时随当前时间更新但不改变真实采样步数，超过预估不显示零秒', () => {
  const before = JSON.stringify(active);
  assert.match(eta.presentation(active,1000).remaining,/2 分钟/);
  assert.equal((eta.presentation(active,1000).remaining + eta.presentation(active,1000).clock).match(/预计/g).length, 1);
  assert.equal(eta.presentation(active,1000).stage, '当前阶段 4/8');
  assert.match(eta.presentation(active,1100).remaining,/20 秒/);
  assert.equal(eta.presentation(active,1120).remaining,'用时比预期稍长');
  assert.equal(eta.presentation(active,1200).remaining,'用时比预期稍长');
  assert.equal(JSON.stringify(active),before);
});
test('解码与保存保留预估，克隆窗口明确后续区间对齐与超分', () => {
  for (const stage of ['decode','save']) assert.match(eta.presentation({...active,sampling_timing:{...active.sampling_timing,stage}},1000).remaining,/预计还需/);
  assert.match(eta.presentation({...active,kind:'generate',request:{upscale:true}},1000).evidence,/对齐与超分/);
});
test('两个任务独立，刷新使用同一后端预计时间', () => {
  const second = {...active, sampling_timing:{...active.sampling_timing,estimated_completion_at:1600}};
  assert.match(eta.presentation(second,1000).remaining,/10 分钟/);
  assert.match(eta.presentation(JSON.parse(JSON.stringify(active)),1000).remaining,/2 分钟/);
});

test('底部文字按真实阶段点亮，采样100%仍属于生成，解码与超分各自切换', () => {
  const items = Array.from({length:4}, (_,index) => ({dataset:{pipelineStep:String(index)}, classes:new Set(),
    classList:{toggle(name,on){ on ? items[index].classes.add(name) : items[index].classes.delete(name); }},
    setAttribute(name,value){this[name]=value;}, removeAttribute(name){delete this[name];}}));
  const pipeline = {dataset:{},querySelectorAll:()=>items};
  eta.renderPipeline(pipeline,active);
  assert.equal(items[2]['aria-current'],'step');
  assert.equal(items[0].classes.has('done'),true);
  eta.renderPipeline(pipeline,{...active,sampling_timing:{...active.sampling_timing,completed_steps:8}});
  assert.equal(items[2]['aria-current'],'step');
  eta.renderPipeline(pipeline,{...active,sampling_timing:{...active.sampling_timing,stage:'decode'}});
  assert.equal(items[3]['aria-current'],'step');
  assert.equal(items[2].classes.has('is-active'),false);
  pipeline.dataset.pipelineKind = 'clone';
  eta.renderPipeline(pipeline,{...active,phase:'h3',sampling_timing:{...active.sampling_timing,stage:'decode'}});
  assert.equal(items[2]['aria-current'],'step');
  eta.renderPipeline(pipeline,{...active,phase:'upscale',sampling_timing:null});
  assert.equal(items[3]['aria-current'],'step');
  eta.renderPipeline(pipeline,{status:'running',cloud:true});
  assert.equal(items.some(item => item.classes.has('is-active')),false);
  delete pipeline.dataset.pipelineKind;
  eta.renderPipeline(pipeline,{status:'running',phase:'upscale',sampling_timing:null,message:'等待自动超分完成后统一保存作品'});
  assert.equal(items[3]['aria-current'],'step');
});

test('局域网任务等待自动超分时不沿用原片过期计时显示合成保存超时', () => {
  const stale = {...active, phase:'upscale', message:'等待自动超分完成后统一保存作品',
    sampling_timing:{...active.sampling_timing, stage:'save', completed_steps:8, estimated_completion_at:500}};
  assert.equal(eta.presentation(stale,6000), null);
  assert.equal(eta.presentation({...stale, sampling_timing:null},6000), null);
});

test('云端只使用平台剩余时间，按快照倒计时且过期/终态不伪造进度',()=>{
 const job={cloud:true,status:'running',created_at:900,estimated_remaining_seconds:120,eta_updated_at:1000};
 assert.match(eta.presentation(job,1000).remaining,/平台预计还需约 2 分钟/);
 assert.match(eta.presentation(job,1060).remaining,/1 分钟/);
 assert.match(eta.presentation({...job,estimated_remaining_seconds:30},1040).remaining,/超过平台预估/);
 assert.match(eta.presentation({...job,estimated_remaining_seconds:0},1000).remaining,/正在收尾/);
 assert.match(eta.presentation(job,1091).remaining,/正在获取/);
 assert.match(eta.presentation({...job,estimated_remaining_seconds:null},1000).evidence,/暂未提供/);
 assert.match(eta.presentation({...job,status:'queued'},1000).stage,/排队/);
 for(const status of ['done','failed','error','canceled'])assert.equal(eta.presentation({...job,status},1000),null);
 assert.equal(eta.presentation({...job,pendingSubmission:true},1000),null);
});
