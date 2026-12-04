import { workCardActions, workCardInfo, workCardName } from './work-card.js';
import {bindVideoComparison,saveComparisonSources} from './video-comparison.js';
import {loadExampleMaterials} from './workflow-examples.js';
import {mountCloneHeader} from './clone-toolbar.js';
import {bindClusterSettings,clusterLabel} from './cluster-settings.js';
import {bindWorkflowCenter,bindVideoWorkflowSelector} from './workflow-center.js?v=0.4.182';
import {checkGenerationService,promptToStartGenerationService,startBrowserGenerationService} from './generation-service.js';
import {bindImageDownloads} from './image-download.js';
import {bindWorksBatch} from './works-batch.js?v=20261130-ctrl-delete';
let worksBatch;
import {cloudTaskVisible,currentCloudScope,workVisible} from './cloud-scope.js';
import {cloudErrorText, taskFailureText} from './cloud-error-zh.js';
import {hideArchivedVideoFiles, hideLanExecutions, RemoteTaskArchive, ResultSaveQueue} from './remote-tasks.js?v=20261202-local-video-sync';
import { bindAssistantChat } from "./assistant-chat.js";
import { bindLocalAssistant, localAssistantCommand } from './local-assistant.js';
import { bindQwenKeySettings } from './qwen-key-settings.js';
import { readNativeMaterial, isNativeMaterial } from './clone-center/native-materials.js';
import { prepareCloudReferenceVideo } from './clone-center/cloud-video.js';
import { materialTemplate, materialReplacement } from './clone-center/material-template.js';
import { bindResolutionSelectors, displayResolution, isSelectableResolution, resolutionAspect } from "./resolution-selectors.js";
import {taskSeconds, taskTimeLabel} from './task-time.js';
import { SubmissionQueue } from './submission-queue.js';
import {uploadJson,uploadText} from './media-upload.js';
import {bindDepthTool} from './depth-tool.js';
import { ASSISTANT_PRESETS, activeLocalAssistant, assistantModeProviders, normalizedAssistantUrl, preferredAssistantModel } from "./assistant-providers.js";
import { AssetPicker, appendAssetFiles } from "./assets.js";
import './generation-eta.js';
import { CLOUD_SPEC, cloudOptions, mapLocalResolution, cloudSourcePrompt, lightweightSourcePrompt, buildCloudPayload, fileDataUrl, savedCloudTasks, saveCloudTask, removeCloudTask, normalizeCloudTask, mergeCloudTasks, cloudTaskNeedsRefresh, flushCloudTasks, allCloudTasks } from "./cloud-h3.js";
import { platformApi } from './platform-api.js';
import { upscaleRecords, upscaleRecord, saveUpscaleRecord, removeUpscaleRecord, isUpscaleVideo, upscaleSourceName, upscaleVideoLabel } from './upscale-records.js';
import { bindUpscaleSettings } from './upscale-settings.js';
import { assetManifest, normalizeUserReferences, validateReferences } from "./references.js";
import { isH3Prompt, assistantPromptText } from "./prompt-format.js?v=20261028-assistant242";
import { pageCount, lastOffset, worksFailure, LatestRequest, combineAbortSignals, createPoller, ThumbnailLoader } from "./performance.js";
import {NODE_MODE_KEY, NODE_STORAGE_KEY, normalizeNodeAddress, savedNodeAddress, probeNode} from './compute-node.js';
import {ComputePool,bindComputePool} from './compute-pool.js';
import {bindLanSettings} from './lan-settings.js';
import {createNativeLanBridge} from './lan-native.js';
import {connectedLan,lanAssistantProviders,lanAssistantCommand,uploadLanMaterial,lanMyWorks,assertLanTarget} from './lan-client.js';
import {StatusRefresh, boundedStatus, fetchStatusJson} from './status-refresh.js';
import {abnormalTask} from './task-cleanup.js';
import {normalizeApiBase, submissionBase, rebaseServiceMedia, bindServiceAddressSelect} from './service-endpoint.js';
import {readImageVideoFiles} from './image-video-import.js?v=20261021-cors-cache-207';
import {backendTransition} from './acceleration-status.js';
import {IntervalEditor,isIntervalPlaybackKey} from './interval-editor.js';
import {intervalCreationDraft} from './interval-creation.js';
import {bindPreviewVideoControls} from './preview-video-controls.js';
import {bindVideoSourceEditor,prepareVideoSourceDraft} from './video-source-editor.js';
import {bindApiCard,createApiCardModel,bindGenerationPicker,bindGenerationSettings,acceptsGenerationReferences,generationDataUrl,generationPath,generationRequest} from './generation-api.js';
const root = document.querySelector("#minimax-plan");
const qs = (selector) => root.querySelector(selector);
const serviceAddress = bindServiceAddressSelect(qs('.service-api-address'), base => fetchStatusJson(base, '/api/qwen/access', undefined, 10000));
const qsa = (selector) => [...root.querySelectorAll(selector)];
const depthPage = qs('[data-page="depth-video"]');
const depthTool = depthPage && bindDepthTool(depthPage, {
  getBase:async () => {
    if (!window.MinimaxBrowser && !isNode() && !connectedLan()) return aiSetBase();
    await ensureLocalEndpoint();
    return API;
  },
  request:submissionApi,
  sendReference:file => {
    if (assetPicker.references.filter(item=>item.video).length >= 3) {
      throw new Error('视频参考最多支持 3 个，请移除一个再发送。');
    }
    assetPicker.addFiles([file],{mode:'references'});
    if (videoIntervals.enabled) videoIntervals.setEnabled(false);
    assetPicker.setMode('references');
    showPage('workbench');
    videoSourceEditor.showSource();
    qs('.workbench-subtitle').textContent='已添加深度视频参考，可调整入点和出点';
  },
  onSaved:()=>{runtime.worksLoadedAt=0;},
});

