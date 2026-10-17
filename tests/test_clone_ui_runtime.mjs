import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

test('替换核验进度和失败候选片可预览，保持失败状态', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  assert.equal(vm.runInContext("generationPhaseLabel({phase:'verify'})",ui.context),'替换效果核验');
  vm.runInContext("state.jobs=[{id:'rejected',kind:'generate',status:'error',request:{},result_check:{status:'rejected',candidate_video:'/outputs/candidate.mp4'}}]; showResultInPreview(state.jobs[0],state.jobs[0].result_check.candidate_video)",ui.context);
  assert.match(ui.elements.get('videoLabel').textContent,/候选片 · 替换核验未通过/);
  assert.match(ui.elements.get('resultVideo').src,/candidate\.mp4$/);
  assert.equal(vm.runInContext('state.jobs[0].status',ui.context),'error');
});

test('手机查看生成窗口时自动轮询不跳回已展开的任务页', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("window.matchMedia = () => ({matches:true}); state.jobs = [{id:'running',kind:'generate',status:'running',percent:50,request:{}}]; renderQueue(); setCloneMobileView('workspace',false); renderQueue();", ui.context);
  assert.equal(vm.runInContext('document.body.dataset.cloneMobileView', ui.context), 'workspace');
});

// 从正式 HTML 构造最小 DOM，完整运行脚本，捕获初始化中断与轮询未启动。
function boot(settings = {}, storage = new Map(), materialWorkflow = false) {
  const html = readFileSync(new URL("../web/clone-center/index.html", import.meta.url), "utf8");
  const sharedPrompt = readFileSync(new URL("../web/clone-center/cloud-source-prompt.js", import.meta.url), "utf8").replace(/^export /gm, '');
  const eta = readFileSync(new URL('../web/generation-eta.js', import.meta.url), 'utf8');
  const references = readFileSync(new URL('../web/clone-center/references.js', import.meta.url), 'utf8').replace(/^export /gm, '');
  // 服务连接由独立浏览器验收覆盖；这里隔离连接检查，继续验证生成编辑器。
  const service = 'const requestGenerationService = async apiBase => ({allowed:true,apiBase});';
  const script = service + '\n' + eta + '\n' + references + '\n' + sharedPrompt + '\n' + readFileSync(new URL("../web/clone-center/app.js", import.meta.url), "utf8").replace(/^import .*;\r?\n/gm, '');
  function element() {
    const classes = new Set();
    return {
      value: "", checked: false, hidden: true, style: {setProperty() {}}, dataset: {}, listeners: {},
      classList: {
        add(name) { classes.add(name); },
        remove(name) { classes.delete(name); },
        toggle(name, force) {
          const enabled = force ?? !classes.has(name);
          if (enabled) classes.add(name);
          else classes.delete(name);
          return enabled;
        },
        contains(name) { return classes.has(name); },
      },
      append() {}, replaceChildren() {}, querySelectorAll: () => [], querySelector: () => null,
      getBoundingClientRect() { return {right: 300, bottom: 100, width: 150, height: 120}; },
      addEventListener(name, fn) { this.listeners[name] = fn; },
      setAttribute(name, value) { this[name] = value; },
      removeAttribute(name) { delete this[name]; },
      getAttribute(name) { return this[name] ?? null; },
      pause() {},
      reportValidity() { return true; },
      load() {}, focus() {},
      play() { return Promise.resolve(); },
      showModal() { this.hidden = false; this.open = true; },
      close() { this.hidden = true; this.open = false; },
    };
  }
  const elements = new Map([...html.matchAll(/id="([^"]+)"/g)].map((m) => [m[1], element()]));
  for (const id of ['videoCompareSource', 'videoCompareResult']) elements.get(id).parentElement = element();
  elements.get('queuePanel').hidden = false;
  const slots = elements.get('slots');
  const slotNodes = new Map();
  slots.querySelectorAll = (selector) => selector === '[data-image-slot]'
    ? [...slots.innerHTML.matchAll(/data-image-slot="(\d+)"/g)].map((match) => {
        if (!slotNodes.has(match[1])) {
          const slot = element();
          slot.dataset.imageSlot = match[1];
          slot.contains = () => false;
          slotNodes.set(match[1], slot);
        }
        return slotNodes.get(match[1]);
      })
    : [];
  const overlay = element();
  overlay.dataset.pipelineKind = 'clone';
  const depthControls = ['far_point','near_point','midtone','contrast','brightness','smooth'].map(name => {
    const input = element();
    input.dataset.depthControl = name;
    const output = element();
    input.closest = () => ({querySelector: () => output});
    return input;
  });
  const timers = [];
  const requests = [];
  const posts = [];
  const parentMessages = [];
  const created = [];
  const windowListeners = {};
  const documentListeners = [];
  class HTMLElementMock {
    matches() { return false; }
  }
  const parent = { postMessage(message) { parentMessages.push(message); } };
  let task = { id: "depth-test", kind: "depth", status: "running", percent: 36, message: "加载深度模型权重", request: { source_id: "source-test" } };
  const context = vm.createContext({
    document: { body: element(), getElementById: (id) => elements.get(id) || null, querySelector: () => overlay, querySelectorAll: selector => selector === '[data-depth-control]' ? depthControls : [], createElement: (tag) => { const item = element(); item.tagName = tag; created.push(item); return item; }, addEventListener(name, fn, capture) { documentListeners.push({name, fn, capture}); } },
    HTMLElement: HTMLElementMock,
    window: { parent, addEventListener(name, fn) { (windowListeners[name] ||= []).push(fn); } }, parent, location: { hostname: "127.0.0.1", port: "7860", origin: "http://127.0.0.1:7860" },
    Option: function () {}, crypto: {randomUUID: () => 'upscale-nonce'}, AbortSignal,
    setTimeout: (fn) => timers.push(fn), setInterval: (fn) => timers.push(fn), clearTimeout() {},
    localStorage: { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
    fetch: async (url, options = {}) => {
      requests.push(url);
      if (options.method === "POST") posts.push({url, body: JSON.parse(options.body)});
      const data = url.includes("/config")
        ? { resolutions: ["0.2MP 16:9 - 608x352"], settings: { depth_mode: "portrait", depth_model: "small", upscale: true, steps: 20, seed: "", ...settings }, models: {}, depth_models: [{id:"base",installed:false}] }
        : /\/tasks\/[^?]+/.test(url) || options.method === "POST" ? task : { items: [task], paused: false };
      return { ok: true, json: async () => data };
    },
  });
  vm.runInContext(script, context);
  // 原有用例继续验证历史任务内部流程；新素材流程另设用例并由真实路由浏览器验证。
  vm.runInContext(`state.materialWorkflow = ${materialWorkflow}`, context);
  return { context, elements, depthControls, overlay, timers, requests, posts, parentMessages, created, storage, parent, windowListeners, documentListeners, HTMLElementMock, setTask: (next) => { task = { ...task, ...next }; } };
}

test('新草稿默认纯提示词；自由参考显式选择后可一键回到人物替换', async () => {
  const ui = boot({reference_mode:'source_video'});
  await new Promise(setImmediate);
  for (const id of ['readyTitle', 'readyDetail', 'cloneContract', 'contractTitle', 'contractDetail']) {
    assert.equal(ui.elements.has(id), false);
  }
  assert.equal(ui.elements.get('referenceMode').value, 'prompt_video');
  const goal = ui.elements.get('generationGoal');
  goal.value = 'reference'; goal.onchange();
  assert.equal(ui.elements.get('referenceMode').value, 'source_video');
  assert.equal(vm.runInContext('payload().generation_goal', ui.context), 'reference');
  assert.equal(ui.elements.get('useRecommended').hidden, false);
  ui.elements.get('useRecommended').onclick();
  assert.equal(ui.elements.get('referenceMode').value, 'prompt_video');
  assert.equal(vm.runInContext('payload().generation_goal', ui.context), 'replace');
  assert.equal(ui.elements.get('useRecommended').hidden, true);
});

test('轻量克隆无需深度或人数解析，支持多人、预览、云端及本地可选超分', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',name:'source.mp4',mode:'single',duration:6,start:1,end:5,people:[{position:'中间',images:[{id:'person'}]}]})", ui.context);
  ui.elements.get('referenceMode').value = 'prompt_video';
  ui.elements.get('referenceMode').onchange();
  assert.equal(ui.elements.get('generate').disabled, false);
  assert.equal(ui.elements.get('generate').textContent, '开始轻量克隆');
  assert.equal(ui.elements.get('depthExtractionOptions').hidden, true);
  assert.equal(ui.elements.get('regionOptions').hidden, true);
  assert.equal(ui.elements.get('upscale').checked, true);
  assert.equal(ui.elements.get('upscale').disabled, false);
  assert.equal(vm.runInContext('payload().upscale', ui.context), true);
  ui.elements.get('upscale').checked = false;
  ui.elements.get('upscale').onchange();
  assert.equal(vm.runInContext('payload().upscale', ui.context), false);
  ui.elements.get('upscale').checked = true;
  ui.elements.get('upscale').onchange();
  assert.equal(ui.elements.get('controlStrength').disabled, true);
  assert.match(ui.elements.get('lightweightPromptText').value, /retention_analysis/);
  assert.equal(vm.runInContext('payload().generation_goal', ui.context), 'replace');
  vm.runInContext("chooseMode('multi'); state.people.forEach(p=>p.images=[{id:'person'}]); update()", ui.context);
  assert.equal(vm.runInContext('state.people.length', ui.context), 2);
  assert.equal(ui.elements.get('analyze').hidden, true);
  assert.equal(ui.elements.get('generate').disabled, false);
  ui.elements.get('supplement').value = '保留墨镜';
  ui.elements.get('supplement').oninput();
  assert.match(ui.elements.get('lightweightPromptText').value, /保留墨镜/);
  for (const listener of ui.windowListeners.message)
    listener({source:ui.parent,data:{type:'cloud-h3-state',engine:'compshare_h3',referenceType:'depth',jobs:[]}});
  assert.equal(ui.elements.get('referenceMode').value, 'prompt_video');
  assert.equal(ui.elements.get('cloudDepthOptions').hidden, true);
  assert.equal(ui.elements.get('generate').disabled, false);
  assert.equal(vm.runInContext('payload().reference_type', ui.context), 'source');
  assert.equal(vm.runInContext('payload().analysis_id', ui.context), null);
  assert.equal(ui.elements.get('upscale').disabled, true);
  assert.equal(vm.runInContext('payload().upscale', ui.context), false);
  for (const listener of ui.windowListeners.message)
    listener({source:ui.parent,data:{type:'cloud-h3-state',engine:'local',jobs:[]}});
  assert.equal(ui.elements.get('upscale').disabled, false);
  assert.equal(ui.elements.get('upscale').checked, true);
  assert.equal(vm.runInContext('payload().upscale', ui.context), true);
});

test('迟到的本地配置不覆盖用户目标；引擎切换保留用户目标', async () => {
  const ui = boot({reference_mode:'extracted_depth'});
  ui.elements.get('generationGoal').value = 'reference';
  ui.elements.get('generationGoal').onchange();
  await new Promise(setImmediate);
  assert.equal(ui.elements.get('referenceMode').value, 'source_video');
  ui.elements.get('useRecommended').onclick();
  for (const listener of ui.windowListeners.message)
    listener({source:ui.parent,data:{type:'cloud-h3-state',engine:'compshare_h3',referenceType:'source',jobs:[]}});
  assert.equal(ui.elements.get('referenceMode').value, 'prompt_video');
});

test('演员区域必须准备且确认；修改区间使旧预览失效，云端不允许提交', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',mode:'single',duration:2,start:0,end:2,people:[{position:'中间',images:[{id:'person'}]}]})",ui.context);
  ui.elements.get('referenceMode').value = 'region_video';
  ui.elements.get('supplement').value = '保留之前输入的草稿';
  ui.elements.get('referenceMode').onchange();
  assert.match(readFileSync(new URL("../web/clone-center/index.html", import.meta.url), "utf8"),
    /id="regionFill"><option value="track">/);
  assert.equal(ui.elements.get('generate').disabled,true);
  vm.runInContext("state.regionId='region';state.regions=[{start:0,end:1,box:[.2,.2,.5,.7],fill:'track'}];state.regionStats={missing_frames:0};update()",ui.context);
  assert.equal(ui.elements.get('generate').disabled,true);
  ui.elements.get('regionConfirm').checked=true;
  ui.elements.get('regionConfirm').onchange();
  assert.equal(ui.elements.get('generate').disabled,false);
  assert.equal(vm.runInContext('payload().region_id',ui.context),'region');
  assert.equal(vm.runInContext('payload().supplement',ui.context),undefined);
  assert.equal(ui.elements.get('supplement').value,'保留之前输入的草稿');
  for (const listener of ui.windowListeners.message) listener({source:ui.parent,data:{type:'cloud-h3-state',engine:'compshare_h3',jobs:[]}});
  assert.equal(ui.elements.get('generate').disabled,true);
  vm.runInContext('generationEngine="local";invalidate();update()',ui.context);
  assert.equal(ui.elements.get('regionConfirm').checked,false);
  assert.equal(vm.runInContext('state.regionId',ui.context),null);
  assert.equal(vm.runInContext('state.regions.length',ui.context),0);
});

