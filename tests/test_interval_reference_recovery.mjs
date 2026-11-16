import test from 'node:test';
import assert from 'node:assert/strict';
import {reconcileIntervalReferences,bindIntervalReference,intervalPlan,intervalErrors} from '../desktop-workbench/src/interval-editor.js';
const entry=(id='photo',number=1)=>({id,tag:`<Picture ${number}>`,file:{name:'人物.png',size:900,lastModified:123}});
const segment=()=>({id:'a',name:'A',start:0,end:2,operation:'人物',instruction:'将<Video 1>里的舞者替换为<Picture 1>',target:'银色上装舞者',refs:['photo'],preserve:['动作']});

test('素材异步恢复后引用、标签及绑定恢复，状态可持久化',()=>{
  const rows=[segment()];
  reconcileIntervalReferences(rows,[entry()],[]);
  assert.match(rows[0].instruction,/已移除素材/);
  const restored=JSON.parse(JSON.stringify(rows));
  reconcileIntervalReferences(restored,[],[entry()]);
  assert.deepEqual(restored[0].refs,['photo']);
  assert.equal(restored[0].instruction,segment().instruction);
  assert.deepEqual(restored[0].missing_references,[]);
});
test('重新选择同一文件生成新ID后，按签名恢复绑定并保持新编号',()=>{
  const rows=[segment()];
  reconcileIntervalReferences(rows,[entry()],[entry('new',2)]);
  assert.deepEqual(rows[0].refs,['new']);
  assert.match(rows[0].instruction,/<Picture 2>/);
});
test('真实删除及歧义同名图片保持失效，不误绑其他图片',()=>{
  const rows=[segment()];
  reconcileIntervalReferences(rows,[entry()],[]);
  const other={...entry('other'),file:{name:'人物.png',size:901,lastModified:124}};
  reconcileIntervalReferences(rows,[],[other]);
  assert.match(rows[0].instruction,/已移除素材/);
  const legacy=[{...segment(),instruction:'替换为[已移除素材：人物.png]'}];
  reconcileIntervalReferences(legacy,[],[entry('x'),entry('y',2)]);
  assert.match(legacy[0].instruction,/已移除素材/);
});
test('旧版本损坏草稿仅在图片文件名唯一时修复',()=>{
  const rows=[{...segment(),instruction:'替换为[已移除素材：人物.png]'}];
  reconcileIntervalReferences(rows,[],[entry('restored')]);
  assert.equal(rows[0].instruction,'替换为<Picture 1>');
  assert.deepEqual(rows[0].refs,['restored']);
});
test('用户明确重新选择图片可以替换唯一失效绑定，多个失效绑定不猜测',()=>{
  const row=segment();reconcileIntervalReferences([row],[entry()],[]);
  const replacement={...entry('new'),file:{name:'新人物.png'}};
  bindIntervalReference(row,'new',[replacement]);
  assert.deepEqual(row.refs,['new']);assert.equal(row.instruction,segment().instruction);
  assert.deepEqual(row.missing_references,[]);
  const several={...segment(),refs:['old1','old2'],instruction:'[已移除素材：甲.png]与[已移除素材：乙.png]'};
  bindIntervalReference(several,'new',[replacement]);
  assert.match(several.instruction,/已移除素材/);assert.equal(several.refs.length,3);
});
test('自动或手动空白、禁用区间不校验素材也不生成，完整输出保留原片',()=>{
  const ctx={duration:40,sourceId:'video',globalPrompt:'',materials:[{id:'photo'}]};
  const rows=[segment(),{...segment(),id:'b',name:'B',start:15,end:30,instruction:' ',refs:['missing']},
    {...segment(),id:'c',name:'C',start:30,end:40,edit_enabled:false,refs:['missing']}];
  assert.deepEqual(intervalErrors(rows,ctx),[]);
  const plan=intervalPlan(rows,ctx);
  assert.deepEqual(plan.execution.jobs.map(job=>job.window_index),[0]);
  assert.deepEqual(plan.parts.map(part=>[part.kind,part.start,part.end]),[['edit',0,2],['preserve',2,40]]);
  assert.ok(intervalErrors(rows.slice(1),ctx).some(error=>error.includes('本段要求')));
});