const resolutionControls = bindResolutionSelectors(qs('.resolution-select'), qs('.aspect-select'), qs('.resolution-size-select'));
const nativeInvoke = window.__TAURI__.core.invoke;
const nativeLan=createNativeLanBridge(nativeInvoke,{browser:Boolean(window.MinimaxBrowser)});
const invoke = async (name,args) => {
  await nativeLan.ready;
  if(nativeLan.handles(name))return nativeLan.invoke(name,args);
  if ((connectedLan() && ['get_assistant_settings','set_assistant_enabled','save_assistant_providers','fetch_assistant_models','chat_assistant_api','optimize_server_prompt','optimize_assistant_prompt','local_assistant'].includes(name)) || (window.MinimaxLan?.server_enabled&&['optimize_server_prompt','optimize_assistant_prompt'].includes(name))) {
    return lanAssistantCommand(LOCAL_API,name,args);
  }
  if (!window.MinimaxBrowser && (name === 'local_assistant' || args?.request?.baseUrl === 'local://assistant' ||
      (name === 'optimize_server_prompt' && args?.request?.providerId === 'local-assistant'))) {
    return localAssistantCommand(nativeInvoke, name, args);
  }
  return nativeInvoke(name,name==='list_local_works'?{...args,cloudScope:currentCloudScope()}:args);
};
bindImageDownloads(root,{invoke,base:async()=>{await ensureLocalEndpoint();return API;},prepare:async()=>{
  if(runtime.settings?.download_mode==='quick'&&!runtime.settings.download_directory){
    renderDownloadSettings(await invoke('pick_download_directory'));
    return Boolean(runtime.settings.download_directory);
  }
  return true;
}});
const assistantSettings = {enabled:true, error:null, ready:null};
const upscaleSettingsUI = bindUpscaleSettings(root, invoke);
const workflowCenterUI = bindWorkflowCenter(root, invoke);
window.__TAURI__.event?.listen('service-operation-error', event => {
  runtime.serviceCommandError = String(event.payload);
  qs('.hero-status p').textContent = runtime.serviceCommandError;
  notifyError(event.payload);
}).catch(error => console.error(error));
window.__TAURI__.event?.listen('service-operation-state', event => {
  runtime.serviceCommandRunning = Boolean(event.payload.running);
  if (runtime.serviceCommandRunning) {
    qsa('.service-control-actions button').forEach(button => { button.disabled = true; });
    qs('.hero-status p').textContent = event.payload.message || '正在停止本地服务…';
  } else {
    runtime.serviceCommandError = event.payload.ok === false ? event.payload.message : '';
    refreshOverview({force:true}).catch(console.error);
  }
}).catch(error => console.error(error));
let LOCAL_API = window.MinimaxBrowser ? location.origin : "http://127.0.0.1:7860";
let lanNativeIdentity='';
let nodeEnabled = !window.MinimaxBrowser && localStorage.getItem(NODE_MODE_KEY) === 'true' && Boolean(savedNodeAddress());
let API = nodeEnabled ? savedNodeAddress() : LOCAL_API;
const computePool = new ComputePool({persist:async nodes=>{
  const settings=await invoke('set_compute_nodes',{nodes});
  return settings.compute_nodes;
}});
let computePoolUI;
const clusterSettingsUI = bindClusterSettings(root,()=>API,{pool:window.MinimaxBrowser ? null : computePool});
function sendLanContext(){
  const state=window.MinimaxLan;
  const shared={server:state?.server?{device_id:state.server.device_id,device_name:state.server.device_name}:null,
    server_enabled:Boolean(state?.server_enabled),device_name:state?.device_name,assistant:state?.assistant};
  for(const frame of qsa('.image-studio-frame,.clone-center-frame'))if(frame.hasAttribute('src'))frame.contentWindow?.postMessage({type:'workbench-lan-state',state:shared},new URL(frame.src).origin);
}
qsa('.image-studio-frame,.clone-center-frame').forEach(frame=>frame.addEventListener('load',sendLanContext));
let serverPoolSelected = null;
const lanSettingsUI = bindLanSettings(root, {
  base:()=>LOCAL_API, prepare:async()=>{
    if(!window.MinimaxBrowser){
      await nativeLan.ready;
      const endpoint=await nativeLan.endpoint();
      LOCAL_API=endpoint.web_url;
      if(!isNode())API=LOCAL_API;
      lanNativeIdentity=await nativeInvoke('lan_device_identity')||'';
      const response=await fetch(LOCAL_API+'/api/lan/info');
      if(!response.ok||(await response.json()).device_id!==lanNativeIdentity)throw new Error('当前端点不是本机工作台服务，未修改连接或设置');
    }else await ensureLocalEndpoint(false,true);
  }, invoke,
  activateLocal:async()=>{
    if(!(await ensureServiceRuntime()))throw new Error('本机运行环境尚未准备完成');
    await nativeInvoke('start_aux_service');
    await ensureLocalEndpoint(true,true);
  },
  showGroup:group=>showSettingsGroup(group),
  showWorks:()=>{runtime.worksMine=true;showPage('works');loadWorks({force:true});},
  onChange:async state=>{
    const previous=window.MinimaxLan;
    window.MinimaxLan=state;
    if(!state.server_enabled)serverPoolSelected=null;
    if((state.server||state.server_enabled)&&(isNode()||isCloud()))await activateRunMode('local');
    updateRunModeControls();
    syncPlatformShell();
    if(state.server){assistantSettings.enabled=Boolean(state.assistant.enabled);assistantSettings.error=null;}
    else if(previous?.server){const value=await nativeInvoke('get_assistant_settings');assistantSettings.enabled=value.enabled;}
    for(const element of qsa('.local-assistant,.assistant-master-toggle,#workbench-assistant-apis .provider-picker,#workbench-assistant-apis .add-provider')) {
      element.inert=Boolean(state.server);element.setAttribute('aria-disabled',String(Boolean(state.server)));
    }
    let notice=qs('[data-lan-assistant-notice]');
    if(!notice){notice=document.createElement('p');notice.dataset.lanAssistantNotice='';notice.className='subtitle';qs('[data-setting-pane="assistant"]').prepend(notice);}
    notice.hidden=!state.server;
    notice.textContent=state.server?`已连接 ${state.server.device_name}：仅使用服务器配置的 AI 助手，本地不可选。任务优化由服务器分配到节点助手。`:'';
    compileState.fingerprint='';compileState.plan=null;
    window.dispatchEvent(new Event('lan-assistant-state'));
    sendLanContext();
  },
});
const videoWorkflowUI=bindVideoWorkflowSelector(root,()=>API,{onUseExample:useVideoWorkflowExample,readLocalChoices:readLocalWorkflowChoices,useBundled:()=>!isNode(),prepare:async()=>{
  // 首次读取也必须先发现实际端口，不能抢在服务地址初始化之前访问默认端口。
  await Promise.resolve();
  await ensureLocalEndpoint();
}});
const isNode = () => nodeEnabled && (runtime.settings?.generation_engine || localStorage.getItem('minimax-active-generation-engine') || 'local') === 'local';
const isPlatform = () => runtime.settings?.generation_engine === 'platform_h3';
const isCloud = () => ['compshare_h3','platform_h3'].includes(runtime.settings?.generation_engine);
root.addEventListener('video-workflow-selected',()=>renderVideoSteps());
let nativeCloneAvailable = Boolean(window.MinimaxCloudPortal);
const nativeCloneReady = window.MinimaxBrowser ? Promise.resolve() : invoke('cloud_clone_capabilities').then(result => {
  nativeCloneAvailable = result?.native_materials === true;
}).catch(() => {});
const SETTINGS_GROUP_PANES = {
  generation: ['engine', 'performance', 'upscale'],
  connection: ['service'],
  cluster: ['cluster'],
  lan: ['lan'],
  'works-storage': ['works-storage'],
  'upload-cache': ['upload-cache'],
  assistant: ['assistant', 'api-config'],
  'api-config': ['api-config'],
  'assistant-models': ['assistant-models'],
  'qwen-api': ['qwen-api'],
  'workflows': ['workflows'],
  'model-composer': ['model-composer'],
  'model-downloads': ['model-downloads'],
  files: ['storage'],
  app: ['window', 'appearance', 'update'],
  diagnostics: ['about'],
};
function showSettingsGroup(group, target) {
  const browser = window.MinimaxBrowser;
  if (browser && group === 'works-storage') return;
  if (browser?.canManage === false && !browser.settingsPreview && group !== 'app') return;
  if (root.dataset.publicEdition === 'video-clone' && group === 'qwen-api') return;
  const panes = SETTINGS_GROUP_PANES[group];
  if (!panes) return;
  qsa('[data-setting]').forEach(button => {
    const active = button.dataset.setting === group;
    button.classList.toggle('active', active);
    if (active) {
      button.setAttribute('aria-current', 'page');
      button.closest('.settings-nav-group')?.setAttribute('open', '');
    }
    else button.removeAttribute('aria-current');
  });
  qsa('[data-setting-pane]').forEach(pane => pane.classList.toggle('active', panes.includes(pane.dataset.settingPane)));
  if (group === 'generation') upscaleSettingsUI.load();
  if (!browser?.settingsPreview) {
    if (group === 'files') loadStorageSettings();
    if (group === 'cluster') clusterSettingsUI.load();
    if (group === 'lan') lanSettingsUI.load();
    if (group === 'works-storage') lanSettingsUI.loadStorage().catch(notifyError);
    if (group === 'upload-cache') lanSettingsUI.loadCache().catch(notifyError);
    if (group === 'qwen-api') qwenKeySettings.load();
    if (group === 'api-config' || group === 'assistant') void refreshCompanions();
    if (group === 'api-config') void generationApiSettings.refresh({showError:true});
    if (group === 'assistant') generationApiSettings.selectCategory('assistant');
    if (['workflows','model-composer','model-downloads'].includes(group)) workflowCenterUI.load(group);
  }
  const page = qs('[data-page="settings"]');
  if (target) {
    target.closest('details')?.setAttribute('open', '');
    requestAnimationFrame(() => target.scrollIntoView({block:'center'}));
  } else {
    page.scrollTop = 0;
    qs('.settings-content').scrollTop = 0;
  }
}
function renderSettingsMode() {
  const mode = isNode() ? 'node' : runtime.settings?.generation_engine || 'local';
  qsa('.settings-mode-only').forEach(element => {
    element.hidden = !element.dataset.settingsModes.split(' ').includes(mode);
  });
}
function bindSettingsSearch() {
  const input = qs('.settings-search');
  const results = qs('.settings-search-results');
  const rows = qsa('.settings-content .setting, .settings-content .provider-field');
  const update = () => {
    const query = input.value.trim().toLocaleLowerCase();
    results.replaceChildren();
    if (!query) { results.hidden = true; return; }
    const matches = rows.filter(row => {
      if (row.hidden || row.closest('.settings-mode-only[hidden]')) return false;
      if (row.closest('[data-browser-unavailable]')) return false;
      if (root.dataset.publicEdition === 'video-clone' && row.closest('[data-setting-pane="qwen-api"]')) return false;
      return row.textContent.toLocaleLowerCase().includes(query);
    }).slice(0, 12);
    if (!matches.length) {
      const empty = document.createElement('div');
      empty.className = 'settings-search-empty';
      empty.textContent = '没有找到设置项';
      results.append(empty);
    }
    for (const row of matches) {
      const pane = row.closest('[data-setting-pane]');
      const group = Object.keys(SETTINGS_GROUP_PANES).find(key => SETTINGS_GROUP_PANES[key].includes(pane?.dataset.settingPane));
      if (!group) continue;
      const button = document.createElement('button');
      button.type = 'button';
      const title = document.createElement('span');
      title.textContent = row.querySelector('strong, span')?.textContent || row.textContent.trim().slice(0, 32);
      const context = document.createElement('small');
      context.textContent = pane.querySelector('.settings-pane-head h2')?.textContent || '';
      button.append(title, context);
      button.addEventListener('click', () => {
        showSettingsGroup(group, row);
        input.value = '';
        results.hidden = true;
      });
      results.append(button);
    }
    results.hidden = false;
  };
  input.addEventListener('input', update);
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') { input.value = ''; results.hidden = true; }
    if (event.key === 'Enter') results.querySelector('button')?.click();
  });
  document.addEventListener('click', event => {
    if (event.target !== input && !results.contains(event.target)) results.hidden = true;
  });
}
const submitCloud = payload => isPlatform() ? platformApi.submit(payload) : invoke('cloud_h3_submit',{payload});
const queryCloud = row => row.provider === 'platform' ? platformApi.task(row.id) : invoke('cloud_h3_task',{taskId:row.id});
const cancelCloud = row => row.provider === 'platform' ? platformApi.cancel(row.id) : invoke('cloud_h3_cancel',{taskId:row.id});
const remoteMediaUrl = work => work.remoteNode && work.sourceBase===connectedLan()?.base_url ? LOCAL_API+work.output : work.externalUrl || (/^https?:\/\//.test(work.output || '') ? work.output : `${work.sourceBase || API}${work.output || ''}`);
const mediaUrl = work => work.localPath ? localWorkUrl(work) : remoteMediaUrl(work);
const taskKey = job => job.archiveKey || job.id;
const upscaledTaskKeys = new Set();

function taskUpscaledWork(job) {
  const record = upscaleRecord(job.id);
  const saved = record?.status === 'done' && (record.path || !record.nodeBase || record.nodeBase === (job.sourceBase || API)) ? record : null;
  const manual = job.manualUpscale;
  const variant = manual?.status === 'done' && manual.output && manual.output_available !== false ? manual : job.upscale;
  const localPath = saved?.path || (variant?.status==='done' ? variant.localPath : '') || '';
  const output = saved?.output || (variant?.status === 'done' ? variant.output : job.result?.upscaled_video);
  if (!output && !localPath) return null;
  const sourceBase = saved?.nodeBase || (localPath ? undefined : remoteArchive.getTransferBase(job.sourceBase));
  const filename = saved?.name || variant?.filename || (localPath ? localPath.split(/[\\/]/).pop() : taskVideoName({output}));
  return {...job, filename, output:output || `/outputs/${encodeURIComponent(filename)}`, localPath, sourceBase,
    output_available:true, externalUrl:'', cloud:false, remoteNode:!localPath && Boolean(saved?.nodeBase || job.remoteNode), isUpscaleVariant:true,
    resolution:`${job.resolution} · ${upscaleVideoLabel(filename)}`};
}

function selectedTaskWork(job) {
  return (upscaledTaskKeys.has(taskKey(job)) && taskUpscaledWork(job)) || job;
}
let localResolutionOptions = null;
function renderVideoSteps() {
  const workflow = videoWorkflowUI?.apply();
  const mode = runtime.config?.acceleration_mode || runtime.settings?.acceleration_mode || '';
  const fixed = mode === 'vsa_4step' ? 4 : mode.startsWith('turbo') ? 8 : null;
  const steps = qs('.steps-input');
  steps.disabled = isCloud() || (!workflow && fixed !== null);
  if (!workflow && fixed !== null) steps.value = fixed;
}
function renderEngineControls() {
  const cloud = isCloud();
  const select = qs('.resolution-select');
  if (!localResolutionOptions) localResolutionOptions = [...select.options].map(option => ({value:option.value,label:option.textContent}));
  const previous = select.value;
  const options = cloud ? cloudOptions() : (runtime.config?.resolutions || localResolutionOptions.map(item => item.value)).map(value => ({value,label:localResolutionOptions.find(item => item.value === value)?.label || value}));
  select.replaceChildren(...options.map(item => new Option(item.label, item.value)));
  select.value = options.some(item => item.value === previous) ? previous : cloud ? mapLocalResolution(previous) : (runtime.config?.defaults?.resolution || localResolutionOptions[0].value);
  select.disabled = false;
  const duration = qs('.duration-input');
  duration.min = cloud ? '4' : '1'; duration.max = cloud ? '30' : '15'; duration.step = cloud ? '1' : '0.5';
  if (cloud && (!Number.isInteger(Number(duration.value)) || Number(duration.value) < 4 || Number(duration.value) > 30)) duration.value = String(CLOUD_SPEC.duration);
  duration.disabled = false;
  videoSourceEditor?.sync();
  renderVideoSteps();
  qs('.seed-input').disabled = cloud;
  for (const selector of ['.performance-reference-model','.performance-acceleration','.performance-default-steps','.performance-default-steps-preset',
    '.performance-free-cache','.performance-nsfw','.performance-nsfw-profile']) {
    qs(selector).disabled = cloud || isNode();
  }
  qs('.preflight-state').hidden = !cloud;
  qs('.preflight-state').textContent = cloud ? '优云 H3 可选择分辨率、画幅和 4–30 秒时长；积分消耗随规格变化' : '';
  updateSpecs();
}
const H3_TIPS = [
  "H3 多参考素材会按 Picture / Video 编号理解，提示词中写明主体、动作和镜头关系更稳定。",
  "首尾帧模式适合控制开头和结尾姿态，中间动作建议描述为连续变化，避免互相冲突。",
  "Turbo 8-step 会固定采样步数；想要更细腻的运动细节，可在设置里切回非 Turbo 方案。",
  "参考素材越清晰，主体一致性越好；同一人物建议保留服装、发型和场景线索。",
  "长镜头更容易累积漂移，提示词可以按先后顺序写动作节奏，帮助 H3 维持方向感。",
  "Seed 留空会随机探索；喜欢某次构图时，复制 Seed 可以复用同一随机起点继续微调。"
];
const runtime = {
  page: "overview",
  worksOffset: 0,
  worksTargetOffset: 0,
  worksTotal: 0,
  worksSize: [12, 24, 48, 100, 200].includes(Number(localStorage.getItem("minimax-works-size"))) ? Number(localStorage.getItem("minimax-works-size")) : 24,
  worksType: 'all',
  worksViewType: 'all',
  worksQuery: "",
  worksOrder: "desc",
  worksSignature: "",
  worksLoadedAt: 0,
  worksFailed: false,
  worksViewSize: 24,
  worksViewQuery: "",
  worksViewOrder: "desc",
  tasksLoadedAt: 0,
  taskItems: [],
  activeSignature: "",
  mode: "references",
  files: [],
  currentJob: localStorage.getItem("minimax-current-job") || "",
  selectedWork: null,
  playerMedia: null,
  previewWork: null,
  mediaViews: new WeakMap(),
  previewJobId: localStorage.getItem("minimax-current-job") || "",
  previewTaskKey: '',
  taskSignature: "",
  tasksLoading: false,
  worksLoading: false,
  serviceCommandRunning: false,
  serviceCommandError: "",
  overviewGeneration: 0,
  serviceStatus: null,
  apiStatus: null,
  resources: null,
  settings: null,
  submitting: false,
  config: null,
  configLoading: null,
  draftRestored: false,
  activeJobIds: new Set(),
  autoUpscalesPending: false,
  platformPricing: null,
  platformPage: 'overview',
};
const videoComparison=bindVideoComparison({root,getApiBase:()=>API,invoke,onError:notifyError,upscaledWork:taskUpscaledWork,
  resultUrl:job=>job.localPath?localWorkUrl(job):job.externalUrl||new URL(job.output||job.result?.video,(job.sourceBase||API)+'/').href});
let imageVideoImporting = false;

function syncPlatformShell() {
  const frame = qs('.platform-shell');
  const active = isPlatform() && runtime.page === 'overview';
  root.classList.toggle('platform-shell-active', active);
  root.classList.toggle('platform-recharge-active', active && runtime.platformPage === 'recharge');
  if (active && !frame.hasAttribute('src')) frame.src = frame.dataset.src;
  frame.hidden = !active;
  const switcher = qs('.platform-run-switch');
  switcher.hidden = !['overview','workbench','clone'].includes(runtime.page) || (active && runtime.platformPage !== 'overview');
  qs('.cloud-points').hidden = switcher.hidden || !isCloud();
  qsa('[data-run-mode]').forEach(button => {
    const selected = button.dataset.runMode === (isPlatform() ? 'cloud' : isNode() || (window.MinimaxLan?.server_enabled && (serverPoolSelected ?? window.MinimaxLan.cluster_only)) ? 'node' : 'local');
    button.classList.toggle('active', selected);
    button.setAttribute('aria-pressed', String(selected));
  });
}

qs('.platform-shell').addEventListener('load', () => {
  qs('.platform-shell').contentWindow?.postMessage({type:'platform-theme',theme:localStorage.getItem('minimax-theme') || 'night'}, '*');
  if (isPlatform() && ['overview','settings'].includes(runtime.page)) {
    qs('.platform-shell').contentWindow?.postMessage({type:'platform-navigate',page:runtime.page}, '*');
  }
});

let runModeChanging = false;
function updateRunModeControls(){
  qsa('[data-run-mode]').forEach(button=>{
    const mode=button.dataset.runMode;
    button.disabled=runModeChanging || (connectedLan() && mode!=='local') || (window.MinimaxLan?.server_enabled && mode==='cloud');
    if(mode==='node')button.title=window.MinimaxLan?.server_enabled?'查看集群算力节点，生成任务由本机服务器统一调度':'';
  });
}
async function setRunMode(mode, verifiedAddress) {
  if(connectedLan()&&mode!=='local')throw new Error('请先断开局域网服务器，再切换计算模式');
  if(window.MinimaxLan?.server_enabled){
    if(mode==='cloud')throw new Error('服务器模式下请在集群服务器中配置云算力节点');
    serverPoolSelected=mode==='node';
    if(serverPoolSelected){showPage('settings');showSettingsGroup('cluster');}
    syncPlatformShell();
    return;
  }
  if (mode === 'node' && !verifiedAddress) { openComputeNodeDialog(); return; }
  if (runModeChanging) throw new Error('正在切换运行模式，请稍候');
  runModeChanging = true;
  qsa('[data-run-mode]').forEach(button => { button.disabled = true; });
  try { await activateRunMode(mode, verifiedAddress); }
  finally { runModeChanging = false; updateRunModeControls(); }
}
async function activateRunMode(mode, verifiedAddress) {
  const previousMode = {nodeEnabled, api: API};
  if (mode === 'node') {
    nodeEnabled = true;
    API = verifiedAddress;
  } else {
    nodeEnabled = false;
    API = LOCAL_API;
  }
  const engine = mode === 'cloud' ? 'platform_h3' : mode === 'personal' ? 'compshare_h3' : 'local';
  try {
    const settings = await invoke('set_generation_engine', {engine,nodeEnabled,nodeAddress:mode === 'node' ? API : null});
    localStorage.setItem(NODE_MODE_KEY, String(nodeEnabled));
    if (mode === 'node') localStorage.setItem(NODE_STORAGE_KEY, API);
    renderPerformanceSettings(settings);
    renderServiceAddress();
  } catch (error) {
    nodeEnabled = previousMode.nodeEnabled;
    API = previousMode.api;
    localStorage.setItem(NODE_MODE_KEY, String(nodeEnabled));
    if (runtime.settings) renderPerformanceSettings(runtime.settings);
    throw error;
  }
  if (mode === 'node') qs('.compute-node-dialog').close();
  if (isPlatform()) await loadPlatformPricing();
  runtime.overviewGeneration += 1;
  worksRequest.cancel();
  runtime.serviceStatus = null; runtime.apiStatus = null; runtime.videoUpscaleTasks = []; runtime.worksLoadedAt = 0; runtime.tasksLoadedAt = 0;
  runtime.resources = null;
  runtime.taskSignature = ''; runtime.worksSignature = ''; runtime.activeSignature = ''; runtime.taskItems = [];
  runtime.currentJob = ''; localStorage.removeItem('minimax-current-job');
  const frame = qs('.clone-center-frame');
  frame?.removeAttribute('src');
  if (frame) frame.dataset.src = window.MinimaxBrowser ? new URL('clone-center/entry.html',window.MinimaxBrowser.assetBase||`${location.origin}/assets/`).href : runtime.serviceStatus?.running || isNode() ? `${API}/clone-center/entry.html` : 'clone-center/entry.html';
  await loadConfig().catch(error => { runtime.config = null; notifyError(error); });
  showPage('overview');
  syncPlatformShell();
  await refreshOverview({force:true}).catch(notifyError);
  await loadTasks().catch(notifyError);
  if (isCloud()) await refreshCloudBalance();
  if (isPlatform()) qs('.platform-shell').contentWindow?.postMessage({type:'platform-sync'}, '*');
}

async function loadPlatformPricing() {
  try { runtime.platformPricing = await platformApi.raw('/pricing'); }
  catch { runtime.platformPricing = null; }
  updateSpecs();
}

qsa('[data-run-mode]').forEach(button => button.addEventListener('click', () => settingsStartup.then(()=>setRunMode(button.dataset.runMode)).catch(notifyError)));
window.addEventListener('message', event => {
  if (event.source !== qs('.platform-shell')?.contentWindow) return;
  if (event.data?.type === 'platform-page') { runtime.platformPage = event.data.page; syncPlatformShell(); }
  if (event.data?.type === 'platform-open' && ['workbench','clone','works','assistant'].includes(event.data.page)){showPage(event.data.page==='assistant'?'settings':event.data.page);if(event.data.page==='assistant')showSettingsGroup('assistant');}
  if (event.data?.type === 'platform-open-task' && isPlatform() && typeof event.data.jobId === 'string') {
    openPlatformRecentTask(event.data.jobId).catch(notifyError);
  }
  if (event.data?.type === 'platform-balance' && Number.isFinite(Number(event.data.available))) updateCloudPointBadges(`积分 ${Number(event.data.available).toLocaleString()}`);
  if (event.data?.type === 'platform-logout') { updateCloudPointBadges('请登录查看积分'); runtime.taskSignature = ''; loadTasks().catch(() => {}); }
  if (event.data?.type === 'platform-theme-change' && ['night','ivory','pure'].includes(event.data.theme)) setTheme(event.data.theme);
});

const worksRequest = new LatestRequest();
const thumbnails = new ThumbnailLoader(4);

function syncEditorModeToolbar(){
  const slot=qs('.editor-mode-slot');if(!slot)return;
  const scope=runtime.page==='workbench'?'video':runtime.page==='clone'?'clone':null;
  let visible=false;
  for(const toolbar of slot.children){toolbar.hidden=toolbar.dataset.ieScope!==scope;visible ||= !toolbar.hidden;}
  slot.hidden=!visible;
  qs('.app')?.classList.toggle('clone-header-active',runtime.page==='clone'&&Boolean(slot.querySelector('.clone-header-toolbar')));
}
function mountCloneEditorModeToolbar(){
  const toolbar=qs('.clone-center-frame')?.contentDocument?.querySelector('.ie-page-toolbar[data-ie-scope="clone"]');
  if(!toolbar)return;
  const slot=qs('.editor-mode-slot');
  if(slot.querySelector('.clone-header-toolbar')){syncEditorModeToolbar();return;}
  slot.querySelectorAll('.ie-page-toolbar[data-ie-scope="clone"]').forEach(old=>old.remove());
  slot.append(toolbar);syncEditorModeToolbar();
}
function aiSetAvailable() {
  return !window.MinimaxCloudPortal && window.MinimaxBrowser?.canManage !== false;
}

const isWhiteboxWork = work => work?.media_type === 'whitebox';
let aiSetConnecting;
let aiSetServiceStartup;
let aiSetReady;
const aiSetTheme = () => ({ivory:'light',pure:'pure-white'})[localStorage.getItem('minimax-theme')] || 'dark';

async function aiSetBase() {
  if (window.MinimaxBrowser) return location.origin;
  const endpoint = await invoke('service_endpoint');
  syncLocalEndpoint(endpoint, true);
  try {
    const result = await fetch(LOCAL_API + '/api/node-info',{signal:AbortSignal.timeout(1200)});
    if (result.ok) return LOCAL_API;
  } catch { /* 服务尚未启动，使用辅助服务入口。 */ }
  aiSetServiceStartup ||= invoke('start_aux_service').finally(() => { aiSetServiceStartup = null; });
  const result = await aiSetServiceStartup;
  syncLocalEndpoint(result.status, true);
  return LOCAL_API;
}

function postAISet(type, payload, requestId) {
  const frame = qs('.ai-set-frame');
  if (!frame?.hasAttribute('src')) return;
  frame.contentWindow?.postMessage({type,payload,requestId},new URL(frame.src).origin);
}

async function connectAISet() {
  if (aiSetConnecting) return aiSetConnecting;
  aiSetConnecting = (async () => {
    const apiBase = await aiSetBase();
    if (runtime.page !== 'ai-set') return;
    const frame = qs('.ai-set-frame');
    if (!frame.hasAttribute('src')) {
      const path = window.MinimaxBrowser
        ? new URL('ai-set/index.html',window.MinimaxBrowser.assetBase)
        : new URL('./ai-set/index.html',import.meta.url);
      frame.src = path.href;
    } else if (aiSetReady) {
      postAISet('storyai:ai-set-active',{active:true,apiBase});
    }
  })().finally(() => { aiSetConnecting = null; });
  return aiSetConnecting;
}

async function listWhitebox(params, signal) {
  const sourceBase = await aiSetBase();
  const data = await submissionApi(sourceBase,`/api/ai-set/whitebox?${params}`,{signal});
  return {...data,items:data.items.map(work => ({...work,sourceBase}))};
}

async function attachWhitebox(work, blob) {
  if (!isWhiteboxWork(work) || !/^[a-f0-9]{32}$/.test(work.id)) throw new Error('白模参考 ID 无效');
  let item = assetPicker.references.find(reference => reference.video && reference.whiteboxId === work.id);
  if (!item) {
    const checkSpace = () => {
      if (assetPicker.references.filter(reference=>reference.video).length >= 3) {
        throw new Error('视频参考最多支持 3 个，请移除一个再设为参考');
      }
    };
    checkSpace();
    if (!blob) {
      const base = work.sourceBase || await aiSetBase();
      const response = await fetch(`${base}/api/ai-set/whitebox/${work.id}/media`,{signal:AbortSignal.timeout(120000)});
      if (!response.ok) throw new Error('无法读取白模参考视频');
      blob = await response.blob();
    }
    checkSpace();
    const file = new File([blob],work.filename,{type:'video/mp4'});
    assetPicker.addFiles([file],{mode:'references'});
    item = assetPicker.references.find(reference => reference.file === file);
    if (!item) throw new Error('白模视频未能加入视频参考');
    item.whiteboxId = work.id;
    item.clipRange = {start:0,end:Math.min(work.duration,15)};
  }
  // 保留其他素材，并让现有裁切器选择这份白模。重排时由 AssetPicker 同步提示词标签。
  const index = assetPicker.references.indexOf(item);
  const firstVideo = assetPicker.references.findIndex(reference=>reference.video);
  assetPicker.references.splice(firstVideo,0,assetPicker.references.splice(index,1)[0]);
  if (videoIntervals.enabled) videoIntervals.setEnabled(false);
  assetPicker.setMode('references');
  showPage('workbench');
  videoSourceEditor.showSource();
  updateCompiledState();updateSpecs();saveDraft();
  qs('.workbench-subtitle').textContent = work.duration > 15
    ? '已添加白模参考，默认选取前 15 秒，可调整入点和出点'
    : '已添加白模参考，可调整入点和出点';
}

window.addEventListener('message', async event => {
  const frame = qs('.ai-set-frame');
  if (!frame?.hasAttribute('src') || event.source !== frame.contentWindow || event.origin !== new URL(frame.src).origin) return;
  const {type,payload,requestId} = event.data || {};
  if (type === 'storyai:ai-set-ready') {
    try {
      const placementHint = frame.contentDocument.getElementById('placement-hint');
      const hideIdleHint = () => {
        if (placementHint.textContent === '右键转向 · Alt 拖动环绕 · 中键或 Shift 平移 · 滚轮缩放 · 双击聚焦') {
          placementHint.textContent = '';
        }
        placementHint.style.display = placementHint.textContent ? '' : 'none';
      };
      new MutationObserver(hideIdleHint).observe(placementHint, {childList: true});
      hideIdleHint();
      const apiBase = await aiSetBase();
      const instanceId = 'workbench';
      const {project} = await submissionApi(apiBase,`/api/ai-set/workspaces/${instanceId}`);
      aiSetReady = true;
      postAISet('storyai:ai-set-session',{apiBase,instanceId,project,theme:aiSetTheme(),accountId:'local'});
      postAISet('storyai:ai-set-active',{active:runtime.page==='ai-set',apiBase});
    } catch (error) {
      frame.removeAttribute('src');
      notifyError(error);
    }
    return;
  }
  if (type === 'storyai:ai-set-close') { showPage('workbench');return; }
  if (type === 'storyai:ai-set-settings') {
    showPage('settings');qs('[data-setting="assistant"]')?.click();return;
  }
  if (!['storyai:ai-set-reference','storyai:ai-set-media'].includes(type)) return;
  try {
    if (type === 'storyai:ai-set-reference') await attachWhitebox(payload.work,payload.blob);
    else {
      const items = payload.items;
      if (!Array.isArray(items) || !items.length || items.some(item=>item.blob?.type!=='image/png')) throw new Error('分镜图组无效');
      if (payload.generation==='video') {
        const free = 9-assetPicker.references.filter(item=>!item.video&&!item.audio).length;
        if (free < items.length) throw new Error(`当前还可添加 ${free} 张参考图，请减少分镜或移除已有素材`);
        assetPicker.addFiles(items.map(item=>new File([item.blob],item.fileName,{type:'image/png'})),{mode:'references'});
        assetPicker.setMode('references');showPage('workbench');
      } else {
        await connectImageStudio();
        const imageFrame = qs('.image-studio-frame');
        const send = () => imageFrame.contentWindow.postMessage({type:'image-studio-ai-set',items},new URL(imageFrame.src).origin);
        showPage('image');
        if (imageFrame.contentDocument?.readyState==='complete'&&imageFrame.contentDocument.URL!=='about:blank') send();
        else imageFrame.addEventListener('load',send,{once:true});
      }
    }
    postAISet('storyai:ai-set-result',{ok:true},requestId);
  } catch (error) {
    postAISet('storyai:ai-set-result',{ok:false,error:error.message},requestId);
  }
});

function showPage(name) {
  if(name==='clone')name='workbench';
  if (['ai-set','depth-video'].includes(name) && !aiSetAvailable()) name = 'overview';
  if (!["overview", "workbench", "image", "ai-set", "depth-video", "clone", "works", "settings"].includes(name)) name = "overview";
  if (name !== 'image') {
    root.classList.remove('image-viewer-open');
    qs('.image-studio-frame')?.contentWindow?.postMessage({type:'image-studio-viewer-close'}, '*');
  }
  const changed = runtime.page !== name;
  if (changed && runtime.page === "depth-video") depthTool?.pause();
  runtime.page = name;
  syncEditorModeToolbar();
  if (name === 'image') connectImageStudio().catch(notifyError);
  if (name === 'ai-set') connectAISet().catch(notifyError);
  else if (changed) postAISet('storyai:ai-set-active', {active:false});
  qs(".app").classList.toggle("show-mode-titlebar", ['overview','workbench','clone'].includes(name) || (isPlatform() && name === 'settings'));
  const cloneFrame = qs('.clone-center-frame');
  if (name === 'clone' && cloneFrame && !cloneFrame.hasAttribute('src')) connectCloneFrame().catch(notifyError);
  else if (name === 'clone') sendCloneState();
  if (name !== 'clone') cloneFrame?.contentWindow?.postMessage({type:'clone-hidden'}, '*');
  if (changed) {
    qs(".preview-media")?.pause();
    qs('.video-source-media')?.pause();
    closePlayer();videoComparison.close();
    if (name !== "works") { worksRequest.cancel(); runtime.worksLoading = false; renderPagination(); }
  }
  qsa(".page").forEach((page) => page.classList.toggle("active", page.dataset.page === name));
  qsa(".dock button[data-target]").forEach((button) => {
    const active = button.dataset.target === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  qs('.film-toolbox-trigger').classList.toggle('active',name==='ai-set');
  localStorage.setItem("minimax-page", name);
  if (name === 'settings') {
    if (window.MinimaxBrowser?.settingsPreview) upscaleSettingsUI.load();
    else if (window.MinimaxBrowser?.canManage === false) showSettingsGroup('app');
    else {
      upscaleSettingsUI.load();
      queueMicrotask(() => generationApiSettings.refreshCards());
    }
  }
  if (name === "works") loadWorks({background:Boolean(runtime.worksSignature)}).catch(() => {});
  if (name === "workbench" || name === "overview") { runtime.taskSignature = ""; loadTasks().catch(() => {}); }
  if (name === "workbench") {
    requestAnimationFrame(fitCenterPreview);
    // 首次打开工作台时轮询器可能尚未定义，微任务会在模块初始化后运行。
    queueMicrotask(()=>previewPoller.wake());
  }
  syncPlatformShell();
  if (isPlatform() && ['overview','settings'].includes(name)) {
    qs('.platform-shell').contentWindow?.postMessage({type:'platform-navigate',page:name}, '*');
  }
}

function setTheme(name) {
  root.classList.toggle("theme-ivory", name === "ivory");
  root.classList.toggle("theme-pure", name === "pure");
  qsa(".theme-choice button").forEach((button) => button.classList.toggle("active", button.dataset.themeName === name));
  localStorage.setItem("minimax-theme", name);
  qs('.platform-shell').contentWindow?.postMessage({type:'platform-theme',theme:name}, '*');
  sendImageStudioTheme();
  postAISet('storyai:ai-set-theme', {theme:aiSetTheme()});
  sendCloneState();
}

function sendImageStudioTheme() {
  const frame = qs('.image-studio-frame');
  if (frame?.hasAttribute('src')) frame.contentWindow?.postMessage({type:'image-studio-theme',theme:localStorage.getItem('minimax-theme') || 'night',apiBase:API,endpointMode:isNode()?'node':'local',serviceCheck:true,nativeDownload:!window.MinimaxBrowser}, new URL(frame.src).origin);
  if (runtime.imageEditId && runtime.imageEditSent !== runtime.imageEditId && frame?.hasAttribute('src')) {
    runtime.imageEditSent = runtime.imageEditId;
    frame.contentWindow?.postMessage({type:'image-studio-edit',imageId:runtime.imageEditId}, new URL(frame.src).origin);
  }
  if(runtime.lanImageReference&&frame?.hasAttribute('src')){
    frame.contentWindow?.postMessage({type:'image-studio-lan-reference',material:runtime.lanImageReference,apiBase:LOCAL_API},new URL(frame.src).origin);
  }
}
async function connectImageStudio() {
  await ensureLocalEndpoint().catch(() => {});
  await settingsStartup;
  await ensureLocalEndpoint().catch(() => {});
  const frame = qs('.image-studio-frame');
  const url = (window.MinimaxBrowser ? new URL('image-studio/index.html',window.MinimaxBrowser.assetBase||`${location.origin}/assets/`).href+'?embedded=1' : 'image-studio/index.html?embedded=1') + `&apiBase=${encodeURIComponent(API)}&endpointMode=${isNode()?'node':'local'}`;
  if (!frame.hasAttribute('src')) { frame.addEventListener('load',sendImageStudioTheme,{once:true}); frame.src=url; }
  else sendImageStudioTheme();
}
window.addEventListener('message',async event=>{
  const frames=[qs('.clone-center-frame'),qs('.image-studio-frame')];
  if(!frames.some(frame=>frame?.hasAttribute('src')&&event.source===frame.contentWindow&&event.origin===new URL(frame.src).origin)||window.MinimaxBrowser||event.data?.type!=='node-task-submitted')return;
  try{const base=event.data.apiBase;if(!remoteArchive.sources.has(base)&&(!isNode()||base!==API))return;await remoteArchive.watch(base);await remoteArchive.remember(base,event.data.kind,event.data.task);renderCachedTasks();}catch(error){notifyError(error);}
});
window.addEventListener('message', async event => {
  const frame = qs('.image-studio-frame');
  if (!frame?.hasAttribute('src') || event.source !== frame.contentWindow || event.origin !== new URL(frame.src).origin) return;
  if (event.data?.type === 'image-studio-settings') {
    if(window.MinimaxBrowser?.canManage===false){notifyError('请联系服务管理员配置 AI 助手');return;}
    showPage('settings');showSettingsGroup('assistant');return;
  }
  if (event.data?.type === 'image-studio-ready') { root.classList.remove('image-viewer-open'); sendImageStudioTheme(); return; }
  if (event.data?.type === 'image-studio-edit-received') { runtime.imageEditId = null; return; }
  if(event.data?.type==='image-studio-lan-reference-received'){runtime.lanImageReference=null;return;}
  if (event.data?.type === 'image-studio-viewer-state') {
    if (event.data.open) globalThis.WorkbenchMotion?.settle(qs('[data-page="image"]'));
    root.classList.toggle('image-viewer-open', event.data.open === true && runtime.page === 'image');
    return;
  }
  if (event.data?.type !== 'image-studio-video') return;
  if (imageVideoImporting) return;
  imageVideoImporting = true;
  const generate = qs('.generate');
  try {
    const imageIds=event.data.imageIds || (event.data.imageId?[event.data.imageId]:[]);
    if (imageIds.length) {
      generate.disabled = true;
      showPage('workbench');
      qs('.workbench-subtitle').textContent = '正在导入图片参考素材…';
      await addImageVideoReferences(imageIds, event.data);
      assetPicker.setMode('references');
      updateCompiledState(); saveDraft();
      qs('.workbench-subtitle').textContent = '已添加图片创作参考图，可继续添加素材并描述视频内容';
    }
    showPage('workbench');
  } catch (error) { notifyError(error); }
  finally { imageVideoImporting = false; syncVideoGenerationButton(); }
});

async function connectCloneFrame() {
  if (runtime.cloneConnecting) return;
  runtime.cloneConnecting = true;
  const frame=qs('.clone-center-frame');
  const hint=qs('.clone-service-hint');
  const retry=qs('.clone-service-retry');
  frame.hidden=true; hint.hidden=false; retry.hidden=true;
  hint.querySelector('strong').textContent='正在准备克隆中心';
  hint.querySelector('p').textContent='正在检查服务连接，请稍候…';
  try {
    // 恢复上次页面可能在模块初始化期间触发，先等待初始化变量完成赋值。
    await Promise.resolve();
    await settingsStartup;
    await ensureLocalEndpoint(true);
    if (!window.MinimaxBrowser && !isNode() && !isCloud()) {
      let service = await invoke('service_status');
      if (!service?.running) {
        hint.querySelector('p').textContent='正在启动本地服务，请稍候…';
        if (!(await ensureServiceRuntime())) throw new Error('本地运行环境尚未就绪');
        // 等待 Web API 就绪；模型仍在提交生成后按需加载。
        service = (await invoke('start_aux_service')).status;
        if (!service?.running) throw new Error('本地服务未能启动');
      }
      runtime.serviceStatus=service;
      syncLocalEndpoint(service,true);
    }
    if (isNode()) await probeNode(API);
    const cloneUrl = window.MinimaxBrowser ? new URL('clone-center/entry.html',window.MinimaxBrowser.assetBase||`${location.origin}/assets/`).href+'?embedded=1' : !isCloud() ? `${API}/clone-center/entry.html` : 'clone-center/entry.html';
    // 本地/节点页由当前服务同源提供，避免桌面资源跨域上传；纯云端仍使用安装版页面。
    frame.dataset.src = `${cloneUrl}${cloneUrl.includes('?') ? '&' : '?'}apiBase=${encodeURIComponent(API)}&endpointMode=${isNode()?'node':'local'}`;
    frame.addEventListener('load', sendCloneState, {once:true});
    frame.src=frame.dataset.src;
    frame.hidden=false; hint.hidden=true;
    await nativeCloneReady;
    sendCloneState();
  } catch (error) {
    frame.hidden=true;
    frame.removeAttribute('src');
    hint.hidden=false; retry.hidden=false;
    hint.querySelector('strong').textContent='克隆中心暂时无法打开';
    hint.querySelector('p').textContent=String(error.message || error);
    throw error;
  } finally {
    runtime.cloneConnecting=false;
  }
}
async function readLocalWorkflowChoices() {
  if (window.MinimaxBrowser || isNode() || connectedLan()) return;
  const catalog = await invoke('workflow_center',{request:{action:'offline_choices'}});
  if (Array.isArray(catalog?.workflows)) return catalog;
}

async function canGenerate() {
  try {
    if (isNode()) API = await computePool.primary(API);
    await ensureLocalEndpoint(true);
    if (isNode()) {
      await probeNode(API);
      return true;
    }
    return await checkGenerationService(API, Boolean(window.MinimaxLan?.server_enabled || connectedLan()));
  } catch { return false; }
}

async function generationServiceAvailable() {
  if (await canGenerate()) return true;
  window.alert(isNode()
    ? '算力节点后端服务未连接，请先启动节点后端服务并检查连接后再点击生成。'
    : '后端服务未启动，请在概览页点击“启动服务”后再点击生成。');
  return false;
}

async function startGenerationService() {
  if (isNode() || connectedLan() || window.MinimaxBrowser) {
    await startBrowserGenerationService(API);
    await refreshOverview({force:true});
  } else {
    const service=await invoke('service_status');
    if (service.running) {
      await startBrowserGenerationService(API);
      await refreshOverview({force:true});
    } else if (!await runServiceCommand('start_service','启动中')) {
      if (runtime.serviceCommandError) throw new Error(runtime.serviceCommandError);
      return false;
    }
  }
  window.dispatchEvent(new Event('workflow-center-changed'));
  return true;
}
window.addEventListener('message', async event => {
  const frames = [qs('.clone-center-frame'), qs('.image-studio-frame')];
  const frame = frames.find(item => item?.hasAttribute('src') && event.source === item.contentWindow && event.origin === new URL(item.src).origin);
  if (!frame) return;
  if (event.data?.type === 'image-studio-offline-workflows' && frame === qs('.image-studio-frame')) {
    const catalog=await readLocalWorkflowChoices().catch(()=>null);
    if (catalog) event.source.postMessage({type:'image-studio-offline-workflows-result',revision:event.data.revision,catalog},event.origin);
    return;
  }
  if (event.data?.type === 'generation-service-start' && frame === qs('.image-studio-frame')) {
    try {
      const started=await startGenerationService();
      event.source.postMessage({type:'generation-service-start-result',nonce:event.data.nonce,started},event.origin);
    } catch (error) {
      event.source.postMessage({type:'generation-service-start-result',nonce:event.data.nonce,error:String(error.message||error)},event.origin);
    }
    return;
  }
  if (event.data?.type === 'service-endpoint-check') {
    try {
      await ensureLocalEndpoint(event.data.force === true);
      event.source.postMessage({type:'service-endpoint-result',nonce:event.data.nonce,apiBase:API,endpointMode:isNode()?'node':'local'},event.origin);
    } catch (error) {
      event.source.postMessage({type:'service-endpoint-result',nonce:event.data.nonce,error:String(error)},event.origin);
    }
    return;
  }
  if (event.data?.type !== 'generation-service-check') return;
  const allowed = await (event.data.offerStart===true ? canGenerate() : generationServiceAvailable());
  event.source.postMessage({type:'generation-service-result',nonce:event.data.nonce,allowed,apiBase:API,endpointMode:isNode()?'node':'local'}, event.origin);
});
window.addEventListener('workbench-service-changed', () => refreshOverview());
const runningUpscales = new Map();
function sendCloneState() {
  qs('.clone-center-frame')?.contentWindow?.postMessage({type:'cloud-h3-state',theme:localStorage.getItem('minimax-theme') || 'night',engine:runtime.settings?.generation_engine || 'local',
    materialInput:'v1',backgroundSubmission:'v1',serviceCheck:true,openjutsuEdit:runtime.openjutsuEdit||null,
    nativeMaterials:nativeCloneAvailable && isCloud() ? 'v1' : null,
    assistantRevision:JSON.stringify(enabledPromptProviders().map(provider => [provider.id,provider.name,provider.baseUrl,provider.defaultModel,provider.apiType])),
    referenceType:runtime.settings?.cloud_clone_reference_type || 'source',apiBase:API,endpointMode:isNode()?'node':'local',
    upscales:upscaleRecords().map(record => ({sourceId:record.sourceId,
      status:record.status === 'running' && !runningUpscales.has(record.sourceId) ? 'failed' : record.status,
      output:record.output,
      url:record.status === 'done' ? (record.path ? localWorkUrl({localPath:record.path,output:record.output}) : record.nodeBase && record.output ? `${record.nodeBase}${record.output}` : '') : '',
      error:record.status === 'running' && !runningUpscales.has(record.sourceId) ? '上次超分未完成，可重试' : record.error || ''})),
    jobs:[...visiblePendingTasks().filter(row => row.clone),...savedCloudTasks().filter(row => row.clone)].map(row => ({id:row.id,kind:'generate',cloud:true,created_at:row.created_at,
      started_at:row.started_at,running_at:row.running_at,completed_at:row.completed_at,elapsed_seconds:row.elapsed_seconds,
      estimated_remaining_seconds:row.estimated_remaining_seconds,eta_updated_at:row.eta_updated_at,
      phase:row.phase,pendingSubmission:row.pendingSubmission,resolution:row.resolution,ratio:row.ratio,duration:row.duration,status:row.status === 'done' && row.output ? 'done' : ['failed','error'].includes(row.status) ? 'error' : cloudTaskNeedsRefresh(row) && row.status !== 'queued' ? 'running' : row.status,
      percent:row.status === 'done' ? 100 : 0,message:row.message || row.error || '',error:row.error,error_raw:row.error_raw,error_code:row.error_code,request_id:row.request_id,request:row.cloneRequest,
      result:row.output ? {video:row.localPath ? localWorkUrl(row) : row.output,
        original_video:row.localPath ? localWorkUrl(row) : row.output,
        upscaled_video:upscaleRecord(row.id)?.status === 'done' ? localWorkUrl({localPath:upscaleRecord(row.id).path}) : ''} : null}))}, '*');
}
async function submitCloneCloud(request, snapshot, context) {
  const base = snapshot.apiBase;
  if (request.input_mode === 'materials' && (!Array.isArray(request.reference_images) || request.reference_images.length > 9 ||
      new Set(request.reference_images).size !== request.reference_images.length || typeof request.prompt !== 'string' || !request.prompt.trim()))
    throw new Error('请检查提示词与参考素材，图片最多 9 张且不能重复');
  if (request.reference_mode === 'region_video') throw new Error('演员区域替换当前仅支持本地引擎');
  request = {...request, upscale:false};
  if (request.input_mode === 'materials') delete request.people;
  const lightweight = request.reference_mode === 'prompt_video';
  const referenceType = lightweight ? 'source' : request.reference_type || snapshot.referenceType;
  request.reference_type = referenceType;
  if (!lightweight && request.generation_goal === 'replace' && referenceType !== 'depth')
    throw new Error('人物替换请使用深度参考；原片语义参考可能保留源人物');
  // 云端仅提供语义参考；不能沿用本地 ControlNet 的能力声明。
  request.input_contract = {
    identity:'assigned_pictures', motion:'semantic_reference',
    source_rgb_to_generator:referenceType === 'source', fidelity:'approximate',
  };
  if (lightweight) Object.assign(request.input_contract, {
    motion:'prompt_video_reference', auxiliary_models:false, unselected_shots:'semantic_preservation',
  });
  if (request.input_mode === 'materials') request.input_contract.identity = 'user_assigned_references';
  const files = snapshot.nativeReferences ? [...snapshot.nativeReferences] : [];
  const imageIds = request.input_mode === 'materials' ? request.reference_images || [] : (request.people || []).flatMap(person => person.images || []);
  if (!snapshot.nativeReferences) {
  for (const id of imageIds) {
    const response = await fetch(`${base}/api/clone/assets/${encodeURIComponent(id)}/media`);
    if (!response.ok) throw new Error(`参考图 ${id} 读取失败`);
    const blob = await response.blob();
    files.push({file:new File([blob], `${id}.${blob.type === 'image/jpeg' ? 'jpg' : 'png'}`, {type:blob.type || 'image/png'}),video:false,audio:false});
  }
  }
  let prompt;
  if (snapshot.nativeReferences) {
    if (referenceType !== 'source' || request.input_mode !== 'materials') throw new Error('桌面云端素材仅支持原视频素材克隆');
    prompt = request.prompt.trim();
  } else if (referenceType === 'depth') {
    const plan = request.cloud_plan;
    if (plan?.schema !== 'clone.cloud-depth/v2' || plan.reference_type !== 'depth' ||
        plan.depth_id !== (request.depth_id || null) || (plan.reference_mode || 'extracted_depth') !== (request.reference_mode || 'extracted_depth') ||
        (plan.source_id ?? null) !== (request.source_id ?? null) || (plan.start ?? null) !== (request.start ?? null) || (plan.end ?? null) !== (request.end ?? null) ||
        plan.background_image_id !== request.background_image_id ||
        plan.scene_text !== request.scene_text || plan.source_prompt !== (request.manual_prompt ? request.prompt : '') ||
        JSON.stringify(plan.supplement || null) !== JSON.stringify(request.supplement || null) ||
        JSON.stringify(plan.people_image_ids) !== JSON.stringify(imageIds)) {
      throw new Error('Qwen引用规划与当前素材不一致，请重新规划');
    }
    const scene = await fetch(`${base}/api/clone/assets/${encodeURIComponent(request.background_image_id)}/media`);
    if (!scene.ok) throw new Error('无法读取背景场景图');
    const sceneBlob = await scene.blob();
    files.push({file:new File([sceneBlob], 'cloud-scene.png', {type:sceneBlob.type || 'image/png'}),video:false,audio:false});
    const response = request.reference_mode === 'depth_video'
      ? await fetch(`${base}/api/clone/assets/${encodeURIComponent(request.source_id)}/clip?start=${encodeURIComponent(request.start)}&end=${encodeURIComponent(request.end)}&cloud=true`)
      : await fetch(`${base}/api/clone/tasks/${encodeURIComponent(request.depth_id)}/cloud-depth`);
    if (!response.ok) throw new Error((await response.text()) || '深度视频读取失败');
    files.push({file:new File([await response.blob()], 'clone-depth.mp4', {type:'video/mp4'}),video:true,audio:false});
    prompt = plan.prompt;
  } else {
    const response = ['source_video','prompt_video'].includes(request.reference_mode)
      ? await fetch(`${base}/api/clone/assets/${encodeURIComponent(request.source_id)}/clip?start=${encodeURIComponent(request.start)}&end=${encodeURIComponent(request.end)}&cloud=true`)
      : await fetch(`${base}/api/clone/tasks/${encodeURIComponent(request.depth_id)}/source?cloud=true`);
    if (!response.ok) throw new Error((await response.text()) || '无法读取云端参考视频');
    files.push({file:new File([await response.blob()], 'clone-reference.mp4', {type:'video/mp4'}),video:true,audio:false});
    prompt = request.input_mode === 'materials' || request.manual_prompt ? request.prompt.trim() : lightweight
      ? lightweightSourcePrompt(request.people || [], request.duration, request.output_duration, request.supplement)
      : cloudSourcePrompt(request.people || [], request.duration, request.output_duration);
    if (request.supplement?.text && (!lightweight || request.manual_prompt)) prompt += `\n\n本次补充要求（${request.supplement.target?.kind === 'subject' ? `人物 ${request.supplement.target.subject_index}` : '全体'}）：${request.supplement.text}`;
  }
  const duration = request.output_duration;
  const resolution = `${request.cloud_resolution}|${request.cloud_ratio}`;
  if (request.input_mode === 'materials') validateReferences(prompt, 'references', files);
  const payload = await buildCloudPayload({prompt,resolution,duration,mode:'references',references:files});
  payload.use_context_ir = true;
  await context.submitting();
  const result = await submitSnapshotCloud(payload, snapshot, {requestId:context.requestId,clone:true,cloneRequest:request,mode:'references'});
  if (!result.task_id) throw new Error('优云智算未返回任务 ID');
  request.prompt = prompt;
  saveCloudTask({id:result.task_id,requestId:context.requestId,localReceipt:true,personalScope:result.personal_scope||snapshot.personalScope,cloud:true,provider:snapshot.engine === 'platform_h3' ? 'platform' : 'personal',ownerId:snapshot.ownerId,clone:true,cloneRequest:request,mode:'references',prompt,
    status:'queued',output:'',resolution:payload.resolution,ratio:payload.ratio,duration:payload.duration,created_at:Date.now()/1000});
  await flushCloudTasks(); sendCloneState(); refreshCloudBalance().catch(() => {});
  return savedCloudTasks().find(row => row.id === result.task_id);
}
window.addEventListener('message', async event => {
  if (event.source !== qs('.clone-center-frame')?.contentWindow) return;
  if(event.data?.type==='openjutsu-toolbar-state'){mountCloneHeader(qs('.editor-mode-slot'),qs('.clone-center-frame'),event.data);syncEditorModeToolbar();return;}
  if (event.data?.type === 'clone-material-clip') {
    const {nonce,request} = event.data;
    try {
      if (!nativeCloneAvailable || !isCloud() || !isNativeMaterial(request.source_id)) throw new Error('原参考视频不可用');
      const files = await nativeCloneReferences({...request,input_mode:'materials',reference_mode:'prompt_video',reference_images:[]},API);
      event.source.postMessage({type:'clone-material-prompt-result',nonce,result:{file:files[0].file}},event.origin);
    } catch (error) { event.source.postMessage({type:'clone-material-prompt-result',nonce,error:String(error.message || error)},event.origin); }
    return;
  }
  if (event.data?.type === 'clone-material-prompt') {
    const {nonce,request} = event.data;
    try {
      if (!nativeCloneAvailable || !isCloud()) throw new Error('当前模式不支持桌面云端素材');
      const references = await nativeCloneReferences(request, API);
      const result = await compileNativeClone(request, references, structuredClone(enabledPromptProviders()));
      event.source.postMessage({type:'clone-material-prompt-result',nonce,result},event.origin);
    } catch (error) { event.source.postMessage({type:'clone-material-prompt-result',nonce,error:String(error.message || error)},event.origin); }
    return;
  }
  if (event.data?.type === 'clone-result-playback-available') {
    runtime.cloneResultPlaybackAvailable = Boolean(event.data.available);
    return;
  }
  if (event.data?.type === 'clone-interval-playback-available') {runtime.cloneIntervalPlaybackAvailable=Boolean(event.data.available);return;}
  if (event.data?.type === 'clone-ready') { runtime.cloneResultPlaybackAvailable = false;runtime.cloneIntervalPlaybackAvailable=Boolean(event.data.intervalPlaybackAvailable);mountCloneEditorModeToolbar();sendCloneState(); updateCloudPointBadges(); return; }
  if (event.data?.type === 'clone-cloud-cancel') {
    try {
      if (event.data.taskId.startsWith('prepare-')) await submissionQueue.cancel(event.data.taskId);
      else await cancelCloud(savedCloudTasks().find(row=>row.id===event.data.taskId)||{id:event.data.taskId,provider:isPlatform()?'platform':'personal'});
      sendCloneState(); await loadTasks();
    }
    catch (error) { notifyError(error); }
    return;
  }
  if (event.data?.type === 'clone-upscale') {
    const {nonce,taskId,cloud} = event.data;
    try {
      let job;
      if (cloud) {
        job = savedCloudTasks().find(row => row.id === taskId && row.clone);
      } else {
        job = await api(`/api/clone/tasks/${encodeURIComponent(taskId)}`);
        if (job.kind !== 'generate' || job.status !== 'done') throw new Error('原片尚未生成，无法超分');
        job = {id:job.id,output:job.result?.original_video || job.result?.video,cloud:false};
      }
      if (!job?.output || (cloud && job.status !== 'done')) throw new Error('原片尚未生成，无法超分');
      event.source.postMessage({type:'clone-upscale-result',nonce}, '*');
      upscaleWork(job).catch(notifyError);
    } catch (error) { event.source.postMessage({type:'clone-upscale-result',nonce,error:String(error)}, '*'); }
    return;
  }
  if (event.data?.type === 'clone-export-compare') {
    const {nonce,taskId,cloud,variant,comparisonView} = event.data;
    try {
      const job = cloud
        ? savedCloudTasks().find(row => row.id === taskId && row.clone)
        : await api(`/api/clone/tasks/${encodeURIComponent(taskId)}`);
      const request = (cloud ? job?.cloneRequest : job?.request) || {};
      const extractedDepth = (request.reference_mode || 'extracted_depth') === 'extracted_depth';
      const depthId = extractedDepth ? request.depth_id : null;
      const sourceId = extractedDepth ? null : request.source_id;
      const upscale = upscaleRecord(taskId);
      const savedUpscale = upscale?.status === 'done' ? (upscale.path || upscale.output) : '';
      const upscaledVideo = cloud ? savedUpscale : (job?.result?.upscaled_video || savedUpscale);
      const originalVideo = cloud ? (job?.localPath || job?.output) : (job?.result?.original_video || job?.result?.video);
      const resultVideo = variant === 'original' ? originalVideo : (upscaledVideo || originalVideo);
      if (!job || job.status !== 'done' || !(depthId || sourceId) || !resultVideo) throw new Error('原视频或克隆视频不可用，无法导出对比');
      let sourceDataUrl = null;
      if (isNativeMaterial(sourceId)&&!window.MinimaxCloudPortal) {
        const references = await nativeCloneReferences({...request,reference_images:[]},API);
        sourceDataUrl = await fileDataUrl(references[0].file);
      }
      const result = await invoke('export_clone_comparison', {depthId,sourceId,variant,comparisonView,upscaled:variant !== 'original' && Boolean(upscaledVideo),...(sourceDataUrl ? {sourceDataUrl} : {}),
        start:extractedDepth ? null : request.start,end:extractedDepth ? null : request.end,taskId,resultVideo});
      event.source.postMessage({type:'clone-export-compare-result',nonce,result}, '*');
    } catch (error) { event.source.postMessage({type:'clone-export-compare-result',nonce,error:String(error)}, '*'); }
    return;
  }
  if (event.data?.type !== 'clone-cloud-submit') return;
  const {nonce,request} = event.data;
  try {
    if (!isCloud()) throw new Error('当前生成引擎不是优云智算 H3');
    const pending = await submissionQueue.add({cloneRequest:request,apiBase:API,engine:runtime.settings.generation_engine,
      providers:structuredClone(enabledPromptProviders()),ownerId:platformApi.userId(),personalScope:sessionStorage.getItem('minimax-personal-cloud-scope')||'',referenceType:request.reference_type || runtime.settings?.cloud_clone_reference_type || 'source'},
      {clone:true,cloud:true,cloneRequest:request,mode:'references',prompt:request.prompt,resolution:request.cloud_resolution,ratio:request.cloud_ratio,duration:request.output_duration});
    event.source.postMessage({type:'clone-cloud-submit-result',nonce,taskId:pending.id}, '*');
  } catch (error) { event.source.postMessage({type:'clone-cloud-submit-result',nonce,error:String(error)}, '*'); }
});
function bindInterface() {
  const toolbox=qs('.film-toolbox'),toolboxTrigger=qs('.film-toolbox-trigger'),toolboxMenu=qs('.film-toolbox-menu');
  const showToolbox=open=>{toolboxMenu.hidden=!open;toolboxTrigger.setAttribute('aria-expanded',String(open));};
  toolbox.hidden=!aiSetAvailable();
  toolbox.addEventListener('pointerenter',event=>{if(event.pointerType==='mouse')showToolbox(true);});
  toolbox.addEventListener('pointerleave',()=>{if(!toolbox.contains(document.activeElement))showToolbox(false);});
  toolboxTrigger.addEventListener('click',()=>showToolbox(toolboxMenu.hidden));
  toolbox.addEventListener('focusout',event=>{if(!toolbox.contains(event.relatedTarget))showToolbox(false);});
  toolbox.addEventListener('keydown',event=>{
    if(event.key==='Escape'){showToolbox(false);toolboxTrigger.focus();event.preventDefault();}
    if(event.key==='ArrowDown'){showToolbox(true);toolboxMenu.querySelector('button').focus();event.preventDefault();}
  });
  document.addEventListener('pointerdown',event=>{if(!toolbox.contains(event.target))showToolbox(false);});
  qsa('[data-tool-target]').forEach(button=>button.addEventListener('click',()=>{showToolbox(false);showPage(button.dataset.toolTarget);}));
  qs('.clone-service-retry')?.addEventListener('click', () => connectCloneFrame().catch(notifyError));
  qs('.open-clone-settings')?.addEventListener('click', () => {
    const frame=qs('.clone-center-frame');const loaded=frame.hasAttribute('src');
    if (!loaded) frame.addEventListener('load',()=>frame.contentWindow.postMessage({type:'clone-settings'},'*'),{once:true});
    showPage('clone');if(loaded)frame.contentWindow.postMessage({type:'clone-settings'},'*');
  });
  if (!aiSetAvailable()) {
    qs('[data-works-type="whitebox"]').hidden = true;
  }
  qsa(".dock button[data-target]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.target)));
  qsa(".goto-workbench").forEach((button) => button.addEventListener("click", () => showPage("workbench")));
  qsa(".goto-works").forEach((button) => button.addEventListener("click", () => showPage("works")));
  qsa(".goto-settings").forEach((button) => button.addEventListener("click", () => showPage("settings")));
  qsa('[data-setting]').forEach(button => button.addEventListener('click', () => showSettingsGroup(button.dataset.setting)));
  bindSettingsSearch();
  const themes = ["night", "ivory", "pure"];
  qs(".theme-switch")?.addEventListener("click", () => {
    const current = localStorage.getItem("minimax-theme") || "night";
    setTheme(themes[(themes.indexOf(current) + 1) % themes.length]);
  });
  qsa(".theme-choice button").forEach((button) => button.addEventListener("click", () => setTheme(button.dataset.themeName)));
  qs(".work-prompt").addEventListener("input", () => {
    qs(".prompt-count").textContent = `需求 ${Array.from(qs(".work-prompt").value.trim()).length} 字`;
    updateCompiledState();
  });
  qs(".task-menu-layer")?.addEventListener("click", (event) => { if (event.target === event.currentTarget) closeTaskMenu(); });
  document.addEventListener("pointerdown", (event) => {
    if (qs(".task-menu-layer")?.hidden || event.target.closest(".task-menu-panel, .task-menu-trigger")) return;
    closeTaskMenu();
  });
  showPage(localStorage.getItem("minimax-page") || "overview");
  setTheme(localStorage.getItem("minimax-theme") || "night");
}

let localEndpointRequest = null;
let localEndpointCheckedAt = 0;
async function ensureLocalEndpoint(force = false, localOnly = false) {
  if (isNode() && !localOnly) return API;
  if (!force && Date.now() - localEndpointCheckedAt < 1500) return API;
  localEndpointRequest ||= boundedStatus(invoke(window.MinimaxBrowser ? 'service_status' : 'service_endpoint')).then(service => {
    syncLocalEndpoint(service, true);
    localEndpointCheckedAt = Date.now();
  }).finally(() => { localEndpointRequest = null; });
  await localEndpointRequest;
  return API;
}
async function api(path, options = {}) {
  await ensureLocalEndpoint();
  const base = API;
  const requestOptions = {signal:AbortSignal.timeout(options.method === 'POST' ? 120000 : 15000), ...options};
  let response;
  try { response = await fetch(`${base}${path}`, requestOptions); }
  catch (error) {
    // 只重试未产生副作用的读取；生成、删除和上传不能在网络错误后自动重发。
    if (isNode() || !['GET','HEAD'].includes(options.method || 'GET') || requestOptions.signal.aborted) throw error;
    await ensureLocalEndpoint(true);
    if (API === base) throw error;
    response = await fetch(`${API}${path}`, requestOptions);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(cloudErrorText(data, {status:response.status}));
    error.status = response.status;
    throw error;
  }
  return data;
}

function intercept(element, handler) {
  element?.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopImmediatePropagation();
    Promise.resolve().then(() => handler(event)).catch(error => notifyError(error));
  }, true);
}

function notifyError(error) {
  error = cloudErrorText(error);
  qs('.workbench-subtitle').textContent = `操作失败：${error.message || error}`;
  window.alert(`操作失败：${error.message || error}`);
}

function currentH3Tip(seed = "") {
  const textSeed = [...String(seed)].reduce((sum, char) => sum + char.charCodeAt(0), 0);
  const index = (Math.floor(Date.now() / 5200) + textSeed) % H3_TIPS.length;
  return H3_TIPS[index];
}

function formatElapsedSeconds(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value) || value <= 0) return "";
  const rounded = Math.round(value);
  const minutes = Math.floor(rounded / 60);
  const rest = rounded % 60;
  return minutes > 0 ? `${minutes} 分 ${String(rest).padStart(2, "0")} 秒` : `${rest} 秒`;
}

function formatUsedSeconds(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const minutes = Math.floor(total / 60);
  const rest = String(total % 60).padStart(2, "0");
  return `${minutes}分${rest}秒`;
}

function setPreview(title, message, progress = 0, options = {}) {
  if (videoIntervals?.enabled && intervalSourceUrl && title === 'Minimax H3 导演工作台' && !options.loading)
    return previewInterval(videoIntervals.current());
  if (/失败|错误|无法/.test(title) && !options.loading) message=taskFailureText(options.job, message);
  const media = qs(".preview-media");
  resetMediaView(qs(".preview"));
  if (media.getAttribute('src')) releaseMedia(media);
  media.hidden = true;
  runtime.previewWork = null;
  qs(".preview-copy").hidden = false;
  const preview = qs(".preview");
  const loading = Boolean(options.loading);
  runtime.previewEtaJob = loading ? options.job || null : null;
  globalThis.GenerationEta.render(qs('.generation-eta'), runtime.previewEtaJob);
  qs('.preview-copy').classList.toggle('has-generation-eta', !qs('.generation-eta').hidden);
  qs('.preview-copy').classList.toggle('has-model-preparation', Boolean(loading && options.job?.model_preparation));
  globalThis.GenerationEta.renderPipeline(qs('.preview-generation-stages'), options.job);
  preview.classList.toggle("is-loading", loading);
  preview.classList.toggle("is-cloud", Boolean(options.job?.cloud));
  const failed = /失败|错误|无法/.test(title) && !loading;
  preview.classList.toggle("is-failed", failed);
  qs(".preview-copy-error").hidden = !failed;
  qs(".preview-copy-error").textContent = "复制原因";
  preview.classList.remove("is-welcome");
  qs(".preview-copy").classList.toggle("is-loading", loading);
  qs(".preview-copy").classList.toggle("is-uploading", Boolean(loading && options.job?.pendingSubmission && options.job?.upload));
  preview.style.width = "";
  preview.style.aspectRatio = "";
  runtime.previewJobId = options.jobId || "";
  runtime.previewTaskKey = options.job?.archiveKey || '';
  qsa(".task-card").forEach((card) => card.classList.toggle("selected", card.dataset.jobId === runtime.previewJobId && (!runtime.previewTaskKey || card.dataset.taskKey === runtime.previewTaskKey)));
  qs(".preview-title").textContent = title;
  qs(".preview-message").textContent = message || "";
  const tip = qs(".preview-tip");
  tip.hidden = !loading;
  tip.textContent = loading ? options.tip || currentH3Tip(`${title}${message || ""}`) : "";
  qs(".preview-progress i").style.width = `${Math.max(0, Math.min(100, progress))}%`;
  // 自动超分阶段沿用的原片计时已过期，旧服务仍可能返回该快照。
  const timing = runtime.previewEtaJob?.phase === 'upscale' ? null : runtime.previewEtaJob?.sampling_timing;
  const preparation = options.job?.model_preparation;
  qs('.preview-sampling-label').textContent = preparation && loading ? `${preparation.phase === 'verify' ? '校验' : '补齐'} ${Math.round(preparation.percent)}%` : timing?.stage === 'sample'
    ? `${Math.round(progress)}%`
    : timing?.stage === 'decode' || timing?.stage === 'save' ? '处理中' : '';
  if (timing && loading) {
    qs('.preview-title').textContent = timing.stage === 'decode' ? '正在解码音画' : timing.stage === 'save' ? '正在合成保存' : '视频生成';
  }
}

function fitCenterPreview() {
  const preview = qs(".preview");
  // 容器使用完整预览空间，视频由 object-fit:contain 按原始比例适配。
  preview.style.removeProperty('width');
  preview.style.removeProperty('aspect-ratio');
}

