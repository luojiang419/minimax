import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source=readFileSync(new URL('../desktop-workbench/src/demo-runtime.js',import.meta.url),'utf8');
const helpers=['taskDisplayPriority','compareTaskDisplay'].map(name=>source.match(new RegExp(`function ${name}\\([^]*?\\n\\}`))?.[0]).join('\n');
const compare=vm.runInNewContext(`${helpers}\ncompareTaskDisplay`,{cloudTaskNeedsRefresh:job=>Boolean(job.refresh)});
const ids=rows=>[...rows].sort(compare).map(j=>j.id);

test('正在生成置顶，排队其次，历史任务在下',()=>{
  const rows=[{id:'done-new',status:'done',created_at:100},{id:'queued',status:'queued',created_at:50},
    {id:'running-old',status:'running',created_at:1},{id:'failed',status:'error',created_at:90}];
  assert.deepEqual(ids(rows),['running-old','queued','done-new','failed']);
});
test('进行中按全局提交序号排序，不受入口时间差影响',()=>{
  const rows=[{id:'second',status:'running',queue_node:'B',submission_sequence:2,created_at:1},
    {id:'first',status:'running',queue_node:'B',submission_sequence:1,created_at:50}];
  assert.deepEqual(ids(rows),['first','second']);
});
test('等待按提交顺序，已完成按最新时间显示',()=>{
  assert.deepEqual(ids([{id:'q2',status:'queued',created_at:2},{id:'q1',status:'queued',created_at:1},
    {id:'d1',status:'done',created_at:3},{id:'d2',status:'done',created_at:4}]),['q1','q2','d2','d1']);
});
test('上传等待和云任务状态均参与排序，失败项不占用活动位置',()=>{
  assert.deepEqual(ids([{id:'failed',status:'failed',pendingSubmission:true,created_at:100},
    {id:'upload',status:'running',pendingSubmission:true,created_at:2},
    {id:'cloud',cloud:true,refresh:true,status:'processing',created_at:3}]),['cloud','upload','failed']);
});