test('演员遮罩完成后显示预览，漏检不能确认或生成', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.setTask({id:'region',kind:'region',status:'done',request:{source_id:'source'},result:{duration:2,missing_frames:2}});
  vm.runInContext("Object.assign(state,{sourceId:'source',duration:2,start:0,end:2,mode:'single',people:[{position:'中间',images:[{id:'person'}]}],pending:{id:'region',kind:'region'}});$('referenceMode').value='region_video'",ui.context);
  await vm.runInContext('poll()',ui.context);
  assert.equal(ui.elements.get('regionPreview').hidden,false);
  assert.equal(ui.elements.get('regionConfirm').disabled,true);
  assert.match(ui.elements.get('regionReviewHint').textContent,/2 帧漏检/);
  assert.equal(ui.elements.get('generate').disabled,true);
});

test('未添加的新画框不能沿用旧遮罩，取消草稿后仍需重新确认预览', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',regionId:'old-region',regionStats:{missing_frames:0},regions:[{start:0,end:1,box:[.2,.2,.5,.5]}],duration:2,start:0,end:2,mode:'single',people:[{position:'中间',images:[{id:'person'}]}]});$('referenceMode').value='region_video';$('regionConfirm').checked=true;update()",ui.context);
  const values = {regionLeft:'30',regionTop:'20',regionRight:'60',regionBottom:'80'};
  for (const [id,value] of Object.entries(values)) ui.elements.get(id).value=value;
  ui.elements.get('regionLeft').oninput();
  assert.equal(ui.elements.get('generate').disabled,true);
  assert.equal(ui.elements.get('regionPrepare').disabled,true);
  assert.equal(ui.elements.get('regionCancelDraft').hidden,false);
  ui.elements.get('regionCancelDraft').onclick();
  assert.equal(ui.elements.get('regionPrepare').disabled,false);
  assert.equal(ui.elements.get('generate').disabled,true);
});