function playTaskInPreview(job) {
  if (!job?.output || job.output_available === false) {
    setPreview("视频文件已不存在", "该任务已完成，但历史输出文件已被移除，无法播放。任务参数和提示词仍会保留。");
    return;
  }
  const media = qs(".preview-media");
  const src = mediaUrl(job);
  runtime.previewJobId = job.id;
  runtime.previewTaskKey = job.archiveKey || '';
  runtime.previewWork = job;
  resetMediaView(qs(".preview"));
  qs(".preview").classList.remove("is-loading", "is-welcome", "is-failed", "is-cloud");
  qs(".preview-copy").classList.remove("is-loading");
  qs(".preview-copy-error").hidden = true;
  qs(".preview-tip").hidden = true;
  qs(".preview-copy").hidden = true;
  media.hidden = false;
  if (media.getAttribute("src") !== src) media.src = src;
  if (!media.dataset.aspectRatioBound) {
    media.dataset.aspectRatioBound = "1";
    media.addEventListener("loadedmetadata", fitCenterPreview);
  }
  if (!media.dataset.playbackErrorBound) {
    media.dataset.playbackErrorBound = "1";
    media.addEventListener("error", () => {
      const job = runtime.previewWork;
      if (media.error && runtime.previewJobId === job?.id && media.getAttribute('src')) {
        // 本机媒体读取失败时仍可读取原节点；不把完整成片直接当作丢失。
        const fallback = job.localPath && job.output ? remoteMediaUrl(job) : '';
        if (fallback && media.getAttribute('src') !== fallback) {
          media.src = fallback;
          media.play().catch(() => {});
          return;
        }
        setPreview("视频无法播放", "视频文件无法加载，可能已被移除或当前媒体格式无法解码。请刷新任务列表后重试。");
      }
    });
  }
  if (media.readyState >= 1) fitCenterPreview();
  qs(".preview-spec").textContent = `历史任务 · ${displayResolution(job.resolution || "规格未知")}`;
  qs(".preview-time").textContent = `${job.duration || "--"} 秒`;
  qsa(".task-card").forEach((card) => card.classList.toggle("selected", card.dataset.taskKey === taskKey(job)));
  media.play().catch(() => {});
}

async function loadConfig() {
  if (runtime.configLoading) return runtime.configLoading;
  runtime.configLoading = applyConfig().finally(() => { runtime.configLoading = null; });
  return runtime.configLoading;
}

function resolutionOptionLabel(name) {
  const value = String(name);
  const square = value.match(/^Square (\d+)x(\d+)$/);
  if (square) return `Square · ${square[1]}×${square[2]}`;
  const match = value.match(/^(\S+MP)\s+(\S+)\s+-\s+(\d+)x(\d+)(?:\s+\((.+)\))?$/);
  if (!match) return value;
  return [match[1], match[2], `${match[3]}×${match[4]}`, match[5]].filter(Boolean).join(" · ");
}

async function applyConfig() {
  if (isCloud()) { renderEngineControls(); restoreDraft(); return; }
  const config = await api("/api/config");
  config.resolutions = config.resolutions.filter(isSelectableResolution);
  const select = qs(".resolution-select");
  const previous = select.value;
  select.innerHTML = "";
  config.resolutions.forEach((name) => select.add(new Option(resolutionOptionLabel(name), name)));
  select.value = config.resolutions.includes(previous) ? previous : config.defaults.resolution;
  if (!runtime.config) {
    qs(".duration-input").value = config.defaults.duration;
    if(!videoWorkflowUI?.selected())qs(".steps-input").value = runtime.settings?.default_steps || config.defaults.steps;
  }
  runtime.config = config;
  renderRuntimeCompatibility();
  if (config.hardware_acceleration) videoWorkflowUI?.setPolicy(config.hardware_acceleration);
  restoreDraft();
  videoWorkflowUI?.commitUpgradeDefaults();
  qs('.preflight-state').hidden = true;
  qs('.preflight-state').textContent = '';
  updateSpecs();
  renderEngineControls();
}
function displayVideoDuration(value) {
  if (value == null || value === '') return '-';
  const seconds = Number(value);
  return Number.isFinite(seconds) && seconds >= 0
    ? String(Math.trunc((seconds + Number.EPSILON) * 10) / 10)
    : (value || '-');
}

function archivedUpscale(job) {
  return Boolean(!window.MinimaxBrowser && job.remoteNode && job.localPath && !job.cloud);
}

function upscaleBase(job) {
  return !archivedUpscale(job) && usesUpscaleApi(job) ? remoteArchive.getTransferBase(job.sourceBase) || API : '';
}

function usesUpscaleApi(job) {
  return !job.cloud && (isNode() || globalThis.MinimaxBrowser || connectedLan() || job.lan || window.MinimaxLan?.server_enabled);
}

function lanVideoWorkId(work) {
  const output = work.output || '';
  const path = output.startsWith('/api/lan/local/media?') ? new URLSearchParams(output.split('?')[1]).get('path') : output;
  return /^\/api\/lan\/works\/([a-f0-9-]+)\/file$/.exec(path || '')?.[1];
}

async function archivedUpscaleEndpoint(signal) {
  const probe = () => fetch(LOCAL_API+'/api/lan/upscale/availability?idle_only=true', {
    signal:combineAbortSignals([signal, AbortSignal.timeout(10000)]),cache:'no-store',
  });
  try {
    await ensureLocalEndpoint(false,true);
    let response;
    try { response = await probe(); }
    catch (error) {
      signal.throwIfAborted();
      await invoke('start_aux_service');
      await ensureLocalEndpoint(true,true);
      response = await probe();
    }
    const report = response.ok ? await response.json() : {};
    return report.idle_only && report.remote_available ? LOCAL_API : '';
  } catch {
    signal.throwIfAborted();
    return '';
  }
}

const returnedUpscaleAcks = new Set();

async function saveReturnedUpscale(record, result) {
  const work = result.works[0];
  record.phase = 'saving';
  saveUpscaleRecord(record);
  renderCachedTasks();
  const path = await invoke('archive_node_upscale', {baseUrl:record.nodeBase,work});
  const completed = {...record,status:'done',path,name:result.name,
    returnedOutput:record.returnToClient ? work.output : result.delivery_ack || null};
  saveUpscaleRecord(completed);
  if (completed.returnedOutput) await acknowledgeReturnedUpscale(completed).catch(()=>{});
}

async function recoverUpscaleDownload(record) {
  if (runningUpscales.has(record.sourceId) || record.retryAt > Date.now()) return;
  const controller = new AbortController();
  runningUpscales.set(record.sourceId, controller);
  try {
    const response = await fetch(record.nodeBase+'/api/upscale/'+encodeURIComponent(record.taskId), {
      signal:combineAbortSignals([controller.signal,AbortSignal.timeout(15000)])});
    if (!response.ok) throw new Error('超分结果暂时无法读取');
    const result = await response.json();
    if (result.status === 'done') {
      if (record.returnToClient || result.delivery_ack) await saveReturnedUpscale(record,result);
      else saveUpscaleRecord({...record,status:'done',output:result.output,name:result.name});
    } else if (!['queued','running'].includes(result.status)) {
      saveUpscaleRecord({...record,status:'failed',taskFailed:true,error:result.error || '超分执行已中断'});
    }
  } catch (error) {
    if (!controller.signal.aborted) saveUpscaleRecord({...record,retryAt:Date.now()+15000,error:String(error)});
  } finally {
    runningUpscales.delete(record.sourceId);
    renderCachedTasks();
  }
}

async function acknowledgeReturnedUpscale(record) {
  if (returnedUpscaleAcks.has(record.taskId)) return;
  returnedUpscaleAcks.add(record.taskId);
  try {
    const response = await fetch(record.nodeBase+record.returnedOutput, {method:'DELETE',signal:AbortSignal.timeout(10000)});
    if (!response.ok) return;
    const current = upscaleRecord(record.sourceId);
    if (current?.taskId === record.taskId && current.returnedOutput) {
      saveUpscaleRecord({...current,returnedOutput:null});
    }
  } finally {
    returnedUpscaleAcks.delete(record.taskId);
  }
}

function matchingLocalArchive(work, rows) {
  const sourceBase = work.sourceBase || connectedLan()?.base_url || (isNode() ? API : '');
  return rows.find(row => row.kind==='video' && row.localPath && !row.archivedDeleted &&
    (work.archiveKey===row.archiveKey || work.localPath===row.localPath ||
      (sourceBase===row.sourceBase && work.output===row.output)));
}

async function upscaleWork(job) {
  if (!window.MinimaxBrowser) job = matchingLocalArchive(job, remoteArchive.rows()) || job;
  if (runningUpscales.has(job.id) || !(job.output || job.localPath)) return;
  const fromArchive = archivedUpscale(job);
  const controller = new AbortController();
  const {signal} = controller;
  runningUpscales.set(job.id, controller);
  let record;
  try {
    const saved = upscaleRecord(job.id);
    const resumeArchive = fromArchive && saved?.nodeBase && saved.requestId && !saved.taskFailed &&
      (saved.status==='running' || saved.status==='failed' && (saved.taskId || saved.phase==='submitting'));
    const nodeBase = fromArchive ? (resumeArchive ? saved.nodeBase : await archivedUpscaleEndpoint(signal)) : upscaleBase(job);
    const retryDownload = saved?.phase==='saving' && !saved.taskFailed && saved.taskId && saved.nodeBase===nodeBase;
    const previous = resumeArchive || retryDownload || nodeBase && saved?.status==='running' && (!saved.nodeBase || saved.nodeBase===nodeBase) ? saved : null;
    record = {...previous, sourceId:job.id, status:'running', nodeBase,fromArchive,
      returnToClient:fromArchive && Boolean(nodeBase) && (previous?.returnToClient ?? !previous),
      expectLocalCopy:!window.MinimaxBrowser && Boolean(connectedLan() || isNode()),
      requestId:nodeBase ? previous?.requestId || crypto.randomUUID() : undefined,
      createdAt:previous?.createdAt || Date.now()};
    saveUpscaleRecord(record);
    sendCloneState();
    runtime.taskSignature = '';
    loadTasks().catch(() => {});
    if (nodeBase) {
      const sourceFilename = taskVideoName(job);
      const workId = lanVideoWorkId(job);
      const request = async (path, options = {}) => {
        const timeout = AbortSignal.timeout(15000);
        const response = await fetch(`${nodeBase}${path}`, {signal:combineAbortSignals([signal, timeout]), ...options});
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw Object.assign(new Error(cloudErrorText(data, {status:response.status})),{status:response.status});
        return data;
      };
      let taskId = previous?.taskId;
      const start = async () => {
        let source = {filename:sourceFilename, work_id:workId};
        if (fromArchive) {
          const localPath = await invoke('local_archive_video', {sourceFilename,archiveKey:job.archiveKey});
          saveUpscaleRecord({...record,phase:'uploading'});
          renderCachedTasks();
          const response = await fetch(localWorkUrl({localPath}), {signal});
          if (!response.ok) throw new Error('无法读取本机已同步的原片');
          const file = new File([await response.blob()], localPath.split(/[\\/]/).pop(), {type:'video/mp4'});
          const material = await uploadLanMaterial(nodeBase,file,signal);
          source = {material_sha256:material.sha256};
          record.phase = 'submitting';
          saveUpscaleRecord(record);
        }
        const started = await request(record.returnToClient ? '/api/lan/upscale/local-archive' : '/api/upscale', {method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({...source,request_id:record.requestId,
            ...(!fromArchive && !window.MinimaxBrowser && (connectedLan() || isNode()) ? {request_local_copy:true} : {})})});
        taskId = started.task_id;
        Object.assign(record,{sourceFilename,taskId,phase:started.status});
        saveUpscaleRecord(record);
      };
      if (!taskId) await start();
      let result;
      do {
        try { result = await request(`/api/upscale/${encodeURIComponent(taskId)}`); }
        catch (error) {
          if (error.status !== 404) throw error;
          await start();
          result = {status:'queued'};
        }
        if (['queued','running'].includes(result.status)) {
          if (record.phase !== result.status) {
            record.phase = result.status;
            saveUpscaleRecord(record);
            renderCachedTasks();
          }
          await new Promise(resolve => setTimeout(resolve, 3000));
        }
      } while (['queued','running'].includes(result.status));
      signal.throwIfAborted();
      if (result.status !== 'done') {
        record.taskFailed = true;
        throw new Error(result.error || '节点超分失败');
      }
      if (fromArchive || result.delivery_ack) {
        await saveReturnedUpscale(record,result);
      } else {
        saveUpscaleRecord({...record,taskId,status:'done',name:result.name,output:result.output});
      }
      runtime.worksSignature = '';
      if (runtime.page === 'works') loadWorks({force:true}).catch(() => {});
      sendCloneState();
      return;
    }
    const localCommand = window.MinimaxBrowser ? invoke : nativeInvoke;
    const upscaleSettings = await localCommand('get_upscale_settings', {settingsOnly:true});
    const runtimeReady = upscaleSettings.settings.engine === 'realesrgan'
      ? await ensureAuxRuntime(localCommand)
      : !window.MinimaxLan?.native_client || await ensureServiceRuntime(localCommand);
    if (!runtimeReady) {
      saveUpscaleRecord({sourceId:job.id,status:'deferred',createdAt:Date.now()});
      return;
    }
    let sourceFilename = fromArchive ? job.filename || job.localPath.split(/[\\/]/).pop()
      : job.cloud ? job.filename : decodeURIComponent(job.output.split('/').pop());
    if (job.cloud && job.output.startsWith('https://')) {
      const localPath = await invoke('cloud_h3_download', {taskId:job.id,url:job.output,filename:job.filename || null});
      sourceFilename = localPath.split(/[\\/]/).pop();
      saveCloudTask({...job,localPath,filename:sourceFilename});
    } else if (job.cloud) {
      sourceFilename = job.filename || decodeURIComponent(job.output.split('/').pop());
    }
    const result = await localCommand('upscale_video', {sourceFilename, ...(fromArchive ? {archiveKey: job.archiveKey} : {})});
    saveUpscaleRecord({sourceId:job.id,status:'done',path:result.path,output:result.output,name:result.name,createdAt:Date.now()});
    runtime.worksSignature = '';
    if (runtime.page === 'works') loadWorks({force:true}).catch(() => {});
    sendCloneState();
  } catch (error) {
    if (!signal.aborted) {
      if (record) saveUpscaleRecord({...record,status:'failed',error:String(error)});
      notifyError(error);
    }
  } finally {
    runningUpscales.delete(job.id);
    sendCloneState();
    runtime.taskSignature = '';
    loadTasks().catch(() => {});
  }
}

let auxiliaryInstallPromise = null;
async function ensureAuxRuntime(command=invoke) {
  if (auxiliaryInstallPromise) await auxiliaryInstallPromise;
  if (await command('aux_runtime_available')) return true;
  if (!window.confirm('此功能需要可选辅助运行时（下载约 4 GB，安装后约 8 GB，不包含本地 H3 权重）。现在从魔塔下载并安装吗？')) return false;
  if (!auxiliaryInstallPromise) auxiliaryInstallPromise = command('install_aux_runtime').finally(() => { auxiliaryInstallPromise = null; });
  qs('.workbench-subtitle').textContent = '正在从魔塔下载并安装辅助运行环境…';
  await auxiliaryInstallPromise;
  return true;
}

async function ensureServiceRuntime(command=invoke) {
  if (auxiliaryInstallPromise) await auxiliaryInstallPromise;
  if (await command('service_runtime_available')) return true;
  if (!window.confirm('本地服务尚未安装 Python 运行环境，需要从魔塔下载并安装运行时（约 4 GB，不包含 H3 模型权重）。现在安装吗？')) return false;
  if (!auxiliaryInstallPromise) auxiliaryInstallPromise = command('install_service_runtime').finally(() => { auxiliaryInstallPromise = null; });
  qs('.workbench-subtitle').textContent = '正在安装本地服务运行环境…';
  await auxiliaryInstallPromise;
  return true;
}

function updateSpecs() {
  resolutionControls.sync();
  const duration = Number(qs(".duration-input").value) || 1;
  qs(".preview-time").textContent = `00:${String(Math.round(duration)).padStart(2, "0")}`;
  const resolution = qs(".resolution-select").value;
  const dimensions = resolution.match(/(\d+)x(\d+)/);
  qs(".preview-spec").textContent = isCloud() ? `优云智算 H3 · ${resolution.replace('|', ' · ')} · ${duration} 秒` : dimensions ? `预览输出 · ${dimensions[1]} × ${dimensions[2]}` : resolution;
  const estimate = qs('.platform-cost-estimate');
  estimate.hidden = !isPlatform();
  if (isPlatform()) {
    const rate = runtime.platformPricing?.rates_per_second?.[resolution.split('|')[0]];
    estimate.textContent = Number.isInteger(rate) && Number.isInteger(duration) && duration >= 4 && duration <= 30
      ? `本次预计 ${Number(rate * duration).toLocaleString()} 积分 · ${rate} 积分/秒 × ${duration} 秒`
      : '请确认云端分辨率与 4–30 秒时长，或等待价格加载';
  }
}

let assetPicker;
let videoSourceEditor;
let videoExampleRequest=0;
let videoIntervals;
let intervalSource = null;
let intervalSourceDuration = 0;
let intervalSourceUrl = '';
let intervalDurationBefore = null;
let loadingIntervalDemo = false;
function syncVideoIntervals() {
  if (!videoIntervals || loadingIntervalDemo) return;
  const source = assetPicker.mode === 'references' ? assetPicker.references.find(item=>item.video) : null;
  if (source !== intervalSource) {
    intervalSource = source;intervalSourceDuration = 0;
    if (intervalSourceUrl) URL.revokeObjectURL(intervalSourceUrl);
    intervalSourceUrl = source ? URL.createObjectURL(source.file) : '';
    if (source) {
      const probe = document.createElement('video');const token = source;
      probe.preload = 'metadata';
      probe.onloadedmetadata = () => {
        if (intervalSource === token) { intervalSourceDuration = probe.duration;videoIntervals.sync();if(videoIntervals.enabled)previewInterval(videoIntervals.current()); }
        probe.removeAttribute('src');probe.load();
      };
      probe.onerror = () => {if(intervalSource===token)videoIntervals.status('源视频时长读取失败，请更换可播放的视频。');};
      probe.src = intervalSourceUrl;
    } else if (videoIntervals.enabled) {
      qs('.preview-media').pause();qs('.preview-media').hidden=true;qs('.preview-copy').hidden=false;
    }
  }
  videoIntervals.sync();
  videoSourceEditor?.sync();
}
function previewInterval(segment, play = false) {
  if (!segment || !intervalSourceUrl) return;
  const media = qs('.preview-media');
  if (media.getAttribute('src') !== intervalSourceUrl) media.src=intervalSourceUrl;
  media.hidden=false;qs('.preview-copy').hidden=true;
  qs('.preview').classList.remove('is-welcome','is-loading','is-failed');
  const seek=()=>{media.currentTime=Math.max(0,Math.min(segment.start,media.duration||0));if(play)media.play().catch(()=>{});};
  if (media.readyState >= 1) seek();else media.addEventListener('loadedmetadata',seek,{once:true});
  qs('.preview-spec').textContent=`源片预览 · ${segment.name} 段 ${segment.start.toFixed(2)}–${segment.end.toFixed(2)} 秒`;
}
function syncVideoCreationInputs(editor){
  let controls=editor.creationInputs;
  if(!controls){
    const prompt=qs('.prompt-editor-wrap'),label=prompt.previousElementSibling,counter=prompt.nextElementSibling,footer=qs('.workbench-generate-footer');
    const nodes=[label,prompt,counter,footer].map(node=>{const anchor=document.createComment('creation-input-original-position');node.before(anchor);return {node,anchor};});
    const detail=editor.$('.ie-detail'),global=document.createElement('div'),tabs=document.createElement('div'),bottom=document.createElement('div'),head=document.createElement('div');
    global.className='ie-global-inputs';tabs.className='ie-input-tabs';bottom.className='ie-input-actions';head.className='ie-input-head';
    tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label','创作要求');
    tabs.innerHTML='<button type="button" role="tab" data-ie-input-tab="segment">本段要求</button><button type="button" role="tab" data-ie-input-tab="global">全局需求</button>';
    const local=[editor.$('.ie-fields'),editor.$('.ie-material-row'),editor.$('.ie-prompt-label')],preserve=editor.$('.ie-preserve');
    head.append(tabs);detail.insertBefore(head,local[2]);local[2].after(global);detail.append(bottom);
    controls=editor.creationInputs={nodes,global,tabs,bottom,head,local,preserve,detail,label,originalLabel:label.textContent,originalSegmentLabel:local[2].firstChild.textContent,active:'segment'};
    tabs.onclick=event=>{const button=event.target.closest('[data-ie-input-tab]');if(button){controls.active=button.dataset.ieInputTab;editor.referenceMenu.close();editor.render();}};
  }
  const {nodes,global,tabs,bottom,head,local,preserve,detail,label}=controls;
  editor.host.classList.toggle('ie-creation-merged',editor.enabled);
  local[2].firstChild.textContent=editor.enabled?'':controls.originalSegmentLabel;
  label.hidden=editor.enabled;
  if(editor.enabled){
    for(const {node} of nodes.slice(0,3))if(node.parentElement!==global)global.append(node);
    if(preserve.parentElement!==head)head.append(preserve);
    if(nodes[3].node.parentElement!==bottom)bottom.append(nodes[3].node);
    if(editor.context.sourceId)controls.active='segment';
    else if(!editor.current())controls.active='global';
    const isGlobal=controls.active==='global';
    tabs.hidden=!!editor.context.sourceId;head.hidden=false;bottom.hidden=false;global.hidden=!isGlobal;
    tabs.querySelector('[data-ie-input-tab=global]').hidden=!!editor.context.sourceId;
    tabs.querySelector('[data-ie-input-tab=segment]').disabled=!editor.current();
    tabs.querySelectorAll('[data-ie-input-tab]').forEach(button=>button.setAttribute('aria-selected',String(button.dataset.ieInputTab===controls.active)));
    local.forEach(node=>node.hidden=isGlobal);preserve.hidden=isGlobal;
    detail.querySelector('.ie-detail-head>span').hidden=isGlobal;detail.querySelector('.ie-edit-toggle').hidden=isGlobal;
    const segment=editor.current(),format=value=>Number.isFinite(value)?value.toFixed(2):'—';
    editor.$('[data-ie-title]').textContent=isGlobal?'全局需求 · 用于未分配区间':segment?`${segment.name} 段 · ${format(segment.start)}–${format(segment.end)} 秒`:'请选择或添加区间';
    label.textContent='全局需求 · 输入 @ 引用素材，空白时段按此创作';
  }else{
    for(const {node,anchor} of nodes)if(node.parentNode!==anchor.parentNode)anchor.after(node);
    if(preserve.parentElement===head)bottom.before(preserve);
    head.hidden=true;tabs.hidden=true;global.hidden=true;bottom.hidden=true;local.forEach(node=>node.hidden=false);preserve.hidden=false;
    detail.querySelector('.ie-detail-head>span').hidden=false;detail.querySelector('.ie-edit-toggle').hidden=false;
    label.textContent=controls.originalLabel;
  }
  // 全局输入不依赖当前是否选中了某个区间，空时间轴下也能继续编辑。
  qs('.work-prompt').disabled=false;
}
function syncVideoGenerationButton(editor=videoIntervals) {
  const button=qs('.generate');
  if(editor?.enabled && !generationVideoPicker.selected())editor.syncButton(button);
  else {button.disabled=false;button.removeAttribute('title');}
  button.disabled ||= runtime.submitting || imageVideoImporting;
}
function installVideoIntervals() {
  videoIntervals=new IntervalEditor(qs('.workbench'),{
    scope:'video',
    getDetectionSource:()=>({file:intervalSource?.file,url:intervalSourceUrl}),
    assetsPanel:qs('.workbench > .rail:first-child'),taskPanel:qs('.workbench > .rail:last-of-type'),modeContainer:qs('.editor-mode-slot'),parametersPanel:qs('.canvas-controls'),
    getReferences:()=>assetPicker.mode==='references'?assetPicker.references:Object.values(assetPicker.frames).filter(Boolean),
    getBatchEndpoint:()=>({apiBase:API,endpointMode:isNode()?'node':'local'}),
    getGenerationSnapshot:()=>{
      if(!intervalSource)return {creationDraft:snapshotVideoDraft()};
      return {engine:runtime.settings?.generation_engine||'local',apiBase:API,endpointMode:isNode()?'node':'local',serviceCheck:false,
        sourceFile:intervalSource.file,sourceName:intervalSource.file.name,
        materials:assetPicker.references.filter(item=>!item.video&&!item.audio).map(item=>({key:item.id,file:item.file,name:item.file.name,url:item.url})),
        settings:{resolution:qs('.resolution-select').value,steps:Number(qs('.steps-input').value),seed:qs('.seed-input').value,upscale:false}};
    },
    submitCreation:async(draft,plan)=>{
      await assistantSettings.ready;
      if(assistantSettings.error)throw new Error(assistantSettings.error);
      const creation=intervalCreationDraft(draft,plan);
      if(creation.seed&&(!/^-?\d+$/.test(creation.seed)||BigInt(creation.seed)>9223372036854775807n))throw new Error('Seed 请输入不大于 9223372036854775807 的整数');
      const pending=await enqueueVideoDraft(creation);
      if(!pending)throw new Error('生成服务尚未就绪，请检查服务状态后重试');
      return pending.id;
    },
    getContext:()=>({sourceId:intervalSource?.id||null,sourceKey:intervalSource?`${intervalSource.file.name}:${intervalSource.file.size}:${intervalSource.file.lastModified}`:'new',
      sourceName:intervalSource?.file.name||'',sourceUrl:intervalSourceUrl,duration:intervalSource?intervalSourceDuration:Number(qs('.duration-input').value),
      globalPrompt:qs('.work-prompt').value,materials:assetPicker.references.filter(item=>!item.video&&!item.audio&&item.url).map(item=>({id:item.id,name:item.file.name,url:item.url}))}),
    onSelect:segment=>{if(videoIntervals?.creationInputs){videoIntervals.creationInputs.active='segment';syncVideoCreationInputs(videoIntervals);}previewInterval(segment);},onPlay:segment=>previewInterval(segment,true),
    isPlaybackActive:()=>runtime.page==='workbench',
    onTogglePlayback:segment=>{
      const media=qs('.preview-media');
      if(!media.paused){media.pause();return;}
      if(media.getAttribute('src')!==intervalSourceUrl||media.currentTime<segment.start||media.currentTime>=segment.end-1/24)previewInterval(segment,true);
      else media.play().catch(()=>{});
    },
    onMode:enabled=>{
      qs('.generate').textContent=enabled?'预览分段生成方案':'开始生成';
      if(!enabled&&intervalDurationBefore!==null){qs('.duration-input').value=intervalDurationBefore;qs('.duration-input').disabled=false;qs('.duration-input').max='15';qs('.duration-input').closest('label').querySelector('span').textContent='时长';intervalDurationBefore=null;}
      qs('.workbench-subtitle').textContent='';
      if(enabled)previewInterval(videoIntervals.current());
      else {qs('.preview-media').pause();setPreview('Minimax H3 导演工作台','开始创造你的想法');}
    },
    onUpdate:editor=>{
      syncVideoCreationInputs(editor);
      syncVideoGenerationButton(editor);
      if(editor.enabled&&intervalSource&&intervalSourceDuration){
        if(intervalDurationBefore===null)intervalDurationBefore=qs('.duration-input').value;
        const input=qs('.duration-input');input.disabled=true;input.max=intervalSourceDuration.toFixed(2);input.value=intervalSourceDuration.toFixed(2);input.closest('label').querySelector('span').textContent='全片时长';
      }
      if(editor.enabled&&!intervalSource&&intervalDurationBefore!==null){
        const input=qs('.duration-input');input.value=intervalDurationBefore;input.disabled=false;input.max='15';input.closest('label').querySelector('span').textContent='时长';intervalDurationBefore=null;editor.context.duration=Number(input.value);
      }
      if(editor.enabled && intervalSourceUrl && (qs('.preview-media').hidden || qs('.preview-media').getAttribute('src') !== intervalSourceUrl))previewInterval(editor.current());
      videoSourceEditor?.sync();
    },
  });
  syncEditorModeToolbar();
  qs('.preview-media').addEventListener('timeupdate',()=>{
    if(!videoIntervals.enabled)return;
    const media=qs('.preview-media'),segment=videoIntervals.current();
    videoIntervals.$('[data-ie-position]').textContent=`${media.currentTime.toFixed(2)} 秒`;
    if(segment&&!media.paused&&media.currentTime>=segment.end){media.pause();media.currentTime=segment.start;}
  });
}
function installAssetPicker() {
  assetPicker = new AssetPicker(root, async () => {
    await ensureLocalEndpoint(true);
    return API;
  }, mode => {
    runtime.mode = mode;
    root.dataset.videoMode = mode;
    root.dispatchEvent(new Event('video-generation-mode-changed'));
  }, updateCompiledState);
}

async function useVideoWorkflowExample({workflow,value,example,signal}){
  if(!assetPicker)throw Error('创作编辑器仍在初始化，请稍后重试');
  if(isCloud())throw Error('此案例对应本地工作流，请先切换到本地或算力节点模式');
  if(runtime.submitting||imageVideoImporting||assetPicker.active||assetPicker.queue.length)throw Error('当前输入仍在处理，请稍后使用示例');
  const select=qs('.video-workflow-select'),inputs=['resolution','duration','steps','seed'];
  const field=key=>qs(key==='resolution'?'.resolution-select':`.${key}-input`);
  const revision=()=>JSON.stringify({prompt:qs('.work-prompt').value,workflow:select.value,mode:runtime.mode,fields:inputs.map(key=>field(key).value),assets:[...assetPicker.references,...Object.values(assetPicker.frames).filter(Boolean)].map(item=>item.id),segments:videoIntervals?.segments});
  const request=++videoExampleRequest,version=revision();
  const materials=await loadExampleMaterials(example,{signal});
  if(signal.aborted)throw new DOMException('已取消示例载入','AbortError');
  if(request!==videoExampleRequest||version!==revision())throw Error('输入已变化，示例未覆盖当前内容，请重试');
  const target=value,option=[...select.options].find(item=>item.value===target);
  if(!option||workflow.supported===false)throw Error('此工作流已变化或尚未适配，请刷新教程后重试');
  const copy=item=>item?{id:item.id,file:item.file}:null;
  const before={mode:runtime.mode,prompt:qs('.work-prompt').value,compiled:qs('.compiled-prompt').value,workflow:select.value,
    fields:Object.fromEntries(inputs.map(key=>[key,field(key).value])),references:assetPicker.references.map(copy),frames:Object.fromEntries(Object.entries(assetPicker.frames).map(([role,item])=>[role,copy(item)])),
    compile:{fingerprint:compileState.fingerprint,plan:structuredClone(compileState.plan),optimized:compileState.optimized},
    interval:videoIntervals?{enabled:videoIntervals.enabled,modePreference:videoIntervals.modePreference,segments:structuredClone(videoIntervals.segments),selected:videoIntervals.selected,output:videoIntervals.output,viewState:structuredClone(videoIntervals.viewState),sourceClock:structuredClone(videoIntervals.sourceClock),sourceFrameTimes:structuredClone(videoIntervals.sourceFrameTimes),shotUndo:structuredClone(videoIntervals.shotUndo),previousReferences:(videoIntervals.previousReferences||[]).map(item=>({id:item.id,tag:item.tag,file:{name:item.file.name}}))}:null};
  function replaceAssets(state){
    if(videoIntervals?.enabled)videoIntervals.setEnabled(false);
    qs('.work-prompt').value='';assetPicker.clear();assetPicker.setMode(state.mode);
    if(state.mode==='references'){
      assetPicker.addFiles(state.references.map(item=>item.file),{mode:'references'});
      assetPicker.references.forEach((item,index)=>{item.id=state.references[index].id||item.id;});
    }else for(const [role,item] of Object.entries(state.frames))if(item){assetPicker.addFiles([item.file],{mode:'keyframes',role});assetPicker.frames[role].id=item.id||assetPicker.frames[role].id;}
    assetPicker.previousEntries=[];
  }
  function fields(state){
    select.value=state.workflow;select.dispatchEvent(new Event('change',{bubbles:true}));
    for(const key of inputs){const input=field(key),next=state.fields[key];if(next!=null&&!input.disabled&&(key!=='resolution'||[...input.options].some(item=>item.value===next)))input.value=next;}
    field('resolution').dispatchEvent(new Event('change',{bubbles:true}));
    qs('.work-prompt').value=state.prompt;qs('.compiled-prompt').value=state.compiled||'';qs('.work-prompt').dispatchEvent(new Event('input',{bubbles:true}));assetPicker.render();updateSpecs();saveDraft();
  }
  const next={mode:example.mode,references:example.mode==='references'?materials.map(item=>({file:item.file})):[],frames:{first_frame:null,last_frame:null}};
  if(example.mode==='keyframes')for(const item of materials)next.frames[item.role]={file:item.file};
  replaceAssets(next);
  const sizes=[...field('resolution').options].map(item=>{const match=item.value.match(/(\d+)x(\d+)/);return match?{value:item.value,width:Number(match[1]),height:Number(match[2])}:null;}).filter(Boolean);
  const area=Math.min(...sizes.map(item=>item.width*item.height)),ratio=example.mode==='references'?16/9:4/5;
  const resolution=sizes.filter(item=>item.width*item.height<=area*1.05).sort((a,b)=>Math.abs(a.width/a.height-ratio)-Math.abs(b.width/b.height-ratio))[0]?.value||field('resolution').value;
  fields({workflow:target,prompt:example.prompt,fields:{resolution,duration:String(example.duration),steps:example.steps==null?null:String(example.steps),seed:String(example.seed)}});
  Object.assign(compileState,{fingerprint:'',plan:null,optimized:false});showPage('workbench');
  return {message:`“${example.title}”已回填，${workflow.ready===false?'点击“开始生成”将自动补齐所需资源':'可点击“开始生成”'}`,focus:()=>qs('.prompt-editor-wrap .reference-editor')?.focus(),undo:()=>{
    videoExampleRequest++;replaceAssets(before);fields(before);Object.assign(compileState,before.compile);
    if(videoIntervals&&before.interval){const saved=before.interval;Object.assign(videoIntervals,{segments:structuredClone(saved.segments),selected:saved.selected,output:saved.output,viewState:structuredClone(saved.viewState),sourceClock:structuredClone(saved.sourceClock),sourceFrameTimes:structuredClone(saved.sourceFrameTimes),shotUndo:structuredClone(saved.shotUndo),previousReferences:saved.previousReferences});videoIntervals.setEnabled(saved.enabled);videoIntervals.modePreference=saved.modePreference;try{const key='minimax.editor-mode.v1.video';if(saved.modePreference)localStorage.setItem(key,saved.modePreference);else localStorage.removeItem(key);}catch{}videoIntervals.render();videoIntervals.persist();}
    showPage('workbench');saveDraft();
  }};
}

