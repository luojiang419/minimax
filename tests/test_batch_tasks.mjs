import test from 'node:test';
import assert from 'node:assert/strict';
import {parseBatchRequirements,matchBatchInputs,batchNameError} from '../desktop-workbench/src/batch-tasks.js';

test('编号文档支持 BOM、中文标题和多行需求，按数值编号匹配而非上传顺序',()=>{
  const prompts=parseBatchRequirements('\uFEFF10、十号\r\n续行\r\n\r\n【02】二号\n\n01\n一号');
  const result=matchBatchInputs([{name:'10.png'},{name:'1-主体.jpg'},{name:'002.webp'}],prompts);
  assert.deepEqual(result.errors,[]);
  assert.deepEqual(result.rows.map(row=>[row.label,row.image.name,row.prompt]),[['01','1-主体.jpg','一号'],['02','002.webp','二号'],['10','10.png','十号\n续行']]);
});
test('重复、缺图、缺需求和未编号图片会阻止执行，不静默丢弃',()=>{
  const result=matchBatchInputs([{name:'01.png'},{name:'1.jpg'},{name:'03.png'},{name:'未编号.jpg'}],parseBatchRequirements('01\n甲\n01\n乙\n02\n丙'));
  assert.match(result.errors.join('；'),/未编号.jpg/);
  assert.match(result.errors.join('；'),/图片编号重复/);
  assert.match(result.errors.join('；'),/需求编号重复/);
  assert.match(result.errors.join('；'),/02：缺少图片/);
  assert.match(result.errors.join('；'),/03：缺少需求/);
  assert.throws(()=>parseBatchRequirements('没有标题\n01\n需求'),/先写编号/);
});
test('批次名称可用作本地和服务器目录名',()=>{
  for(const name of ['','../示例','CON','NUL.txt','测试.'])assert.ok(batchNameError(name),name);
  assert.equal(batchNameError('秋日产品短片'), '');
});