test('深度调参生成新深度任务，后续提交引用新结果并保留生成需求', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.elements.get('referenceMode').value = 'extracted_depth';
  ui.elements.get('referenceMode').onchange();
  vm.runInContext("Object.assign(state,{sourceId:'source',depthId:'depth-test',depth:true,mode:'single',duration:8,start:0,end:8,people:[{position:'中间',images:[{id:'image'}]}]}); state.jobs=[{id:'depth-test',kind:'depth',status:'done',request:{controls:{contrast:120}}}]; update()", ui.context);
  ui.elements.get('supplement').value = '保留红色外套';
  ui.elements.get('depthAdjustOpen').onclick();
  assert.equal(ui.elements.get('depthAdjustDialog').open, true);
  const contrast = ui.depthControls.find(input => input.dataset.depthControl === 'contrast');
  assert.equal(contrast.value, '120');
  contrast.value = '135';
  contrast.listeners.input();
  assert.match(ui.elements.get('depthAdjustPreview').style.filter, /contrast\(1\.35\)/);
  ui.setTask({id:'adjusted-depth',status:'queued',request:{adjusted_from:'depth-test'}});
  await ui.elements.get('depthAdjustApply').onclick();
  assert.equal(ui.posts.at(-1).body.adjusted_from, 'depth-test');
  assert.equal(ui.posts.at(-1).body.controls.contrast, 135);
  const depthVideo = ui.elements.get('depthVideo');
  depthVideo.src = 'http://127.0.0.1:7860/api/clone/tasks/depth-test/media';
  depthVideo.hidden = false;
  depthVideo.paused = false;
  depthVideo.currentTime = 2;
  depthVideo.pause = () => { depthVideo.paused = true; };
  let resumed = 0;
  depthVideo.play = () => { depthVideo.paused = false; resumed++; return Promise.resolve(); };
  const depthTab = ui.elements.get('depthTab');
  depthTab.classList.add('active');
  depthTab.click = () => depthTab.onclick();
  ui.setTask({status:'done',result:{duration:8}});
  await vm.runInContext('poll()', ui.context);
  assert.equal(vm.runInContext('payload().depth_id', ui.context), 'adjusted-depth');
  assert.equal(vm.runInContext('payload().supplement.text', ui.context), '保留红色外套');
  assert.equal(depthVideo.src, 'http://127.0.0.1:7860/api/clone/tasks/adjusted-depth/media');
  assert.equal(depthVideo.currentTime, 2);
  assert.equal(depthVideo.paused, false);
  assert.equal(resumed, 1);
});

test("人物整张面板与背景区域接收拖入图片并沿用上传路径", async () => {
  const ui = boot();
  ui.context.URL = {createObjectURL: (file) => `blob:${file.name}`};
  vm.runInContext('upload = async (file) => ({id: file.name, name: file.name, url: `/assets/${file.name}`})', ui.context);
  vm.runInContext('state.people = [{position:"中间", images:[]}, {position:"左侧", images:[]}]; renderPeople()', ui.context);
  const secondSlot = ui.elements.get('slots').querySelectorAll('[data-image-slot]')[1];
  const drop = (target, files) => {
    let prevented = false;
    target.listeners.dragover({dataTransfer: {types: ['Files'], dropEffect: 'none'}, preventDefault() { prevented = true; }});
    assert.equal(prevented, true);
    assert.equal(target.classList.contains('dragover'), true);
    target.listeners.drop({dataTransfer: {files}, preventDefault() { prevented = true; }});
    assert.equal(target.classList.contains('dragover'), false);
  };
  drop(secondSlot, [{name: 'front.png', type: 'image/png'}, {name: 'side.jpg', type: 'image/jpeg'}]);
  await new Promise(setImmediate);
  assert.deepEqual([...vm.runInContext('state.people.map(p => p.images.map(i => i.id))', ui.context)].map((ids) => [...ids]), [[], ['front.png', 'side.jpg']]);
  drop(ui.elements.get('cloudDepthOptions'), [{name: 'room.webp', type: 'image/webp'}]);
  await new Promise(setImmediate);
  assert.equal(vm.runInContext('state.backgroundImage.id', ui.context), 'room.webp');
  assert.equal(ui.elements.get('backgroundImageName').textContent, 'room.webp');
});

test("选中生成结果后空格键在页面任意非输入区域切换播放状态", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  const result = ui.elements.get("resultVideo");
  let plays = 0;
  let pauses = 0;
  result.paused = true;
  result.play = () => { plays++; result.paused = false; return Promise.resolve(); };
  result.pause = () => { pauses++; result.paused = true; };
  vm.runInContext('showResultInPreview({id:"generated",result:{video:"/outputs/generated.mp4"}})', ui.context);
  assert.equal(plays, 1);
  assert.equal(ui.parentMessages.at(-1).available, true);
  const onSpace = ui.documentListeners.find(listener => listener.name === "keydown" && listener.capture).fn;
  const target = new ui.HTMLElementMock();
  const key = (target, repeat = false) => {
    let prevented = 0;
    let stopped = 0;
    onSpace({code: "Space", target, repeat, preventDefault() { prevented++; }, stopImmediatePropagation() { stopped++; }});
    return {prevented, stopped};
  };
  assert.deepEqual(key(target), {prevented: 1, stopped: 1});
  assert.equal(pauses, 1);
  assert.deepEqual(key(target), {prevented: 1, stopped: 1});
  assert.equal(plays, 2);
  assert.deepEqual(key(target, true), {prevented: 0, stopped: 0});
  assert.equal(plays, 2);
  const input = new ui.HTMLElementMock();
  input.matches = () => true;
  assert.deepEqual(key(input), {prevented: 0, stopped: 0});
  assert.equal(plays, 2);
  for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {type: "clone-toggle-result-playback"}});
  assert.equal(pauses, 2);
  vm.runInContext("sourceView()", ui.context);
  assert.equal(ui.parentMessages.at(-1).available, false);
  assert.deepEqual(key(target), {prevented: 0, stopped: 0});
});

test("生成任务默认展开且保留入口，忽略旧版折叠偏好", async () => {
  for (const preference of [null, 'false', 'true']) {
    const storage = new Map(preference === null ? [] : [['clone-center.queue-panel.expanded.v1', preference]]);
    const ui = boot({}, storage);
    await new Promise(setImmediate);
    assert.equal(ui.elements.has('queueToggle'), true);
    assert.equal(ui.elements.get('queuePanel').hidden, false);
    ui.setTask({kind: 'generate', request: {people: [{}]}});
    await vm.runInContext('poll()', ui.context);
    assert.equal(ui.elements.get('queuePanel').hidden, false);
    assert.equal(String(ui.elements.get('queueCount').textContent), '1');
    assert.equal(storage.get('clone-center.queue-panel.expanded.v1') ?? null, preference);
  }
});

test('手机从预览进入素材，任务轮询不改变当前分区', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("window.matchMedia = () => ({matches:true}); setCloneMobileView('workspace', false);", ui.context);
  ui.elements.get('assetsToggle').onclick();
  assert.equal(vm.runInContext('document.body.dataset.cloneMobileView', ui.context), 'flow');
  await vm.runInContext('poll()', ui.context);
  assert.equal(vm.runInContext('document.body.dataset.cloneMobileView', ui.context), 'flow');
});

test("清理异常从独立接口移除异常任务并显示数量", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  let cleaned = 3;
  ui.context.fetch = async (url) => ({
    ok: true,
    json: async () => url.endsWith("/tasks/cleanup")
      ? { cleaned, deferred: 0 }
      : { items: [], paused: false },
  });
  await ui.elements.get("cleanupQueue").onclick();
  assert.match(ui.elements.get("toast").textContent, /已清理 3 条异常生成任务/);
  assert.equal(ui.elements.get("cleanupQueue").disabled, false);
  cleaned = 0;
  await ui.elements.get("cleanupQueue").onclick();
  assert.equal(ui.elements.get("toast").textContent, "没有可清理的异常任务");
});

