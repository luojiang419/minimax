import test from 'node:test';
import assert from 'node:assert/strict';
import {intervalCreationDraft} from '../desktop-workbench/src/interval-creation.js';

const draft=()=>({mode:'references',references:[],frames:{},brief:'旧的全局需求',cached:{prompt:'旧缓存'},seed:'23',duration:'6',steps:4});
const part=(start,end,instruction)=>({kind:'edit',name:'A',operation:'自定义',target:'小鸟',start,end,instruction});
test('从零两段冻结为一个有完整时间线的提交，移除旧优化缓存',()=>{
  const source=draft(),plan={source_id:null,duration:4,parts:[part(0,2,'转头'),{...part(2,4,'扇翅膀'),name:'B'}]};
  const result=intervalCreationDraft(source,plan);
  assert.equal(result.mode,'keyframes');assert.equal(result.duration,'4');assert.equal(result.cached,null);
  assert.match(result.brief,/0\.000–2\.000 秒.*转头/);assert.match(result.brief,/2\.000–4\.000 秒.*扇翅膀/);
  plan.parts[0].instruction='后续编辑';source.seed='99';
  assert.equal(result.intervalPlan.parts[0].instruction,'转头');assert.equal(result.seed,'23');
});
test('仅选定区间输出重排为连续时间，不保留未输出的绝对空白',()=>{
  const result=intervalCreationDraft(draft(),{source_id:null,duration:4,parts:[part(3,5,'第一段'),part(8,10,'第二段')]});
  assert.match(result.brief,/0\.000–2\.000 秒.*第一段/);assert.match(result.brief,/2\.000–4\.000 秒.*第二段/);
});
test('全局空白、归一化参考标签与已选素材保留',()=>{
  const source=draft();source.references=[{id:'picture'}];
  const result=intervalCreationDraft(source,{source_id:null,duration:3,parts:[{kind:'global',start:0,end:1,instruction:'树林'}, {...part(1,3,'图片1'),compiled_instruction:'<Picture 1> 的小鸟'}]});
  assert.equal(result.mode,'references');assert.equal(result.references[0].id,'picture');
  assert.match(result.brief,/0\.000–1\.000 秒（全局创作）：树林/);assert.match(result.brief,/<Picture 1> 的小鸟/);
});
test('原片、超长、空要求与错误时长不能冒充可提交创作',()=>{
  const base={source_id:null,duration:2,parts:[part(0,2,'小鸟')]};
  for(const patch of [{source_id:'source'},{duration:16},{duration:3},{parts:[part(0,2,'')]},{parts:[part(0,0,'小鸟')]},{parts:[]}])assert.throws(()=>intervalCreationDraft(draft(),{...base,...patch}));
});

test('重叠区间共用输出时间，随后跳过未选空白',()=>{
  const result=intervalCreationDraft(draft(),{source_id:null,duration:5,parts:[part(1,4,'前段'),part(3,5,'后段'),part(7,8,'下一幕')]});
  assert.match(result.brief,/0\.000–3\.000 秒.*前段/);
  assert.match(result.brief,/2\.000–4\.000 秒.*后段/);
  assert.match(result.brief,/4\.000–5\.000 秒.*下一幕/);
});