async function fileToAssistantImage(item, tag) {
  if(item.lanMaterial)return null;
  const bitmap = await createImageBitmap(item.file);
  try {
    const scale = Math.min(1, 4096 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return {tag, name:item.file.name, dataUrl:canvas.toDataURL('image/jpeg', 0.86)};
  } finally { bitmap.close(); }
}

async function assistantImages(mode, source = assetPicker) {
  if (mode === 'references') {
    let picture = 0;
    const items = source.references.filter(item => !item.video && !item.audio);
    return (await Promise.all(items.map(item => fileToAssistantImage(item, `<Picture ${++picture}>`)))).filter(Boolean);
  }
  const items = [source.frames.first_frame, source.frames.last_frame].filter(Boolean);
  return (await Promise.all(items.map((item, index) => fileToAssistantImage(item, `<Picture ${index + 1}>`)))).filter(Boolean);
}

const compileState = {fingerprint:'', plan:null, optimized:false};
function enabledPromptProviders() {
  if (assistantSettings.enabled === false) return [];
  const managed=lanAssistantProviders(LOCAL_API);
  if(managed)return managed;
  const configured = assistantModeProviders(savedProviders());
  const providers = activeLocalAssistant(configured) ? configured : withCompanionProviders(configured);
  return providers.filter(provider => {
    if (!provider || provider.enabled === false || typeof provider.baseUrl !== 'string' || !provider.baseUrl.trim() || typeof provider.defaultModel !== 'string' || !provider.defaultModel.trim()) return false;
    if (provider.baseUrl === 'local://assistant') return true;
    if (window.MinimaxBrowser && provider.serverManaged === true) return true;
    if ((typeof provider.encryptedKey === 'string' && provider.encryptedKey.trim()) || (typeof provider.apiKey === 'string' && provider.apiKey.trim())) return true;
    try { return ['localhost','127.0.0.1','[::1]'].includes(new URL(provider.baseUrl).hostname); }
    catch { return false; }
  });
}
function compileFingerprint() {
  const mode = runtime.mode;
  const assets = mode === 'references' ? assetPicker.references : [assetPicker.frames.first_frame, assetPicker.frames.last_frame].filter(Boolean);
  return JSON.stringify({brief:qs('.work-prompt').value, mode,
    workflow:videoWorkflowUI?.selected(),
    assets:assets.map(item => [item.id,item.file.name,item.file.size,item.file.lastModified,item.whiteboxId ? item.clipRange : null]),
    sourceClip:videoSourceEditor?.snapshot(),
    duration:qs('.duration-input').value, resolution:qs('.resolution-select').value,
    engine:runtime.settings?.generation_engine,
    referenceModel:runtime.settings?.workbench_reference_model,
    assistantEnabled:assistantSettings.enabled,
    assistants:enabledPromptProviders().map(provider => [provider.id,provider.baseUrl,provider.apiType,provider.defaultModel,provider.encryptedKey])});
}
function updateCompiledState() {
  if (!assetPicker) return;
  syncVideoIntervals();
  if (compileState.fingerprint !== compileFingerprint()) compileState.plan = null;
}
function snapshotVideoDraft() {
  videoSourceEditor?.validate();
  videoSourceEditor?.syncDuration();
  const sourceClip=videoSourceEditor?.snapshot();
  return {
    mode:runtime.mode, references:assetPicker.references.map(item => ({...item})), frames:{...assetPicker.frames},
    sourceClip,
    brief:qs('.work-prompt').value, fingerprint:compileFingerprint(),
    resolution:qs('.resolution-select').value, duration:sourceClip?String(Number((sourceClip.end-sourceClip.start).toFixed(6))):qs('.duration-input').value,
    steps:qs('.steps-input').value, seed:qs('.seed-input').value.trim(), workflowId:videoWorkflowUI?.id()||'', workflowProfile:structuredClone(videoWorkflowUI?.selected()||null),
    engine:runtime.settings?.generation_engine || 'local', apiBase:API, remoteNode:isNode(),endpointMode:isNode()?'node':'local',
    lanServerId:connectedLan()?.device_id||'',
    ownerId:platformApi.userId(), personalScope:sessionStorage.getItem('minimax-personal-cloud-scope')||'', providers:structuredClone(enabledPromptProviders()),
    referenceModel:runtime.settings?.workbench_reference_model || 'fl2va',
    assistantEnabled:assistantSettings.enabled,
    cached:compileState.optimized && compileState.fingerprint === compileFingerprint()
      ? {prompt:qs('.compiled-prompt').value, plan:compileState.plan} : null,
  };
}
// 提示词优化的执行位置：local=本机模型（与本机生成共用 GPU），managed=服务器统一调度，api=远程 API（不占本机 GPU，可并发）。
// cached=false 时忽略已准备结果，用于判断任务原本的助手类型。
function assistantRoute(draft, {cached=true}={}) {
  if (draft.generationApi || draft.assistantEnabled === false || cached && draft.cached?.prompt) return 'none';
  const providers = draft.providers || [];
  if (!providers.length) return 'none';
  const local = provider => {
    if (provider.baseUrl === 'local://assistant') return true;
    try { return ['localhost','127.0.0.1','[::1]'].includes(new URL(provider.baseUrl).hostname); } catch { return false; }
  };
  if (providers.some(provider => provider.serverManaged)) return 'managed';
  return providers.some(local) ? 'local' : 'api';
}
async function compileVideoSnapshot(draft, {node='', context=null}={}) {
  await assertLanTarget(draft.lanServerId,draft.apiBase||API,draft.engine==='local'&&!draft.generationApi);
  const {mode, references, frames, brief, duration, providers} = draft;
  const original = warning => {
    if (!brief.trim()) throw new Error('未配置 AI 助手，请填写生成提示词');
    if (Array.from(brief).length > 7000) throw new Error('提示词超过 7000 字符');
    validateReferences(brief, mode, references, frames);
    return {prompt:brief, plan:{}, optimized:false, warning};
  };
  if (draft.assistantEnabled === false) return original('AI 助手已关闭，直接使用原始提示词');
  if (!providers.length) return original('未启用 AI 助手，直接使用原始提示词');
  try {
    if (draft.cached?.prompt) return {...draft.cached, prompt:assistantPromptText(draft.cached.prompt), optimized:true};
    const raw = brief.trim();
    if (isH3Prompt(raw) && !draft.workflowProfile?.prompt_skill) return {prompt:assistantPromptText(raw), plan:{}, optimized:true};
    const manifest = assetManifest(mode, references, frames);
    if (!raw && !manifest.some(item => item.kind === 'Picture' || item.kind === 'Video')) throw new Error('智能创作至少需要一张图片或视频');
    const normalized = normalizeUserReferences(raw, manifest);
    validateReferences(normalized.text, mode, references, frames);
    const images = await assistantImages(mode, draft);
    const video = await assistantVideoFrames(mode, draft);
    const durations = {...video.durations, ...await assistantAudioDurations(mode, draft)};
    const assets = `目标画幅与分辨率：${draft.resolution}\n` + manifest.map(item => `${item.tag} (${item.role || item.kind})：${item.name}${durations[item.id] ? `，${durations[item.id].toFixed(2)} 秒` : ''}`).join('\n') + (draft.cloneRules ? `\n克隆编辑约束（显式用户编辑优先）：\n${draft.cloneRules}` : '');
    const request = {prompt:normalized.text, mode, duration:Number(duration), assets, images, seed:draft.seed||null, workflowId:draft.workflowId||'__legacy__', workflowSkillId:draft.workflowProfile?.prompt_skill||'', workflowSkillSha256:draft.workflowProfile?.prompt_profile?.sha256||'',
      videoFrames:video.frames, manifest:manifest.map(item => ({...item, duration:durations[item.id] || null}))};
    request.lanMaterials=manifest.flatMap(entry=>{const item=[...references,...Object.values(frames)].find(item=>item?.id===entry.id);return item?.lanMaterial?[{...item.lanMaterial,tag:entry.tag,kind:entry.kind}]:[];});
    const failures = [];
    if (node) {
      // 算力节点模式：交给已分配节点上的 AI 助手优化；节点未配置助手或失败时才使用本机助手（本机 GPU 不参与节点生成）。
      try {
        const result = await submissionApi(node, '/api/workbench/command/optimize_server_prompt', {method:'POST',
          headers:{'Content-Type':'application/json'}, body:JSON.stringify({request}), signal:context?.signal});
        if (!['passthrough','disabled'].includes(result?.optimizer?.source)) {
          assistantPromptText(result.prompt);
          return {prompt:result.prompt, plan:result.plan || {}, optimized:true};
        }
        if (result?.optimizer?.warning) failures.push(`${computePool.label(node)}：${result.optimizer.warning}`);
      } catch (error) {
        if (error.name === 'AbortError') throw error;
        failures.push(`${computePool.label(node)}：${error.message || error}`);
      }
      context?.check?.();
    }
    // 局域网服务器的本地助手所在设备正在生成时返回稍后重试，在此等待而不判为失败。
    const lanWait = context && (connectedLan() || window.MinimaxLan?.server_enabled) ? {signal:context.signal, check:context.check,
      waiting:message => context.stage?.('prompt', `${message}（自动重试）`)} : {};
    for (const provider of providers) {
      try {
        const apiKey = provider.serverManaged ? '' : provider.encryptedKey ? await invoke('unprotect_assistant_key', {encrypted:provider.encryptedKey}) : (provider.apiKey || '');
        const result = provider.serverManaged || provider.baseUrl === 'local://assistant'
          ? await invoke('optimize_server_prompt', {request:{...request,providerId:provider.id}, ...lanWait})
          : await invoke('optimize_assistant_prompt', {request:{baseUrl:provider.baseUrl, apiKey, model:provider.defaultModel, apiType:provider.apiType, ...request}});
        if (['passthrough','disabled'].includes(result?.optimizer?.source))
          throw new Error(result.optimizer.warning || '服务端未完成 AI 助手优化，请检查助手开关和接口配置');
        const prompt = typeof result === 'string' ? result : result.prompt;
        assistantPromptText(prompt);
        return {prompt, plan:typeof result === 'string' ? {} : result.plan || {}, optimized:true};
      } catch (error) { failures.push(`${provider.name || provider.defaultModel}：${error.message || error}`); }
    }
    throw new Error(failures.join('\n'));
  } catch (error) { throw new Error(`AI 助手优化失败，尚未提交视频生成。${error.message || error}`); }
}
async function submissionApi(base, path, options = {}) {
  const response = await fetch(`${base}${path}`, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(cloudErrorText(data.detail || data,{status:response.status})),{raw:data});
  return data;
}
async function nativeCloneReferences(request, base, context={}) {
  if (request.input_mode !== 'materials' || request.reference_mode !== 'prompt_video') throw new Error('桌面云端素材需要使用原视频素材克隆');
  const references = [];
  for (const id of request.reference_images || []) {
    if (isNativeMaterial(id)) {
      const asset = await readNativeMaterial(id,'image');
      references.push({id,file:asset.file,video:false,audio:false});
    } else {
      const response = await fetch(`${base}/api/clone/assets/${encodeURIComponent(id)}/media`);
      if (!response.ok) throw new Error('原参考图不可用，请在云端模式重新添加');
      references.push({id,file:new File([await response.blob()],`${id}.png`,{type:'image/png'}),video:false,audio:false});
    }
  }
  let file;
  if (isNativeMaterial(request.source_id)) {
    if(window.MinimaxCloudPortal){
      let last=-1;
      file=await prepareCloudReferenceVideo(request.source_id,Number(request.start),Number(request.end),{check:context.check,signal:context.signal,
        progress:value=>{const percent=Math.floor(value/10)*10;if(percent!==last){last=percent;context.stage?.('prompt',`正在浏览器裁切转码 ${percent}%`).catch(()=>{});}}});
    }else{
      const asset = await readNativeMaterial(request.source_id,'video');
      const result = await invoke('cloud_h3_clip_video',{dataUrl:await fileDataUrl(asset.file),start:request.start,end:request.end});
      const response = await fetch(result.data_url);
      file = new File([await response.blob()],asset.name,{type:'video/mp4'});
    }
  } else {
    const response = await fetch(`${base}/api/clone/assets/${encodeURIComponent(request.source_id)}/clip?start=${request.start}&end=${request.end}&cloud=true`);
    if (!response.ok) throw new Error('原参考视频不可用，请在云端模式重新添加');
    file = new File([await response.blob()],request.source_name || 'reference.mp4',{type:'video/mp4'});
  }
  references.push({id:request.source_id,file,video:true,audio:false});
  return references;
}
async function compileNativeClone(request, references, providers) {
  validateReferences(request.prompt,'references',references);
  const manifest = assetManifest('references',references);
  for (const item of manifest) item.number = Number(item.tag.match(/\d+/)[0]);
  if (!providers.length) return materialTemplate(request,manifest);
  const rules = materialTemplate(request,manifest).prompt;
  const compiled = await compileVideoSnapshot({mode:'references',references,frames:{},brief:request.prompt,
    duration:request.output_duration,resolution:request.cloud_ratio,providers,cloneRules:rules});
  if (!compiled.optimized) throw new Error(compiled.warning || '克隆提示词优化失败，请检查 AI 助手或重试');
  const retention = compiled.prompt.split(/retention_analysis\s*:?/i).at(-1).split(/detailed_description\s*:?/i)[0];
  const contract = materialReplacement(request);
  if (contract && (/<Video\s+1>[^\n]*\bfully_preserved\b/i.test(retention)
      || contract.wholePerson && /only\s+(?:(?:her|his|the|their)\s+)?(?:facial identity|face|facial features)|only.{0,30}(?:identity and hairstyle|face and hair)/i.test(compiled.prompt)))
    throw new Error('克隆提示词优化缩小了人物替换范围，请检查 AI 助手或重试');
  return {...compiled,manifest,optimizer:{source:'assistant',name:'AI 助手'}};
}
function submitSnapshotCloud(payload, snapshot, context = {}) {
  if (snapshot.engine === 'platform_h3') {
    if (snapshot.ownerId !== platformApi.userId()) throw new Error('提交账号已变化，请使用原账号重新提交');
    return platformApi.submit(payload, context.requestId, context);
  }
  if(snapshot.ownerId!==platformApi.userId() || snapshot.personalScope!==(sessionStorage.getItem('minimax-personal-cloud-scope')||''))throw new Error('提交账号或优云 Key 已变化，请使用原身份重新提交');
  return invoke('cloud_h3_submit', {payload,context:{...context,ownerId:snapshot.ownerId,personalScope:snapshot.personalScope,requestId:context.requestId,prompt:payload.content?.find(item=>item.type==='text')?.text}});
}
async function executeSubmission(draft, context) {
  if (draft.generationApi) {
    if (isNode()) throw new Error('请切回本地工作台后重试视频 API 任务');
    await ensureLocalEndpoint(true);
    const references = draft.apiReference ? [await generationDataUrl(draft.apiReference)] : [];
    context.check();
    await context.submitting();
    return submissionApi(LOCAL_API, generationPath('video'),
      generationRequest('POST', {...draft.generationApi, references, request_id:context.requestId}));
  }
  if (draft.engine === 'local' && draft.remoteNode && !isNode()) throw new Error('运行模式已切换，请切回算力节点模式后重试');
  if (draft.engine === 'local') {
    if (!(await generationServiceAvailable())) throw new Error('生成服务尚未就绪，可稍后重试');
    draft.apiBase = draft.remoteNode && !draft.cloneRequest ? (draft.selectedNode || API) : submissionBase({...draft,endpointMode:draft.endpointMode || (draft.remoteNode?'node':'local')},
      {apiBase:API,endpointMode:isNode()?'node':'local'});
  }
  if (draft.cloneRequest) {
    const request = {...draft.cloneRequest};
    const usesNative = isNativeMaterial(request.source_id) || (request.reference_images || []).some(isNativeMaterial);
    const nativeReferences = usesNative ? await nativeCloneReferences(request, draft.apiBase, context) : null;
    request.reference_type ||= request.reference_mode === 'prompt_video' ? 'source' : draft.referenceType;
    if (request.prepare_prompt) {
      const compiled = nativeReferences ? await compileNativeClone(request, nativeReferences, draft.providers || [])
        : await submissionApi(draft.apiBase, '/api/clone/compile-prompt', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(request)});
      if (!['assistant','template'].includes(compiled.optimizer?.source) || compiled.optimizer?.warning || !compiled.prompt?.trim())
        throw new Error(compiled.optimizer?.warning || '提示词服务版本不兼容，请更新服务后重试');
      Object.assign(request, {prompt:compiled.prompt, optimizer:compiled.optimizer, material_manifest:compiled.manifest, prompt_plan:compiled.plan});
      delete request.prepare_prompt;
    }
    context.check();
    if (request.reference_type === 'depth') request.cloud_plan = await submissionApi(draft.apiBase, '/api/clone/cloud-plan', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(request)});
    context.check();
    return submitCloneCloud(request, {...draft,nativeReferences}, context);
  }
  draft = await prepareVideoSourceDraft(draft,{invoke,context});
  let node = '';
  // 使用 AI 助手的任务等有空闲算力节点才分配：本地助手由该节点上的 AI 助手优化，API 助手已准备的提示词直接提交。
  // 未使用助手的任务保持按负载立即分配到节点队列。
  if (draft.engine === 'local' && draft.remoteNode && assistantRoute(draft, {cached:false}) !== 'none') {
    if (!isNode()) throw new Error('运行模式已切换，请切回算力节点模式后重试');
    draft.selectedNode = await computePool.acquireIdle(context.requestId, {check:context.check,
      waiting:() => context.stage('waiting', '等待空闲算力节点，空闲后自动分配')});
    if (assistantRoute(draft) === 'local') node = draft.selectedNode;
    await context.stage('prompt', `已分配到 ${computePool.label(draft.selectedNode)}，正在准备提示词`);
  }
  const compiled = await compileVideoSnapshot(draft, {node, context});
  context.check();
  // 后台结果只更新仍与快照相同的草稿。
  if (draft.fingerprint === compileFingerprint()) {
    qs('.compiled-prompt').value = compiled.prompt;
    Object.assign(compileState, {fingerprint:draft.fingerprint, plan:compiled.plan, optimized:compiled.optimized});
    qs('.workbench-subtitle').textContent = compiled.warning || '生成提示词已准备；创作需求保留原文，可在任务菜单查看生成提示词';
    saveDraft();
  }
  let job;
  if (draft.engine !== 'local') {
    const payload = await buildCloudPayload({...draft, prompt:compiled.prompt});
    await context.submitting();
    const response = await submitSnapshotCloud(payload, draft, {requestId:context.requestId,mode:draft.mode,userBrief:draft.brief,promptPlan:compiled.plan});
    if (!response.task_id) throw new Error('优云智算未返回任务 ID');
    job = {id:response.task_id, requestId:context.requestId, localReceipt:true, personalScope:response.personal_scope||draft.personalScope, cloud:true, provider:draft.engine === 'platform_h3' ? 'platform' : 'personal', ownerId:draft.ownerId,
      mode:draft.mode, prompt:compiled.prompt, userBrief:draft.brief, promptPlan:compiled.plan, status:'queued', output:'',
      resolution:payload.resolution, ratio:payload.ratio, duration:payload.duration, created_at:Date.now()/1000};
    saveCloudTask(job); await flushCloudTasks(); refreshCloudBalance().catch(() => {});
  } else {
    // 助手准备期间服务可能重启；上传前再次发现地址，不能重发已经上传的任务。
    if (!(await generationServiceAvailable())) throw new Error('生成服务尚未就绪，可稍后重试');
    draft.apiBase = draft.remoteNode && !draft.cloneRequest ? (draft.selectedNode || API) : submissionBase({...draft,endpointMode:draft.endpointMode || (draft.remoteNode?'node':'local')},
      {apiBase:API,endpointMode:isNode()?'node':'local'});
    const body = new FormData();
    if (draft.remoteNode) {
      if (!isNode()) throw new Error('运行模式已切换，请切回算力节点模式后重试');
      draft.apiBase = await computePool.select(context.requestId);
      draft.selectedNode = draft.apiBase;
    }
    for (const [key, value] of Object.entries({request_id:context.requestId,mode:draft.mode, reference_model:draft.mode === 'references' ? draft.referenceModel : 'fl2va',
      prompt:compiled.prompt, user_brief:draft.brief, prompt_plan:JSON.stringify(compiled.plan), assistant_prepared:compiled.optimized, resolution:draft.resolution,
      duration:draft.duration, steps:draft.steps, seed:draft.seed, workflow_id:draft.workflowId||''})) body.append(key, value);
    await appendAssetFiles(body, draft.mode, draft.references, draft.frames);
    context.check();
    if(draft.remoteNode)await remoteArchive.watch(draft.apiBase);
    await context.submitting();
    job = await uploadJson(draft.apiBase + '/api/generate-upload', {body,onProgress:context.progress});
    if(draft.remoteNode) {await remoteArchive.watch(draft.apiBase);job=await remoteArchive.remember(draft.apiBase,'video',{...job,requestId:context.requestId,source_name:job.source_name||computePool.label(draft.apiBase)});}
  }
  if(job.cloud||draft.remoteNode)await saveComparisonSources(draft.apiBase||API,job.id,draft.references||[]).catch(error=>notifyError('原片快照保存失败：'+error.message));
  return job;
}
// 本机模型助手与本机生成共用 GPU：等本机生成队列清空（上一条生成完毕）后再开始优化，避免生成交接卸载助手导致失败。
async function waitLocalGenerationIdle(draft, context) {
  let shown = -1;
  for (;;) {
    context.check();
    const base = submissionBase({...draft,endpointMode:draft.endpointMode || 'local'}, {apiBase:API,endpointMode:isNode()?'node':'local'});
    let active;
    try { active = ((await submissionApi(base, '/api/jobs', {cache:'no-store', signal:context.signal})).items || []).filter(job => ['queued','running'].includes(job.status)).length; }
    catch (error) { if (error.name === 'AbortError') throw error; return; } // 服务不可用时由提交流程报告原因。
    if (!active) return;
    if (active !== shown) { shown = active; await context.stage('waiting', `等待上一条任务生成完毕（本机还有 ${active} 个生成任务），再由本地 AI 助手优化`); }
    await new Promise(resolve => setTimeout(resolve, 2000));
  }
}
// 远程节点在开始上传前失败时释放预留，重试会重新等待空闲节点；已开始提交的保持原节点，避免重复任务。
async function runSubmission(draft, context) {
  let started = false;
  try { return await executeSubmission(draft, {...context, submitting:async () => { started = true; await context.submitting(); }}); }
  catch (error) { if (draft.remoteNode && !started) computePool.release(context.requestId); throw error; }
  finally { computePool.settle(context.requestId); }
}
const submissionQueue = new SubmissionQueue('desktop', runSubmission, () => {
  runtime.taskSignature = ''; sendCloneState(); loadTasks().catch(() => {});
}, (pending, job) => {
  if (runtime.previewJobId === pending.id) {
    runtime.currentJob = job.id; runtime.previewJobId = job.id;
    localStorage.setItem('minimax-current-job', job.id);
    showTaskInPreview(job);
  }
  qs('.clone-center-frame')?.contentWindow?.postMessage({type:'clone-submission-complete', pendingId:pending.id, taskId:job.id}, '*');
});
submissionQueue.progressed = job => {
  if (job && runtime.previewJobId === job.id) showTaskInPreview(job);
};
submissionQueue.canRun=draft=>draft.engine==='platform_h3'
  ? Boolean(draft.ownerId && draft.ownerId===platformApi.userId() && (!draft.cloneRequest || !window.MinimaxCloud?.clonePaused))
  : draft.engine==='compshare_h3' ? Boolean(draft.personalScope && draft.personalScope===sessionStorage.getItem('minimax-personal-cloud-scope') && (draft.ownerId||'')===(platformApi.userId()||'')) : true;
// 本地助手：无算力节点时串行（等上一条生成完毕再优化）；算力节点模式由空闲节点上的助手并行优化。
// API 助手：后续任务提前并发优化，轮到时等待上一条生成或空闲节点后直接提交。
const prefetchable = draft => !draft.cloneRequest && !draft.generationApi && !draft.sourceClip
  && !(draft.references || []).some(item => item.video && item.whiteboxId && item.clipRange);
submissionQueue.canPrefetch = draft => prefetchable(draft) && (assistantRoute(draft) === 'api'
  || assistantRoute(draft) === 'local' && draft.engine === 'local' && draft.remoteNode && isNode());
submissionQueue.prefetch = async (draft, context) => {
  let node = '';
  if (assistantRoute(draft) === 'local') node = await computePool.acquireIdle(context.requestId, {check:context.check});
  try {
    const compiled = await compileVideoSnapshot(draft, {node, context});
    context.check();
    return compiled.optimized ? {cached:{prompt:compiled.prompt, plan:compiled.plan}} : null;
  } finally {
    // 只在优化期间占用节点；轮到提交时重新等待空闲节点，避免提前准备的任务占住节点使当前任务无法分配。
    if (node) computePool.release(context.requestId);
  }
};
submissionQueue.gate = async (draft, context) => {
  if (draft.engine === 'local' && !draft.remoteNode && !draft.generationApi && !draft.cloneRequest && assistantRoute(draft) === 'local')
    await waitLocalGenerationIdle(draft, context);
};
if(window.MinimaxCloudPortal){
  window.addEventListener('cloud-clone-pause',()=>{submissionQueue.drain();sendCloneState()});
  window.MinimaxCloud.cleanCloneTasks=async()=>{
    let cleaned=0;
    for(const row of savedCloudTasks().filter(item=>item.clone&&abnormalTask(item))){saveCloudTask({...row,historyHidden:true});cleaned++}
    cleaned+=(await submissionQueue.clearAbnormal(row=>row.clone&&abnormalTask(row))).length;
    await flushCloudTasks();sendCloneState();return {cleaned,deferred:0};
  };
}

async function submitGeneration() {
  const profile = generationVideoPicker.selected();
  if (profile) {
    try {
      const prompt = qs('.work-prompt').value.trim();
      if (!prompt) throw new Error('请输入视频创作需求');
      const generationApi = generationVideoPicker.payload(prompt);
      const apiReference = acceptsGenerationReferences(profile)
        ? qs('.video-api-reference input').files[0] || null : null;
      const parameters = generationApi.parameters;
      await enqueueVideoDraft({
        generationApi, apiReference, engine:'local', mode:'keyframes', brief:prompt, seed:parameters.seed || '',
        resolution:String(parameters.size ?? parameters.resolution ?? ''),
        duration:Number(parameters.seconds ?? parameters.duration ?? 0),
        steps:Number(parameters.steps ?? 0), references:[], frames:{},
      });
    } catch (error) { setPreview('提交失败', error.message || String(error)); }
    return;
  }
  if (videoIntervals?.enabled) return videoIntervals.preview();
  if (runtime.submitting) return;
  try {videoSourceEditor?.validate();videoSourceEditor?.syncDuration();}
  catch(error){notifyError(error);return;}
  if (runtime.mode === 'references' && !assetPicker.references.length) assetPicker.setMode('keyframes');
  for (const input of qsa('.duration-input, .steps-input, .seed-input')) if (!input.reportValidity()) return;
  await assistantSettings.ready;
  await videoWorkflowUI?.ready();
  if (runtime.submitting) return;
  if (assistantSettings.error) return setPreview('读取设置失败', assistantSettings.error);
  let draft;
  try {draft=snapshotVideoDraft();}catch(error){notifyError(error);return;}
  if (!draft.brief.trim() && !assetManifest(draft.mode, draft.references, draft.frames).length) return setPreview('无法提交', '请输入创作需求或上传图片、视频');
  if (draft.seed && (!/^-?\d+$/.test(draft.seed) || BigInt(draft.seed) > 9223372036854775807n)) return setPreview('无法提交', 'Seed 请输入不大于 9223372036854775807 的整数，留空或负数为随机');
  try { await enqueueVideoDraft(draft); }
  catch (error) { setPreview('提交失败', error.message || String(error)); }
}

async function enqueueVideoDraft(draft) {
  if(runtime.submitting)throw new Error('正在提交上一项创作，请稍后重试');
  runtime.submitting = true;
  const button = qs('.generate'); button.disabled = true;
  try {
    if (draft.engine === 'local' && !draft.generationApi && !(await canGenerate())) {
      await promptToStartGenerationService(startGenerationService);
      return;
    }
    // 服务检查可能发现实际监听地址，仍保留检查前的全部创作参数。
    draft.apiBase = API;
    const pending = await submissionQueue.add(draft, {mode:draft.mode, prompt:draft.brief, user_brief:draft.brief,
      resolution:draft.engine !== 'local' ? draft.resolution.split('|')[0] : draft.resolution,
      ratio:draft.resolution.split('|')[1] || '', duration:Number(draft.duration), steps:Number(draft.steps), cloud:draft.engine !== 'local'});
    runtime.currentJob = pending.id;
    videoSourceEditor?.showResult();
    showTaskInPreview({...pending, pendingSubmission:true});
    qs('.workbench-subtitle').textContent = '任务已加入队列，可继续编辑并添加任务';
    return pending;
  }
  finally { runtime.submitting = false; syncVideoGenerationButton(); }
}