test("任务卡隐藏识别摘要与补充需求，保留简洁信息", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.setTask({kind: "generate", request: {people: [{prepared_images: ["front", "side", "back"]}], reference_summary: ["same_person_multiview"], supplement: {text: "替换人物"}}});
  await vm.runInContext("poll()", ui.context);
  const text = ui.created.map(item => item.textContent || "").join(" ");
  assert.doesNotMatch(text, /已识别|本次补充需求|原分辨率/);
});

test("完成任务可用裁剪参考视频打开双屏及划像对比", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext('openVideoCompare({id:"compare-job",request:{depth_id:"depth-test",source_name:"参考片"},result:{video:"/outputs/generated.mp4"}})', ui.context);
  assert.equal(ui.elements.get("videoCompareSource").src, "http://127.0.0.1:7860/api/clone/tasks/depth-test/source");
  assert.equal(ui.elements.get("videoCompareResult").src, "http://127.0.0.1:7860/outputs/generated.mp4");
  assert.equal(ui.elements.get("videoCompareDialog").hidden, false);
  vm.runInContext('setCompareMode("wipe")', ui.context);
  assert.equal(ui.elements.get("videoCompareStage").classList.contains("wipe"), true);
  assert.equal(ui.elements.get("videoCompareWipe").hidden, false);
  const exported = ui.elements.get("exportVideoCompare").listeners.click();
  const message = ui.parentMessages.at(-1);
  assert.equal(message.type, "clone-export-compare");
  assert.equal(message.taskId, "compare-job");
  assert.equal(message.variant, "original");
  assert.equal(ui.elements.get('videoCompareVariants').hidden, true);
  for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {
    type: "clone-export-compare-result", nonce: message.nonce, result: {saved:true,path:"C:/exports/compare.mp4"},
  }});
  await exported;
  assert.equal(ui.elements.get("exportVideoCompare").textContent, "导出对比视频");
  vm.runInContext('closeVideoCompare()', ui.context);
  assert.equal(ui.elements.get("videoCompareDialog").hidden, true);
});

test('对比默认超分，切换保留时间与播放状态并将所选版本交给导出', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext(`openVideoCompare({id:'compare-upscaled',request:{depth_id:'depth-test'},
    result:{video:'/outputs/upscaled.mp4',original_video:'/outputs/original.mp4',upscaled_video:'/outputs/upscaled.mp4'}})`, ui.context);
  const result = ui.elements.get('videoCompareResult');
  assert.equal(result.src, 'http://127.0.0.1:7860/outputs/upscaled.mp4');
  assert.equal(ui.elements.get('videoCompareVariants').hidden, false);
  assert.equal(ui.elements.get('videoCompareUpscaled')['aria-pressed'], 'true');
  result.currentTime = 2; result.duration = 6; result.paused = false;
  let played = 0;
  result.play = () => { played++; return Promise.resolve(); };
  ui.elements.get('videoCompareOriginal').listeners.click();
  assert.equal(result.src, 'http://127.0.0.1:7860/outputs/original.mp4');
  assert.equal(ui.elements.get('videoCompareOriginal')['aria-pressed'], 'true');
  result.onloadedmetadata();
  assert.equal(result.currentTime, 2);
  assert.equal(ui.elements.get('videoCompareSource').currentTime, 2);
  assert.equal(played, 1);
  for (const variant of ['original', 'upscaled']) {
    if (variant === 'upscaled') ui.elements.get('videoCompareUpscaled').listeners.click();
    const pending = ui.elements.get('exportVideoCompare').listeners.click();
    const message = ui.parentMessages.at(-1);
    assert.equal(message.variant, variant);
    for (const listener of ui.windowListeners.message) listener({source:ui.parent,
      data:{type:'clone-export-compare-result',nonce:message.nonce,result:{saved:true,path:'comparison.mp4'}}});
    await pending;
  }
  vm.runInContext('closeVideoCompare()', ui.context);
  assert.equal(result.onloadedmetadata, null);
});

test('云端补生成超分对比使用超分URL，重新打开恢复默认超分', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext(`cloudJobs=[{id:'cloud-compare',kind:'generate',cloud:true,request:{depth_id:'depth-test'},
    result:{video:'https://example.com/original.mp4',original_video:'https://example.com/original.mp4'}}];
    upscaleStates.set('cloud-compare',{status:'done',url:'asset://localhost/upscaled.mp4'});
    openVideoCompare(generationJobs()[0]);`, ui.context);
  assert.equal(ui.elements.get('videoCompareResult').src, 'asset://localhost/upscaled.mp4');
  ui.elements.get('videoCompareOriginal').listeners.click();
  assert.equal(ui.elements.get('videoCompareResult').src, 'https://example.com/original.mp4');
  vm.runInContext('openVideoCompare(generationJobs()[0])', ui.context);
  assert.equal(ui.elements.get('videoCompareResult').src, 'asset://localhost/upscaled.mp4');
});

test("模型设置从服务恢复，保存后提交任务使用独立Base快照", async () => {
  const ui = boot({depth_model:"base"});
  await new Promise(setImmediate);
  ui.elements.get("settingsOpen").onclick();
  assert.equal(ui.elements.get("depthModelSetting").value, "base");
  assert.match(ui.elements.get("depthModelStatus").textContent, /自动下载/);
  await ui.elements.get("saveSettings").onclick();
  assert.equal(ui.posts.at(-1).body.depth_model, "base");
  vm.runInContext('state.sourceId="source-test";state.duration=2;state.end=2;state.mode="single";', ui.context);
  await ui.elements.get("extract").onclick();
  const request = ui.posts.find((p) => p.url.endsWith("/tasks/depth"));
  assert.equal(request.body.depth_model, "base");
  vm.runInContext('state.depthModel="small";', ui.context);
  assert.equal(request.body.depth_model, "base");
});

test("勾选人物遮罩使用quality分割且保持深度模型设置", async () => {
  const ui = boot({depth_model:"small"});
  await new Promise(setImmediate);
  vm.runInContext('state.sourceId="source-test";state.duration=2;state.end=2;', ui.context);
  const mask = ui.elements.get("personMask");
  mask.checked = true;
  mask.onchange();
  assert.match(ui.elements.get("depthHint").textContent, /Small/);
  await ui.elements.get("extract").onclick();
  const masked = ui.posts.find((p) => p.url.endsWith("/tasks/depth"));
  assert.equal(masked.body.depth_model, "small");
  assert.equal(masked.body.remove_background, true);
  assert.equal(masked.body.person_mask_model, "quality");
  mask.checked = false;
  mask.onchange();
  assert.match(ui.elements.get("depthHint").textContent, /Small/);
  await ui.elements.get("extract").onclick();
  const unmasked = ui.posts.filter((p) => p.url.endsWith("/tasks/depth")).at(-1);
  assert.equal(unmasked.body.depth_model, "small");
  assert.equal(unmasked.body.remove_background, false);
  assert.equal(unmasked.body.person_mask_model, undefined);
});

test("节点保存专业模式时仍能勾选人物遮罩并切换人像提取", async () => {
  const ui = boot({depth_mode: "professional", depth_model: "base"});
  await new Promise(setImmediate);
  const mode = ui.elements.get("depthMode");
  const mask = ui.elements.get("personMask");
  assert.equal(mode.value, "professional");
  assert.equal(mask.disabled, false);
  vm.runInContext('state.sourceId="source-test";state.duration=2;state.end=2;', ui.context);
  mask.checked = true;
  mask.onchange();
  assert.equal(mode.value, "portrait");
  await new Promise(setImmediate);
  assert.equal(ui.posts.find((p) => p.url.endsWith("/settings")).body.depth_mode, "portrait");
  await ui.elements.get("extract").onclick();
  const request = ui.posts.find((p) => p.url.endsWith("/tasks/depth"));
  assert.equal(request.body.depth_mode, "portrait");
  assert.equal(request.body.depth_model, "base");
  assert.equal(request.body.remove_background, true);
  assert.equal(request.body.person_mask_model, "quality");
  mode.value = "professional";
  mode.onchange();
  assert.equal(mask.checked, false);
});

