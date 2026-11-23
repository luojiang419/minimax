import test from "node:test";
import assert from "node:assert/strict";
import { assetManifest, normalizeUserReferences, referenceEntries, remapReferences, validateReferences } from "../desktop-workbench/src/references.js";
const a = {id:"a", file:{name:"same.png"}, video:false};
const b = {id:"b", file:{name:"same.png"}, video:false};
const v = {id:"v", file:{name:"clip.mp4"}, video:true};
test("重排按稳定ID同步所有引用，不受同名和交换编号影响", () => {
  const before = referenceEntries([a,v,b]);
  const after = referenceEntries([b,v,a]);
  assert.equal(remapReferences('<Picture 1> 与 <Picture 2> <Picture 1> <Video 1> <Audio 1>',before,after), '<Picture 2> 与 <Picture 1> <Picture 2> <Video 1> <Audio 1>');
  assert.equal(remapReferences('图1的人穿图片2的衣服，参考视频1的动作',before,after), '图2的人穿图片1的衣服，参考视频1的动作');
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

test('普通中文素材引用绑定到实际上传ID，缺号和错型会被拦截', () => {
  const manifest = assetManifest('references', [a,v,b]);
  const result = normalizeUserReferences('图1的人穿图片2的衣服，参考视频1的动作', manifest);
  assert.equal(result.text, '<Picture 1>的人穿<Picture 2>的衣服，<Video 1>的动作');
  assert.deepEqual(result.bindings.map(item => item.assetId), ['a','b','v']);
  assert.throws(() => normalizeUserReferences('图3', manifest), /没有对应/);
  assert.throws(() => normalizeUserReferences('音频1', manifest), /没有对应/);
  assert.throws(() => validateReferences('<Audio 1>', 'references', [v]), /没有对应/);
});

test('仅尾帧的图片编号为Picture 1', () => {
  const manifest = assetManifest('keyframes', [], {last_frame:b});
  assert.equal(manifest[0].tag, '<Picture 1>');
  assert.equal(manifest[0].role, 'last_frame');
  assert.equal(normalizeUserReferences('参考图1作为结尾',manifest).text, '<Picture 1>作为结尾');
});

test('Qwen图片标记可回填并按稳定ID重排、删除和校验', () => {
  const before=referenceEntries([a,b]), after=referenceEntries([b,a]);
  assert.equal(remapReferences('<image1> 与 <image2>',before,after),'<image2> 与 <image1>');
  assert.equal(normalizeUserReferences('<image1>',assetManifest('references',[a,b])).text,'<Picture 1>');
  assert.throws(()=>normalizeUserReferences('<image3>',assetManifest('references',[a,b])),/没有对应/);
  assert.match(remapReferences('<image1>',before,referenceEntries([b])),/已移除素材/);
});
