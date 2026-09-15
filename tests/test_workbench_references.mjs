import test from "node:test";
import assert from "node:assert/strict";
import { referenceEntries, remapReferences, validateReferences } from "../desktop-workbench/src/references.js";
const a = {id:"a", file:{name:"same.png"}, video:false};
const b = {id:"b", file:{name:"same.png"}, video:false};
const v = {id:"v", file:{name:"clip.mp4"}, video:true};
test("重排按稳定ID同步所有引用，不受同名和交换编号影响", () => {
  const before = referenceEntries([a,v,b]);
  const after = referenceEntries([b,v,a]);
  assert.equal(remapReferences('<Picture 1> 与 <Picture 2> <Picture 1> <Video 1> <Audio 1>',before,after), '<Picture 2> 与 <Picture 1> <Picture 2> <Video 1> <Audio 1>');
  assert.deepEqual(after.map(x=>x.label), ['P1','V1','P2']);
});
test("删除已引用素材不会悄悄指向下一个素材，提交时阻止失效引用", () => {
  const text = remapReferences('<Picture 1> <Picture 2>',referenceEntries([a,b]),referenceEntries([b]));
  assert.equal(text, '[已移除素材：same.png] <Picture 1>');
  assert.throws(()=>validateReferences(text,'references',[b]), /已移除/);
  assert.throws(()=>validateReferences('<Video 2>','references',[v]), /没有对应/);
  assert.throws(()=>validateReferences('<Picture 1>','keyframes',[a]), /首尾帧/);
});

test('关键帧优化结果仅允许实际存在的首尾图片编号', () => {
  validateReferences('<Picture 1> <Picture 2>', 'keyframes', [], {first_frame:a,last_frame:b});
  validateReferences('<Picture 1>', 'keyframes', [], {last_frame:b});
  assert.throws(() => validateReferences('<Picture 2>', 'keyframes', [], {first_frame:a}), /没有对应/);
  assert.throws(() => validateReferences('<Video 1>', 'keyframes', [], {first_frame:a}), /没有对应/);
});