test("生成超分98%后done、error、canceled均关闭进度浮层", async () => {
  for (const status of ["done", "error", "canceled"]) {
    const ui = boot();
    await new Promise(setImmediate);
    ui.setTask({kind: "generate", status: "running", phase: "upscale", percent: 98, request: {people: [{}]}});
    await vm.runInContext("poll()", ui.context);
    assert.equal(ui.overlay.hidden, false);
    assert.equal(ui.elements.get("percent").textContent, "98%");
    ui.setTask({status, percent: 100});
    await vm.runInContext("poll()", ui.context);
    assert.equal(ui.overlay.hidden, true);
  }
});

test("轮询只更新运行中任务的进度，保留任务卡与视频缩略图节点", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.setTask({kind: "generate", status: "running", percent: 25, request: {people: [{}]}});
  await vm.runInContext("poll()", ui.context);
  const card = vm.runInContext('queueCards.get("depth-test").card', ui.context);
  const count = ui.created.length;
  ui.setTask({percent: 55, message: "超分 67/120 帧", phase: "upscale"});
  await vm.runInContext("poll()", ui.context);
  assert.equal(vm.runInContext('queueCards.get("depth-test").card', ui.context), card);
  assert.equal(vm.runInContext('queueCards.get("depth-test").progressBar.value', ui.context), 55);
  assert.equal(ui.created.length, count);
});

test("浏览已完成视频隐藏生成浮层，再点击运行中任务恢复", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  const running = {id: "running-test", kind: "generate", status: "running", percent: 55,
    phase: "upscale", message: "超分 67/120 帧", request: {people: [{}]}};
  const completed = {id: "completed-test", kind: "generate", status: "done", percent: 100,
    result: {video: "/outputs/done.mp4"}, request: {people: [{}]}};
  ui.context.fetch = async () => ({ok: true, json: async () => ({items: [running, completed], paused: false})});
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.overlay.hidden, false);
  vm.runInContext('showResultInPreview(state.jobs.find(job => job.id === "completed-test"))', ui.context);
  assert.equal(ui.overlay.hidden, true);
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.overlay.hidden, true);
  const card = vm.runInContext('queueCards.get("running-test").card', ui.context);
  card.listeners.click({target: {closest: () => null}});
  assert.equal(ui.overlay.hidden, false);
  assert.equal(ui.elements.get("percent").textContent, "55%");
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.overlay.hidden, false);
});

test("正式页面全部 ID 依赖存在，启动完成并启动轮询，参数可展开收起", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  assert.ok(ui.requests.some((url) => url.includes("/tasks?")));
  assert.ok(ui.timers.length);
  const button = ui.elements.get("parametersToggle");
  button.listeners.click();
  assert.equal(ui.elements.get("generationParameters").hidden, false);
  assert.equal(button["aria-expanded"], "true");
  button.listeners.click();
  assert.equal(ui.elements.get("generationParameters").hidden, true);
  assert.equal(ui.elements.get("upscale").checked, true);
  assert.equal(ui.elements.get("personMask").checked, false);
  assert.equal(typeof ui.elements.get("personMask").onchange, "function");
});

test("优云引擎同步任务队列并锁定生成参数", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  assert.ok(ui.parentMessages.some(message => message.type === "clone-ready"));
  for (const listener of ui.windowListeners.message) listener({source: ui.context.parent, data: {
    type: "cloud-h3-state", engine: "compshare_h3", jobs: [{
      id: "cloud-clone", kind: "generate", cloud: true, status: "queued", percent: 0,
      request: {people: [{}]}, message: "预计剩余 60 秒",
    }],
  }});
  assert.equal(ui.elements.get("steps").disabled, true);
  assert.equal(ui.elements.get("seed").disabled, true);
  assert.equal(vm.runInContext('cloudJobs[0].id', ui.context), "cloud-clone");
  assert.equal(String(ui.elements.get("queueCount").textContent), "1");
  assert.equal(ui.elements.get("queuePanel").hidden, false);
  ui.elements.get("upscale").checked = true;
  assert.equal(vm.runInContext("payload().upscale", ui.context), false);
});

test("云端同步不静默更改目标，深度模式要求背景图片和场景说明", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.elements.get('referenceMode').value = 'extracted_depth';
  ui.elements.get('referenceMode').onchange();
  const send = referenceType => {
    for (const listener of ui.windowListeners.message) listener({source:ui.parent,data:{
      type:'cloud-h3-state',engine:'compshare_h3',referenceType,jobs:[],
    }});
  };
  vm.runInContext("Object.assign(state,{sourceId:'a',depthId:'b',depth:true,mode:'single',duration:8,start:0,end:8,people:[{position:'中间',images:[{id:'c'}]}]})", ui.context);
  send('source');
  assert.equal(ui.elements.get('cloudDepthOptions').hidden,false);
  assert.equal(vm.runInContext('payload().reference_type',ui.context),'depth');
  assert.equal(ui.elements.has('prompt'), false);
  assert.match(readFileSync(new URL('../web/clone-center/index.html', import.meta.url), 'utf8'), /aria-label="生成需求"/);
  assert.equal(ui.elements.get('generate').disabled,true);
  send('depth');
  assert.equal(ui.elements.get('cloudDepthOptions').hidden,false);
  assert.equal(ui.elements.get('generate').disabled,true);
  vm.runInContext("state.backgroundImage={id:'d',name:'background.png'}; update()",ui.context);
  assert.equal(ui.elements.get('generate').disabled,true);
  ui.elements.get('sceneText').value='场景图A是雨夜街道';
  vm.runInContext('update()',ui.context);
  assert.equal(ui.elements.get('generate').disabled,false);
  assert.equal(vm.runInContext('payload().background_image_id',ui.context),'d');
});

test("已有深度视频与原视频直传均可跳过深度提取直接生成", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'a',depthId:null,depth:false,mode:'single',duration:8,start:1,end:7,people:[{position:'中间',images:[{id:'c'}]}]})", ui.context);
  const select = ui.elements.get('referenceMode');
  select.value = 'source_video';
  select.onchange();
  assert.equal(ui.elements.get('depthExtractionOptions').hidden, true);
  assert.equal(ui.elements.get('depthTab').hidden, true);
  assert.equal(ui.elements.get('generate').disabled, false);
  assert.match(ui.elements.get('referenceModeHint').textContent, /可能保留原演员/);
  assert.equal(vm.runInContext('JSON.stringify({reference_mode:payload().reference_mode,source_id:payload().source_id,start:payload().start,end:payload().end})', ui.context),
    '{"reference_mode":"source_video","source_id":"a","start":1,"end":7}');
  select.value = 'depth_video';
  select.onchange();
  assert.equal(ui.elements.get('generate').disabled, false);
  assert.match(ui.elements.get('referenceModeHint').textContent, /只进入逐帧深度控制/);
});

test("克隆中心右上角随工作台余额与引擎状态更新", async () => {
  const ui = boot();
  const badge = ui.elements.get("cloudPoints");
  const send = (data) => {
    for (const listener of ui.windowListeners.message) listener({source: ui.parent, data});
  };
  send({type: "cloud-h3-balance", visible: true, label: "优云智算可用积分 850"});
  assert.equal(badge.hidden, false);
  assert.equal(badge.textContent, "优云智算可用积分 850");
  send({type: "cloud-h3-balance", visible: true, label: "优云智算可用积分 600"});
  assert.equal(badge.textContent, "优云智算可用积分 600");
  send({type: "cloud-h3-balance", visible: false});
  assert.equal(badge.hidden, true);
});

