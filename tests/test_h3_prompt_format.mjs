import test from 'node:test';
import assert from 'node:assert/strict';
import { isH3Prompt, validateH3Prompt } from '../desktop-workbench/src/prompt-format.js';

const image = {id:'i1',file:{name:'person.png'},video:false,audio:false};
const video = {id:'v1',file:{name:'walk.mp4'},video:true,audio:false};

test('自然需求与已编译 H3 文本分流', () => {
  assert.equal(isH3Prompt('图1的人参考视频1行走'), false);
  assert.equal(isH3Prompt('subject_definitions:\n<Subject 1> is...'), true);
});

test('六段提示词必须有正确字段、主体关系和合法镜头时间', () => {
  const valid = `subject_definitions:
<Subject 1> is the woman from <Picture 1>.
<Video 1> is the walking-motion reference.

summary:
[reference generation] <Subject 1> follows the motion of <Video 1>.

retention_analysis:
<Subject 1>: fully_preserved — keep her appearance.
<Video 1>: attribute_transfer — use its motion.

detailed_description:
[Shot 1] The woman begins walking as the camera tracks right.
[Shot 2] At 00:02.500, she turns and slows.

overall_soundscape:
Footsteps.

non_diegetic_music:
N/A`;
  assert.equal(validateH3Prompt(valid,'references',5,[image,video],{}), valid);
  assert.throws(() => validateH3Prompt(valid.replace('<Subject 1>: fully_preserved — keep her appearance.',''), 'references', 5, [image,video],{}), /保留关系/);
  assert.throws(() => validateH3Prompt(valid.replace('00:02.500','00:05.000'), 'references', 5, [image,video],{}), /切换时间/);
  assert.throws(() => validateH3Prompt(valid.replace('retention_analysis:', 'retention_analysis'), 'references', 5, [image,video],{}), /字段/);
});

test('三段模式拒绝六段结构和不存在的图片', () => {
  const prompt = 'For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\nintegrated_multimodal_description: [Shot 1] A cat walks from <Picture 1>.\noverall_soundscape: Footsteps.\nnon_diegetic_music: N/A';
  assert.equal(validateH3Prompt(prompt,'keyframes',5,[],{first_frame:image}),prompt);
  assert.throws(() => validateH3Prompt(prompt,'keyframes',5,[],{}), /没有对应/);
});

test('本地历史提示词字段同行首项与换行首项均可复用，仍拒绝实际缺失关系', () => {
  const prompt = `subject_definitions: <Subject 1> is the person from <Picture 1>.
<Subject 2> is the environment from <Picture 2>.
summary: [reference generation] <Subject 1> walks in <Subject 2>.
retention_analysis: <Subject 1> (appears in [Shot 1]): fully_preserved - keep appearance.
<Subject 2> (appears in [Shot 1]): fully_preserved - keep the environment.
detailed_description: [Shot 1] The person walks as the camera tracks right.
overall_soundscape: Footsteps.
non_diegetic_music: N/A`;
  const images = [image, {...image, id:'i2', file:{name:'scene.png'}}];
  for (const text of [prompt, prompt.replace(/: /g, ':\n'), prompt.replace(/\n/g, '\r\n')]) {
    assert.equal(validateH3Prompt(text, 'references', 6, images, {}), text);
  }
  assert.throws(() => validateH3Prompt(prompt.replace('<Subject 1> is the person from <Picture 1>.', '<Picture 1> shows the person.'), 'references', 6, images, {}), /Subject 1.*缺少定义/);
  assert.throws(() => validateH3Prompt(prompt.replace('<Subject 1> (appears in [Shot 1]): fully_preserved - keep appearance.', 'Preserve the appearance.'), 'references', 6, images, {}), /Subject 1.*保留关系/);
  assert.throws(() => validateH3Prompt(prompt.replace('fully_preserved - keep appearance.', 'unknown - keep appearance.'), 'references', 6, images, {}), /Subject 1.*保留关系/);
  assert.throws(() => validateH3Prompt(prompt.replace('<Subject 1> is the person from <Picture 1>.', '<Picture 1> is the person reference.\n<Subject 1> is the person.'), 'references', 6, images, {}), /Picture 1.*保留关系/);
  assert.throws(() => validateH3Prompt(prompt, 'references', 6, [image], {}), /Picture 2.*没有对应/);
});

test('仅尾帧与首尾帧必须对齐真实终点时间和图片编号', () => {
  const body = 'integrated_multimodal_description: [Shot 1] The subject moves toward <Picture 1>.\noverall_soundscape: Footsteps.\nnon_diegetic_music: N/A';
  const lastOnly = `How the reference pictures align with the target video — <Picture 1> (from [Shot 1]) aligns with the 5.00-second mark.\n\n${body}`;
  assert.equal(validateH3Prompt(lastOnly,'keyframes',5,[],{last_frame:image}),lastOnly);
  assert.throws(() => validateH3Prompt(lastOnly.replace('5.00-second','4.00-second'),'keyframes',5,[],{last_frame:image}),/尾帧对齐/);
  const both = `How the reference pictures align with the target video — <Picture 1> (from [Shot 1]) aligns with the 0.00-second mark; <Picture 2> (from [Shot 1]) aligns with the 5.00-second mark.\n\n${body.replace('toward <Picture 1>', 'from <Picture 1> toward <Picture 2>')}`;
  assert.equal(validateH3Prompt(both,'keyframes',5,[],{first_frame:image,last_frame:{...image,id:'last'}}),both);
});
