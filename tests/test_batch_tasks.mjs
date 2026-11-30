import test from 'node:test';
import assert from 'node:assert/strict';
import {batchNameError} from '../desktop-workbench/src/batch-tasks.js';
import {validateBatchPlan,parseAssistantJson,checkedBatchPrompt,taskReferenceContext,batchPlanMessages,BatchAssistant} from '../desktop-workbench/src/batch-assistant.js';
// 被测助手运行在工作台浏览器上下文。
globalThis.window={MinimaxBrowser:false};
const images=[{id:'person',name:'1-1.png'},{id:'clothes',name:'1-2.png'},{id:'scene',name:'1-3.png'}];
const source='需求1：图1使用1-3的背景，图2使用1-1的人物，图3使用1-2的服装，固定机位。';
const plan=()=>({tasks:[{label:'1',sourceQuote:source,references:[{assetId:'scene',documentAlias:'图1',purpose:'背景'},{assetId:'person',documentAlias:'图2',purpose:'人物身份'},{assetId:'clothes',documentAlias:'图3',purpose:'服装'}]}],unmatchedAssetIds:[],issues:[]});
test('由AI返回的稳定ID与语义顺序绑定多图，不使用文件名或上传顺序推断',()=>{
  const row=validateBatchPlan(plan(),images,source)[0];
  assert.deepEqual(row.references.map(r=>[r.tag,r.image.name,r.purpose]),[['<Picture 1>','1-3.png','背景'],['<Picture 2>','1-1.png','人物身份'],['<Picture 3>','1-2.png','服装']]);
  assert.deepEqual(taskReferenceContext(row).manifest.map(r=>r.id),['scene','person','clothes']);
  assert.equal(checkedBatchPrompt('场景<Picture 1>，人物<Picture 2>，服装<Picture 3>',row),'场景<Picture 1>，人物<Picture 2>，服装<Picture 3>');
  assert.throws(()=>checkedBatchPrompt('错误 <Picture 123>',row),/没有对应素材/);
  assert.throws(()=>checkedBatchPrompt('仅 <Picture 1>',row),/遗漏/);
});
test('不接受未知ID、重复引用、无原文依据、遗漏素材及歧义匹配，不做规则兜底',()=>{
  for(const change of [p=>p.tasks[0].references[0].assetId='unknown',p=>p.tasks[0].references[0].assetId='person',p=>p.tasks[0].sourceQuote='编造需求',p=>p.tasks[0].references.pop(),p=>p.issues.push('图123的背景用途不明确')]){const p=plan();change(p);assert.throws(()=>validateBatchPlan(p,images,source));}
  assert.throws(()=>parseAssistantJson('不是JSON'),/不会使用文件名规则兜底/);
  assert.deepEqual(parseAssistantJson('```json\n{"tasks":[]}\n```'),{tasks:[]});
});
test('长文档按完整片段发送，不截断、不把片段边界当作任务边界',()=>{
  const text='这是需求正文。'.repeat(4000);const messages=batchPlanMessages(text,images);
  assert.ok(messages.length>3);assert.ok(messages.every(m=>Buffer.byteLength(m.content)<32000));
  assert.equal(messages.filter(m=>m.content.startsWith('需求文档片段')).map(m=>m.content.slice(m.content.indexOf('\n')+1)).join(''),text);
});
test('未启用助手时禁止伪造匹配结果',async()=>{
  const client=new BatchAssistant(async()=>({enabled:false}));await assert.rejects(client.plan(source,images),/不会退回硬编码规则/);
});
test('批次名称兼容本机和服务器目录',()=>{for(const name of ['','../示例','CON','NUL.txt','测试.'])assert.ok(batchNameError(name));assert.equal(batchNameError('多参考短片'),'');});