test("克隆任务无超分时可补生成，处理中防重复，完成后提供下载", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.setTask({kind: "generate", status: "done", result: {video: "/outputs/local.mp4"},
    request: {source_name: "本地原片", people: [{}]}});
  await vm.runInContext("poll()", ui.context);
  const menuButtons = () => {
    vm.runInContext("openTaskMenu(generationJobs()[0], {getAttribute:()=> 'false', setAttribute(){}, getBoundingClientRect:()=>({right:300,bottom:100})})", ui.context);
    return ui.created.filter(item => item.tagName === "button").slice(-5);
  };
  let buttons = menuButtons();
  assert.equal(buttons[2].textContent, "生成超分视频");
  assert.equal(buttons[2].disabled, false);
  const clicked = buttons[2].listeners.click({stopPropagation() {}});
  const message = ui.parentMessages.at(-1);
  assert.equal(message.type, "clone-upscale");
  assert.equal(message.taskId, "depth-test");
  assert.equal(message.cloud, false);
  for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {type: "clone-upscale-result", nonce: message.nonce}});
  await clicked;
  for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {
    type: "cloud-h3-state", engine: "local", jobs: [], upscales: [{sourceId: "depth-test", status: "running"}],
  }});
  buttons = menuButtons();
  assert.equal(buttons[2].textContent, "超分生成中…");
  assert.equal(buttons[2].disabled, true);
  for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {
    type: "cloud-h3-state", engine: "local", jobs: [], upscales: [{sourceId: "depth-test", status: "done", output: "/outputs/local-2x.mp4"}],
  }});
  buttons = menuButtons();
  assert.equal(buttons[2].textContent, "下载超分视频");
  assert.equal(vm.runInContext("generationJobs()[0].result.upscaled_video", ui.context), "/outputs/local-2x.mp4");
  const cloud = {id: "cloud-clone", kind: "generate", cloud: true, status: "done", created_at: 1790181293,
    request: {source_name: "云端参考视频", people: [{}]}, result: {video: "https://example.com/cloud.mp4"}};
  const sendCloud = (record) => {
    for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {
      type: "cloud-h3-state", engine: "compshare_h3", jobs: [cloud], upscales: record ? [record] : [],
    }});
  };
  sendCloud({sourceId: "cloud-clone", status: "failed", error: "上次超分失败"});
  buttons = menuButtons();
  assert.equal(buttons[2].textContent, "生成超分视频");
  assert.equal(buttons[2].disabled, false);
  const cloudClicked = buttons[2].listeners.click({stopPropagation() {}});
  const cloudMessage = ui.parentMessages.at(-1);
  assert.equal(cloudMessage.taskId, "cloud-clone");
  assert.equal(cloudMessage.cloud, true);
  for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {type: "clone-upscale-result", nonce: cloudMessage.nonce}});
  await cloudClicked;
  sendCloud({sourceId: "cloud-clone", status: "done", url: "http://127.0.0.1:7860/outputs/cloud-2x.mp4"});
  buttons = menuButtons();
  assert.equal(buttons[2].textContent, "下载超分视频");
  assert.equal(vm.runInContext("generationJobs()[0].result.upscaled_video", ui.context), "http://127.0.0.1:7860/outputs/cloud-2x.mp4");
});

test("云端排队任务可打开耗时进度，完成状态自动切换到结果", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  const send = (status, result) => {
    for (const listener of ui.windowListeners.message) listener({source: ui.parent, data: {
      type: "cloud-h3-state", engine: "compshare_h3", jobs: [{
        id: "cloud-progress", kind: "generate", cloud: true, status,
        created_at: Math.floor(Date.now() / 1000) - 125, percent: 0,
        message: "预计剩余 60 秒", request: {people: [{}]}, result,
      }],
    }});
  };
  send("queued", null);
  const card = vm.runInContext('queueCards.get("cloud-progress").card', ui.context);
  assert.equal(card.classList.contains('can-preview'), true);
  card.listeners.click({target: {closest: () => null}});
  assert.equal(ui.overlay.hidden, false);
  assert.equal(ui.overlay.classList.contains('cloud-active'), true);
  assert.match(ui.elements.get('progressDetail').textContent, /已用 2 分/);
  send("running", null);
  assert.equal(ui.overlay.hidden, false);
  send("done", {video:"https://example.com/video.mp4"});
  assert.equal(ui.overlay.hidden, true);
  assert.equal(ui.elements.get('resultVideo').hidden, false);
});

test("本地和优云克隆任务同时显示，旧云任务缺少请求快照也不中断列表", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.setTask({kind: "generate", created_at: 1790132952, request: {source_name: "本地源片", people: [{}]}});
  await vm.runInContext("poll()", ui.context);
  for (const listener of ui.windowListeners.message) listener({source: ui.context.parent, data: {
    type: "cloud-h3-state", engine: "local", jobs: [{
      id: "legacy-cloud-clone", kind: "generate", cloud: true, created_at: 1790181293,
      status: "done", percent: 100,
      result: {video: "https://example.com/clone.mp4"},
    }],
  }});
  assert.equal(String(ui.elements.get("queueCount").textContent), "2");
  assert.equal(vm.runInContext('queueCards.has("depth-test") && queueCards.has("legacy-cloud-clone")', ui.context), true);
  assert.equal(vm.runInContext('generationJobs()[0].id', ui.context), "legacy-cloud-clone");
  assert.equal(ui.elements.get("queuePanel").hidden, false);
});

test("旧工作台未发送云端创建时间时仍将云端复刻显示在列表前面", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.setTask({kind: "generate", created_at: 1790132952, request: {people: [{}]}});
  await vm.runInContext("poll()", ui.context);
  for (const listener of ui.windowListeners.message) listener({source: ui.context.parent, data: {
    type: "cloud-h3-state", engine: "compshare_h3", jobs: [{
      id: "01a0cf1e-bd94-7066-9d48-35943f2448ff", kind: "generate", cloud: true,
      status: "done", request: {source_name: "案例视频2.mp4", people: [{}]},
      result: {video: "https://example.com/clone.mp4"},
    }],
  }});
  assert.equal(vm.runInContext("generationJobs()[0].id", ui.context), "01a0cf1e-bd94-7066-9d48-35943f2448ff");
});

test("完整初始化后深度进度与详细消息持续更新，完成和失败均恢复操作", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext('state.pending = {id:"depth-test",kind:"depth"}; state.busy = true;', ui.context);
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("percent").textContent, "36%");
  assert.equal(ui.elements.get("progressDetail").textContent, "加载深度模型权重");
  ui.setTask({ percent: 82, message: "人物分割 40/48 帧" });
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("percent").textContent, "82%");
  assert.equal(ui.elements.get("progressDetail").textContent, "人物分割 40/48 帧");
  ui.setTask({ status: "done", percent: 100, result: { duration: 2 } });
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("percent").textContent, "100%");
  assert.equal(vm.runInContext("state.depth && !state.busy && state.pending === null", ui.context), true);
  assert.equal(ui.overlay.hidden, true);
  vm.runInContext('state.pending = {id:"depth-test",kind:"depth"}; state.busy = true;', ui.context);
  ui.setTask({ status: "error", message: "深度模型加载失败" });
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("toast").textContent, "深度模型加载失败");
  assert.equal(vm.runInContext("state.busy", ui.context), false);
});