function taskVideoName(job) {
  const candidates = [job.filename, job.name, job.works?.[0]?.filename, job.localPath?.split(/[\\/]/).pop(), String(job.output || '').split('/').pop(), job.id];
  for (const candidate of candidates) {
    let name = String(candidate || '').replace(/^file:/, '').split(/[?#]/)[0];
    try { name = decodeURIComponent(name); } catch { /* 保留原文件名 */ }
    if (/\.(?:mp4|mov|webm|mkv)$/i.test(name)) return name;
  }
  return '';
}


let taskStateReady = false;
let taskHistoryGeneration = 0;
const resultSaves = new ResultSaveQueue(2);
const remoteArchive = new RemoteTaskArchive(invoke, async (base,path) => {
  const response = await fetch(remoteArchive.getTransferBase(base)+path,{signal:AbortSignal.timeout(12000)});
  if(!response.ok) throw Object.assign(new Error(`节点请求失败 HTTP ${response.status}`),{status:response.status});
  return response.json();
}, () => {
  if(!taskStateReady)return;
  runtime.taskSignature='';renderCachedTasks();
  if(runtime.page==='works')loadWorks({force:true,background:true}).catch(()=>{});
}, resultSaves);
remoteArchive.getLocalBase=()=>lanNativeIdentity?LOCAL_API:'';
remoteArchive.getRetainRemote=()=>Boolean(window.MinimaxLan?.server_enabled);
remoteArchive.getTransferBase=base=>connectedLan()?.base_url===base ? LOCAL_API : base;
remoteArchive.getSelfDeviceId=()=>lanNativeIdentity||window.MinimaxLan?.device_id||'';
window.addEventListener('task-persistence-error', event => {qs('.workbench-subtitle').textContent=`任务记录保存失败：${event.detail}。请暂时保持工作台运行。`;});
function cachedTaskItems(){
  // 节点同步与历史接口独立回包，每次渲染都用当前归档识别同一任务。
  const archives = remoteArchive.rows(true);
  const localRows = (runtime.visibleLocalTasks || []).filter(row => !runtime.visibleHistoryBase ||
    !archives.some(saved => saved.id === row.id && (saved.sourceBase === runtime.visibleHistoryBase || row.cluster && saved.cluster)));
  const rows=hideArchivedVideoFiles([...visiblePendingTasks().filter(row=>!row.clone&&(!isPlatform()||row.cloud)),...savedCloudTasks(true),...(!isPlatform()?[...archives.filter(row=>!row.historyHidden&&row.kind!=='image'),...localRows]:[])], runtime.visibleHistoryBase);
  // 兼容旧服务和已保存的远端历史：超分文件只作为原任务的可选版本。
  const tasks=hideLanExecutions(rows).filter(row=>!row.isUpscaleVariant && !(String(row.id).startsWith('file:')&&isUpscaleVideo(taskVideoName(row))))
    .filter(row => row.kind !== 'upscale');
  for (const row of runtime.upscaleExecutions || []) {
    if (row.expires_at && row.expires_at <= Date.now()/1000) continue;
    tasks.push({...row,archiveKey:'upscale-execution|'+row.id});
  }
  const submitted = new Set(tasks.filter(row=>!row.pendingSubmission && !row.cloud)
    .flatMap(row=>[row.id,row.requestId]).filter(Boolean));
  const byWork = new Map(), byName = new Map();
  for (const row of runtime.videoUpscaleTasks || []) {
    if (row.source_work_id) {
      if (!byWork.has(row.source_work_id)) byWork.set(row.source_work_id, row);
      continue;
    }
    const outputName = taskVideoName({output:row.output});
    const source = row.filename || (isUpscaleVideo(outputName) ? upscaleSourceName(outputName) : '');
    if (source && !byName.has(source)) byName.set(source, row);
  }
  return [...new Map(tasks.filter(row=>!row.pendingSubmission || row.cloud || !submitted.has(row.id) && !submitted.has(row.id.replace(/^prepare-/,''))).map(row=>[taskKey(row),row])).values()].sort((a,b)=>(b.created_at||0)-(a.created_at||0)).slice(0,100)
    .map(row => {
      if (row.cloud || (row.sourceBase || API) !== API) return row;
      const manualUpscale = byWork.get(lanVideoWorkId(row)) || byName.get(taskVideoName(row));
      return manualUpscale ? {...row, manualUpscale} : row;
    });
}
function renderCachedTasks(){renderTaskItems(cachedTaskItems());}
function scheduleCloudSave(row){
  if(window.MinimaxCloudPortal)return;
  if(!cloudTaskVisible(row)||row.status!=='done'||!row.output||row.localPath)return;
  resultSaves.add(`cloud:${row.provider}:${row.id}`,async()=>{
    try {
      const path=await invoke('cloud_h3_download',{taskId:row.id,url:row.output,filename:row.filename||null});
      const latest=savedCloudTasks(true).find(item=>item.id===row.id)||row;
      saveCloudTask({...latest,localPath:path,filename:path.split(/[\\/]/).pop(),archiveError:'',message:'已自动保存到本机'});
      await flushCloudTasks();runtime.taskSignature='';renderCachedTasks();sendCloneState();
      if(runtime.page==='works')loadWorks({force:true,background:true}).catch(()=>{});
    }catch(error){saveCloudTask({...row,archiveError:`成片已生成，自动保存暂未完成：${cloudErrorText(error)}`,message:`成片已生成，自动保存暂未完成：${cloudErrorText(error)}`});throw error;}
  });
}
async function refreshPersonalIdentity(){
  if(window.MinimaxBrowser)return;
  const result=await invoke('cloud_h3_identity').catch(()=>({scope:''}));
  sessionStorage.setItem('minimax-personal-cloud-scope',result.scope||'');
}
function visiblePendingTasks(){return submissionQueue.rows().filter(row=>!row.cloud || cloudTaskVisible(row));}
function filterVisibleWorks(works){
  const known=new Map();
  for(const task of allCloudTasks())if(task.filename){known.set(task.filename,task);known.set(task.filename.replace(/\.mp4$/i,'-2x.mp4'),task);}
  return works.filter(work=>{const task=known.get(work.filename);return task?cloudTaskVisible(task):workVisible(work);});
}
window.addEventListener('platform-identity-changed',()=>{
  worksRequest.cancel();runtime.worksLoading=false;runtime.worksSignature='';runtime.taskSignature='';
  runtime.currentJob='';runtime.previewJobId='';runtime.previewWork=null;runtime.selectedWork=null;
  closePlayer();closeTaskMenu();qs('.prompt-modal').classList.remove('open');qs('.prompt-dialog p').textContent='';
  setPreview('Minimax H3 导演工作台','请选择当前账号的任务');
  const grid=qs('.works-grid');thumbnails.release(grid);grid.replaceChildren();runtime.worksTotal=0;
  qs('.works-status').textContent='正在读取当前账号的作品';
  // 清除旧账户在其他区域的预览、提示词和统计，异步旧请求也由身份检查阻止回填。
  clearSelectedWork();renderPagination();
  qs('.clone-center-frame')?.contentWindow?.postMessage({type:'cloud-h3-account-changed'},'*');
  sendCloneState();renderCachedTasks();submissionQueue.drain();
  loadTasks().catch(()=>{});
  if(runtime.page==='works')loadWorks({force:true}).catch(()=>{});
});

async function loadTasks() {
  renderCachedTasks();
  if (!taskStateReady) return;
  if (runtime.tasksLoading) return;
  runtime.tasksLoading = true;
  const historyGeneration = taskHistoryGeneration;
  const source = API, engine = runtime.settings?.generation_engine;
  let data;
  try {
    const ownerId=platformApi.userId();
    if (ownerId) {
      const serverJobs = await platformApi.request('/jobs').catch(() => []);
      for (const job of (platformApi.userId()===ownerId ? serverJobs : [])) {
        if (allCloudTasks().some(row => row.id === job.id)) continue;
        saveCloudTask(normalizeCloudTask({task:{...job,content:{url:job.result_url||''}}},
          {id:job.id,cloud:true,provider:'platform',ownerId}));
      }
    }
    await refreshPersonalIdentity();
    const rows = savedCloudTasks(true);
    const remoteActive = rows.filter(row => cloudTaskNeedsRefresh(row) ||
      (row.cloneRequest?.upscale && row.status === 'done' && !upscaleRecord(row.id)));
    await Promise.all(remoteActive.map(async row => {
      try {
        const result = await queryCloud(row);
        // 删除期间发出的状态请求可能晚于删除返回。
        if (!savedCloudTasks(true).some(current => current.id === row.id)) return;
        const next = normalizeCloudTask(result, row);
        scheduleCloudSave(next);
        saveCloudTask(next);renderCachedTasks();
        if (cloudTaskVisible(next) && next.cloneRequest?.upscale && next.status === 'done' && next.output && !upscaleRecord(next.id)) {
          queueMicrotask(() => upscaleWork(next).catch(notifyError));
        }
      } catch (error) {
        if (savedCloudTasks(true).some(current => current.id === row.id)) {
          saveCloudTask({...row,message:cloudErrorText(error),query_error_raw:String(error)});
        }
      }
    }));
    sendCloneState();
    if (!window.MinimaxLan?.native_client) {
      try {
        const response = await fetch(LOCAL_API+'/api/lan/local/upscale-executions', {cache:'no-store',signal:AbortSignal.timeout(3000)});
        if (response.ok) runtime.upscaleExecutions = (await response.json()).items;
      } catch { /* 连接恢复后刷新本机执行状态。 */ }
    } else runtime.upscaleExecutions = [];
    let localItems = null;
    if (isNode() || runtime.serviceStatus?.running || window.MinimaxLan?.server_enabled) {
      try {
        const [activeData, upscaleData] = await Promise.all([
          api("/api/jobs"), api("/api/video-upscale-tasks").catch(() => null),
        ]);
        if (source === API && engine === runtime.settings?.generation_engine) runtime.videoUpscaleTasks = upscaleData?.items || [];
        const activeItems = activeData.items || [];
        const activeSignature = JSON.stringify(activeItems.map(job => [job.id,job.status]));
        if (activeSignature !== runtime.activeSignature || runtime.taskItems.some(job => job.upscale?.status === 'running') || Date.now() - runtime.tasksLoadedAt > 30000) {
          const history = await api("/api/job-history?limit=100&order=desc");
          if (historyGeneration !== taskHistoryGeneration) return;
          runtime.taskItems = history.items || [];
          runtime.tasksLoadedAt = Date.now();
          runtime.activeSignature = activeSignature;
        }
        const activeIds = new Set(activeItems.map(job => job.id));
        localItems = hideArchivedVideoFiles([...activeItems,...runtime.taskItems.filter(job => !activeIds.has(job.id) && !['queued','running'].includes(job.status))]);
      } catch { runtime.activeSignature = ''; }
    }
    if (!localItems && window.MinimaxLan?.server_enabled) return;
    if (!localItems && !isNode()) {
      try {
        const offline = await invoke('list_local_works', {offset:0,limit:100,order:'desc',query:''});
        localItems = (offline.items || []).filter(work => !work.cloud && !work.remoteNode && !work.isUpscaleVariant && !isUpscaleVideo(work.filename))
          .map(work => ({...work,status:'done',output_available:true}));
      } catch { localItems = []; }
    }
    if (!localItems) localItems = [];
    if (historyGeneration !== taskHistoryGeneration || source !== API || engine !== runtime.settings?.generation_engine) return;
    const historyBase = connectedLan()?.base_url || (isNode() ? API : '');
    runtime.visibleHistoryBase = historyBase;
    runtime.visibleLocalTasks = localItems
      .map(row=>isNode()?{...row,sourceBase:API,archiveKey:`${API}|video|${row.id}`} : row);
    data = {items:cachedTaskItems()};
  } finally {
    runtime.tasksLoading = false;
  }
  renderTaskItems(data.items || []);
  for (const record of upscaleRecords()) {
    if (record.status==='done' && record.returnedOutput) acknowledgeReturnedUpscale(record).catch(()=>{});
    else if ((record.expectLocalCopy || record.returnToClient) && record.nodeBase && record.taskId && !record.taskFailed &&
             ['running','failed'].includes(record.status)) recoverUpscaleDownload(record).catch(()=>{});
  }
  for (const job of data.items || []) {
    const record = upscaleRecord(job.id);

    if (!job.output || record?.status !== 'running' || runningUpscales.has(job.id)) continue;
    if (archivedUpscale(job) && record.fromArchive && record.nodeBase && record.requestId ||
        upscaleBase(job) && (record.taskId || record.requestId || window.MinimaxBrowser && !record.nodeBase) && (!record.nodeBase || record.nodeBase === upscaleBase(job))) {
      queueMicrotask(() => upscaleWork(job).catch(notifyError));
    } else if (!record.nodeBase || record.nodeBase === (job.sourceBase || API)) {
      saveUpscaleRecord({...record,status:'failed',error:'上次超分未完成，可重试'});
      renderCachedTasks();
    }
  }
}

const taskTimeJobs = new Map();
const taskCardNumber = new Intl.NumberFormat('zh-CN', {maximumFractionDigits: 1, useGrouping: false});
function setTaskElapsed(element, job) {
  const label = taskTimeLabel(job);
  if (element.textContent !== label) element.textContent = label;
  element.classList.toggle('has-task-time', taskSeconds(job) !== null);
}
function updateTaskTimes() {
  for (const element of qsa('.task-elapsed')) setTaskElapsed(element, taskTimeJobs.get(element.dataset.taskTimeId) || {});
}
function archivedTaskLabel(job) {
  const label = document.createElement('small');
  label.className = 'task-meta';
  label.style.overflowWrap = 'anywhere';
  label.textContent = `已取回本地 · 任务号 ${job.id}`;
  return label;
}

function taskCardDetails(job) {
  const resolution = displayResolution(job.resolution || '');
  const size = resolution.match(/(\d+)\s*[x×]\s*(\d+)/i);
  const area = size ? Number(size[1]) * Number(size[2]) / 1e6 : Number(resolution.match(/([\d.]+)\s*MP/i)?.[1]);
  const duration = Number(job.duration);
  const acceleration = {standard:'标准注意力',sage_attention:'SageAttention',turbo_8step:'Turbo LoRA',
    turbo_8step_sage:'Turbo LoRA + SageAttention',vsa_4step:'FastH3 VSA'}[job.acceleration_mode];
  const details = [
    ['分辨率', size ? `${size[1]}×${size[2]}` : resolution],
    ['画幅', job.ratio || resolutionAspect(resolution)],
    ['时长', duration > 0 ? `${taskCardNumber.format(duration)} 秒` : ''],
    ['步数', job.steps || ''],
    ['模式', job.cloud ? '优云智算 H3' : job.id.startsWith('file:') ? '' : ({references:'多参考',keyframes:'首尾帧'}[job.mode] || job.mode || '')],
    ['像素', area > 0 ? `${taskCardNumber.format(area)} MP` : ''],
    ['加速', acceleration],
    ['节点', job.remoteNode ? job.source_code || job.source_name || computePool.label(job.sourceBase) : ''],
  ];
  const grid = document.createElement('dl');
  grid.className = 'task-meta task-spec-grid';
  grid.setAttribute('aria-label', '生成规格');
  for (const [label, value] of details) {
    if (!value) continue;
    const cell = document.createElement('div');
    const term = document.createElement('dt');
    const definition = document.createElement('dd');
    term.textContent = label;
    definition.textContent = value;
    definition.title = definition.textContent;
    cell.append(term, definition);
    grid.append(cell);
  }
  return grid;
}

function taskCardNote(job) {
  const notes = [];
  if (job.cloud && ['failed','error'].includes(job.status)) notes.push('点击查看失败原因');
  else if (job.cloud && job.message) notes.push(job.message);
  if (job.resolution_adjustment) notes.push('显存保护已降档');
  if (job.remoteNode) {
    const archive = job.localPath ? '已自动保存本机'
      : job.archivedDeleted ? '本机视频已移除'
      : job.mediaMissing ? '成片不可用'
      : job.archiveError ? '保存待重试'
      : job.status === 'done' ? '正在自动保存'
      : job.status === 'unavailable' ? job.message : '任务已保存';
    if (archive && !notes.includes(archive)) notes.push(archive);
    if (job.archiveError) notes.push(job.archiveError);
    if (job.remoteCleanupPending) notes.push(`云端待清理：${job.remoteCleanupError || '等待确认'}`);
    else if (job.remoteCleaned) notes.push('云端已清理');
  }
  if (!notes.length) return null;
  const note = document.createElement('div');
  note.className = 'task-card-note';
  note.textContent = notes.join(' · ');
  note.title = [note.textContent, job.resolution_adjustment].filter(Boolean).join(' · ');
  return note;
}

function renderTaskItems(items) {
  taskTimeJobs.clear();items.forEach(job=>taskTimeJobs.set(taskKey(job),job));updateTaskTimes();
  updateCurrentTask(items);
  const completedActive = items.some(job => runtime.activeJobIds.has(taskKey(job)) && (job.status === 'done' || job.status === 'succeeded'));
  if (completedActive) {
    runtime.worksLoadedAt = 0;
    if (runtime.page === 'works') loadWorks({force:true,background:true}).catch(() => {});
  }
  runtime.activeJobIds = new Set(items.filter((job) => job.cloud ? cloudTaskNeedsRefresh(job) : ["queued", "running"].includes(job.status)).map(taskKey));
  const wasUpscaling = runtime.autoUpscalesPending;
  runtime.autoUpscalesPending = items.some(job => job.kind==='upscale-execution' && ['queued','running','returning'].includes(job.status) || job.upscale?.status === 'running' || ['queued','running'].includes(job.manualUpscale?.status));
  if (runtime.autoUpscalesPending && !wasUpscaling) queueMicrotask(() => tasksPoller.wake());

  const signature = JSON.stringify(items.map((job) => [taskKey(job), job.kind, job.filename, job.execution_device, job.error, job.received_local, job.status, job.phase, job.upload?.phase, job.output, job.localPath, job.archiveError, job.remoteCleanupPending, job.remoteCleanupError, job.output_available, job.mode, job.resolution, job.ratio, job.source_code, job.source_name, job.archivedDeleted, job.mediaMissing, job.remoteCleaned, job.duration, job.steps, job.seed, job.lan, job.device_name, job.user_name, job.source_filename, job.thumbnail_version, (job.cloud || job.status === "unavailable") && job.message, job.resolution_adjustment, job.prompt, job.acceleration_mode, job.result?.upscaled_video, job.upscale, job.manualUpscale, upscaleRecord(job.id)]));
  const active = items.filter((job) => job.cloud ? !['done','failed','error','canceled','cancelled'].includes(job.status) : ["queued", "running"].includes(job.status)).length;
  if (!["overview", "workbench"].includes(runtime.page)) return;
  qs(".task-count").textContent = active ? String(active) : "";
  qs(".task-summary span").textContent = `最近 100 条 · ${active} 个活动任务`;
  if (signature === runtime.taskSignature) return;
  runtime.taskSignature = signature;
  const list = qs(".task-list");
  const previous = new Map([...list.children].map((card) => [card.dataset.taskKey, card]));
  const cards = [];
  for (const job of (runtime.page === "workbench" ? items : [])) {
    const cardSignature = JSON.stringify([job.id, job.kind, job.filename, job.execution_device, job.error, job.received_local, job.status, job.phase, job.upload?.phase, job.output, job.localPath, job.archiveError, job.remoteCleanupPending, job.remoteCleanupError, job.output_available, job.mode, job.resolution, job.ratio, job.source_code, job.source_name, job.archivedDeleted, job.mediaMissing, job.remoteCleaned, job.duration, job.steps, job.seed, job.lan, job.device_name, job.user_name, job.source_filename, job.thumbnail_version, (job.cloud || job.status === "unavailable") && job.message, job.resolution_adjustment, job.prompt, job.acceleration_mode, job.result?.upscaled_video, job.upscale, job.manualUpscale, upscaleRecord(job.id)]);
    const key = taskKey(job);
    const old = previous.get(key);
    if (old?.dataset.signature === cardSignature) { cards.push(old); previous.delete(key); continue; }
    const card = document.createElement("article");
    if (job.kind === 'upscale-execution') {
      card.className = 'task-card';
      card.dataset.jobId = job.id;
      card.dataset.taskKey = key;
      card.dataset.signature = cardSignature;
      const heading = document.createElement('strong');
      heading.className = 'task-heading';
      heading.textContent = '超分任务 · ' + (job.filename || job.id);
      const state = document.createElement('span');
      state.className = 'task-status';
      state.textContent = [taskStatusLabel(job),job.error].filter(Boolean).join(' · ');
      card.append(heading,state);
      cards.push(card);
      continue;
    }
    const outputAvailable = Boolean(job.output) && job.output_available !== false;
    const selectable = job.pendingSubmission || outputAvailable || (job.cloud && ['failed','error'].includes(job.status)) || (job.cloud ? cloudTaskNeedsRefresh(job) : ["queued", "running"].includes(job.status)) || (job.status === "done" && Boolean(job.output) && !job.received_local) || job.status === 'unavailable' || Boolean(job.mediaMissing);
    card.className = `task-card${job.status === "canceled" ? " is-cancelled" : ""}${selectable ? " can-preview" : ""}`;
    card.dataset.jobId = job.id;
    card.dataset.taskKey = key;
    card.dataset.signature = cardSignature;
    if (selectable) {
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.setAttribute("aria-label", `在中心区域查看任务 ${job.id.replace(/^prepare-/, '').slice(0, 8)}`);
      card.classList.toggle("selected", runtime.previewJobId === job.id && (!runtime.previewTaskKey || runtime.previewTaskKey === key));
      card.addEventListener("click", (event) => {
        if (!event.target.closest("button")) {
          showTaskInPreview(taskTimeJobs.get(key) || job);
        }
      });
      card.addEventListener("dblclick",event=>{if(!event.target.closest("button"))videoComparison.open(job).catch(notifyError);});
      card.addEventListener("keydown", (event) => {
        if(event.key==='Enter'&&event.target===card&&job.status==='done'){event.preventDefault();videoComparison.open(job).catch(notifyError);return;}
        if (event.target !== card || !["Enter", " "].includes(event.key)) return;
        event.preventDefault();
        showTaskInPreview(taskTimeJobs.get(key) || job);
      });
    }
    const thumbnail = document.createElement("div");
    thumbnail.className = "task-thumbnail";
    if (outputAvailable) {
      thumbnail.append(createThumbnail(job));
    } else {
      const label = document.createElement('span');
      label.className = 'task-thumbnail-label';
      label.textContent = job.status === 'done' && job.output ? (job.received_local ? "已取回本地" : "文件缺失") : taskStatusLabel(job);
      thumbnail.append(label);
    }
    const heading = document.createElement("div");
    heading.className = "task-heading";
    const title = document.createElement("strong");
    const videoName = job.remoteNode && /^node-[a-f0-9]{32}\.mp4$/i.test(job.filename || '')
      ? job.source_filename || taskVideoName({output:job.output}) || taskVideoName(job)
      : taskVideoName(job);
    title.textContent = job.lan ? `${taskStatusLabel(job)} · ${job.device_name}` : videoName || `任务 ${job.id.replace(/^prepare-/, '').slice(0, 8)}`;
    title.title = title.textContent;
    const summary = document.createElement('div');
    summary.className = 'task-heading-row';
    const status = document.createElement('span');
    status.className = 'task-status';
    status.textContent = taskStatusLabel(job);
    const elapsed = document.createElement('span');
    elapsed.className = 'task-elapsed';
    elapsed.dataset.taskTimeId = key;
    setTaskElapsed(elapsed, job);
    summary.append(status, elapsed);
    heading.append(title, summary);

    const body = document.createElement('div');
    body.className = 'task-body';
    const details = taskCardDetails(job);
    if (details.childElementCount) body.append(details);
    const note = taskCardNote(job);
    if (note) body.append(note);
    if (job.received_local) body.append(archivedTaskLabel(job));
    if (job.status === 'done') {
      const variants = document.createElement('div');
      variants.className = 'task-variants';
      const record = upscaleRecord(job.id);
      const upscaled = taskUpscaledWork(job);
      const manual = job.manualUpscale;
      const activeManual = ['queued','running'].includes(manual?.status);
      const failed = [record?.status, manual?.status, job.upscale?.status].includes('failed');
      const error = record?.error || manual?.error || job.upscale?.error;
      function addVersion(label, isUpscaled) {
        const button = document.createElement('button');
        button.type = 'button'; button.textContent = label;
        button.setAttribute('aria-pressed', String(isUpscaled === Boolean(upscaled && upscaledTaskKeys.has(key))));
        button.addEventListener('click', event => {
          event.stopPropagation();
          if (isUpscaled) upscaledTaskKeys.add(key);
          else upscaledTaskKeys.delete(key);
          for (const version of variants.querySelectorAll('[aria-pressed]')) version.setAttribute('aria-pressed', String(version === button));
          playTaskInPreview(isUpscaled ? upscaled : job);
        });
        variants.append(button);
      }
      if (outputAvailable) addVersion('原片', false);
      if (upscaled) addVersion(upscaleVideoLabel(upscaled.filename), true);
      if (activeManual || ['queued','running'].includes(job.upscale?.status) || record?.status === 'running') {
        const pending = document.createElement('span');
        const phases = {uploading:'上传原片…',queued:'超分排队中…',running:'超分中…',saving:'保存超分成片…'};
        const phase = record?.status === 'running' ? record.phase : manual?.status || job.upscale?.status;
        pending.textContent = job.upscale?.status === 'running' && !activeManual && record?.status !== 'running'
          ? '自动超分中…' : phases[phase] || '超分中…';
        variants.append(pending);
      } else if (!upscaled && manual?.received_local) {
        const transferred = document.createElement('span');
        transferred.textContent = '超分成片已取回本地';
        variants.append(transferred);
      } else if (!upscaled && outputAvailable) {
        const create = document.createElement('button');
        create.type = 'button'; create.textContent = failed ? '重试超分' : '生成超分';
        if (error) create.title = error;
        create.addEventListener('click', event => { event.stopPropagation(); upscaleWork(job).catch(notifyError); });
        variants.append(create);
      }
      if (variants.childElementCount) body.append(variants);
    }
    const action = document.createElement("button");
    action.className = "task-menu-trigger";
    action.textContent = "⋯";
    action.title = "任务菜单";
    action.setAttribute("aria-label", `打开任务 ${job.id.replace(/^prepare-/, '').slice(0, 8)} 的菜单`);
    action.setAttribute("aria-haspopup", "menu");
    action.setAttribute("aria-expanded", "false");
    action.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      openTaskMenu(taskTimeJobs.get(key) || job, action);
    });
    if(job.lan){const owner=document.createElement('small');owner.textContent=job.user_name;owner.className='lan-task-owner';body.append(owner);}
    card.append(thumbnail, heading, action, body);
    cards.push(card);
  }
  if (runtime.page === "workbench") {
    for (const card of previous.values()) { releaseTaskMedia(card); card.remove(); }
    // insertBefore 只移动顺序有变化的卡片，保留焦点和已加载缩略图。
    cards.forEach((card, index) => { if (list.children[index] !== card) list.insertBefore(card, list.children[index] || null); });
  }
  if (runtime.page !== "overview") return;
  const activity = qs(".activity");
  qs('.activity-empty').hidden = items.length > 0;
  qs('.activity-empty').textContent = '暂无任务';
  const recent = new Map(qsa(".activity-row").map(row => [row.dataset.taskKey, row]));
  const rows = [];
  for (const job of items.slice(0, 3)) {
    const key = taskKey(job);
    const signature = JSON.stringify([taskStatusLabel(job), job.status, job.output, job.output_available,
      job.localPath, job.sourceBase, job.filename, job.source_filename, job.thumbnail_version, job.lan,
      job.device_name, job.resolution, job.duration, job.steps, job.completed_at, job.created_at]);
    const old = recent.get(key);
    if (old?.dataset.signature === signature) {
      rows.push(old);
      recent.delete(key);
      continue;
    }
    const row = document.createElement("div");
    row.className = "activity-row";
    row.dataset.taskKey = key;
    row.dataset.signature = signature;
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-label", `查看任务 ${taskVideoName(job) || job.id.replace(/^prepare-/, '').slice(0, 8)}${job.status === 'done' ? ' 并播放作品' : ' 的状态'}`);
    row.addEventListener("click", () => openRecentTask(taskTimeJobs.get(key) || job).catch(notifyError));
    row.addEventListener("keydown", event => {
      if (event.target !== row || !["Enter", " "].includes(event.key)) return;
      event.preventDefault();
      openRecentTask(taskTimeJobs.get(key) || job).catch(notifyError);
    });
    const outputAvailable = Boolean(job.output) && job.output_available !== false;
    const missingOutput = job.status === "done" && job.output && !outputAvailable;
    const status = missingOutput ? "文件缺失" : taskStatusLabel(job);
    const thumbnail = document.createElement("div");
    thumbnail.className = "activity-thumb";
    if (outputAvailable) thumbnail.append(createThumbnail(job));
    else {
      const label = document.createElement("span");
      label.className = "activity-thumb-label";
      label.textContent = missingOutput ? "文件缺失" : taskStatusLabel(job);
      thumbnail.append(label);
    }
    const copy = document.createElement("div");
    const title = document.createElement("strong");
    const videoName = job.remoteNode && /^node-[a-f0-9]{32}\.mp4$/i.test(job.filename || '')
      ? job.source_filename || taskVideoName({output:job.output}) || taskVideoName(job)
      : taskVideoName(job);
    title.textContent = job.lan ? `${taskStatusLabel(job)} · ${job.device_name}` : videoName || `任务 ${job.id.replace(/^prepare-/, '').slice(0, 8)}`;
    const meta = document.createElement("small");
    meta.textContent = `${displayResolution(job.resolution || "-")} · ${displayVideoDuration(job.duration)} 秒 · ${job.steps || "-"} steps`;
    copy.append(title, meta);
    const badge = document.createElement("span");
    badge.className = `badge${missingOutput ? " is-missing" : ""}`;
    badge.textContent = status;
    row.append(thumbnail, copy, badge);
    rows.push(row);
  }
  for (const row of recent.values()) { releaseTaskMedia(row); row.remove(); }
  let anchor = qs(".activity-empty");
  for (const row of rows) {
    if (anchor.nextElementSibling !== row) anchor.after(row);
    anchor = row;
  }
}

async function loadTodayCompleted() {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const data = await api(`/api/job-stats?since=${start.getTime() / 1000}`);
  qsa(".metric strong")[2].textContent = String(data.completed);
}

let currentTaskTimer = null;
function renderCurrentTaskTimer() {
  if (!currentTaskTimer) return;
  const seconds = Math.max(0, Math.floor(currentTaskTimer.seconds + (Date.now() - currentTaskTimer.sampledAt) / 1000));
  const hours = String(Math.floor(seconds / 3600)).padStart(2, '0');
  const minutes = String(Math.floor(seconds / 60) % 60).padStart(2, '0');
  const remainder = String(seconds % 60).padStart(2, '0');
  qs('.queue-main strong').textContent = `运行中 · ${hours}:${minutes}:${remainder}`;
}
function updateCurrentTask(items) {
  const active = items.find(job => job.status === 'running') || items.find(job => job.status === 'queued');
  currentTaskTimer = active?.status === 'running' ? {
    id: active.id,
    seconds: active.run_seconds != null ? Number(active.run_seconds) : active.running_at
      ? Math.max(0, Date.now() / 1000 - Number(active.running_at))
      : currentTaskTimer?.id === active.id ? currentTaskTimer.seconds + (Date.now() - currentTaskTimer.sampledAt) / 1000 : 0,
    sampledAt: Date.now(),
  } : null;
  const detail = active ? `${active.message || ''}${active.status === 'queued' ? ` · 前方 ${active.jobs_ahead ?? 0} 个任务` : ''}` : '暂无活动任务';
  qs('.queue-main div span').textContent = detail;
  qs('.queue-main > span').textContent = `队列 ${items.filter(job => job.status === 'queued').length}`;
  renderCurrentTaskTimer();
  const job = items.find(job => job.id === runtime.previewJobId && (!runtime.previewTaskKey || taskKey(job) === runtime.previewTaskKey));
  if (!job || runtime.page !== 'workbench' || runtime.submitting) return;
  if(runtime.previewTaskKey && job.archiveKey && runtime.previewTaskKey!==job.archiveKey)return;
  if (job.status==='done' && job.output && job.output_available !== false && !qs('.preview-media').hidden
      && qs('.preview-copy').hidden && runtime.previewWork?.id===job.id) return;
  showTaskInPreview(job);
}

// 当前节点任务独立轮询，不能被别的引擎历史、图片列表或本机归档阻塞。
const previewTaskRefresh = new StatusRefresh();
async function refreshNodeTaskPreview({force=false}={}) {
  if(!taskStateReady || !isNode() || runtime.page!=='workbench' || runtime.submitting)return;
  const id=runtime.previewJobId||runtime.currentJob;
  if(!id)return;
  const row=remoteArchive.rows().find(item=>item.id===id && (runtime.previewTaskKey?item.archiveKey===runtime.previewTaskKey:item.sourceBase===API));
  if(!row||!['video','clone'].includes(row.kind))return;
  if(['done','failed','error','canceled'].includes(row.status)) {
    updateCurrentTask(cachedTaskItems());
    return;
  }
  const selected=()=>runtime.page==='workbench' && runtime.previewJobId===id && (!runtime.previewTaskKey||runtime.previewTaskKey===row.archiveKey);
  return previewTaskRefresh.run(row.archiveKey,async request=>{
    try {
      const path=`/api/${row.kind==='clone'?'clone/tasks':'jobs'}/${encodeURIComponent(id)}`;
      const raw=await fetchStatusJson(row.sourceBase,path,request.signal);
      if(!request.current()||!selected())return;
      await boundedStatus(remoteArchive.remember(row.sourceBase,row.kind,raw),request.signal);
      if(request.current()&&selected())renderCachedTasks();
    }catch(error){
      if(request.current()&&selected())qs('.workbench-subtitle').textContent=`节点任务进度读取失败，将自动重试：${error.message||error}`;
    }
  },{force});
}

function showTaskInPreview(job) {
  if (job.pendingSubmission && job.upload?.phase === 'failed' && ['error','failed'].includes(job.status)) {
    setPreview('素材上传失败',job.error || job.upload.error,0,{jobId:job.id,job});
    return;
  }
  if (job.pendingSubmission && job.upload && ['queued','running'].includes(job.status)) {
    const transfer = job.upload;
    setPreview(transfer.phase === 'uploading' ? '正在上传素材' : '上传完成，准备生成',
      uploadText(transfer), transfer.percent, {loading:true,jobId:job.id,job,tip:'素材接收确认后进入生成队列'});
    qs('.preview-sampling-label').textContent = transfer.total ? Math.floor(transfer.percent) + '%' : '';
    return;
  }
  if (job.status === 'done' && job.output && job.output_available !== false) {
    playTaskInPreview(selectedTaskWork(job));
  } else if (job.status === 'done' && job.output) {
    setPreview('视频文件已不存在', '该任务已完成，但历史输出文件已被移除，无法播放。任务参数和提示词仍会保留。');
  } else {
    const titles = {unavailable:'节点记录不可用', queued: '任务排队中', running: '正在生成', failed: '生成失败', canceled: '任务已取消', error: '生成失败'};
    const loading = job.cloud ? !['failed','error','canceled'].includes(job.status) && cloudTaskNeedsRefresh(job) : ["queued", "running"].includes(job.status);
    setPreview(
      job.model_preparation ? (job.model_preparation.phase === 'verify' ? '正在校验生成模型' : '正在补齐生成模型') : job.pendingSubmission && job.phase === 'waiting' && job.status === 'running' ? '等待空闲资源' : job.phase === 'prompt' && job.status === 'running' ? '准备提示词' : job.phase === 'upscale' && job.status === 'running' ? '正在自动超分' : job.cloud && job.status === 'done' && !job.output ? '正在获取视频地址' : titles[job.status] || job.status,
      job.error || `${displayResolution(job.message || '')}${job.run_seconds != null ? ` · 已用${formatUsedSeconds(job.run_seconds)}` : ''}`,
      job.model_preparation ? job.model_preparation.percent : job.sampling_timing?.total_steps > 0 ? 100 * job.sampling_timing.completed_steps / job.sampling_timing.total_steps : 0,
      { loading, jobId: job.id, job }
    );
  }
}

const DRAFT_KEY = 'minimax-workbench-draft';
function clearCreationInput() {
  qs('.work-prompt').value = '';
  qs('.compiled-prompt').value = '';
  Object.assign(compileState, {fingerprint:'', plan:null, optimized:false});
  assetPicker.clear();
  qs('.work-prompt').dispatchEvent(new Event('input', {bubbles:true}));
  // 即使服务尚未连接，也覆盖旧草稿，避免稍后配置返回又恢复旧输入。
  runtime.draftRestored = true;
  saveDraft();
  qs('.input-save-state').textContent = '输入已清空';
  qs('.work-prompt').focus();
}
qs('.clear-creation-input').addEventListener('click', clearCreationInput);
function saveDraft() {
  if (!runtime.draftRestored) return;
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify({prompt: qs('.work-prompt').value, compiledPrompt:qs('.compiled-prompt').value, mode: runtime.mode,
      resolution: qs('.resolution-select').value, duration: qs('.duration-input').value,
      steps: qs('.steps-input').value, seed: qs('.seed-input').value}));
    qs('.input-save-state').textContent = '文本参数已保存';
    qs('.input-save-state').title = '参考文件仅在本次窗口内保留，重新打开后需重新选择';
  } catch { qs('.input-save-state').textContent = '草稿保存失败'; }
}
function restoreDraft() {
  if (runtime.draftRestored) return;
  runtime.draftRestored = true;
  try {
    const draft = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
    if (!draft) return;
    assetPicker.setMode(draft.mode);
    qs('.work-prompt').value = draft.prompt || '';
    qs('.compiled-prompt').value = draft.compiledPrompt || '';
    for (const key of ['resolution', 'duration', 'steps', 'seed']) {
      const input = qs(key === 'resolution' ? '.resolution-select' : `.${key}-input`);
      if (draft[key] != null && !input.disabled && (key !== 'resolution' || [...input.options].some(option => option.value === draft[key]))) input.value = draft[key];
    }
    qs('.work-prompt').dispatchEvent(new Event('input'));
    qs('.input-save-state').textContent = '草稿已恢复';
    qs('.workbench-subtitle').textContent = '已恢复文本和参数，参考文件需重新选择';
  } catch { qs('.input-save-state').textContent = '草稿读取失败'; }
}

function createThumbnail(work) {
  if (isImageWork(work)) {
    const image = document.createElement('img');
    image.alt = work.filename || '图片作品'; image.decoding = 'async';
    image.dataset.src = mediaUrl(work); thumbnails.observe(image); return image;
  }
  if (isWhiteboxWork(work)) return createWorkMedia(work);
  const sharedVideo = lanVideoWorkId(work);
  if (work.cloud && !work.localPath) {
    const video = document.createElement('video');
    video.src = work.output; video.muted = true; video.playsInline = true; video.preload = 'metadata';
    return video;
  }
  if (work.externalUrl && !work.localPath && !sharedVideo) {
    const video = document.createElement("video");
    video.src = work.externalUrl;
    video.muted = true; video.playsInline = true; video.preload = "metadata";
    return video;
  }
  if (work.localPath) {
    const video = document.createElement("video");
    video.src = localWorkUrl(work);
    video.muted = true; video.playsInline = true; video.preload = "metadata";
    return video;
  }
  const image = document.createElement("img");
  image.alt = work.filename || `任务 ${String(work.id).slice(0, 8)}`;
  image.decoding = "async";
  if (work.lan && work.clientLocal) {
    const path = `/api/lan/works/${work.id}/thumbnail`;
    image.dataset.src = `${LOCAL_API}/api/lan/local/media?path=${encodeURIComponent(path)}`;
  } else if (sharedVideo) {
    image.dataset.src = `${work.sourceBase || API}${work.output.replace(/\/file$/, '/thumbnail')}`;
  } else {
    const filename = work.filename || decodeURIComponent(work.output.split('/').at(-1));
    image.dataset.src = `${work.sourceBase || API}/api/work-thumbnail/${encodeURIComponent(filename)}?v=${encodeURIComponent(work.thumbnail_version || work.completed_at || work.created_at || 0)}`;
  }
  thumbnails.observe(image);
  return image;
}

function localWorkUrl(work) {
  const convertFileSrc = window.__TAURI__?.core?.convertFileSrc;
  if (work.localPath && typeof convertFileSrc === "function") return convertFileSrc(work.localPath);
  return `${API}${work.output || ""}`;
}

function releaseMedia(media) {
  if (!(media instanceof HTMLVideoElement)) return;
  media.pause();
  media.removeAttribute("src");
  media.load();
}

function releaseTaskMedia(container) {
  thumbnails.release(container);
  container.querySelectorAll('video').forEach(releaseMedia);
}

function isImageWork(work) {
  return work.media_type === 'image' || /\.(?:avif|gif|jpe?g|png|webp)$/i.test(work.filename || work.output || "");
}

function createWorkMedia(work) {
  const element = document.createElement(isImageWork(work) ? "img" : "video");
  element.src = mediaUrl(work);
  element.setAttribute("aria-label", work.filename || "作品预览");
  if (element instanceof HTMLVideoElement) {
    element.preload = "metadata";
    element.muted = true;
    element.playsInline = true;
  } else {
    element.alt = work.filename || "作品预览";
    element.loading = "lazy";
  }
  return element;
}

function formatMediaTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.floor(seconds % 60);
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

function updatePlayerState() {
  const media = runtime.playerMedia;
  const toggle = qs(".player-toggle");
  const stageToggle = qs(".player-stage-toggle");
  const progress = qs(".player-progress");
  const time = qs(".player-time");
  if (!(media instanceof HTMLVideoElement)) {
    qs(".player-controls").classList.add("image-mode");
    toggle.hidden = true;
    stageToggle.hidden = true;
    progress.hidden = true;
    time.textContent = "图片";
    return;
  }
  qs(".player-controls").classList.remove("image-mode");
  toggle.hidden = false;
  stageToggle.hidden = false;
  progress.hidden = false;
  const paused = media.paused;
  toggle.textContent = paused ? "▶" : "Ⅱ";
  toggle.setAttribute("aria-label", paused ? "播放" : "暂停");
  stageToggle.textContent = paused ? "▶" : "Ⅱ";
  const duration = Number.isFinite(media.duration) ? media.duration : 0;
  progress.value = duration ? String((media.currentTime / duration) * 100) : "0";
  time.textContent = `${formatMediaTime(media.currentTime)} / ${formatMediaTime(duration)}`;
}

function fitPlayerToMedia() {
  const media = runtime.playerMedia;
  if (!media) return;
  const sourceWidth = media instanceof HTMLVideoElement ? media.videoWidth : media.naturalWidth;
  const sourceHeight = media instanceof HTMLVideoElement ? media.videoHeight : media.naturalHeight;
  if (!sourceWidth || !sourceHeight) return;
  const ratio = sourceWidth / sourceHeight;
  const maxWidth = Math.min(1080, window.innerWidth * 0.92);
  const maxHeight = Math.max(240, window.innerHeight - 150);
  const width = Math.min(maxWidth, maxHeight * ratio);
  qs(".fullscreen-player").style.width = `${Math.round(width)}px`;
  qs(".fullscreen-stage").style.aspectRatio = `${sourceWidth} / ${sourceHeight}`;
}

async function togglePlayerPlayback() {
  const media = runtime.playerMedia;
  if (!(media instanceof HTMLVideoElement)) return;
  if (media.paused) await media.play();
  else media.pause();
  updatePlayerState();
}

function openPlayer(work = runtime.selectedWork) {
  if (!work) return;
  const modal = qs(".player-modal");
  const stage = qs(".fullscreen-stage");
  releaseMedia(runtime.playerMedia);
  const media = createWorkMedia(work);
  resetMediaView(stage);
  stage.replaceChildren(media, qs(".player-stage-toggle"));
  runtime.playerMedia = media;
  runtime.playerWork = work;
  qs(".player-title").textContent = work.filename || `作品 ${String(work.id).slice(0, 8)}`;
  modal.classList.add("open");
  worksBatch?.playerChanged(work);
  if (media instanceof HTMLVideoElement) {
    media.muted = false;
    media.addEventListener("loadedmetadata", () => {
      fitPlayerToMedia();
      updatePlayerState();
    });
    media.addEventListener("timeupdate", updatePlayerState);
    media.addEventListener("play", updatePlayerState);
    media.addEventListener("pause", updatePlayerState);
    media.addEventListener("ended", updatePlayerState);
  } else {
    media.addEventListener("load", fitPlayerToMedia);
  }
  if ((media instanceof HTMLVideoElement && media.readyState >= 1) || (media instanceof HTMLImageElement && media.complete)) fitPlayerToMedia();
  updatePlayerState();
}

function closePlayer() {
  const media = runtime.playerMedia;
  releaseMedia(media);
  runtime.playerMedia = null;
  runtime.playerWork = null;
  qs(".player-modal").classList.remove("open");
  const stageToggle = qs(".player-stage-toggle");
  const stage = qs(".fullscreen-stage");
  resetMediaView(stage);
  stage.style.aspectRatio = "";
  qs(".fullscreen-player").style.width = "";
  stage.replaceChildren(stageToggle);
}

function selectWork(work, card) {
  const unchanged = runtime.selectedWork?.id === work.id;
  syncWhiteboxInspector(work);
  runtime.selectedWork = work;
  qsa(".work-card").forEach((item) => item.classList.toggle("selected", item === card));
  const preview = qs(".large-preview");
  if (!unchanged) { thumbnails.release(preview); preview.replaceChildren(createThumbnail(work)); }
  const inspectorTitle = qs(".inspector-title");
  inspectorTitle.textContent = workCardName(work, isImageWork(work));
  inspectorTitle.title = work.source_filename || work.filename || "";
  qs(".inspector-subtitle").textContent = isImageWork(work) ? "点击画面可全屏查看图片" : "点击画面可全屏播放";
  qs('[data-work-detail="id"]').textContent = work.id || "--";
  qs('[data-work-detail="spec"]').textContent = isImageWork(work) ? `${work.resolution || '--'} · 图片` : `${displayResolution(work.resolution || "--")} · ${work.duration || "--"} 秒`;
  qs('[data-work-detail="mode"]').textContent = work.mode || "--";
  qs('[data-work-detail="elapsed"]').textContent = formatElapsedSeconds(work.elapsed_seconds) || "--";
}

function resetMediaView(viewport) {
  if (!viewport) return;
  const media = viewport.querySelector("video, img");
  if (media) media.style.transform = "";
  runtime.mediaViews.delete(viewport);
  viewport.classList.remove("is-zoomed", "is-panning");
}

