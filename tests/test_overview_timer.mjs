import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

test('首页运行计时逐秒更新，并在任务结束后停止', () => {
  const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
  const timerCode = source.slice(source.indexOf('let currentTaskTimer = null;'), source.indexOf('function showTaskInPreview('));
  const elements = new Map();
  const qs = selector => {
    if (!elements.has(selector)) elements.set(selector, { textContent: '' });
    return elements.get(selector);
  };
  let now = 100_000;
  const clock = class extends Date { static now() { return now; } };
  const context = vm.createContext({ qs, runtime: { page: 'overview' }, Date: clock });
  vm.runInContext(`${timerCode}\nthis.updateCurrentTask = updateCurrentTask; this.renderCurrentTaskTimer = renderCurrentTaskTimer;`, context);
  context.updateCurrentTask([{ id: 'local-1', status: 'running', run_seconds: 65, message: '生成中' }]);
  assert.equal(qs('.queue-main strong').textContent, '运行中 · 00:01:05');
  now += 2_000;
  context.renderCurrentTaskTimer();
  assert.equal(qs('.queue-main strong').textContent, '运行中 · 00:01:07');
  context.updateCurrentTask([{ id: 'local-1', status: 'done' }]);
  qs('.queue-main strong').textContent = '空闲';
  now += 2_000;
  context.renderCurrentTaskTimer();
  assert.equal(qs('.queue-main strong').textContent, '空闲');
});