test("补充需求随当前提交绑定人物轨迹，不进入默认请求", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext('state.people=[{trackId:7,position:"左侧",images:[]}];', ui.context);
  ui.elements.get("supplement").value = "只替换左侧人物";
  ui.elements.get("supplementTarget").value = "subject:1:7";
  const request = vm.runInContext("payload()", ui.context);
  assert.deepEqual(JSON.parse(JSON.stringify(request.supplement)), {
    text: "只替换左侧人物",
    target: {kind: "subject", subject_index: 1, track_id: 7},
  });
  ui.elements.get("supplement").value = "";
  assert.equal(vm.runInContext("payload().supplement", ui.context), undefined);
});

test("提交防重、成功清空及失败保留补充草稿", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.elements.get("supplement").value = "黑色夹克";
  ui.elements.get("supplementTarget").value = "all";
  ui.elements.get("generate").disabled = false;
  let resolveRequest;
  let calls = 0;
  ui.context.fetch = () => { calls++; return new Promise(resolve => { resolveRequest = resolve; }); };
  const first = ui.elements.get("generate").onclick();
  await ui.elements.get("generate").onclick();
  assert.equal(calls, 1);
  ui.context.fetch = async () => ({ ok: true, json: async () => ({ items: [], paused: false }) });
  resolveRequest({ ok: true, json: async () => ({ id: "submitted" }) });
  await first;
  assert.equal(ui.elements.get("supplement").value, "");
  ui.elements.get("supplement").value = "失败时保留";
  ui.elements.get("generate").disabled = false;
  ui.context.fetch = async () => { throw Error("network failed"); };
  await ui.elements.get("generate").onclick();
  assert.equal(ui.elements.get("supplement").value, "失败时保留");
});

test("旧请求完成不清除新草稿，同视频参数失效保留需求，换视频清空", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  ui.elements.get("supplement").value = "旧需求";
  ui.elements.get("supplementTarget").value = "all";
  ui.elements.get("generate").disabled = false;
  let resolveRequest;
  ui.context.fetch = () => new Promise(resolve => { resolveRequest = resolve; });
  const pending = ui.elements.get("generate").onclick();
  await new Promise(setImmediate);
  ui.elements.get("supplement").value = "新的草稿";
  ui.context.fetch = async () => ({ ok: true, json: async () => ({ items: [], paused: false }) });
  resolveRequest({ ok: true, json: async () => ({ id: "submitted" }) });
  await pending;
  assert.equal(ui.elements.get("supplement").value, "新的草稿");
  vm.runInContext("invalidate()", ui.context);
  assert.equal(ui.elements.get("supplement").value, "新的草稿");
  vm.runInContext("loadVideo('next.mp4', '下一条视频')", ui.context);
  assert.equal(ui.elements.get("supplement").value, "");
});

test('轻量多人缺图可直接定位，补齐或修正为一人后可提交且保留区间草稿', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',mode:'multi',duration:6,start:0,end:6,people:[{position:'左侧',images:[{id:'first'}]},{position:'右侧',images:[]}]});renderPeople();update()", ui.context);
  assert.equal(ui.elements.get('generate').disabled, true);
  assert.match(ui.elements.get('generateHint').textContent, /人物 2 尚未添加参考图/);
  assert.equal(ui.elements.get('completePerson').hidden, false);
  ui.elements.get('completePerson').onclick();
  assert.equal(ui.elements.get('activePerson').value, '1');
  ui.elements.get('supplement').value = '保留原片背景';
  ui.elements.get('supplementTarget').value = 'subject:1:1';
  vm.runInContext("setRange('out', 5)", ui.context);
  assert.equal(ui.elements.get('supplement').value, '保留原片背景');
  assert.equal(ui.elements.get('supplementTarget').value, 'subject:1:1');
  assert.equal(vm.runInContext('state.people.length', ui.context), 2);
  vm.runInContext("state.people[1].images=[{id:'second'}];renderPeople();update()", ui.context);
  assert.equal(ui.elements.get('generate').disabled, false);
  assert.equal(ui.elements.get('generateHint').hidden, true);
  assert.equal(ui.elements.get('completePerson').hidden, true);
  vm.runInContext("state.people[1].images=[];update()", ui.context);
  ui.elements.get('personCount').value = '1';
  ui.elements.get('personCount').onchange();
  assert.equal(ui.elements.get('generate').disabled, false);
  assert.equal(vm.runInContext('payload().supplement.text', ui.context), '保留原片背景');
});

test('提交等待期间调整视频区间，旧响应不能清空保留的提示词', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',mode:'single',duration:6,start:0,end:6,people:[{position:'中间',images:[{id:'person'}]}]});update()", ui.context);
  ui.elements.get('supplement').value = '保留背景';
  let resolveRequest;
  ui.context.fetch = () => new Promise(resolve => { resolveRequest = resolve; });
  const pending = ui.elements.get('generate').onclick();
  await new Promise(setImmediate);
  vm.runInContext("setRange('out', 5)", ui.context);
  ui.context.fetch = async () => ({ok:true,json:async () => ({items:[],paused:false})});
  resolveRequest({ok:true,json:async () => ({id:'old-submission'})});
  await pending;
  assert.equal(ui.elements.get('supplement').value, '保留背景');
});

test('统一素材无需人数、人物位置或图片，视频与需求齐备即可生成', async () => {
  const ui = boot({}, new Map(), true);
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',url:'source.mp4',name:'source.mp4',duration:6,start:0,end:6});update()", ui.context);
  assert.equal(ui.elements.get('generate').disabled, true);
  ui.elements.get('supplement').value = '保持 <Video 1> 动作，改为水彩';
  ui.elements.get('supplement').oninput();
  assert.equal(ui.elements.get('generate').disabled, false);
  const request = JSON.parse(vm.runInContext('JSON.stringify(payload())', ui.context));
  assert.equal(request.input_mode, 'materials');
  assert.deepEqual(request.reference_images, []);
  assert.equal(request.people, undefined);
  assert.equal(request.supplement, undefined);
  vm.runInContext("setRange('out', 5)", ui.context);
  assert.equal(ui.elements.get('supplement').value, '保持 <Video 1> 动作，改为水彩');
});

test('旧轻量入口的动物替换预览不混入人物服装、示例道具或参考图尾帧', async () => {
  const ui = boot();
  await new Promise(setImmediate);
  const prompt = vm.runInContext(`lightweightSourcePrompt([
    {position:'left',images:['duck1']},{position:'right',images:['duck2']}
  ],13.302993,13,{text:'将两只小鸡换成图片里的两只鸭子',target:{kind:'all'}})`, ui.context);
  assert.match(prompt, /<Picture 1>/);
  assert.match(prompt, /<Picture 2>/);
  assert.match(prompt, /screen left/);
  assert.match(prompt, /screen right/);
  assert.equal(prompt.match(/将两只小鸡换成图片里的两只鸭子/g).length, 1);
  assert.doesNotMatch(prompt, /person|garment|clothing|hair|face|collar|sleeve|sunglasses|hat|microphone|photorealistic/i);
  assert.match(prompt, /including the final frame/);
  assert.match(prompt, /source visual style/);
  assert.match(prompt, /source visual style for unchanged content/);
  assert.match(prompt, /replacement subjects use the rendering style explicitly requested by the user/);
  assert.match(prompt, /Retime the 13.303-second source/);
});

test('统一素材重排按 ID 改写引用，删除已引用图片阻止生成', async () => {
  const ui = boot({}, new Map(), true);
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',url:'source.mp4',duration:6,start:0,end:6,materials:[{id:'a',key:'ka',name:'a.png'},{id:'b',key:'kb',name:'b.png'}]})", ui.context);
  ui.elements.get('supplement').value = '<Picture 1> 和 <Picture 2> 使用 <Video 1> 的动作';
  vm.runInContext('const previous = materialEntries();state.materials.reverse();materialReferencesChanged(previous)', ui.context);
  assert.equal(ui.elements.get('supplement').value, '<Picture 2> 和 <Picture 1> 使用 <Video 1> 的动作');
  vm.runInContext('const beforeRemoval = materialEntries();state.materials.pop();materialReferencesChanged(beforeRemoval)', ui.context);
  assert.match(ui.elements.get('supplement').value, /已移除素材：a.png/);
  assert.equal(ui.elements.get('generate').disabled, true);
});