function applyMediaView(viewport) {
  const media = viewport.querySelector("video:not([hidden]), img:not([hidden])");
  const view = runtime.mediaViews.get(viewport);
  if (!media || !view) return;
  media.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.scale})`;
  viewport.classList.toggle("is-zoomed", view.scale > 1 || view.x !== 0 || view.y !== 0);
}

function bindMediaViewport(viewport) {
  runtime.mediaViews.set(viewport, { scale: 1, x: 0, y: 0 });
  viewport.addEventListener("wheel", (event) => {
    if(event.target.closest('[data-preview-controls]'))return;
    const media = viewport.querySelector("video:not([hidden]), img:not([hidden])");
    if (!media) return;
    event.preventDefault();
    const view = runtime.mediaViews.get(viewport) || { scale: 1, x: 0, y: 0 };
    const nextScale = Math.max(1, Math.min(5, view.scale * (event.deltaY < 0 ? 1.15 : 1 / 1.15)));
    const bounds = viewport.getBoundingClientRect();
    const px = event.clientX - bounds.left - bounds.width / 2;
    const py = event.clientY - bounds.top - bounds.height / 2;
    view.x = px - ((px - view.x) * nextScale) / view.scale;
    view.y = py - ((py - view.y) * nextScale) / view.scale;
    view.scale = nextScale;
    if (nextScale === 1) view.x = view.y = 0;
    runtime.mediaViews.set(viewport, view);
    applyMediaView(viewport);
  }, { passive: false });
  viewport.addEventListener("mousedown", (event) => {
    if(event.target.closest('[data-preview-controls]'))return;
    if (event.button !== 1 || !viewport.querySelector("video:not([hidden]), img:not([hidden])")) return;
    event.preventDefault();
    const view = runtime.mediaViews.get(viewport) || { scale: 1, x: 0, y: 0 };
    const origin = { clientX: event.clientX, clientY: event.clientY, x: view.x, y: view.y };
    viewport.classList.add("is-panning");
    const move = (moveEvent) => {
      view.x = origin.x + moveEvent.clientX - origin.clientX;
      view.y = origin.y + moveEvent.clientY - origin.clientY;
      runtime.mediaViews.set(viewport, view);
      applyMediaView(viewport);
    };
    const stop = () => {
      viewport.classList.remove("is-panning");
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", stop);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", stop, { once: true });
  });
  viewport.addEventListener("auxclick", (event) => { if (event.button === 1) event.preventDefault(); });
}

function activePlaybackVideo() {
  if (qs(".player-modal").classList.contains("open") && runtime.playerMedia instanceof HTMLVideoElement) return runtime.playerMedia;
  if(videoSourceEditor?.active)return null;
  const preview = qs(".preview-media");
  return runtime.page === "workbench" && !preview.hidden ? preview : null;
}

async function toggleActivePlayback() {
  const media = activePlaybackVideo();
  if (!media) return;
  if (media.paused) await media.play();
  else media.pause();
  if (media === runtime.playerMedia) updatePlayerState();
}

let historyEditService = null;
async function prepareHistoryEditService() {
  if (window.MinimaxBrowser || isNode()) return;
  try {
    const service = await invoke('service_status');
    syncLocalEndpoint(service);
    if (service?.running) return;
    qs('.workbench-subtitle').textContent = '正在准备历史编辑所需的本地服务…';
    // 仅启动 Web API，ComfyUI 仍在用户提交生成后按需启动。
    historyEditService ||= invoke('start_aux_service').finally(() => { historyEditService = null; });
    const result = await historyEditService;
    runtime.serviceStatus = result.status;
    syncLocalEndpoint(result.status);
  } catch (cause) {
    throw new Error('历史编辑所需的本地服务无法启动，请在概览页检查服务状态后重试。当前创作已保留。', {cause});
  }
}

async function editWork(work) {
  if (!work) return;
  const clonePlan = work.promptPlan || work.prompt_plan;
  if (clonePlan?.engine === 'openjutsu' && clonePlan.clone_request) {
    showPage('workbench');qs('.work-prompt').value=work.userBrief||work.prompt||'';
    qs('.workbench-subtitle').textContent='已载入提示词，请在视频创作中选择素材继续编辑';return;
  }
  if (isImageWork(work)) {
    await prepareHistoryEditService();
    if (!await generationServiceAvailable()) return;
    runtime.imageEditId = work.id;
    runtime.imageEditSent = null;
    showPage('image');
    return;
  }
  if (work.pendingSubmission) {
    const draft = submissionQueue.snapshot(work.id);
    if (draft?.generationApi) {
      qs('.work-prompt').value = draft.brief;
      generationVideoPicker.select(draft.generationApi.profile_id, draft.generationApi.model);
      showPage('workbench');
      return;
    }
    if (!draft) throw new Error('任务快照已不存在');
    [...assetPicker.references, ...Object.values(assetPicker.frames)].forEach(item => assetPicker.dispose(item));
    assetPicker.references = []; assetPicker.frames = {first_frame:null,last_frame:null}; assetPicker.previousEntries = [];
    assetPicker.setMode(draft.mode);
    if (draft.mode === 'references') {
      assetPicker.addFiles(draft.references.map(item => item.file));
      assetPicker.references.forEach((item,index)=>{if(draft.references[index].clipRange)item.clipRange=structuredClone(draft.references[index].clipRange);});
      videoSourceEditor?.sync();
    }
    else for (const [role, item] of Object.entries(draft.frames)) if (item) assetPicker.addFiles([item.file], {mode:draft.mode,role});
    qs('.work-prompt').value = draft.brief; qs('.compiled-prompt').value = '';
    qs('.resolution-select').value = isCloud() && draft.engine === 'local' ? mapLocalResolution(draft.resolution) : draft.resolution;
    qs('.duration-input').value = draft.duration; qs('.steps-input').value = draft.steps; qs('.seed-input').value = draft.seed;
    Object.assign(compileState, {fingerprint:'',plan:null,optimized:false});
    qs('.work-prompt').dispatchEvent(new Event('input'));
    showPage('workbench'); updateSpecs(); saveDraft();
    qs('.workbench-subtitle').textContent = '已恢复任务需求和参考素材，可编辑后重新加入队列';
    return;
  }
  if (work.cloud) {
    qs('.work-prompt').value = work.userBrief || work.prompt || '';
    qs('.compiled-prompt').value = work.userBrief ? work.prompt || '' : '';
    compileState.fingerprint = ''; compileState.plan = work.promptPlan || null;
    qs('.resolution-select').value = `${work.resolution}|${work.ratio || '16:9'}`;
    qs('.duration-input').value = work.duration || 5;
    qs('.work-prompt').dispatchEvent(new Event('input'));
    updateCompiledState();
    showPage('workbench'); updateSpecs();
    qs('.workbench-subtitle').textContent = '云端任务参数已载入；参考素材需重新选择';
    return;
  }
  const hasReferences = work.first_frame || work.last_frame ||
    ['reference_images', 'reference_videos', 'reference_audios'].some(key => work[key]?.length);
  if (!isCloud() || hasReferences) await prepareHistoryEditService();
  try { await loadConfig(); }
  catch (cause) {
    throw new Error(isNode()
      ? '无法读取算力节点的历史编辑配置，请检查节点连接后重试。当前创作已保留。'
      : '无法读取历史编辑配置，请在概览页检查本地服务后重试。当前创作已保留。', {cause});
  }
  // 地址可能已因服务重启或模式切换改变，不能使用素材选择器初始化时的旧值。
  await assetPicker.restoreWork(work);
  qs(".work-prompt").value = work.user_brief || work.prompt || "";
  qs('.compiled-prompt').value = work.user_brief ? work.prompt || '' : '';
  compileState.fingerprint = ''; compileState.plan = work.prompt_plan || null;
  if (isCloud()) qs('.resolution-select').value = mapLocalResolution(work.resolution);
  else if (runtime.config?.resolutions.includes(work.resolution)) qs('.resolution-select').value = work.resolution;
  if (work.duration != null) qs(".duration-input").value = work.duration;
  if (work.steps != null && !qs('.steps-input').disabled) qs(".steps-input").value = work.steps;
  qs(".seed-input").value = work.seed ?? "";
  qs('.work-prompt').dispatchEvent(new Event('input'));
  updateCompiledState();
  showPage("workbench");
  updateSpecs();
  runtime.draftRestored = true;
  saveDraft();
  qs('.workbench-subtitle').textContent = '已恢复历史任务的提示词、参考素材和参数，可继续编辑';
}

async function editSelectedWork() {
  await editWork(runtime.selectedWork);
}

function taskStatusLabel(job) {
  if (job.kind === 'upscale-execution') {
    return ({queued:'超分排队中',running:'正在超分',staging:'计算完成 · 待服务器接收',returning:'成片已就绪 · 待请求机取回',failed:'超分失败',error:'超分失败',canceled:'已取消'})[job.status] || job.status;
  }
  if (job.pendingSubmission && job.status === 'running') {
    if (job.upload) return job.upload.phase === 'uploading' ? '上传素材' : '等待素材确认';
    if (job.phase === 'submitting') return '正在提交';
    if (job.phase === 'waiting') return '等待中';
  }
  if (job.phase === 'prompt' && job.status === 'running') return '准备提示词';
  if (job.phase === 'upscale' && job.status === 'running') return '自动超分';
  if (job.status === "done" && job.output && job.output_available === false) return "文件缺失";
  return ({ unavailable: "状态不可用", queued: "排队中", running: "生成中", done: "已完成", failed: "失败", error: "失败", canceled: "已取消", cancelled: "已取消" })[job.status] || job.status || "未知";
}

function closeTaskMenu() {
  const layer = qs(".task-menu-layer");
  if (!layer) return;
  layer.hidden = true;
  layer.innerHTML = "";
  qsa(".task-menu-trigger[aria-expanded='true']").forEach((button) => button.setAttribute("aria-expanded", "false"));
}

function positionTaskMenu(trigger) {
  const panel = qs(".task-menu-panel");
  if (!panel) return;
  const triggerRect = trigger.getBoundingClientRect();
  const panelRect = panel.getBoundingClientRect();
  const gap = 5;
  const left = Math.max(8, Math.min(window.innerWidth - panelRect.width - 8, triggerRect.right - panelRect.width));
  let top = triggerRect.bottom + gap;
  if (top + panelRect.height > window.innerHeight - 8) top = Math.max(8, triggerRect.top - panelRect.height - gap);
  panel.style.left = `${left}px`;
  panel.style.top = `${top}px`;
}

async function deleteTaskVideo(job) {
  if (!job?.output || job.output_available === false || job.archivedDeleted) return;
  const message = job.remoteNode
    ? '删除这条任务保存在本机的作品？'
    : job.cloud && !window.MinimaxCloudPortal
      ? '删除这条云端任务的本地原片、超分视频和作品记录？'
      : '确定删除这个视频吗？视频将从作品库移除。';
  if (!window.confirm(message)) return;
  try {
    await deleteLibraryWork(job, {includeUpscale:true});
    await loadTasks();
  } catch (error) {
    showWorkDeleteError(error, true);
  }
}

function openPromptDialog(prompt, title = '作品提示词') {
  qs('.prompt-dialog h2').textContent = title;
  qs('.prompt-dialog p').textContent = prompt || '此任务没有可用的生成提示词。';
  qs('.prompt-modal').classList.add('open');
}

async function openWorkPath(work) {
  if(work.clientLocal&&work.clientLocalPath)return invoke('open_collaboration_path',{path:work.clientLocalPath});
  const workId = lanVideoWorkId(work) || (work.lan ? work.id : null);
  if (workId) {
    const { path } = await api(`/api/lan/works/${workId}/path`);
    return invoke('open_collaboration_path', { path });
  }
  if (!work.localPath && (work.cloud || work.remoteNode || isNode())) return downloadWork(work);
  await invoke('open_work_video_path', { sourceFilename: work.filename || taskVideoName(work) });
}

async function attachCreationReference(work) {
  await ensureLocalEndpoint();
  let material;
  if(work.lan&&!work.clientLocal)material=await api(`/api/lan/works/${work.id}/reference`,{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  else {
    const response=await fetch(mediaUrl(work));if(!response.ok)throw new Error('原始作品不可读取');
    const file=new File([await response.blob()],work.filename||`reference.${isImageWork(work)?'png':'mp4'}`,{type:isImageWork(work)?'image/png':'video/mp4'});
    material={...await uploadLanMaterial(LOCAL_API,file),media_type:isImageWork(work)?'image':'video'};
  }
  if(material.media_type==='image'){
    runtime.lanImageReference=material;
    showPage('image');
    sendImageStudioTheme();
  }else{
    assetPicker.setMode('references');assetPicker.addServerMaterial(material,LOCAL_API);showPage('workbench');
  }
}

function openTaskMenu(job, trigger) {
  const layer = qs(".task-menu-layer");
  if (!layer) return;
  const wasOpen = trigger.getAttribute("aria-expanded") === "true";
  closeTaskMenu();
  if (wasOpen) return;
  const outputAvailable = Boolean(job.output) && job.output_available !== false;
  const active = ["queued", "running"].includes(job.status);
  const actions = [
    { label: "重新编辑", run: () => editWork(job) },
    { label: "查看生成提示词", disabled: !job.prompt, run: () => openPromptDialog(job.prompt, '实际生成提示词') },
    { label: "复制提示词", run: async (button) => { await navigator.clipboard.writeText(job.prompt || ""); button.textContent = "已复制"; } },
    { label: "打开路径", disabled: !outputAvailable, run: () => openWorkPath(selectedTaskWork(job)) },
    { label: "下载视频", disabled: !outputAvailable, run: () => downloadWork(selectedTaskWork(job)) },
    job.remoteNode && !job.localPath && (job.archivedDeleted || job.mediaMissing || job.status==='unavailable')
      ? {label:'移除本机记录',danger:true,run:async()=>{
        if(window.confirm('从本机任务列表移除这条记录？'))await remoteArchive.hideRecord(job.archiveKey);
      }}
      : { label: "删除视频", disabled: !outputAvailable || job.archivedDeleted, danger: true, run: () => deleteTaskVideo(job) },
  ];
  if (active) {
    actions.push({
      label: "取消任务",
      danger: true,
      run: async () => {
        if (job.pendingSubmission) await submissionQueue.cancel(job.id);
        else if (job.cloud) await cancelCloud(job);
        else if(job.remoteNode)await submissionApi(job.sourceBase,`/api/${job.kind==='clone'?'clone/tasks':job.kind==='image-job'?'image-studio/jobs':'jobs'}/${encodeURIComponent(job.id)}`,{method:'DELETE'});
        else await api(`/api/jobs/${encodeURIComponent(job.id)}`, { method: "DELETE" });
        if (runtime.currentJob === job.id) {
          runtime.currentJob = "";
          localStorage.removeItem("minimax-current-job");
        }
        runtime.tasksLoadedAt = 0;
        runtime.taskSignature = "";
        await loadTasks();
      },
    });
  }
  const panel = document.createElement("div");
  panel.className = "task-menu-panel";
  panel.setAttribute("role", "menu");
  for (const action of actions) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = action.label;
    button.disabled = Boolean(action.disabled);
    button.classList.toggle("danger", Boolean(action.danger));
    button.setAttribute("role", "menuitem");
    button.addEventListener("click", async (event) => {
      event.stopPropagation();
      if (button.disabled) return;
      button.disabled = true;
      try { await action.run(button); }
      catch (error) { notifyError(error); }
      finally { if (button.isConnected) button.disabled = false; }
      if (action.label !== "复制提示词") closeTaskMenu();
    });
    panel.append(button);
  }
  layer.replaceChildren(panel);
  layer.hidden = false;
  trigger.setAttribute("aria-expanded", "true");
  positionTaskMenu(trigger);
  panel.querySelector("button:not(:disabled)")?.focus();
}

function bindWorkViewer() {
  const playerModal = qs(".player-modal");
  const promptModal = qs(".prompt-modal");
  const toggle = () => { void togglePlayerPlayback().catch(() => {}); };

  qs(".large-preview").addEventListener("click", () => openPlayer());
  qs(".player-toggle").addEventListener("click", toggle);
  qs(".player-stage-toggle").addEventListener("click", toggle);
  bindMediaViewport(qs(".fullscreen-stage"));
  bindMediaViewport(qs(".preview"));
  bindPreviewVideoControls(qs('.preview'),qs('.preview-media'),{resetView:()=>resetMediaView(qs('.preview'))});
  qs(".player-reset-view").addEventListener("click", () => resetMediaView(qs(".fullscreen-stage")));
  qs(".player-download").addEventListener("click", () => {
    if (runtime.selectedWork) downloadWork(runtime.selectedWork).catch(notifyError);
  });
  qs(".player-progress").addEventListener("input", (event) => {
    const media = runtime.playerMedia;
    if (!(media instanceof HTMLVideoElement) || !Number.isFinite(media.duration)) return;
    media.currentTime = media.duration * (Number(event.currentTarget.value) / 100);
    updatePlayerState();
  });
  qs('[aria-label="关闭播放器"]').addEventListener("click", closePlayer);
  qs('[aria-label="关闭提示词"]').addEventListener("click", () => promptModal.classList.remove("open"));
  playerModal.addEventListener("click", (event) => { if (event.target === playerModal) closePlayer(); });
  promptModal.addEventListener("click", (event) => { if (event.target === promptModal) promptModal.classList.remove("open"); });

  qs('[data-inspector-action="download"]').addEventListener("click", () => {
    if (runtime.selectedWork) downloadWork(runtime.selectedWork).catch(notifyError);
  });
  qs('[data-inspector-action="prompt"]').addEventListener("click", () => {
    if (!runtime.selectedWork) return;
    openPromptDialog(runtime.selectedWork.prompt);
  });
  intercept(qs('[data-inspector-action="edit"]'), editSelectedWork);
  qs('[data-inspector-action="reference"]').addEventListener('click', async event => {
    const button = event.currentTarget;
    const work = runtime.selectedWork;
    if (!isWhiteboxWork(work)) return;
    button.disabled = true;
    try { await attachWhitebox(work); }
    catch (error) { notifyError(error); }
    finally { button.disabled = false; }
  });
  qs('[data-inspector-action="delete"]').addEventListener("click", async () => {
    const work = runtime.selectedWork;
    if (!work || !window.confirm("确定删除这个作品吗？")) return;
    try { await deleteWorkFromGallery(work); }
    catch (error) { showWorkDeleteError(error, true); }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeTaskMenu();
      if (playerModal.classList.contains("open")) closePlayer();
      if (promptModal.classList.contains("open")) promptModal.classList.remove("open");
    }
    const target = event.target;
    const editing = target instanceof HTMLElement && (target.matches("input, textarea, select") || target.isContentEditable);
    if(isIntervalPlaybackKey(event)&&runtime.page==='clone'&&runtime.cloneIntervalPlaybackAvailable&&!document.querySelector('dialog[open],.player-modal.open,.prompt-dialog.open')){
      event.preventDefault();event.stopImmediatePropagation();
      if(!event.repeat)qs('.clone-center-frame')?.contentWindow?.postMessage({type:'clone-toggle-interval-playback'},'*');
      return;
    }
    if (event.code === "Space" && !event.repeat && !editing && runtime.page === "clone" && runtime.cloneResultPlaybackAvailable) {
      event.preventDefault();
      event.stopImmediatePropagation();
      qs('.clone-center-frame')?.contentWindow?.postMessage({type:'clone-toggle-result-playback'}, '*');
      return;
    }
    if (event.code === "Space" && !event.repeat && !editing && activePlaybackVideo()) {
      event.preventDefault();
      event.stopPropagation();
      void toggleActivePlayback().catch(() => {});
    }
  }, true);
  window.addEventListener("resize", () => {
    closeTaskMenu();
    if (playerModal.classList.contains("open")) fitPlayerToMedia();
    fitCenterPreview();
  });
}

function syncWhiteboxInspector(work) {
  const whitebox = isWhiteboxWork(work);
  qs('[data-inspector-action="reference"]').hidden = !whitebox;
  qs('[data-inspector-action="prompt"]').hidden = whitebox;
  qs('[data-inspector-action="edit"]').hidden = whitebox;
}

function clearSelectedWork() {
  runtime.selectedWork = null;
  syncWhiteboxInspector(null);
  const preview = qs(".large-preview");
  thumbnails.release(preview);
  preview.textContent = "选择作品查看详情";
  qs(".inspector-title").textContent = "未选择作品";
  for (const field of qsa("[data-work-detail]")) field.textContent = "--";
}

function renderPagination() {
  const page = Math.floor(runtime.worksOffset / runtime.worksViewSize) + 1;
  const pages = pageCount(runtime.worksTotal, runtime.worksViewSize);
  qs(".works-page-info").textContent = `第 ${page} / ${pages} 页 · 共 ${runtime.worksTotal} 个作品`;
  for (const button of qsa("[data-works-page]")) {
    const backwards = ["first", "previous"].includes(button.dataset.worksPage);
    button.disabled = runtime.worksLoading || runtime.worksFailed || (backwards ? page <= 1 : page >= pages);
  }
  qs(".refresh-works").disabled = runtime.worksLoading;
  qs(".works-grid").setAttribute("aria-busy", String(runtime.worksLoading));
}

function updateWorksSearchClearVisibility() {
  qs(".works-search-clear").hidden = !qs(".works-search").value;
}

function bindWorksPagination() {
  worksBatch = bindWorksBatch({root, api,
    context: () => ({base:API, type:runtime.worksType, query:runtime.worksQuery, total:runtime.worksTotal}),
    reload: () => loadWorks({force:true,background:true}),
    downloadSingle: downloadWork,
    deleteSingle: work => deleteWorkFromGallery(work, {reload:false}),
    currentWork: () => runtime.selectedWork,
    playerWork: () => runtime.playerWork,
    filterChanged: () => loadWorks({offset:0,force:true}),
    cacheRatings: (filenames,rating) => window.MinimaxBrowser || !isNode() ? Promise.resolve() : invoke('persist_work_ratings',{filenames,rating}),
  });
  qs('.works-media-type').addEventListener('change', (event) => {
    runtime.worksType = event.currentTarget.value;
    loadWorks({offset:0}).catch(() => {});
  });
  for(const button of qsa('[data-works-owner]'))button.addEventListener('click',()=>{
    runtime.worksMine=button.dataset.worksOwner==='mine';qsa('[data-works-owner]').forEach(item=>item.setAttribute('aria-pressed',String(item===button)));loadWorks({offset:0,force:true});
  });
  qs(".works-start-service").addEventListener("click", async () => {
    await runServiceCommand("start_service", "启动中");
    if (runtime.serviceStatus?.running && !runtime.worksLoading) loadWorks().catch(() => {});
  });
  qs(".works-service-overview").addEventListener("click", () => showPage("overview"));
  qs(".works-page-size").value = String(runtime.worksSize);
  qs(".works-page-size").addEventListener("change", (event) => {
    runtime.worksSize = Number(event.target.value);
    localStorage.setItem("minimax-works-size", String(runtime.worksSize));
    loadWorks({ offset: 0 }).catch(() => {});
  });
  qs(".works-order").addEventListener("change", (event) => {
    runtime.worksOrder = event.target.value;
    loadWorks({ offset: 0 }).catch(() => {});
  });
  let searchTimer;
  const searchInput = qs(".works-search");
  searchInput.addEventListener("input", (event) => {
    updateWorksSearchClearVisibility();
    clearTimeout(searchTimer);
    worksRequest.cancel();
    runtime.worksLoading = false;
    runtime.worksQuery = event.target.value.trim();
    searchTimer = setTimeout(() => loadWorks({ offset: 0 }).catch(() => {}), 250);
  });
  qs(".works-search-clear").addEventListener("click", () => {
    clearTimeout(searchTimer);
    worksRequest.cancel();
    runtime.worksLoading = false;
    searchInput.value = "";
    runtime.worksQuery = "";
    updateWorksSearchClearVisibility();
    searchInput.focus();
    loadWorks({ offset: 0 }).catch(() => {});
  });
  updateWorksSearchClearVisibility();
  qs(".refresh-works").addEventListener("click", () => loadWorks({ force: true }).catch(() => {}));
  for (const button of qsa("[data-works-page]")) button.addEventListener("click", () => {
    const offsets = { first: 0, previous: Math.max(0, runtime.worksOffset - runtime.worksSize), next: runtime.worksOffset + runtime.worksSize, last: lastOffset(runtime.worksTotal, runtime.worksSize) };
    loadWorks({ offset: offsets[button.dataset.worksPage] }).catch(() => {});
  });
}

function enrichUnifiedWorks(works) {
  const cloudByFile = new Map(savedCloudTasks().filter(task => task.filename).map(task => [task.filename, task]));
  const archives = remoteArchive.rows();
  const nodeByFile = new Map(archives.filter(task=>task.localPath&&task.filename).map(task=>[task.filename,task]));
  const variants = archives.filter(task=>task.upscale?.localPath && task.upscale.status==='done');
  const syncedVariants = new Map(variants.map(task=>[task.upscale.localPath.split(/[\\/]/).pop(),task]));
  const variantsByFile = new Map(upscaleRecords().filter(record => record.status === 'done' && record.name && (record.path || (isNode() ? record.nodeBase === API : !record.nodeBase))).map(record => [record.path?.split(/[\\/]/).pop() || record.name, record]));
  return works.map(work => {
    const cloud = cloudByFile.get(work.filename);
    if (cloud) return {...work,id:cloud.id,cloud:true,localPath:cloud.localPath || work.localPath,
      prompt:cloud.prompt,userBrief:cloud.userBrief,promptPlan:cloud.promptPlan,
      resolution:cloud.resolution,duration:cloud.duration,mode:cloud.mode,created_at:cloud.created_at};
    const node = nodeByFile.get(work.filename) || matchingLocalArchive(work, archives);
    if(node)return {...work,id:node.id,remoteNode:true,archiveKey:node.archiveKey,sourceBase:node.sourceBase,
      source_name:node.source_name||computePool.label(node.sourceBase),localPath:node.localPath,
      prompt:node.prompt,resolution:node.resolution,duration:node.duration,mode:node.mode,steps:node.steps,
      elapsed_seconds:node.elapsed_seconds,created_at:node.created_at};
    const sourceBase = work.sourceBase || connectedLan()?.base_url || (isNode() ? API : '');
    const synced = syncedVariants.get(work.filename) || variants.find(task=>task.sourceBase===sourceBase && task.upscale.output===work.output);
    if (synced) return {...work, id:`${synced.id}:remote-upscale`, sourceId:synced.id,
      isUpscaleVariant:true, localPath:synced.upscale.localPath, prompt:synced.prompt, duration:synced.duration,
      resolution:`${synced.resolution || ''} · ${upscaleVideoLabel(synced.upscale.filename || work.filename)}`};
    const variant = variantsByFile.get(work.filename);
    if (variant) {
      const source = savedCloudTasks().find(task => task.id === variant.sourceId) || remoteArchive.rows().find(task => task.id === variant.sourceId) || runtime.taskItems.find(task => task.id === variant.sourceId);
      return {...work,id:`${variant.sourceId}:2x`,sourceId:variant.sourceId,isUpscaleVariant:true,localPath:variant.path || work.localPath,
        cloud:Boolean(source?.cloud),prompt:source?.prompt || work.prompt || '',duration:source?.duration || work.duration,
        resolution:`${source?.resolution || work.resolution || ''} · ${upscaleVideoLabel(variant.name || variant.output)}`};
    }
    return work;
  });
}

async function openRecentTask(job) {
  if (job.status !== 'done' || (job.output_available === false && !job.localPath) || !(job.output || job.localPath)) {
    showPage('workbench');
    showTaskInPreview(job);
    return;
  }
  let workTask = job;
  if (job.cloud && !job.localPath && /^https?:\/\//.test(job.output || '')) {
    const localPath = await invoke('cloud_h3_download', {taskId:job.id,url:job.output,filename:job.filename || null});
    workTask = {...job,localPath,filename:localPath.split(/[\\/]/).pop()};
    saveCloudTask(workTask);
  }
  const filename = taskVideoName(workTask);
  if (!filename) throw new Error('此任务没有可定位的作品文件');
  runtime.worksQuery = filename;
  runtime.worksType = 'video';
  qs('.works-media-type').value = 'video';
  runtime.worksTargetOffset = 0;
  qs('.works-search').value = filename;
  updateWorksSearchClearVisibility();
  showPage('works');
  const works = await loadWorks({offset:0,force:true});
  if (runtime.page !== 'works' || !works) return;
  const work = works.find(item => item.id === workTask.id && item.filename === filename)
    || works.find(item => item.filename === filename);
  if (!work) {
    qs('.works-status').textContent = `未找到任务对应的视频：${filename}`;
    return;
  }
  const card = [...qsa('.work-card')].find(item => item.dataset.workId === work.id);
  if (!card) return;
  selectWork(work, card);
  card.scrollIntoView({block:'nearest'});
  openPlayer(work);
  if (runtime.playerMedia instanceof HTMLVideoElement) {
    await runtime.playerMedia.play().catch(() => {});
    updatePlayerState();
  }
}

async function openPlatformRecentTask(jobId) {
  const ownerId=platformApi.userId();
  if(!ownerId)throw new Error('请先登录云端账号');
  let previous=savedCloudTasks(true).find(task=>task.provider==='platform'&&task.id===jobId);
  if(!previous){
    const rows=await platformApi.request('/jobs');
    if(platformApi.userId()!==ownerId)return;
    const raw=rows.find(row=>row.id===jobId);
    if(!raw)throw new Error('当前账号没有该任务');
    previous=normalizeCloudTask({...raw,content:{url:raw.result_url||''}},{id:jobId,cloud:true,provider:'platform',ownerId});
  }
  const result=await platformApi.task(jobId);
  if(platformApi.userId()!==ownerId)return;
  const job=normalizeCloudTask(result,previous);saveCloudTask(job);await openRecentTask(job);
}

async function fileToAssistantVideoFrames(item, tag) {
  const url = URL.createObjectURL(item.file);
  const video = document.createElement('video');
  video.preload = 'auto'; video.muted = true; video.playsInline = true;
  try {
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error(`视频 ${item.file.name} 解码超时`)), 12000);
      video.onloadedmetadata = () => { clearTimeout(timeout); resolve(); };
      video.onerror = () => { clearTimeout(timeout); reject(new Error(`无法解析视频 ${item.file.name}`)); };
      video.src = url;
    });
    if (!Number.isFinite(video.duration) || video.duration <= 0 || !video.videoWidth) throw new Error(`视频 ${item.file.name} 缺少有效画面`);
    if (video.readyState < 2) await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error(`视频 ${item.file.name} 读取首帧超时`)), 10000);
      video.onloadeddata = () => { clearTimeout(timeout); resolve(); };
      video.onerror = () => { clearTimeout(timeout); reject(new Error(`视频 ${item.file.name} 读取首帧失败`)); };
    });
    const fractions = video.duration > 6 ? [0, 0.25, 0.5, 0.75, 1] : [0, 0.5, 1];
    const times = [...new Set(fractions.map(fraction => Number(Math.min(Math.max(0, video.duration - 0.1), video.duration * fraction).toFixed(2))))];
    const scale = Math.min(1, 1024 / Math.max(video.videoWidth, video.videoHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    const frames = [];
    for (const time of times) {
      if (Math.abs(video.currentTime - time) > 0.025 || !video.readyState) {
        await new Promise((resolve, reject) => {
          const timeout = setTimeout(() => reject(new Error(`视频 ${item.file.name} 定位画面超时`)), 10000);
          video.onseeked = () => { clearTimeout(timeout); resolve(); };
          video.onerror = () => { clearTimeout(timeout); reject(new Error(`视频 ${item.file.name} 定位画面失败`)); };
          video.currentTime = time;
        });
      }
      canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
      frames.push({tag, name:item.file.name, timeSeconds:time, dataUrl:canvas.toDataURL('image/jpeg', 0.8)});
    }
    return {frames, duration:video.duration};
  } finally {
    video.removeAttribute('src'); video.load(); URL.revokeObjectURL(url);
  }
}

async function assistantVideoFrames(mode, source = assetPicker) {
  if (mode !== 'references') return {frames:[], durations:{}};
  const manifest = assetManifest(mode, source.references, source.frames);
  const videos = source.references.filter(item => item.video && !item.lanMaterial);
  const results = await Promise.all(videos.map(item => fileToAssistantVideoFrames(item, manifest.find(entry => entry.id === item.id).tag)));
  return {frames:results.flatMap(result => result.frames), durations:Object.fromEntries(videos.map((item, index) => [item.id, results[index].duration]))};
}

async function assistantAudioDurations(mode, source = assetPicker) {
  if (mode !== 'references') return {};
  const entries = await Promise.all(source.references.filter(item => item.audio && !item.lanMaterial).map(async item => {
    const url = URL.createObjectURL(item.file);
    const audio = document.createElement('audio');
    try {
      const duration = await new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error('音频元数据超时')), 5000);
        audio.onloadedmetadata = () => { clearTimeout(timeout); resolve(audio.duration); };
        audio.onerror = () => { clearTimeout(timeout); reject(new Error('音频元数据不可读')); };
        audio.src = url;
      });
      return [item.id, Number.isFinite(duration) ? duration : null];
    } catch { return [item.id, null]; }
    finally { audio.removeAttribute('src'); audio.load(); URL.revokeObjectURL(url); }
  }));
  return Object.fromEntries(entries);
}

const workCardSnapshots = new WeakMap();
async function loadWorks({ offset = runtime.worksTargetOffset, force = false, background = false } = {}) {
  if (background && (runtime.worksLoading || runtime.page !== "works")) return;
  const request = worksRequest.begin();
  const grid = qs(".works-grid");
  const status = qs('.works-status');
  runtime.worksLoading = true;
  runtime.worksTargetOffset = offset;
  runtime.worksFailed = false;
  if (!background && !runtime.worksSignature) status.textContent = "正在读取作品…";
  if (!background) renderPagination();
  const size = runtime.worksSize;
  const query = runtime.worksQuery;
  const order = runtime.worksOrder;
  const mediaType = runtime.worksType;
  try {
    const params = new URLSearchParams({ offset, limit: size, order, query, refresh: String(force), media_type:mediaType });
    if(runtime.worksMine)params.set('mine','true');
    for (const [name,value] of Object.entries(worksBatch.params())) params.set(name,value);
    const signal = combineAbortSignals([request.signal, AbortSignal.timeout(15000)]);
    const whitebox = mediaType === 'whitebox';
    const service = whitebox || isNode() ? runtime.serviceStatus : await invoke("service_status").catch(() => runtime.serviceStatus);
    const offline = !whitebox && !window.MinimaxBrowser && (isPlatform() || isNode() || service?.running === false);
    const readPage = () => connectedLan()&&runtime.worksMine&&!window.MinimaxBrowser
      ? lanMyWorks(params,{api,invoke,signal}) : whitebox
      ? listWhitebox(params, signal)
      : offline
        ? invoke("list_local_works", { offset, limit: size, order, query, refresh: force, mediaType, ...worksBatch.params() })
        : api(`/api/works/page?${params}`, { signal });
    let data = await readPage();
    if (!request.current()) return;
    if (offset > lastOffset(data.total, size)) {
      offset = lastOffset(data.total, size);
      params.set("offset", offset);
      data = await readPage();
      if (!request.current()) return;
    }
    const changedPage = runtime.worksOffset !== offset || size !== runtime.worksViewSize || query !== runtime.worksViewQuery || order !== runtime.worksViewOrder || mediaType !== runtime.worksViewType;
    runtime.worksViewType = mediaType;
    runtime.worksOffset = offset;
    runtime.worksTargetOffset = offset;
    runtime.worksViewSize = size;
    runtime.worksViewQuery = query;
    runtime.worksViewOrder = order;
    runtime.worksTotal = data.total;
    runtime.worksLoadedAt = Date.now();
    qs(".works-error-actions").hidden = true;
    status.textContent = offline
      ? (query ? `离线浏览：找到 ${data.total} 个作品` : `离线浏览：${data.total} 个作品`)
      : (query ? `找到 ${data.total} 个作品` : `${data.total} 个作品`);
    if (!whitebox) data.items = enrichUnifiedWorks(filterVisibleWorks(data.items || []));
    const signature = JSON.stringify([offset, size, query, order, mediaType, data.items]);
    if (signature === runtime.worksSignature) return data.items;
    runtime.worksSignature = signature;
    const previous = new Map([...grid.children].map(card => [card.dataset.workId, card]));
    const cards = [];
    for (const work of data.items || []) {
      const snapshot = JSON.stringify([API, mediaType, work]);
      const existing = previous.get(String(work.id));
      if (existing && workCardSnapshots.get(existing) === snapshot) {
        cards.push(existing);
        previous.delete(String(work.id));
        continue;
      }
      const card = document.createElement("article");
      card.className = "work-card";
      card.dataset.workId = work.id;
      card.tabIndex = 0;
      card.setAttribute("aria-label", `查看 ${workCardName(work, isImageWork(work))}`);
      const media = document.createElement("div");
      media.className = "work-image media-target";
      media.append(createThumbnail(work));
      card.addEventListener("click", event => { if (!worksBatch.choose(work, event)) selectWork(work, card); });
      card.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && event.target === card) { if (!worksBatch.choose(work, event)) { selectWork(work, card); openPlayer(work); } }
      });
      media.addEventListener("dblclick", event => { if (!qs('.works-grid').classList.contains('is-multiselect') && !event.shiftKey) { selectWork(work, card); openPlayer(work); } });
      const image = isImageWork(work);
      const info = workCardInfo(work, {
        image, node: clusterLabel(work, computePool.nodes), elapsed: formatElapsedSeconds(work.elapsed_seconds),
      });
      const actions = document.createElement("div");
      actions.className = "work-actions";
      const workActions = whitebox ? [['设为参考','reference'], ['下载','download'], ['删除','delete']]
        : [[isImageWork(work) ? '打开图片路径' : '打开视频路径', 'open-path'], ['下载', 'download'], [isImageWork(work)?'设为图片参考':'设为视频参考','creation-reference'], ...(!isImageWork(work)&&!window.MinimaxCloudPortal ? [['超分','upscale']] : []), ['复制提示词','copy'], ['重新编辑','edit'], ['删除','delete']];
      const buttons = workActions.map(([label, action]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        button.dataset.action = action;
        if (action === 'upscale' && (work.isUpscaleVariant || isUpscaleVideo(work.filename || work.output))) button.disabled = true;
        button.addEventListener("click", async (event) => {
          event.stopPropagation();
          if (menu.matches(":popover-open")) menu.hidePopover();
          try {
            if (action === "open-path") await openWorkPath(work);
            if (action === "download") await downloadWork(work);
            if (action === "reference") await attachWhitebox(work);
            if (action === 'creation-reference') await attachCreationReference(work);
            if (action === 'upscale') await upscaleWork(work);
            if (action === "copy") { await navigator.clipboard.writeText(work.prompt || ""); button.textContent = "已复制"; }
            if (action === "edit") { selectWork(work, card); await editSelectedWork(); }
            if (action === "delete" && window.confirm("确定删除这个作品吗？")) {
              button.disabled = true;
              await deleteWorkFromGallery(work);
            }
          } catch (error) {
            if (action === 'delete') showWorkDeleteError(error);
            else status.textContent = `操作失败：${error.message || error}`;
            if (action === "open-path") notifyError(error);
          }
          finally { button.disabled = false; }
        });
        return button;
      });
      const menu = workCardActions(actions, buttons);
      card.append(media, info, actions);
      worksBatch.decorate(card, work);
      workCardSnapshots.set(card, snapshot);
      cards.push(card);
    }
    if (!data.items?.length) {
      const empty = document.createElement("p");
      empty.className = "subtitle works-empty";
      empty.textContent = whitebox && !query ? '还没有白模参考。从 AI片场导出后可在这里管理。'
        : query || Object.keys(worksBatch.params()).length ? "没有匹配的作品，请调整搜索或筛选条件。" : "还没有作品，完成生成后会显示在这里。";
      cards.push(empty);
    }
    for (const obsolete of previous.values()) {
      thumbnails.release(obsolete);
      obsolete.remove();
    }
    cards.forEach((card, index) => {
      if (grid.children[index] !== card) grid.insertBefore(card, grid.children[index] || null);
    });
    worksBatch.update(data.items || []);
    if (runtime.selectedWork) {
      const selected = data.items.find((work) => work.id === runtime.selectedWork.id);
      const selectedCard = [...grid.children].find((card) => card.dataset.workId === runtime.selectedWork.id);
      if (selected && selectedCard) selectWork(selected, selectedCard);
      else clearSelectedWork();
    }
    if (changedPage) qs('[data-page="works"]').scrollTop = 0;
    return data.items;
  } catch (error) {
    if (!request.current()) return;
    runtime.worksFailed = true;
    let service = runtime.serviceStatus;
    if (!error.status && !isNode()) service = await invoke("service_status").catch(() => service);
    if (!request.current()) return;
    status.textContent = isNode() ? `节点作品读取失败：${error.message || error}` : worksFailure(error, service);
    qs(".works-error-actions").hidden = false;
    qs(".works-start-service").hidden = isNode() || Boolean(error.status) || service?.running !== false;
    if (!runtime.worksSignature) qs(".works-empty").textContent = "作品将在服务连接后显示。";
    throw error;
  } finally {
    if (request.current()) { runtime.worksLoading = false; renderPagination(); }
  }
}

function syncLocalEndpoint(service, localOnly = false) {
  if (isNode() && !localOnly) return;
  const base = normalizeApiBase(service?.web_url);
  if (!base) return;
  const changed = LOCAL_API !== base;
  const previous = LOCAL_API;
  LOCAL_API = base;
  if (!isNode()) API = LOCAL_API;
  if (changed) {
    if (!isNode()) rebaseServiceMedia(root,previous,base);
    runtime.worksSignature = ''; runtime.taskSignature = ''; runtime.tasksLoadedAt = 0;
    renderServiceAddress();
    sendCloneState(); sendImageStudioTheme();
  }
}
function renderServiceAddress() {
  const address = isNode() ? API : LOCAL_API;
  const label = isNode() ? '节点 API' : '本地 API';
  serviceAddress.render(address, !isNode());
  qs('.service-api-address').setAttribute('aria-label', `${label} 地址`);
  qs('.service-api-label').textContent = label;
  qs('.service-api-connection').setAttribute('aria-label', `${label} 地址`);
  qs('.service-copy-address').setAttribute('aria-label', `复制${label}地址`);
  qs('.about-api-address').textContent = `Python API · ${address}`;
}
function renderServiceUptime() {
  const sample = runtime.serviceUptime;
  const elapsed = sample?.generation === runtime.overviewGeneration && sample.base === API
    ? sample.seconds + (performance.now() - sample.sampledAt) / 1000 : 0;
  const seconds = Math.max(0, Math.floor(elapsed));
  const clock = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(part => String(part).padStart(2, '0')).join(':');
  qs('.service-uptime').textContent = `已运行 ${clock}`;
}

function syncServiceUptime(service, apiStatus) {
  if (!service?.running || service.status_error || service.manually_stopped || apiStatus?.backend_start?.manually_stopped) {
    runtime.serviceUptime = null;
  } else {
    const reported = apiStatus?.uptime_seconds;
    const started = service.started_at_ms;
    const seconds = Number.isFinite(reported) && reported >= 0 ? reported
      : Number.isFinite(started) && started > 0 ? Math.max(0, Date.now() - started) / 1000 : null;
    if (seconds !== null) runtime.serviceUptime = {
      seconds, sampledAt: performance.now(), generation: runtime.overviewGeneration, base: API,
    };
  }
  renderServiceUptime();
}

function renderOverview(service, apiStatus = null, resources = null) {
    syncLocalEndpoint(service);
    syncServiceUptime(service, apiStatus);
    const wasRunning = Boolean(runtime.serviceStatus?.running);
    runtime.serviceStatus = service;
    runtime.apiStatus = apiStatus;
    sendCloneState();
    sendImageStudioTheme();
    runtime.resources = resources;
    const running = Boolean(service?.running);
    const transition = backendTransition(apiStatus);
    const dependencyPreparing = apiStatus?.backend_start?.state === 'preparing_dependencies';
    const dependencyChecking = apiStatus?.backend_start?.state === 'checking_dependencies';
    const dependencyFailed = apiStatus?.backend_start?.state === 'failed';
    const ready = Boolean(!transition && running && apiStatus?.ready && apiStatus?.h3_nodes?.ok !== false);
    const auxiliaryReady = running && isCloud();
    const onDemand = running && !apiStatus?.ready && !['starting','checking_dependencies','preparing_dependencies','failed'].includes(apiStatus?.backend_start?.state);
    qs(".start-service").textContent = isNode() ? '节点管理' : running ? "运行中" : "启动服务";
    qs(".start-service").disabled = isNode() || runtime.serviceCommandRunning || running;
    qs(".stop-service").disabled = isNode() || runtime.serviceCommandRunning || !(running || service?.backend_running);
    qs(".restart-service").disabled = isNode() || runtime.serviceCommandRunning || !running;
    if (window.MinimaxBrowser?.serviceControl) {
      const changing=Boolean(apiStatus?.backend_start?.restarting||service?.backend_transitioning);
      const backendRunning=Boolean(apiStatus?.backend?.ready ?? service?.backend_running);
      qs('.start-service').textContent='启动服务';
      qs('.start-service').disabled=runtime.serviceCommandRunning||changing||backendRunning;
      qs('.stop-service').disabled=runtime.serviceCommandRunning||changing||!backendRunning;
      qs('.restart-service').disabled=runtime.serviceCommandRunning||changing||!running;
    }
    for (const selector of ['.settings-stop-service','.settings-restart-service','.settings-open-canvas']) {
      qs(selector).disabled = isNode();
    }
    for (const button of qsa('.service-actions button:not(.service-open-log)')) {
      if (!button.textContent.includes('缓存') && !button.classList.contains('service-copy-address')) button.disabled = isNode();
    }
    if(connectedLan())for(const button of qsa('.start-service,.stop-service,.restart-service,.settings-stop-service,.settings-restart-service'))button.disabled=true;
    qs('.quick-open-output span').textContent = isNode() ? '查看节点作品' : '打开生成目录';
    qs('.storage-open-output').textContent = isNode() ? '查看节点作品' : '打开';
    renderServiceAddress();
    qs(".service-panel .badge").textContent = dependencyChecking ? '正在检查环境' : dependencyPreparing ? '正在修复环境' : auxiliaryReady ? '辅助功能可用' : ready ? "运行正常" : onDemand ? 'Web 已就绪' : running ? "后端未就绪" : "已停止";
    qs(".settings-service-state").textContent = dependencyChecking ? '正在检查运行环境' : dependencyPreparing ? '正在安装缺失依赖' : auxiliaryReady ? '辅助功能可用' : ready ? "服务正常" : onDemand ? '模型按需启动' : running ? "后端未就绪" : "已停止";
    qs(".about-service-state").textContent = running ? "已连接" : "未连接";
    qs(".about-backend-state").textContent = ready ? "正常" : apiStatus?.h3_nodes?.ok === false && apiStatus?.ready ? '节点缺失' : onDemand ? '尚未启动' : running ? "未就绪" : "未连接";
    qs(".mini-status").setAttribute("aria-label", ready ? "服务运行正常" : running ? "服务启动中" : "服务已停止");
    qs(".mini-status").title = ready ? "服务运行正常" : running ? "服务启动中" : "服务已停止";
    qs(".hero-status strong").textContent = isNode() ? (running ? ready ? '节点 H3 已就绪' : '节点已连接，模型按需启动' : '算力节点未连接') : auxiliaryReady || ready ? 'minimaxH3服务已就绪' : onDemand ? 'Web 已就绪，生成时启动模型' : running ? "MiniMax H3 未就绪" : "MiniMax H3 已停止";
    if (dependencyChecking) qs('.hero-status strong').textContent = '正在检查运行环境';
    if (dependencyPreparing) qs('.hero-status strong').textContent = '正在安装缺失依赖';
    qs(".hero-status p").textContent = runtime.serviceCommandError || (dependencyChecking || dependencyPreparing || dependencyFailed
      ? apiStatus.backend_start.error || apiStatus.backend_start.message
      : service?.message) || "服务未运行";
    if (window.MinimaxBrowser?.serviceControl) {
      if (apiStatus?.backend_start?.state==='stopped' && service?.manually_stopped) {
        qs('.hero-status strong').textContent='生成服务已停止';
        qs('.service-panel .badge').textContent='已停止';
      }
      if (apiStatus?.backend_start?.restarting || service?.backend_transitioning || service?.manually_stopped) {
        const phases={starting:'正在启动生成服务',stopping:'正在停止生成服务',restarting:'正在重启生成服务并应用当前配置'};
        qs('.hero-status p').textContent=phases[apiStatus?.backend_start?.state]||apiStatus?.backend_start?.message||service.message;
      }
    }
    if (transition) {
      qs('.hero-status strong').textContent = transition.title;
      qs('.hero-status p').textContent = transition.message;
      qs('.hero-status').setAttribute('role','status');
      qs('.hero-status').setAttribute('aria-live','polite');
      qs('.service-panel .badge').textContent = transition.title;
      qs('.settings-service-state').textContent = transition.title;
      qs('.about-backend-state').textContent = transition.title;
      qs('.mini-status').title = `${transition.title} · ${transition.message}`;
      qs('.mini-status').setAttribute('aria-label', transition.title);
      qs('.performance-settings-state').textContent = transition.title;
    }
    const metrics = qsa(".metric strong");
    const gpu = resources?.gpu?.[0];
    metrics[0].textContent = gpu ? `${gpu.memory_used_gb} / ${gpu.memory_total_gb} GB` : "-";
    metrics[1].textContent = resources?.memory ? `${resources.memory.used_gb} / ${resources.memory.total_gb} GB` : "-";
    metrics[3].textContent = `${apiStatus?.works_count ?? 0}`;
    const runningJobs = Number(apiStatus?.queue?.running_count || 0) + savedCloudTasks().filter(job => job.status === 'running').length;
    const queued = Number(apiStatus?.queue?.queued_count || 0) + savedCloudTasks().filter(job => job.status === 'queued').length;
    qs(".queue .badge").textContent = runningJobs ? "生成中" : queued ? "排队中" : "空闲";
    qs(".queue-main strong").textContent = runningJobs ? "运行中" : "空闲";
    if (runningJobs) renderCurrentTaskTimer();
    qs(".queue-main > span").textContent = `队列 ${queued}`;
    if (service?.status_error) {
      const message = service.message;
      qs('.hero-status strong').textContent = isNode() ? '节点状态读取失败' : '服务状态读取失败';
      qs('.hero-status p').textContent = message;
      qs('.service-panel .badge').textContent = '读取失败';
      qs('.settings-service-state').textContent = message;
      qs('.about-backend-state').textContent = '状态未知';
      qs('.mini-status').title = message;
      qs('.mini-status').setAttribute('aria-label', message);
      qs('.queue .badge').textContent = '状态未知';
      qs('.queue-main strong').textContent = '状态未知';
      qs('.queue-main > span').textContent = '请刷新重试';
    }
    if (running && !wasRunning) {
      runtime.tasksLoadedAt = 0;
      window.dispatchEvent(new Event('workflow-center-changed'));
      const frame=qs('.image-studio-frame');
      if (frame.hasAttribute('src')) frame.contentWindow?.postMessage({type:'workflow-center-changed'},new URL(frame.src).origin);
      Promise.allSettled([runtime.page === "works" ? loadWorks() : Promise.resolve(), loadTasks(), loadTodayCompleted(), loadConfig()]);
    }
}

const overviewRefresh = new StatusRefresh();
async function refreshOverview({force = false} = {}) {
  if (runtime.serviceCommandRunning) return;
  const generation = runtime.overviewGeneration;
  const node = isNode();
  if (node) {
    try { API = await computePool.primary(API); } catch { /* 后续状态读取报告离线，保留来源地址。 */ }
  }
  const base = node ? API : LOCAL_API;
  const currentSource = () => generation === runtime.overviewGeneration && node === isNode() && (!node || API === base);
  return overviewRefresh.run(`${node}:${base}:${generation}`, async request => {
   qs('.refresh-service-status').setAttribute('aria-busy', 'true');
   let confirmedService = null;
   try {
    const service = node
      ? await boundedStatus(probeNode(base, (url, options) => fetch(url, {...options, cache:'no-store', signal:combineAbortSignals([request.signal, options.signal])})), request.signal)
          .then(() => ({running:true,web_url:base,message:`已连接算力节点 ${base}`,managed:false}))
      : await boundedStatus(invoke('service_status'), request.signal);
    if (!request.current() || !currentSource()) return;
    confirmedService = service;
    syncLocalEndpoint(service);
    let apiStatus = null;
    let resources = runtime.resources;
    if (service.running) {
      const target = node ? base : normalizeApiBase(service.web_url) || API;
      if (!node && !window.MinimaxCloudPortal && (!window.MinimaxBrowser || window.MinimaxBrowser.canManage)) {
        void serviceAddress.discover(target, force);
      }
      [apiStatus, resources] = await Promise.all([
        fetchStatusJson(target, '/api/status', request.signal),
        runtime.page === 'overview' || force ? fetchStatusJson(target, '/api/resources', request.signal, 5000).catch(() => null) : Promise.resolve(resources),
      ]);
      if (typeof apiStatus?.ready !== 'boolean') throw new Error('服务状态响应不完整，请检查节点地址');
    } else {
      const works = isNode() ? null : await invoke('list_local_works', {offset:0,limit:1,order:'desc',query:''}).catch(() => null);
      apiStatus = {works_count:works?.total || 0,queue:{}};
    }
    if (request.current() && currentSource() && !runtime.serviceCommandRunning) {
      renderOverview(service, apiStatus, resources);
    }
  } catch (error) {
    if (!request.current() || !currentSource()) return;
    // 生成状态超时不能把已确认运行的服务改成停止，也不能锁死停止/重启按钮。
    renderOverview({...confirmedService,running:Boolean(confirmedService?.running),web_url:confirmedService?.web_url || base,
      status_error:true,message:`${node?'节点':'服务'}状态读取失败：${error.message || error}`}, {ready:false,queue:{}}, null);
  } finally {
    if (request.current()) qs('.refresh-service-status').setAttribute('aria-busy', 'false');
  }
  }, {force});
}

async function runServiceCommand(command, pendingLabel) {
  if(connectedLan()){notifyError(new Error('已连接服务器，请在服务器设备上管理生成服务'));return;}
  if (isNode()) throw new Error('当前使用远端算力节点，请在节点主机管理服务');
  if (runtime.serviceCommandRunning) return;
  if (['start_service','start_aux_service','restart_service'].includes(command)) {
    try { if (!(await ensureServiceRuntime())) return; }
    catch (error) { notifyError(error); return; }
  }
  runtime.serviceCommandRunning = true;
  runtime.serviceCommandError = "";
  runtime.overviewGeneration += 1;
  const controls = qsa(".service-control-actions button");
  const worksStart = qs(".works-start-service");
  worksStart.disabled = true;
  worksStart.textContent = "启动中…";
  controls.forEach((button) => { button.disabled = true; });
  if (pendingLabel) qs(".start-service").textContent = pendingLabel;
  try {
    const result = await invoke(command);
    renderOverview(result.status);
    return result.ok !== false;
  } catch (error) {
    runtime.serviceCommandError = String(error);
    qs(".hero-status p").textContent = String(error);
    if (runtime.page === "works") qs('.works-status').textContent = `服务操作失败：${error}`;
    return false;
  } finally {
    runtime.serviceCommandRunning = false;
    worksStart.disabled = false;
    worksStart.textContent = "启动服务";
    await refreshOverview();
    if (runtime.serviceStatus) renderOverview(runtime.serviceStatus, runtime.apiStatus, runtime.resources);
  }
}

function bindDesktopCommands() {
  qs('.refresh-service-status').addEventListener('click', () => refreshOverview({force:true}));
  const serviceButtons = qsa(".service-panel button");
  intercept(qs(".start-service"), () => runServiceCommand("start_service", "启动中"));
  intercept(qs(".stop-service"), () => runServiceCommand("stop_service"));
  intercept(qs(".restart-service"), () => runServiceCommand("restart_service"));
  intercept(serviceButtons.find((button) => button.textContent.includes("画布")), () => invoke("open_canvas"));
  intercept(qs(".open-web-workbench"), () => invoke("open_workbench"));
  intercept(qs(".service-open-log"), () => invoke("open_service_log"));
  intercept(serviceButtons.find((button) => button.textContent.includes("缓存")), () => (isNode() ? api('/api/comfy/free',{method:'POST'}) : invoke("free_backend_cache")).then(refreshOverview));
}

function setToggleState(toggle, enabled) {
  toggle.classList.toggle("off", !enabled);
  toggle.setAttribute("aria-pressed", String(enabled));
}

function renderRuntimeCompatibility() {
  const field=qs('.performance-acceleration');
  if(!field)return;
  const profile=runtime.config?.runtime_architecture;
  const compatible=profile?.strategy==='windows-arm64-x64-compat';
  const unavailable=compatible&&profile.sage_attention_supported===false;
  for(const option of field.options){
    if (['sage_attention','turbo_8step_sage'].includes(option.value)) option.disabled=unavailable;
    if (option.value==='vsa_4step') option.disabled=compatible;
  }
  let note=qs('.runtime-compatibility-state');
  if(!note){note=document.createElement('p');note.className='subtitle runtime-compatibility-state';note.setAttribute('role','status');qs('[data-setting-pane="performance"]').append(note)}
  note.hidden=!compatible||isCloud();
  if(compatible&&!isCloud()){
    if (field.selectedOptions[0]?.disabled) field.value=runtime.config.acceleration_mode;
    const label=field.selectedOptions[0]?.textContent||runtime.config.acceleration_mode;
    note.textContent=`已检测到 Windows ARM，自动使用 x64 兼容运行方案。当前生效：${label}。`;
  }
}

function renderPerformanceSettings(settings) {
  runtime.settings = settings;
  localStorage.setItem('minimax-active-generation-engine', settings.generation_engine);
  generationVideoPicker.render();
  updateCompiledState();
  sendCloneState();
  qs('.performance-engine').value = isNode() ? 'node' : settings.generation_engine;
  qs('.performance-cloud-clone-reference').value = settings.cloud_clone_reference_type || 'source';
  qs('.performance-reference-model').value = settings.workbench_reference_model || 'fl2va';
  qs(".performance-acceleration").value = settings.acceleration_mode;
  renderRuntimeCompatibility();
  qs(".performance-default-steps").value = String(settings.default_steps);
  qs(".performance-nsfw-profile").value = settings.nsfw_profile;
  setToggleState(qs(".performance-free-cache"), settings.free_gpu_cache_after_task);
  setToggleState(qs(".performance-nsfw"), settings.nsfw_enabled);
  qs('.performance-nsfw-profile').closest('.setting').hidden = !settings.nsfw_enabled;
  if (!videoWorkflowUI?.selected() && !runtime.config) qs(".steps-input").value = settings.default_steps;
  qs(".performance-settings-state").textContent = isNode() ? '节点模式 · 性能配置请在节点主机调整' : isCloud() ? '云端模式 · 本地推理参数已停用' : "已保存";
  qs(".engine-settings-state").textContent = isNode() ? '算力节点' : isPlatform() ? '平台云端' : isCloud() ? '个人优云' : '本地';
  renderSettingsMode();
  renderEngineControls();
  for (const selector of ['.performance-reference-model','.performance-acceleration','.performance-default-steps','.performance-default-steps-preset',
    '.performance-nsfw-profile','.performance-free-cache','.performance-nsfw']) {
    qs(selector).disabled = isNode();
  }
  updateCloudPointBadges();
  renderGeneralSettings(settings);
  syncPlatformShell();
  if (isPlatform() && !runtime.platformPricing) loadPlatformPricing().catch(() => {});
}

function renderGeneralSettings(settings) {
  setToggleState(qs(".window-f11"), settings.f11_fullscreen_enabled);
  setToggleState(qs(".appearance-reduce-motion"), settings.reduce_motion);
  qs(".window-close-behavior").value = settings.close_behavior;
  root.classList.toggle("reduce-motion", Boolean(settings.reduce_motion));
}

async function loadPerformanceSettings() {
  try {
    const previousSource = `${isNode()}:${API}`;
    let settings = await invoke("get_panel_settings");
    if (!window.MinimaxBrowser) await computePool.restore(settings.compute_nodes, settings.compute_node_address, settings.compute_nodes_configured);
    if (!window.MinimaxCloudPortal && !(window.MinimaxLan?.native_client&&!connectedLan())) {
      try {
        const policy = await invoke('workflow_center', {request:{action:'hardware_policy',desktop:!window.MinimaxBrowser}});
        videoWorkflowUI?.setPolicy(policy);
        settings = await invoke('get_panel_settings');
      } catch (error) { console.warn('Hardware acceleration policy unavailable', error); }
    }
    if (!window.MinimaxBrowser) {
      if (settings.compute_node_enabled == null) {
        // 首次升级迁移旧缓存；以后以磁盘配置为准，离线也不改变用户选择。
        const enabled = nodeEnabled && settings.generation_engine === 'local';
        settings = await invoke('set_generation_engine', {engine:settings.generation_engine,nodeEnabled:enabled,nodeAddress:savedNodeAddress() || null});
      }
      nodeEnabled = (settings.compute_node_enabled ?? nodeEnabled) && settings.generation_engine === 'local';
      const address = settings.compute_node_address || savedNodeAddress();
      API = nodeEnabled ? normalizeNodeAddress(address) : LOCAL_API;
      localStorage.setItem(NODE_MODE_KEY, String(nodeEnabled));
      if (address) localStorage.setItem(NODE_STORAGE_KEY, normalizeNodeAddress(address));
      qs('.compute-node-address').value = address;
      qs('.compute-node-state').textContent = address ? `${nodeEnabled ? '使用中' : '已保存'} · ${address}` : '尚未配置';
    }
    renderPerformanceSettings(settings);
    renderServiceAddress();
    if (previousSource !== `${isNode()}:${API}`) {
      runtime.overviewGeneration += 1;
      runtime.resources = null;
      refreshOverview({force:true}).catch(() => {});
    }
  } catch (error) {
    qs(".performance-settings-state").textContent = "读取失败";
  }
}

async function savePerformanceSetting(control, command, args) {
  const accelerationChanged = command === 'set_acceleration_mode' && args.mode !== runtime.settings?.acceleration_mode;
  control.disabled = true;
  const state = control.classList.contains('performance-cloud-clone-reference')
    ? qs('.engine-settings-state') : qs('.performance-settings-state');
  state.textContent = '保存中';
  try {
    renderPerformanceSettings(await invoke(command, args));
    if (command === 'set_nsfw_enabled') window.dispatchEvent(new Event('workflow-center-changed'));
    if (command === 'set_default_steps' && !qs('.steps-input').disabled) {
      qs('.steps-input').value = runtime.settings.default_steps;
      saveDraft();
      updateSpecs();
    }
    if (accelerationChanged && window.MinimaxBrowser?.serviceControl) {
      await refreshOverview();
      const progress=runtime.apiStatus?.backend_start?.message||'正在应用生成配置';
      state.textContent=runtime.apiStatus?.backend_start?.restarting
        ? progress.includes('已保存')?progress:'加速方案已保存，'+progress : runtime.serviceStatus?.manually_stopped
          ? '方案已保存，启动生成服务后生效' : '加速方案已保存，生成服务正在应用配置';
      return;
    }
    if (accelerationChanged && !isNode() && runtime.serviceStatus?.running) {
      runtime.serviceCommandError = '';
      runtime.overviewGeneration += 1;
      const pending = {state:'restarting',restarting:true,message:'加速方案已保存，正在请求重启 ComfyUI'};
      renderOverview(runtime.serviceStatus, {...runtime.apiStatus,backend_start:pending}, runtime.resources);
      try {
        const result = await invoke('request_comfy_restart');
        renderOverview(runtime.serviceStatus, {...runtime.apiStatus,ready:false,backend_start:result.backend_start}, runtime.resources);
        state.textContent = result.message;
      } catch (error) {
        state.textContent = `方案已保存，自动重启失败：${error.message || error}`;
        runtime.serviceCommandError = state.textContent;
        qs('.hero-status p').textContent = state.textContent;
      }
      await loadConfig();
      if (runtime.config?.acceleration_mode && runtime.config.acceleration_mode !== runtime.settings.acceleration_mode) {
        state.textContent = '方案已保存但未生效：服务配置被环境变量覆盖';
        runtime.serviceCommandError = state.textContent;
      }
      return;
    }
    if (control.classList.contains('performance-cloud-clone-reference')) state.textContent = '已保存';
    if (runtime.serviceStatus?.running && !isCloud()) {
      try {
        await loadConfig();
        state.textContent = runtime.config?.acceleration_mode
          ? (runtime.config.acceleration_mode === runtime.settings.acceleration_mode ? '已保存' : '已保存但未生效：服务配置被环境变量覆盖')
          : '已保存，暂无法读取服务实际配置';
      } catch {
        state.textContent = '已保存，暂无法读取服务实际配置';
      }
    }
  } catch (error) {
    await loadPerformanceSettings();
    state.textContent = `保存失败：${error.message || error}`;
  } finally {
    control.disabled = false;
  }
}

function bindPerformanceSettings() {
  const engine = qs('.performance-engine');
  engine.addEventListener('change', async () => {
    const selected = engine.value;
    const previous = nodeEnabled && runtime.settings?.generation_engine === 'local' ? 'node' : runtime.settings?.generation_engine;
    if (selected === 'node') {
      engine.value = previous;
      openComputeNodeDialog();
      return;
    }
    renderSettingsMode();
    engine.disabled = true;
    try {
      await setRunMode(selected === 'platform_h3' ? 'cloud' : selected === 'compshare_h3' ? 'personal' : 'local');
    } catch (error) {
      engine.value = previous;
      renderSettingsMode();
      qs('.engine-settings-state').textContent = String(error);
      qs('.performance-settings-state').textContent = String(error);
    } finally { engine.disabled = false; }
  });
  const acceleration = qs(".performance-acceleration");
  const referenceModel = qs(".performance-reference-model");
  const cloudCloneReference = qs(".performance-cloud-clone-reference");
  const steps = qs(".performance-default-steps");
  const stepPresets = qs(".performance-default-steps-preset");
  const freeCache = qs(".performance-free-cache");
  const nsfw = qs(".performance-nsfw");
  const profile = qs(".performance-nsfw-profile");
  acceleration.addEventListener("change", () => savePerformanceSetting(acceleration, "set_acceleration_mode", { mode: acceleration.value }));
  referenceModel.addEventListener("change", () => savePerformanceSetting(referenceModel, "set_workbench_reference_model", { model: referenceModel.value }));
  cloudCloneReference.addEventListener("change", () => savePerformanceSetting(cloudCloneReference, "set_cloud_clone_reference_type", { referenceType: cloudCloneReference.value }));
  steps.addEventListener("change", () => {
    if (!steps.checkValidity()) {
      qs('.performance-settings-state').textContent = '请输入不小于 4 的整数步数';
      steps.reportValidity();
      return;
    }
    const saving = savePerformanceSetting(steps, "set_default_steps", { steps: Number(steps.value) });
    stepPresets.disabled = true;
    saving.finally(() => { stepPresets.disabled = steps.disabled; });
  });
  stepPresets.addEventListener("change", () => {
    steps.value = stepPresets.value;
    stepPresets.value = '';
    steps.dispatchEvent(new Event('change'));
  });
  freeCache.addEventListener("click", () => savePerformanceSetting(freeCache, "set_free_gpu_cache_after_task", { enabled: freeCache.classList.contains("off") }));
  nsfw.addEventListener("click", () => savePerformanceSetting(nsfw, "set_nsfw_enabled", { enabled: nsfw.classList.contains("off") }));
  profile.addEventListener("change", () => savePerformanceSetting(profile, "set_nsfw_profile", { profile: profile.value }));
}

async function saveGeneralSetting(control, command, args) {
  control.disabled = true;
  try {
    renderPerformanceSettings(await invoke(command, args));
  } catch (error) {
    await loadPerformanceSettings();
    qs(".performance-settings-state").textContent = `保存失败：${error.message || error}`;
  } finally {
    control.disabled = false;
  }
}

async function loadStorageSettings() {
  try {
    renderInstallDirectory(await invoke("install_directory_status"));
  } catch (error) {
    qs(".install-directory-state").textContent = `识别失败：${error.message || error}`;
  }
  try {
    const [paths, cache, settings] = await Promise.all([invoke("storage_paths"), invoke("reference_image_cache_status"), invoke("get_panel_settings")]);
    qs(".storage-output-path").textContent = paths.output;
    qs(".storage-database-path").textContent = paths.database;
    renderDownloadSettings(settings);
    const stale = cache.buckets?.find((bucket) => bucket.id === "h3-refs-stale");
    const copy = qs(".storage-clear-refs").parentElement.querySelector("small");
    if (stale && copy) copy.textContent = `${stale.file_count} 个未引用文件，可释放 ${formatBytes(stale.size_bytes)}`;
    qs('[data-setting-pane="storage"] .settings-pane-head .subtitle').textContent = "已读取存储状态";
  } catch (error) {
    qs('[data-setting-pane="storage"] .settings-pane-head .subtitle').textContent = "读取失败";
  }
}

function renderInstallDirectory(status) {
  qs(".install-directory-input").value = status.path || "";
  qs(".install-directory-state").textContent = status.path
    ? status.source === "manual" ? "手动绑定" : "自动识别"
    : "未找到安装目录";
}

function renderDownloadSettings(settings) {
  runtime.settings = settings;
  qs(".storage-download-mode").value = settings.download_mode;
  const quick = settings.download_mode === "quick";
  qs(".storage-download-directory-setting").hidden = !quick;
  qs(".storage-download-directory").textContent = settings.download_directory || "尚未选择目录";
}

function showInstallCandidates(paths) {
  const select = qs(".install-directory-candidates");
  select.replaceChildren(...paths.map((path) => {
    const option = document.createElement("option");
    option.value = path;
    option.textContent = path;
    return option;
  }));
  select.hidden = paths.length < 2;
  if (paths.length > 1) qs(".install-directory-state").textContent = `找到 ${paths.length} 个安装目录`;
}

async function applyInstallDirectory(path) {
  const state = qs(".install-directory-state");
  state.textContent = "正在绑定";
  const previous = await invoke("install_directory_status");
  const status = await invoke("bind_install_directory", { path });
  showInstallCandidates([]);
  renderInstallDirectory(status);
  if (previous.path?.toLowerCase() !== status.path?.toLowerCase()) {
    runtime.taskSignature = "";
    runtime.worksSignature = "";
    runtime.worksLoadedAt = 0;
    runtime.tasksLoadedAt = 0;
    runtime.config = null;
    runtime.currentJob = "";
    runtime.selectedWork = null;
    runtime.activeJobIds.clear();
    localStorage.removeItem("minimax-current-job");
  }
  await Promise.all([loadStorageSettings(), loadPerformanceSettings(), refreshOverview()]);
}

async function inspectInstallDirectory(path) {
  const candidates = await invoke("inspect_install_directory", { path });
  if (!candidates.length) throw new Error("未找到有效的 MiniMax 安装目录");
  showInstallCandidates(candidates);
  if (candidates.length === 1) await applyInstallDirectory(candidates[0]);
}

function bindInstallDirectorySettings() {
  const input = qs(".install-directory-input");
  const select = qs(".install-directory-candidates");
  const state = qs(".install-directory-state");
  const pick = qs(".install-directory-pick");
  const apply = qs(".install-directory-apply");
  const detect = qs(".install-directory-detect");
  const run = async (button, action) => {
    button.disabled = true;
    try { await action(); }
    catch (error) { state.textContent = `绑定失败：${error.message || error}`; }
    finally { button.disabled = false; }
  };
  input.addEventListener("input", () => { select.hidden = true; });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); apply.click(); }
  });
  pick.addEventListener("click", () => run(pick, async () => {
    const path = await invoke("pick_install_directory");
    if (path) { input.value = path; await inspectInstallDirectory(path); }
  }));
  apply.addEventListener("click", () => run(apply, async () => {
    if (!select.hidden && select.value) await applyInstallDirectory(select.value);
    else await inspectInstallDirectory(input.value.trim());
  }));
  detect.addEventListener("click", () => run(detect, async () => {
    const candidates = await invoke("detect_install_directories");
    if (!candidates.length) throw new Error("未找到有效的 MiniMax 安装目录");
    showInstallCandidates(candidates);
    if (candidates.length === 1) await applyInstallDirectory(candidates[0]);
  }));
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  return `${(value / 1024 ** 3).toFixed(2)} GB`;
}

function bindRemainingSettings() {
  bindInstallDirectorySettings();
  const auxState = qs('.aux-runtime-state');
  window.__TAURI__.event?.listen('aux-runtime-progress', event => {
    if (event.payload.phase === 'manifest') { auxState.textContent = '正在获取下载清单'; return; }
    if (event.payload.phase === 'installing') { auxState.textContent = '正在安装'; return; }
    const {index, total, downloaded, size} = event.payload;
    auxState.textContent = `下载 ${index}/${total}：${Math.min(100, Math.floor(downloaded / size * 100))}%`;
  });
  const refreshAux = () => invoke('aux_runtime_available').then(ready => { auxState.textContent = ready ? '已安装' : '未安装'; });
  refreshAux().catch(() => { auxState.textContent = '检查失败'; });
  qs('.aux-runtime-install').addEventListener('click', async event => {
    const button = event.currentTarget; button.disabled = true;
    try { if (await ensureAuxRuntime()) await refreshAux(); }
    catch (error) { auxState.textContent = String(error); }
    finally { button.disabled = false; }
  });
  const closeBehavior = qs(".window-close-behavior");
  const f11 = qs(".window-f11");
  const reduceMotion = qs(".appearance-reduce-motion");
  closeBehavior.addEventListener("change", () => saveGeneralSetting(closeBehavior, "set_close_behavior", { behavior: closeBehavior.value }));
  f11.addEventListener("click", () => saveGeneralSetting(f11, "set_f11_fullscreen_enabled", { enabled: f11.classList.contains("off") }));
  reduceMotion.addEventListener("click", () => saveGeneralSetting(reduceMotion, "set_reduce_motion", { enabled: reduceMotion.classList.contains("off") }));

  let copyAddressTimer;
  qs(".service-copy-address").addEventListener("click", async () => {
    const status=qs('.service-copy-status');
    try { await navigator.clipboard.writeText(qs('.service-api-address').value); status.textContent='已复制'; }
    catch { status.textContent='复制失败'; }
    clearTimeout(copyAddressTimer);copyAddressTimer=setTimeout(()=>{status.textContent='';},3000);
  });
  qs(".settings-stop-service").addEventListener("click", () => runServiceCommand("stop_service"));
  qs(".settings-restart-service").addEventListener("click", () => runServiceCommand("restart_service"));
  qs(".settings-diagnose-service").addEventListener("click", () => refreshOverview({force:true}));
  qs(".settings-open-canvas").addEventListener("click", () => invoke("open_canvas").catch((error) => { qs(".settings-service-state").textContent = String(error); }));
  qs(".settings-view-addresses").addEventListener("click", async () => {
    const addresses = isNode() ? [API] : await invoke("copyable_addresses");
    window.alert(addresses.join("\n"));
  });

  qs(".storage-open-output").addEventListener("click", () => isNode() ? showPage('works') : invoke("open_generated_directory"));
  qs(".storage-download-mode").addEventListener("change", async (event) => {
    renderDownloadSettings(await invoke("set_download_mode", { mode: event.currentTarget.value }));
  });
  qs(".storage-pick-download-directory").addEventListener("click", async () => {
    renderDownloadSettings(await invoke("pick_download_directory"));
  });
  qs(".storage-open-data").addEventListener("click", () => invoke("open_data_directory"));
  qs(".storage-clear-refs").addEventListener("click", async () => {
    if (!window.confirm("仅删除没有被作品或任务引用的参考图片，是否继续？")) return;
    await invoke("clear_reference_image_cache");
    await loadStorageSettings();
  });
  qs(".storage-free-backend").addEventListener("click", () => (isNode() ? api('/api/comfy/free',{method:'POST'}) : invoke("free_backend_cache")).then(refreshOverview));
  intercept(qs(".about-open-log"), () => invoke("open_service_log"));
  qs(".about-contact-copy").addEventListener("click", async (event) => {
    const feedback = event.currentTarget.querySelector("span");
    try {
      await navigator.clipboard.writeText(qs(".about-contact a").textContent.trim());
      feedback.textContent = "已复制";
    } catch {
      feedback.textContent = "复制失败";
    }
  });

  document.addEventListener("keydown", async (event) => {
    if (event.key !== "F11" || !runtime.settings?.f11_fullscreen_enabled) return;
    event.preventDefault();
    const appWindow = window.__TAURI__.window.getCurrentWindow();
    await appWindow.setFullscreen(!(await appWindow.isFullscreen()));
  });
}

const ASSISTANT_STORAGE_KEY = "minimax-assistant-provider";
function openComputeNodeDialog() {
  if (qs('.compute-node-dialog').open) return;
  computePoolUI.open();
}
function bindComputeNodeSettings() {
  computePoolUI = bindComputePool(root,computePool,{activate:base=>setRunMode('node',base)});
  qs('.compute-node-manage').addEventListener('click',openComputeNodeDialog);
}
function updateCloudPointBadges(label) {
  qsa('.cloud-points').forEach(badge => { badge.hidden = qs('.platform-run-switch').hidden || !isCloud(); if (label) { badge.textContent = label; badge.title = label; } });
  qs('.clone-center-frame')?.contentWindow?.postMessage({type:'cloud-h3-balance',visible:isCloud(),
    label:qs('.cloud-points')?.textContent || '优云智算积分 --'}, '*');
}
async function refreshCloudBalance(force = false) {
  if (!isCloud() && !force) return;
  updateCloudPointBadges();
  try {
    const points = isPlatform() ? await platformApi.balance() : await invoke('cloud_h3_balance');
    updateCloudPointBadges(`积分 ${Number(points.available_points).toLocaleString()}`);
    qs('.cloud-h3-state').textContent = `可用 ${points.available_points} · 预占 ${points.reserved_points}`;
  } catch (error) {
    updateCloudPointBadges('优云智算积分读取失败');
    qs('.cloud-h3-state').textContent = String(error);
  }
}

function bindCloudSettings() {
  const input = qs('.cloud-h3-key');
  const status = qs('.cloud-h3-state');
  invoke('cloud_h3_configured').then(configured => { status.textContent = configured ? '已配置，密钥已加密保存' : '尚未配置'; });
  qs('.cloud-h3-save').addEventListener('click', async () => {
    const button = qs('.cloud-h3-save'); button.disabled = true;
    try {
      const configured = await invoke('cloud_h3_save_key', {key:input.value});
      input.value = '';
      status.textContent = configured ? '已保存，可在生成引擎中选择优云智算 H3' : '密钥已清除';
      if (!configured && runtime.settings?.generation_engine === 'compshare_h3') renderPerformanceSettings(await invoke('set_generation_engine', {engine:'local'}));
      if (configured) await refreshCloudBalance(true);
    } catch (error) { status.textContent = String(error); }
    finally { button.disabled = false; }
  });
  qs('.cloud-h3-refresh').addEventListener('click', () => refreshCloudBalance(true));
}
let companionProviders = [];
let renderCompanionProviders = () => {};
const COMPANION_DEFAULT_API = 'minimax-companion-assistant-default';
function withCompanionProviders(configured) {
  if(connectedLan())return configured;
  const preferredId = localStorage.getItem(COMPANION_DEFAULT_API);
  const preferred = companionProviders.find(item => item.id === preferredId && item.enabled !== false);
  return preferred
    ? [preferred, ...configured, ...companionProviders.filter(item => item.id !== preferredId)]
    : [...configured, ...companionProviders];
}
async function refreshCompanions() {
  if (window.MinimaxCloudPortal || (window.MinimaxBrowser && !window.MinimaxBrowser.canManage)) return;
  try {
    const state = await invoke('companion_integration');
    companionProviders = state.providers;
    renderCompanionProviders();
    updateCompiledState();
  } catch (error) {
    const status = qs('.assistant-global-state');
    if (status) status.title = String(error);
  }
}

const PROVIDERS_KEY = 'minimax-assistant-providers';
const PROVIDER_CARD_ORDER_KEY = 'minimax-assistant-provider-card-order';
function savedProviders() {
  const managed=connectedLan()?lanAssistantProviders(LOCAL_API):null;
  if(managed)return managed;
  try {
    const list = JSON.parse(localStorage.getItem(PROVIDERS_KEY) || 'null');
    if (Array.isArray(list)) return list;
    const legacy = JSON.parse(localStorage.getItem(ASSISTANT_STORAGE_KEY) || 'null');
    return legacy ? [{...legacy,id:legacy.id || 'legacy'}] : [];
  } catch { return []; }
}
async function persistAssistantProviders(providers = savedProviders()) {
  if(connectedLan())return providers;
  // 新配置目录没有本地助手时，启动同步不能清空主机已有共享配置。
  if (arguments.length === 0 && !providers.length) return providers;
  if (window.MinimaxBrowser?.canManage === false) return providers;
  if (window.MinimaxBrowser && arguments.length === 0) return providers;
  if (window.MinimaxBrowser) return invoke('save_assistant_providers', {providers});
  let migrated = false;
  const safe = [];
  for (const provider of providers) {
    let encryptedKey = provider.encryptedKey || '';
    if (!encryptedKey && provider.apiKey) {
      encryptedKey = await invoke('protect_assistant_key', {key:provider.apiKey});
      migrated = true;
    }
    const {apiKey, ...rest} = provider;
    safe.push({...rest, encryptedKey});
  }
  if (migrated) {
    localStorage.setItem(PROVIDERS_KEY, JSON.stringify(safe));
    if (safe[0]) localStorage.setItem(ASSISTANT_STORAGE_KEY, JSON.stringify(safe[0]));
  }
  await invoke('save_assistant_providers', {providers:safe});
  return safe;
}
function assistantElements() {
  const card = qs(".provider-card");
  return {
    card,
    name: card?.querySelector(".provider-config-name"),
    baseUrl: card?.querySelector(".provider-base-url"),
    apiKey: card?.querySelector(".provider-api-key"),
    apiType: card?.querySelector(".api-type"),
    autoModels: card?.querySelector(".auto-models"),
    state: card?.querySelector(".provider-state"),
    preview: card?.querySelector(".url-preview"),
    models: card?.querySelector(".model-options"),
    defaultModel: card?.querySelector(".provider-default-model"),
    toggle: card?.querySelector(".toggle"),
    collapse: card?.querySelector(".provider-collapse"),
  };
}

function setAssistantCardCollapsed() {
  const els = assistantElements();
  els.card.classList.remove('collapsed');
  els.collapse.textContent = '关闭';
  els.collapse.setAttribute('aria-label', '关闭 API 配置');
}

function renderAssistantModels(modelIds, selected = "") {
  const els = assistantElements();
  els.models.innerHTML = "";
  els.defaultModel.innerHTML = "";
  if (!modelIds.length) {
    els.models.innerHTML = '<span class="subtitle">接口未返回可用模型</span>';
    els.defaultModel.add(new Option("未选择模型", ""));
    return;
  }
  for (const id of modelIds) {
    const label = document.createElement("label");
    label.className = "model-option";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = true;
    checkbox.value = id;
    label.append(checkbox, document.createTextNode(id));
    els.models.append(label);
    els.defaultModel.add(new Option(id, id));
  }
  els.defaultModel.value = preferredAssistantModel(modelIds,els.baseUrl.value,els.autoModels.checked?'':selected);
}

async function runAssistantRequest(command, button) {
  const els = assistantElements();
  const request = { baseUrl: els.baseUrl.value, apiKey: els.apiKey.value, providerId: els.card.dataset.providerId };
  button.disabled = true;
  const original = button.textContent;
  button.textContent = command === "fetch_assistant_models" ? "获取中..." : "测试中...";
  els.state.textContent = "正在连接接口";
  try {
    const result = await invoke(command, { request });
    if (els.baseUrl.value !== request.baseUrl || els.apiKey.value !== request.apiKey) throw new Error('请求期间接口配置已改变，请重新操作');
    els.baseUrl.value = result.normalizedBaseUrl;
    els.preview.textContent = `${result.normalizedBaseUrl}/models`;
    renderAssistantModels(result.models, els.defaultModel.value);
    els.state.textContent = result.models.length ? `已获取 ${result.models.length} 个模型` : result.message;
    return result;
  } catch (error) {
    els.state.textContent = String(error);
    throw error;
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

function bindAssistantSettings() {
  const els = assistantElements();
  if (!els.card) return;
  const masterToggle = qs('.assistant-master-toggle');
  const toggleState = qs('.assistant-toggle-state');
  const renderMasterToggle = () => {
    masterToggle.classList.toggle('off', !assistantSettings.enabled);
    masterToggle.setAttribute('aria-checked', String(assistantSettings.enabled));
    toggleState.textContent = assistantSettings.enabled ? '已开启 · 设置自动保存' : '已关闭 · 直接使用填写的提示词，设置自动保存';
    updateAssistantMode();
    if(connectedLan()){masterToggle.disabled=true;toggleState.textContent='使用服务器配置，本地不可选';}
  };
  assistantSettings.ready = invoke('get_assistant_settings').then(settings => {
    if (typeof settings.enabled !== 'boolean') throw new Error('AI 助手开关状态无效');
    assistantSettings.enabled = settings.enabled;
    renderMasterToggle(); updateCompiledState();
  }).catch(error => {
    assistantSettings.error = `读取 AI 助手开关失败：${error}`;
    toggleState.textContent = assistantSettings.error;
  }).finally(() => { masterToggle.disabled = false; });
  masterToggle.addEventListener('click', () => {
    const enabled = !assistantSettings.enabled;
    masterToggle.disabled = true;
    toggleState.textContent = '保存中…';
    assistantSettings.ready = invoke('set_assistant_enabled', {enabled}).then(settings => {
      if (settings.enabled !== enabled) throw new Error('返回的 AI 助手开关状态不一致');
      assistantSettings.enabled = enabled; assistantSettings.error = null;
      compileState.fingerprint = ''; compileState.plan = null;
      qs('.compiled-prompt').value = '';
      renderMasterToggle(); updateCompiledState(); saveDraft();
    }).catch(error => {
      renderMasterToggle();
      toggleState.textContent = `保存失败，开关未更改：${error}`;
    }).finally(() => { masterToggle.disabled = false; });
  });
  let activeId = '';
  const apiProviders = () => savedProviders().filter(item => item?.baseUrl !== 'local://assistant');
  const openChat = bindAssistantChat(root, invoke, () => {
    const local = activeLocalAssistant(savedProviders());
    return local ? [local] : withCompanionProviders(apiProviders());
  }, () => assetPicker?.referenceMenu.entries() || []);
  const picker = qs('.provider-picker');
  const apiDescription = qs('#workbench-assistant-apis .provider-toolbar .subtitle');
  const apiDescriptionDefault = apiDescription.textContent;
  const updateAssistantMode = () => {
    const local = Boolean(activeLocalAssistant(savedProviders()));
    apiDescription.textContent = connectedLan() ? '使用服务器配置的 AI 助手，本地不可选；提示词优化由服务器分配给算力节点。' : local ? '本地模型已开启，可点击“测试 API”测试当前本地模型；关闭后可使用 API 配置。' : apiDescriptionDefault;
    qs('.test-api-chat').disabled = false;
    qs('.add-provider').disabled = local;
    qs('.assistant-global-state').textContent = connectedLan() ? '服务器助手' : !assistantSettings.enabled ? '已关闭'
      : local ? '本地模型' : enabledPromptProviders().length ? 'API 模式' : '未配置';
    return local;
  };
  const updateChoices = () => {
    const local = updateAssistantMode();
    const configured = apiProviders();
    const providers = [...configured, ...companionProviders];
    const cardOrder = JSON.parse(localStorage.getItem(PROVIDER_CARD_ORDER_KEY) || '[]');
    const positions = new Map(cardOrder.map((id, index) => [id, index]));
    providers.sort((left, right) =>
      (positions.get(left.id) ?? positions.size) - (positions.get(right.id) ?? positions.size));
    picker.replaceChildren();
    if (!providers.length) {
      const empty = document.createElement('div');
      empty.className = 'provider-picker-empty';
      empty.textContent = '尚未添加 API 配置';
      picker.append(empty);
      return;
    }
    const defaultId = withCompanionProviders(configured).find(item => item.enabled !== false)?.id;
    for (const item of providers) {
      const shared = item.id.startsWith('video_studio_');
      const isDefault = !local && item.id === defaultId;
      const models = item.models?.length ? item.models : [item.defaultModel].filter(Boolean);
      const card = document.createElement('article');
      card.className = 'provider-choice-card generation-api-profile-card' + (isDefault ? ' active' : '');
      card.dataset.apiCard = [item.name, item.baseUrl, ...models].join(' ').toLocaleLowerCase();
      card.tabIndex = 0;
      card.setAttribute('role', 'button');
      card.setAttribute('aria-label', (item.name || 'AI 助手') + '，设为默认 API');
      card.setAttribute('aria-pressed', String(isDefault));
      const name = document.createElement('strong');
      name.className = 'provider-choice-name';
      name.textContent = item.name || '未命名接口';
      const status = document.createElement('span');
      status.className = 'provider-choice-status';
      const availability = item.enabled === false ? '已停用' : local ? '本地模型运行中' : isDefault ? '当前默认' : '已配置';
      status.textContent = shared ? availability + ' · 导演台共享' : availability;
      const address = document.createElement('span');
      address.className = 'generation-api-card-address';
      address.textContent = item.baseUrl || '';
      const model = createApiCardModel(item.defaultModel || models[0]);
      const edit = shared || connectedLan() ? undefined : () => {
        displayProvider(item);
        updatePreview();
        setAssistantCardCollapsed(false);
        if (!qs('.provider-dialog').open) qs('.provider-dialog').showModal();
        els.name.focus();
      };
      bindApiCard(card, async () => {
        if (local || item.enabled === false || isDefault) return;
        try {
          if (shared) {
            localStorage.setItem(COMPANION_DEFAULT_API, item.id);
          } else {
            const ordered = [item, ...savedProviders().filter(row => row.id !== item.id)];
            const persisted = await persistAssistantProviders(ordered);
            localStorage.setItem(PROVIDER_CARD_ORDER_KEY, JSON.stringify(providers.map(row => row.id)));
            localStorage.setItem(PROVIDERS_KEY, JSON.stringify(persisted));
            localStorage.removeItem(COMPANION_DEFAULT_API);
          }
          compileState.fingerprint = '';
          updateChoices();
          updateCompiledState();
        } catch (error) { notifyError(error); }
      }, edit);
      card.append(name, status, address, model);
      if (edit) {
        const actions = document.createElement('div');
        actions.className = 'api-card-actions';
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'secondary';
        button.setAttribute('aria-label', '编辑 ' + name.textContent);
        button.title = '编辑配置';
        button.textContent = '✎';
        button.onclick = edit;
        actions.append(button);
        card.append(actions);
      }
      picker.append(card);
    }
  };
  window.addEventListener('lan-assistant-state',()=>{renderMasterToggle();updateChoices();});
  bindLocalAssistant(root, invoke, {
    navigate:group=>showSettingsGroup(group),
    providers:savedProviders,
    test:openChat,
    save:async providers => {
      const saved = await persistAssistantProviders(providers);
      localStorage.setItem(PROVIDERS_KEY, JSON.stringify(saved));
      if (activeLocalAssistant(saved)) {
        for (const dialog of [qs('.provider-dialog'), qs('.assistant-chat-dialog')]) if (dialog.open) dialog.close();
      }
      updateChoices();
      updateCompiledState();
    },
  });
  const displayProvider = saved => {
  activeId = saved?.id || crypto.randomUUID();
  els.card.dataset.providerId = saved?.id || '';
  els.apiKey.placeholder = window.MinimaxBrowser && saved?.hasKey ? '已保存，留空保留原 Key' : '请输入 API Key';
  els.apiKey.value = '';
  if (saved) {
    els.name.value = saved.name || "";
    els.baseUrl.value = saved.baseUrl || "";
    els.apiType.value = saved.apiType === 'OpenAI Responses API' ? saved.apiType : 'OpenAI Chat Completions API';
    qs('.provider-preset').value = saved.preset || '0';
    els.autoModels.checked = saved.autoModels !== false;
    els.toggle.classList.toggle("off", saved.enabled === false);
    els.providerEnabled = saved.enabled !== false;
    renderAssistantModels(saved.models || [], saved.defaultModel || "");
    if (!window.MinimaxBrowser && saved.encryptedKey) invoke('unprotect_assistant_key', {encrypted:saved.encryptedKey}).then(key => { if (activeId === saved.id && !els.apiKey.value) els.apiKey.value = key; }).catch(error => { els.state.textContent = String(error); });
    else els.apiKey.value = saved.apiKey || '';
    els.state.textContent = window.MinimaxBrowser ? "已加载服务器配置，已有 Key 不回传" : "已加载本机配置";
    qs(".provider-name").textContent = saved.name || "AI 接口";
    setAssistantCardCollapsed(true);
  } else {
    els.name.value = ''; els.baseUrl.value = ''; els.apiType.value = 'OpenAI Chat Completions API'; qs('.provider-preset').value = '0'; els.autoModels.checked = true;
    els.toggle.classList.remove('off'); renderAssistantModels([]);
    els.state.textContent = '请填写并保存 API 配置'; qs('.provider-name').textContent = '新接口';
    setAssistantCardCollapsed(false);
  }
  updateChoices();
  };
  const presetSelect = qs('.provider-preset');
  ASSISTANT_PRESETS.forEach((preset,index) => {if(!window.MinimaxCloudPortal||!preset.url.startsWith('http://'))presetSelect.add(new Option(preset.name,String(index)))});
  presetSelect.addEventListener('change', () => {
    const preset = ASSISTANT_PRESETS[Number(presetSelect.value)];
    els.baseUrl.value = preset.url;
    els.name.value = preset.name;
    els.apiType.value = preset.apiType || 'OpenAI Chat Completions API';
    els.autoModels.checked = true;
    renderAssistantModels(preset.model ? [preset.model] : []);
    updatePreview();
  });
  renderCompanionProviders = updateChoices;
  displayProvider(apiProviders()[0]);
  persistAssistantProviders().catch(error => { els.state.textContent = `共享 AI 助手配置失败：${error}`; });
  const updatePreview = () => {
    try {
      const value = normalizedAssistantUrl(els.baseUrl.value);
      const endpoint = els.apiType.value === 'OpenAI Responses API' ? 'responses' : 'chat/completions';
      els.preview.textContent = value ? `${value}/${endpoint}` : '请输入服务地址';
    } catch (error) { els.preview.textContent = error.message; }
  };
  els.baseUrl.addEventListener('input', updatePreview);
  els.baseUrl.addEventListener('blur', () => {
    try { els.baseUrl.value = normalizedAssistantUrl(els.baseUrl.value); updatePreview(); }
    catch (error) { els.state.textContent = error.message; }
  });
  els.apiType.addEventListener('change', updatePreview);
  updatePreview();
  els.toggle.addEventListener("click", () => {
    els.providerEnabled = els.toggle.classList.contains("off");
    els.toggle.classList.toggle("off", !els.providerEnabled);
  });
  els.collapse.addEventListener('click', () => qs('.provider-dialog').close());
  qs(".add-provider").addEventListener("click", () => {
    displayProvider(null); updatePreview();
    qs('.provider-dialog').showModal();
    presetSelect.focus();
  });
  qs(".fetch-models").addEventListener("click", () => runAssistantRequest("fetch_assistant_models", qs(".fetch-models")).catch(() => {}));
  let discoveryTimer;
  const discover=()=>{
    clearTimeout(discoveryTimer);
    if(!els.autoModels.checked||els.apiKey.value.trim().length<8||!els.baseUrl.value.trim())return;
    discoveryTimer=setTimeout(()=>{
      if (!activeLocalAssistant(savedProviders())) runAssistantRequest('fetch_assistant_models',qs('.fetch-models')).catch(()=>{});
    },900);
  };
  els.apiKey.addEventListener('input',discover);
  els.defaultModel.addEventListener('change',()=>{els.autoModels.checked=false});
  qs('.add-model').addEventListener('click', () => {
    const id = qs('.manual-model').value.trim();
    if (!id) { els.state.textContent = '请填写模型 ID'; return; }
    const ids = [...els.models.querySelectorAll('input:checked')].map(input => input.value);
    renderAssistantModels([...new Set([...ids,id])], els.defaultModel.value || id);
    els.autoModels.checked = false;
    qs('.manual-model').value = '';
    els.state.textContent = '已添加模型，请保存配置';
  });
  qs('.test-provider').textContent = '测试对话';
  qs('.test-provider').addEventListener('click', () => openChat({id:els.card.dataset.providerId,name:els.name.value,baseUrl:els.baseUrl.value,apiType:els.apiType.value,apiKey:els.apiKey.value,defaultModel:els.defaultModel.value}));
  qs(".save-provider").addEventListener("click", async () => {
    try {
      const savingId = activeId;
      if (!els.baseUrl.value.trim()) { els.state.textContent = "请填写服务地址"; return; }
      const hostname = new URL(normalizedAssistantUrl(els.baseUrl.value)).hostname;
      if (!els.apiKey.value.trim() && !(window.MinimaxBrowser && savedProviders().find(item=>item.id===activeId)?.hasKey) && !['localhost','127.0.0.1','[::1]'].includes(hostname)) {
        els.state.textContent = '请输入 API Key'; return;
      }
      if (qs(".auto-models").checked) {
        try { await runAssistantRequest("fetch_assistant_models", qs(".save-provider")); } catch { return; }
      }
      const models = [...els.models.querySelectorAll('input[type="checkbox"]:checked')].map((input) => input.value);
      if (!models.length) { els.state.textContent = '请获取并选中至少一个模型'; return; }
      const savedProvider = { preset: presetSelect.value, name: els.name.value.trim() || ASSISTANT_PRESETS[Number(presetSelect.value)].name, apiType: els.apiType.value, baseUrl: normalizedAssistantUrl(els.baseUrl.value), autoModels: els.autoModels.checked, enabled: !els.toggle.classList.contains('off'), models, defaultModel: models.includes(els.defaultModel.value) ? els.defaultModel.value : models[0], ...(window.MinimaxBrowser ? {apiKey:els.apiKey.value,serverManaged:true} : {encryptedKey: await invoke('protect_assistant_key', {key:els.apiKey.value})}) };
      if (activeId !== savingId) return;
      savedProvider.id = savingId;
      const list = savedProviders();
      const index = list.findIndex(item => item.id === activeId);
      if (index < 0) list.push(savedProvider); else list[index] = savedProvider;
      const persisted = await persistAssistantProviders(list);
      localStorage.setItem(PROVIDERS_KEY, JSON.stringify(persisted));
      const persistedProvider = persisted.find(item=>item.id===savingId);
      localStorage.setItem(ASSISTANT_STORAGE_KEY, JSON.stringify(persistedProvider));
      if (window.MinimaxBrowser) els.apiKey.value = '';
      updateChoices();
      els.name.value = savedProvider.name;
      els.baseUrl.value = savedProvider.baseUrl;
      qs(".provider-name").textContent = savedProvider.name || "AI 接口";
      els.state.textContent = "配置已保存";
      setAssistantCardCollapsed(true);
      qs('.provider-dialog').close();
    } catch (error) { els.state.textContent = String(error); }
  });
  qs(".delete-provider").addEventListener("click", async () => {
    try {
      const list = savedProviders().filter(item => item.id !== activeId);
      const persisted = await persistAssistantProviders(list);
      localStorage.setItem(PROVIDERS_KEY, JSON.stringify(persisted));
      localStorage.removeItem(ASSISTANT_STORAGE_KEY);
      els.name.value = ""; els.baseUrl.value = ""; els.apiKey.value = "";
      renderAssistantModels([]); updatePreview();
      els.state.textContent = "请填写并保存 API 配置";
      qs(".provider-name").textContent = "未配置接口";
      setAssistantCardCollapsed(false);
      displayProvider(apiProviders()[0]); updatePreview();
      qs('.provider-dialog').close();
    } catch (error) { els.state.textContent = String(error); }
  });
}

qs(".duration-input").addEventListener("input", updateSpecs, true);
qs(".duration-input").addEventListener("input", updateCompiledState, true);
qs(".resolution-select").addEventListener("change", updateSpecs, true);
qs(".resolution-select").addEventListener("change", updateCompiledState, true);
intercept(qs(".generate"), submitGeneration);
intercept(qs(".refresh-tasks"), () => Promise.allSettled([loadTasks(),refreshNodeTaskPreview({force:true})]));
intercept(qs(".clear-failed-tasks"), async () => {
  const button = qs(".clear-failed-tasks");
  const status = qs(".task-cleanup-status");
  button.disabled = true;
  status.hidden = false;
  status.textContent = "正在清理…";
  taskHistoryGeneration += 1;
  try {
    let backendError = '';
    let deletedIds = [];
    if (!isCloud()) {
      try { deletedIds = (await api("/api/job-history/failed", { method: "DELETE" })).deleted_ids || []; }
      catch (error) { backendError = `后端记录清理失败：${error.message || error}`; }
    }
    const removed = new Set(deletedIds.map(id=>`${API}|video|${id}`));
    const removedIds = new Set(deletedIds);
    if (!isPlatform()) {
      for (const key of await remoteArchive.clearAbnormal(API, deletedIds)) { removed.add(key); removedIds.add(key.split('|').at(-1)); }
    }
    for (const row of savedCloudTasks(true).filter(abnormalTask)) {
      saveCloudTask({...row,historyHidden:true});removed.add(`cloud:${row.id}`);removedIds.add(row.id);
    }
    await flushCloudTasks();
    const pendingIds = new Set(visiblePendingTasks().filter(row=>!row.clone&&(!isPlatform()||row.cloud)).map(row=>row.id));
    for (const id of await submissionQueue.clearAbnormal(row=>pendingIds.has(row.id) && abnormalTask(row))) { removed.add(id);removedIds.add(id); }
    runtime.visibleLocalTasks = (runtime.visibleLocalTasks || []).filter(row=>!deletedIds.includes(row.id));
    runtime.taskItems = runtime.taskItems.filter(row=>!deletedIds.includes(row.id));
    if (removedIds.has(runtime.currentJob)) {
      runtime.currentJob = "";
      localStorage.removeItem("minimax-current-job");
    }
    if (removedIds.has(runtime.previewJobId)) {
      setPreview("Minimax H3 导演工作台", "开始创造你的想法");
      qs(".preview").classList.add("is-welcome");
    }
    runtime.tasksLoadedAt = 0;
    runtime.taskSignature = "";
    status.textContent = (removed.size ? `已清理 ${removed.size} 条异常任务` : "没有需要清理的异常任务") + (backendError ? `；${backendError}` : '');
    await loadTasks();
  } catch (error) {
    status.textContent = `清理失败：${error.message}`;
  } finally {
    button.disabled = false;
  }
});
installAssetPicker();
// 分段编辑器构造时同步更新生成按钮，先初始化 API 选择器。
const generationVideoPicker = bindGenerationPicker({
  kind:'video', picker:qs('.video-generation-api'), fields:qs('.video-generation-fields'),
  localFields:[qs('.video-local-fields')], enabled:() => !isNode() && !isCloud() && !window.MinimaxCloudPortal,
  onChange(profile) {
    qs('.video-api-reference').hidden = !profile || !acceptsGenerationReferences(profile);
    syncVideoGenerationButton();
  },
});
installVideoIntervals();
videoSourceEditor=bindVideoSourceEditor({root,
  getSource:()=>assetPicker.mode==='references'?assetPicker.references.find(item=>item.video)||null:null,
  isAdvanced:()=>videoIntervals.enabled,isCloud,isActive:()=>runtime.page==='workbench'&&!qs('.player-modal.open,.prompt-modal.open'),
  onChange:()=>{updateCompiledState();updateSpecs();saveDraft();},onError:notifyError,
  onResult:()=>{if(runtime.previewWork)playTaskInPreview(runtime.previewWork);},
});
videoSourceEditor.sync();
bindDesktopCommands();
bindWorksPagination();
bindInterface();
bindPerformanceSettings();
bindRemainingSettings();
const generationApiSettings = bindGenerationSettings(root, async (path, options) => {
  await ensureLocalEndpoint(false, true);
  return submissionApi(LOCAL_API, path, options);
}, rows => {
  generationVideoPicker.setProfiles(rows);
  qs('.image-studio-frame')?.contentWindow?.postMessage({type:'generation-apis-changed'}, '*');
});
bindAssistantSettings();
void refreshCompanions();
window.addEventListener("focus", refreshCompanions);
const qwenKeySettings = bindQwenKeySettings(root, {baseUrl:()=>LOCAL_API, ensureEndpoint:()=>ensureLocalEndpoint(true,true), startService:()=>runServiceCommand('start_service','启动中')});
const taskRail = qs('.video-task-rail');
const taskViewTrigger = qs('.task-view-trigger');
const taskViews = qs('#videoTaskViews');
const taskViewOptions = [...taskViews.querySelectorAll('[data-task-view-option]')];
const taskViewStorageKey = 'minimax-video-task-view';
function applyTaskView(view) {
  taskRail.dataset.taskView = view;
  taskViewTrigger.querySelector('use').setAttribute('href', `#task-view-${view}`);
  for (const option of taskViewOptions) option.setAttribute('aria-pressed', String(option.dataset.taskViewOption === view));
}
const savedTaskView = localStorage.getItem(taskViewStorageKey);
if (taskViewOptions.some(option => option.dataset.taskViewOption === savedTaskView)) applyTaskView(savedTaskView);
taskViews.addEventListener('beforetoggle', event => {
  if (event.newState !== 'open') return;
  const anchor = taskViewTrigger.getBoundingClientRect();
  taskViews.style.right = `${document.documentElement.clientWidth - anchor.right}px`;
  requestAnimationFrame(() => {
    const below = anchor.bottom + 4;
    const height = taskViews.offsetHeight;
    const top = below + height <= window.innerHeight ? below : anchor.top - height - 4;
    taskViews.style.top = `${Math.max(4, top)}px`;
  });
});
for (const option of taskViewOptions) {
  option.addEventListener('click', () => {
    const view = option.dataset.taskViewOption;
    applyTaskView(view);
    localStorage.setItem(taskViewStorageKey, view);
    taskViews.hidePopover();
    taskViewTrigger.focus();
  });
}
qs('.task-rail-toggle').addEventListener('click', () => {
  taskViews.hidePopover();
  const collapsed = qs('.workbench').classList.toggle('tasks-collapsed');
  const toggle = qs('.task-rail-toggle');
  toggle.setAttribute('aria-expanded', String(!collapsed));
  toggle.title = collapsed ? '展开生成任务' : '收起生成任务';
  qs('#videoTaskBody').inert = collapsed;
});
bindComputeNodeSettings();
bindCloudSettings();
bindWorkViewer();
qs('.preview-copy-error').addEventListener('click',async event=>{
  const button=event.currentTarget;
  try{await navigator.clipboard.writeText(qs('.preview-message').textContent);button.textContent='已复制';}
  catch{button.textContent='请手动选择文字复制';}
});
async function restoreSavedVideoState() {
  try {
    const saved = await invoke('restore_workbench_state');
    remoteArchive.restore(saved);
    for (const [kind,key,id] of [['cloud-tasks',window.MinimaxBrowser ? 'minimax-browser-cloud-h3-tasks' : 'minimax-cloud-h3-tasks','id'],['upscales','minimax-upscale-records','sourceId']]) {
      const disk = saved[kind === 'cloud-tasks' ? 'cloudTasks' : 'upscales'] || [];
      let local = [];
      try { local = JSON.parse(localStorage.getItem(key) || '[]'); } catch {}
      const rows = kind === 'cloud-tasks'
        ? mergeCloudTasks(disk, local)
        : [...new Map([...disk, ...local].filter(item => item?.[id]).map(item => [item[id],item])).values()];
      localStorage.setItem(key, JSON.stringify(rows));
      await invoke('persist_workbench_state', {kind,data:rows});
    }
  } catch (error) { qs('.workbench-subtitle').textContent = `任务状态恢复失败：${error}`; }
}

