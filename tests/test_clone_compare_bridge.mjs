import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../desktop-workbench/src/demo-runtime.js', import.meta.url), 'utf8');
const listener = source.slice(source.indexOf("window.addEventListener('message', async event =>"), source.indexOf('function bindInterface()'));

async function exportJob(request, cloud = false, overrides = {}, variant, upscale) {
  let handler;
  const messages = [], calls = [];
  const job = {id:'task-1',status:'done',clone:true,request,cloneRequest:request,
    result:{original_video:'/outputs/original.mp4',video:'/outputs/upscaled.mp4'},
    output:'https://example.com/generated.mp4',...overrides};
  const frame = {postMessage: message => messages.push(message)};
  vm.runInNewContext(listener, {
    window:{addEventListener: (_type, callback) => {handler = callback;}},
    qs: () => ({contentWindow:frame}),
    API:'http://unavailable',
    api: async () => job,
    savedCloudTasks: () => [job],
    upscaleRecord: () => upscale,
    isNativeMaterial: id => String(id).startsWith('desktop-cloud-'),
    nativeCloneReferences: async () => [{file:'native-clip'}],
    fileDataUrl: async () => 'data:video/mp4;base64,fixture',
    invoke: async (command, args) => {calls.push({command,args}); return {saved:true,path:'comparison.mp4'};},
  });
  await handler({source:frame,data:{type:'clone-export-compare',nonce:'n-1',taskId:job.id,cloud,variant,comparisonView:{scale:6,x:0,y:0,aspect:1}}});
  return {messages,calls};
}

for (const cloud of [false, true]) {
  for (const mode of ['source_video','depth_video','region_video','prompt_video']) {
    test(`${cloud ? '云端' : '本地'} ${mode} 导出使用原视频及选定区间`, async () => {
      const {messages,calls} = await exportJob({reference_mode:mode,source_id:'asset-1',start:1.25,end:3.75,depth_id:'stale-depth'}, cloud);
      assert.equal(messages[0].result.saved, true);
      assert.equal(calls[0].command, 'export_clone_comparison');
      assert.deepEqual(JSON.parse(JSON.stringify(calls[0].args)), {depthId:null,sourceId:'asset-1',start:1.25,end:3.75,
        comparisonView:{scale:6,x:0,y:0,aspect:1},upscaled:false,
        taskId:'task-1',resultVideo:cloud ? 'https://example.com/generated.mp4' : '/outputs/original.mp4'});
    });
  }
  test(`${cloud ? '云端' : '本地'} 历史深度任务兼容`, async () => {
    const {messages,calls} = await exportJob({depth_id:'depth-1',source_id:'asset-1'}, cloud);
    assert.equal(messages[0].result.saved, true);
    assert.equal(calls[0].args.depthId, 'depth-1');
    assert.equal(calls[0].args.sourceId, null);
  });
}

test('缺失原片或结果以及未完成任务不调用导出', async () => {
  for (const [request, overrides] of [
    [{reference_mode:'prompt_video'}, {}],
    [{depth_id:'depth-1'}, {status:'running'}],
    [{depth_id:'depth-1'}, {result:null}],
  ]) {
    const {messages,calls} = await exportJob(request, false, overrides);
    assert.match(messages[0].error, /原视频或克隆视频不可用/);
    assert.equal(calls.length, 0);
  }
});

test('桌面云端素材导出直接传原片，不读取本地 Python API', async () => {
  const {messages,calls} = await exportJob({input_mode:'materials',reference_mode:'prompt_video',source_id:'desktop-cloud-uuid',start:1,end:3},true);
  assert.equal(messages[0].result.saved,true);
  assert.equal(calls[0].args.sourceDataUrl,'data:video/mp4;base64,fixture');
});

test('云端优先使用已下载结果', async () => {
  const {calls} = await exportJob({depth_id:'depth-1'}, true, {localPath:'G:/outputs/web/local.mp4'});
  assert.equal(calls[0].args.resultVideo, 'G:/outputs/web/local.mp4');
});

test('本地自动超分默认导出超分，显式未超分使用原片', async () => {
  const result = {video:'/outputs/upscaled.mp4',original_video:'/outputs/original.mp4',upscaled_video:'/outputs/upscaled.mp4'};
  for (const variant of [undefined, 'upscaled', 'original']) {
    const {calls} = await exportJob({depth_id:'depth-1'}, false, {result}, variant);
    assert.equal(calls[0].args.resultVideo, variant === 'original' ? result.original_video : result.upscaled_video);
  }
});

for (const cloud of [false, true]) {
  test(`${cloud ? '云端' : '本地'} 补生成超分默认导出，切换未超分后保持原片`, async () => {
    const upscale = {status:'done',path:'G:/outputs/web/supplemental-2x.mp4',output:'/outputs/supplemental-2x.mp4'};
    for (const variant of [undefined, 'upscaled', 'original']) {
      const {calls} = await exportJob({depth_id:'depth-1'}, cloud, {}, variant, upscale);
      assert.equal(calls[0].args.resultVideo, variant === 'original'
        ? (cloud ? 'https://example.com/generated.mp4' : '/outputs/original.mp4') : upscale.path);
    }
  });
  test(`${cloud ? '云端' : '本地'} 未完成超分不用于导出`, async () => {
    for (const status of ['running', 'failed', 'deferred']) {
      const {calls} = await exportJob({depth_id:'depth-1'}, cloud, {}, undefined, {status,path:'partial.mp4'});
      assert.equal(calls[0].args.resultVideo, cloud ? 'https://example.com/generated.mp4' : '/outputs/original.mp4');
    }
  });
}

test('仅有超分输出相对路径的补生成记录可导出', async () => {
  const {calls} = await exportJob({depth_id:'depth-1'}, false, {}, 'upscaled', {status:'done',output:'/outputs/result-2x.mp4'});
  assert.equal(calls[0].args.resultVideo, '/outputs/result-2x.mp4');
});
