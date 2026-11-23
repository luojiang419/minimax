import test from 'node:test';
import assert from 'node:assert/strict';
import {intervalErrors,intervalPlan,assignIntervalColors,intervalColor} from '../desktop-workbench/src/interval-editor.js';
import {classifyMixedFiles} from '../desktop-workbench/src/clone-center/mixed-input.js';
import {intervalExecutionPlan} from '../desktop-workbench/src/interval-plan.js';
import {IntervalBatchClient} from '../desktop-workbench/src/interval-submission.js';

const context={duration:12,sourceId:'source',materials:[{id:'person'},{id:'outfit'}],globalPrompt:''};
const segments=()=>[
  {id:'a',name:'A',start:1,end:3,operation:'人物',refs:['person'],target:'前景人物',instruction:'替换人物',preserve:['动作']},
  {id:'b',name:'B',start:4,end:6,operation:'服装',refs:['outfit'],target:'人物服装',instruction:'只换服装',preserve:['镜头']},
];
test('完整输出明确保留所有未选区间',()=>{
  const plan=intervalPlan(segments(),context);
  assert.deepEqual(plan.parts.map(s=>[s.start,s.end,s.kind]),[[0,1,'preserve'],[1,3,'edit'],[3,4,'preserve'],[4,6,'edit'],[6,12,'preserve']]);
  assert.equal(plan.duration,12);
});
test('所选片段输出移除空白且不改变源片绝对时间',()=>{
  const plan=intervalPlan(segments(),context,'selected');
  assert.equal(plan.duration,4);
  assert.deepEqual(plan.parts.map(s=>s.start),[1,4]);
});
test('相邻区间允许共享边界，重叠必须拦截',()=>{
  const rows=segments();rows[1].start=3;
  assert.deepEqual(intervalErrors(rows,context),[]);
  rows[1].start=2.5;
  assert.ok(intervalErrors(rows,context).some(s=>s.includes('重叠')));
});
test('丢失素材、非数字、越界和过短区间均明确报错',()=>{
  for(const patch of [{refs:['removed']},{start:NaN},{start:-1},{end:14},{end:1}]){
    const rows=segments();Object.assign(rows[0],patch);
    assert.ok(intervalErrors(rows,context).length);
  }
});
test('执行快照独立于继续编辑的草稿，边界按24FPS记录',()=>{
  const rows=segments(),plan=intervalPlan(rows,context);
  rows[0].instruction='新草稿';rows[0].refs.push('outfit');
  assert.equal(plan.parts[1].instruction,'替换人物');
  assert.deepEqual(plan.parts[1].refs,['person']);
  assert.equal(plan.parts[1].start_frame,24);assert.equal(plan.parts[1].end_frame,72);
});
test('从零创作空白时段须有全局要求，不能误标保留原片',()=>{
  const ctx={...context,sourceId:null};
  assert.ok(intervalErrors(segments(),ctx).some(s=>s.includes('全局')));
  ctx.globalPrompt='露营场景';
  assert.deepEqual(intervalErrors(segments(),ctx),[]);
  assert.equal(intervalPlan(segments(),ctx).parts[0].kind,'global');
});
test('旧草稿自动补色，新区间和复制区间都使用未占用颜色',()=>{
  const rows=assignIntervalColors(segments());
  assert.deepEqual(rows.map(s=>s.colorIndex),[0,1]);
  rows.push({...structuredClone(rows[0]),id:'copy'});
  assignIntervalColors(rows);
  assert.deepEqual(rows.map(s=>s.colorIndex),[0,1,2]);
  assert.equal(new Set(rows.map(s=>intervalColor(s.colorIndex))).size,3);
});
test('删除或重排区间不改变已有颜色，长视频颜色不循环复用',()=>{
  const rows=assignIntervalColors(Array.from({length:20},(_,i)=>({id:String(i)})));
  const existing=rows[3].colorIndex;
  rows.splice(0,1);rows.reverse();assignIntervalColors(rows);
  assert.equal(rows.find(s=>s.id==='3').colorIndex,existing);
  assert.equal(new Set(rows.map(s=>intervalColor(s.colorIndex))).size,19);
});
test('混合输入同时识别主源视频和图片，保留选择的图片顺序',()=>{
  const files=[{name:'a.png',type:'image/png'},{name:'source.mp4',type:'video/mp4'},{name:'b.jfif',type:''}];
  const batch=classifyMixedFiles(files,2);
  assert.equal(batch.video,files[1]);assert.deepEqual(batch.images,[files[0],files[2]]);
});
test('混合批次整体校验多个主源、图片容量和不支持文件',()=>{
  const video={name:'source.mp4',type:'video/mp4'},image={name:'person.jpg',type:'image/jpeg'};
  assert.throws(()=>classifyMixedFiles([video,video,image]),/一个主源视频/);
  assert.throws(()=>classifyMixedFiles([video,image],9),/9 张/);
  assert.throws(()=>classifyMixedFiles([image,{name:'notes.txt',type:'text/plain'}]),/视频或图片/);
});
test('区间执行快照包含归一化素材标签和精确资产绑定',()=>{
  const ctx={...context,referenceManifest:[{id:'source',tag:'<Video 1>',kind:'Video',name:'source.mp4'},{id:'person',tag:'<Picture 1>',kind:'Picture',name:'person.jpg'},{id:'outfit',tag:'<Picture 2>',kind:'Picture',name:'outfit.jpg'}]};
  const rows=segments();rows[0].instruction='参考<Video 1>的动作，替换为<Picture 1>。';
  assert.deepEqual(intervalErrors(rows,ctx),[]);
  const edit=intervalPlan(rows,ctx).parts[1];
  assert.equal(edit.compiled_instruction,'参考<Video 1>的动作，替换为<Picture 1>。');
  assert.deepEqual(edit.reference_bindings.map(binding=>binding.assetId),['source','person']);
});
test('无效、已移除或未绑定的段内引用禁止预览执行',()=>{
  const ctx={...context,referenceManifest:[{id:'person',tag:'<Picture 1>',kind:'Picture',name:'person.jpg'},{id:'outfit',tag:'<Picture 2>',kind:'Picture',name:'outfit.jpg'}]};
  for(const instruction of ['引用<Picture 9>','引用[已移除素材：person.jpg]','引用<Picture 2>']){
    const rows=segments();rows[0].instruction=instruction;
    assert.ok(intervalErrors(rows,ctx).some(error=>error.startsWith('A 段')));
  }
});
test('一分钟按四个15秒限位，55秒尾段保持10秒，长区间自动拆分',()=>{
  const rows=[{...segments()[0],start:0,end:55}];
  assert.deepEqual(intervalExecutionPlan(rows,55).windows.map(w=>[w.start,w.end]),[[0,15],[15,30],[30,45],[45,55]]);
  assert.deepEqual(intervalExecutionPlan(rows,55).jobs.map(j=>j.generation_duration),[15,15,15,10]);
  assert.equal(intervalExecutionPlan([{...rows[0],end:60}],60).windows.length,4);
  assert.deepEqual(intervalErrors(rows,{...context,duration:55}),[]);
});
test('跨界编辑合并进完整窗口，末尾不足2秒只补帧且准确裁回',()=>{
  const plan=intervalExecutionPlan([{instruction:'修改',id:'a',name:'A',start:44,end:46}],46);
  assert.deepEqual(plan.jobs.map(j=>j.generation_duration),[2,2]);
  assert.deepEqual(plan.jobs.flatMap(j=>j.edits.map(edit=>edit.trim_frames)),[24,24]);
  assert.equal(plan.jobs[1].pad_frames,24);
  assert.equal(plan.jobs[0].clip_end,45);assert.equal(plan.jobs[1].clip_end,46);
  assert.deepEqual(intervalErrors([{...segments()[0],start:45,end:46}],{...context,duration:46}),[]);
  assert.equal(intervalExecutionPlan([{instruction:'修改',id:'a',start:45,end:46}],46).jobs[0].pad_frames,24);
  assert.ok(intervalExecutionPlan([{instruction:'修改',id:'a',start:0,end:55.03}],55.03).jobs.every(j=>j.generation_duration<=15));
});