let imageVideoService = null;
async function prepareImageVideoService() {
  if (window.MinimaxBrowser || isNode()) return;
  qs('.workbench-subtitle').textContent = '正在准备图片导入所需的本地服务…';
  // start_aux_service 会等待 Web API 就绪，不启动模型或提交生成。
  imageVideoService ||= invoke('start_aux_service').finally(() => { imageVideoService = null; });
  const result = await imageVideoService;
  syncLocalEndpoint(result.status, true);
}
async function addImageVideoReferences(ids, source = {}) {
  try {
    if(!Array.isArray(ids)||ids.some(id=>typeof id!=='string'||!/^[a-f0-9]{32}$/.test(id)))throw new Error('来源图片 ID 无效');
    const unique=[...new Set(ids)];
    const checkCapacity=()=>{if(assetPicker.references.filter(item=>!item.video&&!item.audio).length+unique.length>9)throw new Error('视频参考图片最多 9 张，请减少选择或移除已有参考图');};
    checkCapacity();
    const origin = {apiBase:source.apiBase || API, endpointMode:source.endpointMode || (isNode()?'node':'local')};
    const files = await readImageVideoFiles(unique, {
      source:origin,
      endpoint:async () => {
        if (window.MinimaxBrowser) await ensureLocalEndpoint(true);
        else if (!isNode()) syncLocalEndpoint(await invoke('service_endpoint'), true);
        return {apiBase:API,endpointMode:isNode()?'node':'local'};
      },
      prepareLocal:window.MinimaxBrowser ? undefined : prepareImageVideoService,
    });
    checkCapacity();assetPicker.addFiles(files,{mode:'references'});
  } catch (cause) {
    const reason = /[\u3400-\u9fff]/.test(cause.message) ? cause.message : '无法读取来源图片，请确认图片服务已启动且连接正常后重试';
    throw new Error(`图片导入失败：${reason}。当前创作和已有素材已保留，未提交视频生成任务。`, {cause});
  }
}
async function restoreBrowserImageReference() {
  if (!window.MinimaxBrowser) return;
  const imageIds = new URLSearchParams(location.search).getAll('image_id');
  if (!imageIds.length) return;
  await addImageVideoReferences(imageIds);
  assetPicker.setMode('references');showPage('workbench');
  const url = new URL(location.href);url.searchParams.delete('image_id');history.replaceState(null,'',url);
}
// 先读磁盘选择，再决定是否需要本机端点；节点用户不能被本地Python探测挡住启动。
const settingsStartup = loadPerformanceSettings().then(() => ensureLocalEndpoint().catch(() => {})).then(()=>lanSettingsUI.load()).then(restoreSavedVideoState).then(refreshPersonalIdentity);
const taskStartup = settingsStartup.then(loadConfig).then(()=>lanSettingsUI.load()).then(restoreBrowserImageReference)
  .catch(error => {qs('.preflight-state').textContent=cloudErrorText(error);})
  .then(()=>{
    taskStateReady=true;
    if(!runtime.previewJobId&&runtime.currentJob)runtime.previewJobId=runtime.currentJob;
    renderCachedTasks();
    submissionQueue.reconcile([...savedCloudTasks(true),...remoteArchive.rows(true)]).then(()=>submissionQueue.start())
      .catch(error=>{qs('.workbench-subtitle').textContent='后台提交队列暂不可用：'+(error.message||error);});
    refreshCloudBalance().catch(()=>{});
  });
