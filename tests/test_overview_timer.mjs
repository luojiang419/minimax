import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

test('首页运行计时逐秒更新，并在任务结束后停止', () => {
  const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
  const timerCode = source.slice(source.indexOf('let currentTaskTimer = null;'), source.indexOf('const previewTaskRefresh ='));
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

test('首页服务在线时长以服务端时间为准，在切换或停止服务时清零', () => {
  const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
  const timerCode = source.slice(source.indexOf('function renderServiceUptime('), source.indexOf('function renderOverview('));
  const label = {textContent: ''};
  let now = 100_000;
  const runtime = {overviewGeneration: 1};
  const context = vm.createContext({qs: () => label, runtime, API: 'http://localhost:7860', performance: {now: () => now}});
  vm.runInContext(timerCode, context);
  context.syncServiceUptime({running: true}, {uptime_seconds: 65});
  assert.equal(label.textContent, '已运行 00:01:05');
  now += 2_000;
  context.renderServiceUptime();
  assert.equal(label.textContent, '已运行 00:01:07');
  runtime.overviewGeneration++;
  context.renderServiceUptime();
  assert.equal(label.textContent, '已运行 00:00:00');
  context.syncServiceUptime({running: false}, {uptime_seconds: 80});
  assert.equal(label.textContent, '已运行 00:00:00');
});

test('任务卡时长截取到一位小数', () => {
  const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
  const code = source.slice(source.indexOf('function displayVideoDuration('), source.indexOf('async function upscaleWork('));
  const format = vm.runInNewContext(`${code}\ndisplayVideoDuration`);
  assert.equal(format(9.1111111), '9.1');
  assert.equal(format(9), '9');
  assert.equal(format(9.99), '9.9');
});

test('生成预览将已用时间显示为分钟和秒', () => {
  const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
  const start = source.indexOf('function formatUsedSeconds(');
  const end = source.indexOf('\nfunction setPreview(', start);
  const format = vm.runInNewContext(`${source.slice(start, end)}\nformatUsedSeconds`);
  assert.equal(format(755), '12分35秒');
  assert.equal(format(5.9), '0分05秒');
});
