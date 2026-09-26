import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
const helper = source.match(/function taskVideoName\(job\) \{[\s\S]*?\n\}/)?.[0];
assert.ok(helper, '概览应有统一的任务视频文件名解析函数');
const taskVideoName = vm.runInNewContext(`${helper}\ntaskVideoName`);

test('概览显示超分及普通任务的实际文件名', () => {
  assert.equal(taskVideoName({filename:'本地H3-000024-LWai-20260926-013441-2x.mp4', id:'file:old'}), '本地H3-000024-LWai-20260926-013441-2x.mp4');
  assert.equal(taskVideoName({id:'file:本地H3-000024-LWai-20260926-013441-2x.mp4'}), '本地H3-000024-LWai-20260926-013441-2x.mp4');
  assert.equal(taskVideoName({output:'/outputs/%E6%9C%AC%E5%9C%B0H3-2x.mp4'}), '本地H3-2x.mp4');
  assert.equal(taskVideoName({id:'task-123', output:''}), '');
});