const requestedToolPage = new URLSearchParams(location.search).get('page');
if (requestedToolPage === 'clone') showPage('workbench');
if (requestedToolPage === 'depth-video') showPage('depth-video');
if (window.MinimaxSegmentDemo) taskStartup.then(async()=>{
  const fixtures=[['source.mp4','露营动作.mp4','video/mp4'],['person.jpg','人物参考.jpg','image/jpeg'],['outfit.jpg','服装参考.jpg','image/jpeg']];
  const files=await Promise.all(fixtures.map(async([path,name,type])=>new File([await(await fetch(`/_segment-demo/${path}`)).blob()],name,{type,lastModified:1})));
  loadingIntervalDemo=true;
  try{
    assetPicker.addFiles(files);
    assetPicker.references.forEach((item,index)=>item.id=`segment-demo-${index}`);
  }finally{loadingIntervalDemo=false;}
  assetPicker.render();
  qs('.work-prompt').value='按各区间要求克隆和替换，保留源片动作与镜头；未选时段保持原片。';
  qs('.work-prompt').dispatchEvent(new Event('input',{bubbles:true}));
  showPage(new URLSearchParams(location.search).get('page')==='clone'?'clone':'workbench');
}).catch(error=>{qs('.workbench-subtitle').textContent=`演示素材读取失败：${error.message}`;});
const overviewPoller = createPoller(refreshOverview, () => runtime.page === "overview" ? 5000 : 15000);
const tasksPoller = createPoller(async()=>{
  if(!taskStateReady)return;
  const coordinating=Boolean(window.MinimaxLan?.server_enabled);
  const nodes=computePool.nodes.filter(node=>node.enabled);
  const serverBase=connectedLan()?.base_url;
  if(serverBase&&!window.MinimaxBrowser)await remoteArchive.watch(serverBase);
  if(isNode()||coordinating)await Promise.all(nodes.map(node=>remoteArchive.watch(node.address))).catch(notifyError);
  const [queue] = await Promise.all([coordinating?api('/api/lan/queue').catch(()=>null):null,loadTasks()]);
  if(coordinating&&!queue)return;
  const coordinatedIds=new Set((queue?.items||[]).filter(row=>row.lan)
    .flatMap(row=>[row.id,row.execution_task_id]).filter(Boolean));
  remoteArchive.sync({selfDeviceId:window.MinimaxLan?.device_id||'',localBase:LOCAL_API,coordinatedIds,
    connectedServer:serverBase,
    configuredHistory:coordinating?new Map(nodes.map(node=>[node.address,node.name])):null}).catch(()=>{});

}, () => runtime.activeJobIds.size || runtime.autoUpscalesPending ? 3000 : 15000, () => true);
const previewPoller=createPoller(refreshNodeTaskPreview,()=>3000,()=>!document.hidden&&runtime.page==='workbench'&&isNode());
setInterval(() => { if (isCloud() && !document.hidden) refreshCloudBalance().catch(() => {}); }, 60000);
const worksPoller = createPoller(() => Date.now() - runtime.worksLoadedAt >= 5000 ? loadWorks({ background: true }) : Promise.resolve(), () => 5000, () => !document.hidden && runtime.page === "works");
let statsLoadedAt = 0;
const statsPoller = createPoller(async () => { if (Date.now() - statsLoadedAt < 60000) return; await loadTodayCompleted(); statsLoadedAt = Date.now(); }, () => 60000, () => !document.hidden && runtime.page === "overview" && Boolean(runtime.serviceStatus?.running));
const pollers = [overviewPoller, tasksPoller, previewPoller, worksPoller, statsPoller];
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { pollers.filter(poller=>poller!==tasksPoller).forEach((poller) => poller.pause()); tasksPoller.wake(); qs(".preview-media").pause(); qs('.video-source-media')?.pause(); closePlayer(); }
  else pollers.forEach((poller) => poller.wake());
});
qsa(".dock button[data-target], .goto-workbench, .goto-works, .goto-settings").forEach((button) => button.addEventListener("click", () => { worksPoller.wake(); statsPoller.wake(); }));
if (window.MinimaxBrowser) [overviewPoller,worksPoller,statsPoller].forEach(poller=>poller.wake());
taskStartup.then(()=>pollers.forEach((poller) => poller.wake()))
  .catch(error=>{
    qs('.workbench-subtitle').textContent='任务初始化失败：'+(error.message||error);
    [overviewPoller,worksPoller,statsPoller].forEach(poller=>poller.wake());
  });

qsa('[data-quick-mode]').forEach(button => button.addEventListener('click', () => assetPicker.setMode(button.dataset.quickMode)));
intercept(qs('.quick-open-output'), () => isNode() ? showPage('works') : invoke('open_generated_directory'));
if(new URLSearchParams(location.search).get('settings')==='assistant'&&window.MinimaxBrowser?.canManage!==false){
  showPage('settings');showSettingsGroup('assistant');
}
intercept(qs('.quick-performance'), () => { showPage('settings'); showSettingsGroup('generation', qs('[data-setting-pane="performance"]')); });
void generationApiSettings.refresh();
window.addEventListener('workbench-service-changed', () => void generationApiSettings.refresh());
for (const selector of ['.work-prompt', '.duration-input', '.steps-input', '.seed-input', '.resolution-select']) {
  qs(selector).addEventListener('input', saveDraft);
  qs(selector).addEventListener('change', saveDraft);
}
qsa('[data-work-mode]').forEach(button => button.addEventListener('click', saveDraft));
setInterval(() => {
  const preview = qs(".preview");
  const tip = qs(".preview-tip");
  if (document.hidden || runtime.page !== "workbench" || !preview.classList.contains("is-loading")) return;
  tip.hidden = false;
  tip.textContent = currentH3Tip(qs(".preview-title").textContent);
}, 5200);
setInterval(() => { if (!document.hidden) {if(runtime.page === 'overview'){renderCurrentTaskTimer();renderServiceUptime();}if(runtime.page === 'workbench')updateTaskTimes();} }, 1000);
setInterval(() => {
  if (!document.hidden && runtime.page === 'workbench' && !qs('.preview-copy').hidden) {
    globalThis.GenerationEta.render(qs('.generation-eta'), runtime.previewEtaJob);
  }
}, 1000);
window.addEventListener('unhandledrejection', event => { event.preventDefault(); notifyError(event.reason); });
const pendingWorkDeletes = new Map();

function showWorkDeleteError(error, dialog = false) {
  const message = `删除作品失败：${error.message || error}`;
  qs('.works-status').textContent = message;
  if (dialog) window.alert(message);
}

async function deleteWorkFromGallery(work, {reload = true} = {}) {
  if (isWhiteboxWork(work)) {
    await requestWorkDelete(work.sourceBase || await aiSetBase(), `/api/ai-set/whitebox/${encodeURIComponent(work.id)}`);
  } else if(work.lan)await api(`/api/lan/works/${work.id}`,{method:'DELETE'});
  else await deleteLibraryWork(work);
  if (runtime.selectedWork?.id === work.id) clearSelectedWork();
  if (reload && runtime.page === 'works') await loadWorks({force:true});
}

async function requestWorkDelete(base, path) {
  let response;
  try {
    response = await fetch(base + path, {method:'DELETE',signal:AbortSignal.timeout(30000)});
  } catch (error) {
    throw new Error('未收到删除结果，请先刷新作品列表确认状态。', {cause:error});
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !(data?.ok === true || data?.deleted === true)) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : `服务未确认作品已删除（HTTP ${response.status}）。`);
  }
}

function deleteLibraryWork(work, {includeUpscale = false} = {}) {
  const key = JSON.stringify([work.sourceBase || '', Boolean(work.cloud), work.remoteNode && !work.isUpscaleVariant ? work.archiveKey : work.filename || work.id]);
  if (pendingWorkDeletes.has(key)) return pendingWorkDeletes.get(key);
  const deletion = (async () => {
    if ((work.remoteNode && !work.isUpscaleVariant && resultSaves.keys.has(work.archiveKey))
        || (work.cloud && !work.isUpscaleVariant && allCloudTasks().some(row => row.id === work.id && resultSaves.keys.has(`cloud:${row.provider}:${row.id}`)))) {
      throw new Error('作品正在保存，请等保存完成后再删除。');
    }
    if (runtime.playerWork?.id === work.id) closePlayer();
    if (runtime.previewJobId === work.id && (!runtime.previewTaskKey || runtime.previewTaskKey === work.archiveKey)) {
      setPreview('Minimax H3 导演工作台', '开始创造你的想法');
      qs('.preview').classList.add('is-welcome');
    }
    if (window.MinimaxCloudPortal && work.cloud) {
      await invoke('hide_cloud_work', {id:work.id});
    } else if (lanVideoWorkId(work) && !work.localPath) {
      const path = `/api/lan/works/${lanVideoWorkId(work)}${includeUpscale ? '?include_upscale=true' : ''}`;
      await requestWorkDelete(work.sourceBase || API, path);
    } else if (work.remoteNode && !work.isUpscaleVariant) {
      await invoke('remote_archive_delete', {archiveKey:work.archiveKey});
      remoteArchive.removeLocal(work.archiveKey);
    } else if (work.cloud) {
      if (work.filename) await invoke('delete_unified_work', {filename:work.filename});
      const variant = includeUpscale ? upscaleRecord(work.id) : null;
      if (variant?.name) await invoke('delete_unified_work', {filename:variant.name});
      if (variant) removeUpscaleRecord(work.id);
    } else {
      const image = isImageWork(work);
      const filename = work.filename || taskVideoName(work);
      const browser = Boolean(window.MinimaxBrowser);
      const source = work.offline ? '' : work.sourceBase;
      if (source && !normalizeApiBase(source)) throw new Error('作品所属节点地址无效。');
      const service = !browser && !source ? await invoke('service_status') : null;
      if (service?.running === false) {
        if (work.cluster) throw new Error('请启动本地服务后再删除集群作品。');
        if (image) await invoke('delete_local_image_work', {imageId:work.id});
        else await invoke('delete_local_video_work', {filename});
      } else {
        const base = browser ? API : normalizeApiBase(source) || normalizeApiBase(service?.web_url) || LOCAL_API;
        const id = !image && !work.cluster && filename ? `file:${filename}` : work.id;
        await requestWorkDelete(base, `${image ? '/api/image-studio/images/' : '/api/works/'}${encodeURIComponent(id)}`);
      }
    }
    if (includeUpscale) {
      runningUpscales.get(work.id)?.abort();
      removeUpscaleRecord(work.id);
    }
    if (work.isUpscaleVariant) removeUpscaleRecord(work.sourceId);
    else if (work.cloud) {
      const row = allCloudTasks().find(item => item.id === work.id);
      if (row?.provider === 'platform') saveCloudTask({...row,historyHidden:true,filename:'',localPath:''});
      else removeCloudTask(work.id);
      await flushCloudTasks();
    }
    taskHistoryGeneration++;
    runtime.tasksLoadedAt = 0;
    runtime.taskSignature = '';
    runtime.visibleLocalTasks = (runtime.visibleLocalTasks || [])
      .map(row => taskKey(row) === taskKey(work) ? {...row,output_available:false} : row);
    renderCachedTasks();
  })().finally(() => pendingWorkDeletes.delete(key));
  pendingWorkDeletes.set(key,deletion);
  return deletion;
}

async function downloadWork(work) {
  if(work.lan){const response=await fetch(mediaUrl(work));if(!response.ok)throw new Error('作品下载失败');const url=URL.createObjectURL(await response.blob());const link=document.createElement('a');link.href=url;link.download=work.filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),60000);return;}
  if (isWhiteboxWork(work)) {
    const link = document.createElement('a');
    link.href = mediaUrl(work) + '?download=true';
    link.download = work.filename;
    document.body.append(link);link.click();link.remove();
    return;
  }
  if(window.MinimaxCloudPortal&&work.cloud)return invoke('cloud_h3_browser_download',{taskId:work.id});
  if(work.remoteNode && work.localPath){
    await invoke('download_work',{sourceFilename:work.filename,suggestedFilename:work.filename});
    return;
  }
  if (work.cloud) {
    if (work.isUpscaleVariant) {
      await invoke('download_work', {sourceFilename:work.filename,suggestedFilename:work.filename});
      return;
    }
    let sourceFilename = work.filename;
    if (work.output?.startsWith('https://')) {
      const localPath = await invoke('cloud_h3_download', {taskId:work.id,url:work.output,filename:work.filename || null});
      sourceFilename = localPath.split(/[\\/]/).pop();
      saveCloudTask({...work,localPath,filename:sourceFilename});
    }
    await invoke('download_work', {sourceFilename,suggestedFilename:sourceFilename});
    return;
  }
  if (runtime.settings?.download_mode === "quick" && !runtime.settings.download_directory) {
    renderDownloadSettings(await invoke("pick_download_directory"));
    if (!runtime.settings.download_directory) return;
  }
  const sourceFilename = work.isUpscaleVariant && work.localPath ? work.localPath.split(/[\\/]/).pop()
    : isImageWork(work) || work.isUpscaleVariant ? work.filename : decodeURIComponent(String(work.output || "").split('/').pop());
  if (!sourceFilename) throw new Error("作品文件名无效");
  const fromNode = (isNode() || work.remoteNode) && !(work.isUpscaleVariant && work.localPath);
  const suggestedFilename = work.filename || sourceFilename;
  if (fromNode) {
    const baseUrl = work.sourceBase || API;
    const output = work.isUpscaleVariant ? new URL(work.output, baseUrl+'/').pathname
      : isImageWork(work) ? work.output : `/outputs/${encodeURIComponent(sourceFilename)}`;
    await invoke('download_node_work', {baseUrl,output,suggestedFilename});
  } else {
    await invoke('download_work', {sourceFilename,suggestedFilename});
  }
}