test('同一15秒窗口的多区间只提交一次，跨窗使用各自局部时间且跳过空窗',()=>{
  const rows=[{instruction:'修改',id:'b',name:'B',start:4,end:6},{instruction:'修改',id:'a',name:'A',start:1,end:3},{instruction:'修改',id:'c',name:'C',start:44,end:46}];
  const plan=intervalExecutionPlan(rows,55);
  assert.deepEqual(plan.jobs.map(job=>[job.window_index,job.generation_duration]),[[0,5],[2,2],[3,2]]);
  assert.deepEqual(plan.jobs[0].edits.map(edit=>[edit.segment_id,edit.local_start,edit.local_end]),[['a',0,2],['b',3,5]]);
  assert.deepEqual(plan.jobs.slice(1).map(job=>job.edits.map(edit=>[edit.local_start,edit.local_end])),[[[0,1]],[[0,1]]]);
  assert.equal(plan.jobs[0].edits[1].trim_start_frame,3*24);
});

test('旧节点未支持窗口多区间时，在上传和创建任务前拒绝执行',async()=>{
  const originalFetch=globalThis.fetch;
  try{
    for(const result of [{ok:false},{ok:true,json:async()=>({execution_schema:'studio.interval-execution/v1'})}]){
      const calls=[];
      globalThis.fetch=async(url,options)=>{calls.push([url,options?.method||'GET']);return result;};
      const client=Object.create(IntervalBatchClient.prototype);
      await assert.rejects(client.submit({prepareOnly:true,apiBase:'http://node'},{check(){}}),/更新工作台服务或算力节点/);
      assert.deepEqual(calls,[['http://node/api/clone/interval-batches/capabilities','GET']]);
    }
  }finally{globalThis.fetch=originalFetch;}
});