test('统一素材自动编译后提交最终提示词，原文持续留在编辑器', async () => {
  const ui = boot({}, new Map(), true);
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',url:'source.mp4',duration:6,start:0,end:6})", ui.context);
  ui.elements.get('supplement').value = '保留 <Video 1> 动作';
  ui.elements.get('supplement').oninput();
  const requests = [];
  ui.context.fetch = async (url, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : null;
    if (body) requests.push({url,body});
    const data = url.endsWith('/compile-prompt') ? {prompt:'Preserve <Video 1> motion.',optimizer:{source:'assistant',name:'测试助手'},manifest:[]}
      : url.endsWith('/tasks/generate') ? {id:'submitted'} : {items:[],paused:false};
    return {ok:true,json:async()=>data};
  };
  await ui.elements.get('generate').onclick();
  assert.equal(requests.length, 2);
  assert.equal(requests[1].body.prompt, 'Preserve <Video 1> motion.');
  assert.equal(requests[1].body.user_prompt, '保留 <Video 1> 动作');
  assert.equal(ui.elements.get('supplement').value, '保留 <Video 1> 动作');
  assert.match(ui.elements.get('materialOptimizerState').textContent, /测试助手/);
});

for (const engine of ['local','compshare_h3']) {
  for (const source of ['template','assistant']) test(`${source}提示词进入${engine}生成且不携带对象蒙板`, async () => {
    const ui = boot({},new Map(),true);
    await new Promise(setImmediate);
    vm.runInContext(`Object.assign(state,{sourceId:'source',url:'source.mp4',duration:6,start:0,end:6});generationEngine='${engine}';materialCloudProtocol=true`,ui.context);
    ui.elements.get('supplement').value = '把鸭子换成真实鸭，原字幕不动';
    ui.elements.get('supplement').oninput();
    const requests=[];
    ui.context.fetch=async (url,options={})=> {
      const body=options.body?JSON.parse(options.body):null;
      if(body) requests.push({url,body});
      const value=url.endsWith('/compile-prompt')?{prompt:'default template <Video 1>',optimizer:{source,name:source==='assistant'?'测试助手':'默认克隆模板'},manifest:[]}
        :url.endsWith('/tasks/generate')?{id:'submitted'}:{items:[],paused:false};
      return {ok:true,json:async()=>value};
    };
    const pending=ui.elements.get('generate').onclick();
    await new Promise(setImmediate);
    let request;
    if(engine==='local') request=requests.find(item=>item.url.endsWith('/tasks/generate')).body;
    else {
      const sent=ui.parentMessages.findLast(item=>item.type==='clone-cloud-submit');
      assert.ok(sent);
      request=sent.request;
      for(const listener of ui.windowListeners.message) listener({source:ui.parent,data:{type:'clone-cloud-submit-result',nonce:sent.nonce,taskId:'cloud-created'}});
    }
    await pending;
    assert.equal(request.prompt,'default template <Video 1>');
    assert.equal(request.user_prompt,'把鸭子换成真实鸭，原字幕不动');
    assert.equal(request.optimizer.source,source);
    assert.equal(request.preservation,undefined);
    assert.equal(request.preservation_settings,undefined);
    assert.equal(ui.elements.has('configurePreservation'),false);
    assert.equal(ui.elements.has('preserveDialog'),false);
    assert.match(ui.elements.get('materialOptimizerState').textContent,source==='assistant'?/测试助手/:/默认克隆模板/);
  });

  test(`助手错误停止${engine}提交并保留原需求`,async()=> {
    const ui=boot({},new Map(),true);
    await new Promise(setImmediate);
    vm.runInContext(`Object.assign(state,{sourceId:'source',url:'source.mp4',duration:6,start:0,end:6});generationEngine='${engine}'`,ui.context);
    ui.elements.get('supplement').value='原需求';
    ui.elements.get('supplement').oninput();
    let calls=0;
    ui.context.fetch=async()=>{calls++;return {ok:false,json:async()=>({detail:'AI 助手暂不可用，未使用默认模板'})};};
    await ui.elements.get('generate').onclick();
    assert.equal(calls,1);
    assert.equal(ui.elements.get('supplement').value,'原需求');
    assert.match(ui.elements.get('materialOptimizerState').textContent,/编译失败/);
    assert.match(ui.elements.get('toast').textContent,/未使用默认模板/);
    assert.equal(ui.parentMessages.some(item=>item.type==='clone-cloud-submit'),false);
  });
}

test('优化期间编辑需求拒绝旧结果，不提交或覆盖当前草稿', async () => {
  const ui = boot({}, new Map(), true);
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',url:'source.mp4',duration:6,start:0,end:6})", ui.context);
  ui.elements.get('supplement').value = '旧需求';
  ui.elements.get('supplement').oninput();
  let finish;
  let calls = 0;
  ui.context.fetch = () => { calls++; return new Promise(resolve => { finish = resolve; }); };
  const pending = ui.elements.get('generate').onclick();
  await new Promise(setImmediate);
  ui.elements.get('supplement').value = '新的需求';
  ui.elements.get('supplement').oninput();
  finish({ok:true,json:async()=>({prompt:'旧结果',optimizer:{source:'passthrough'}})});
  await pending;
  assert.equal(calls, 1);
  assert.equal(ui.elements.get('supplement').value, '新的需求');
  assert.match(ui.elements.get('toast').textContent, /已变化/);
});

test('旧服务原文直通不能冒充新模板或助手优化结果提交',async()=> {
  const ui=boot({},new Map(),true);
  await new Promise(setImmediate);
  vm.runInContext("Object.assign(state,{sourceId:'source',url:'source.mp4',duration:6,start:0,end:6})",ui.context);
  ui.elements.get('supplement').value='原需求';
  ui.elements.get('supplement').oninput();
  let calls=0;
  ui.context.fetch=async()=>{calls++;return {ok:true,json:async()=>({prompt:'原需求',optimizer:{source:'passthrough'}})};};
  await ui.elements.get('generate').onclick();
  assert.equal(calls,1);
  assert.match(ui.elements.get('toast').textContent,/版本不兼容/);
  assert.equal(ui.elements.get('supplement').value,'原需求');
});

test('新协议无人物字段，旧安装版桥接保持统一素材顺序与手动提示词', async () => {
  const ui = boot({}, new Map(), true);
  await new Promise(setImmediate);
  vm.runInContext("submitCloudClone({input_mode:'materials',reference_images:['a','b'],prompt:'user prompt',manual_prompt:true})", ui.context);
  let request = ui.parentMessages.findLast(message => message.type === 'clone-cloud-submit').request;
  assert.deepEqual(JSON.parse(JSON.stringify(request.people)), [{images:['a','b']}]);
  assert.equal(request.manual_prompt, true);
  assert.equal(request.prompt, 'user prompt');
  for (const listener of ui.windowListeners.message)
    listener({source:ui.parent,data:{type:'cloud-h3-state',engine:'compshare_h3',materialInput:'v1',jobs:[]}});
  vm.runInContext("submitCloudClone({input_mode:'materials',reference_images:['a','b'],prompt:'user prompt',manual_prompt:true})", ui.context);
  request = ui.parentMessages.findLast(message => message.type === 'clone-cloud-submit').request;
  assert.equal(request.people, undefined);
});
