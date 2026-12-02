import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
const helper = source.match(/async function upscaleWork\(job\) \{[\s\S]*?\n\}/)?.[0];
assert.ok(helper);

function harness(engine, auxiliaryReady = true, nativeClient = false) {
  const commands = [], records = [], errors = [];
  let auxiliaryCalls = 0, serviceCalls = 0;
  const context = vm.createContext({
    window: {MinimaxLan:nativeClient ? {native_client:true,server:{device_id:'different-machine'}} : undefined},
    AbortController,
    remoteArchive:{rows:()=>[]},
    matchingLocalArchive:()=>null,
    archivedUpscale:()=>false,
    upscaleRecord:()=>undefined,
    upscaleBase:()=>'',
    runningUpscales: new Map(),
    runtime: {page: 'overview'},
    saveUpscaleRecord: record => records.push(record),
    sendCloneState() {},
    loadTasks: async () => {},
    notifyError: error => errors.push(String(error)),
    isNode: () => false,
    ensureAuxRuntime: async command => { assert.equal(typeof command,'function'); auxiliaryCalls++; return auxiliaryReady; },
    ensureServiceRuntime: async command => { assert.equal(typeof command,'function'); serviceCalls++; return auxiliaryReady; },
    invoke: async command => { throw new Error('执行时意外读取协作服务器：' + command); },
    nativeInvoke: async (command, args) => {
      commands.push({command, args});
      if (command === 'get_upscale_settings') {
        assert.equal(args.settingsOnly,true);
        return {settings: {engine}};
      }
      if (command === 'upscale_video') return {name: 'clip-topaz-prob-4-2x.mp4', output: '/outputs/clip-topaz-prob-4-2x.mp4'};
      throw new Error(command);
    },
  });
  return {run: vm.runInContext(`${helper}\nupscaleWork`, context), commands, records, errors,
    get auxiliaryCalls() { return auxiliaryCalls; }, get serviceCalls() { return serviceCalls; }};
}

test('历史作品选用 Topaz 时直接超分，不触发 CUDA 辅助运行时安装', async () => {
  const h = harness('topaz');
  await h.run({id: 'clip', output: '/outputs/clip.mp4'});
  assert.equal(h.auxiliaryCalls, 0);
  assert.deepEqual(h.commands.map(row => row.command), ['get_upscale_settings', 'upscale_video']);
  assert.equal(h.commands[1].args.sourceFilename, 'clip.mp4');
  assert.equal(h.records.at(-1).status, 'done');
  assert.match(h.records.at(-1).name, /topaz-prob-4/);
  assert.deepEqual(h.errors, []);
});

test('Real-ESRGAN 保留运行时检查，用户推迟安装时不启动超分', async () => {
  for (const ready of [true, false]) {
    const h = harness('realesrgan', ready);
    await h.run({id: 'clip', output: '/outputs/clip.mp4'});
    assert.equal(h.auxiliaryCalls, 1);
    assert.equal(h.commands.some(row => row.command === 'upscale_video'), ready);
    assert.equal(h.records.at(-1).status, ready ? 'done' : 'deferred');
    assert.deepEqual(h.errors, []);
  }
});


test('已连接其他工作台的客户机使用自己的 DLSS 和本地 Python 运行时', async () => {
  for (const ready of [true, false]) {
    const h = harness('dlss', ready, true);
    await h.run({id:'client-copy',output:'/outputs/clip.mp4'});
    assert.equal(h.serviceCalls,1);
    assert.equal(h.auxiliaryCalls,0);
    assert.equal(h.commands.some(row=>row.command==='upscale_video'),ready);
    assert.deepEqual(h.errors,[]);
  }
});
