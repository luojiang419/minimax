export const CLOUD_SPEC = Object.freeze({ resolution: '480P', ratio: '16:9', duration: 5 });
export const CLOUD_RESOLUTIONS = ['480P', '768P', '1080P', '2K', '4K'];
export const CLOUD_RATIOS = ['21:9', '16:9', '4:3', '1:1', '3:4', '9:16'];
const TASKS_KEY = globalThis.MinimaxBrowser ? 'minimax-browser-cloud-h3-tasks' : 'minimax-cloud-h3-tasks';
function persistTasks(rows) {
  localStorage.setItem(TASKS_KEY, JSON.stringify(rows));
  window.__TAURI__?.core?.invoke('persist_workbench_state', {kind:'cloud-tasks',data:rows}).catch(() => {});
}

export function cloudOptions() {
  return CLOUD_RESOLUTIONS.flatMap(resolution => CLOUD_RATIOS.map(ratio => ({
    value: `${resolution}|${ratio}`, label: `${resolution} · ${ratio}`
  })));
}

export function mapLocalResolution(value) {
  const ratio = String(value || '').match(/(21:9|16:9|4:3|1:1|3:4|9:16)/)?.[1] || CLOUD_SPEC.ratio;
  return `${CLOUD_SPEC.resolution}|${ratio}`;
}

export { cloudSourcePrompt, lightweightSourcePrompt } from './clone-center/cloud-source-prompt.js';

export function cloudSpec(value) {
  const [resolution, ratio, extra] = String(value).split('|');
  if (extra || !CLOUD_RESOLUTIONS.includes(resolution) || !CLOUD_RATIOS.includes(ratio)) throw new Error('请选择有效的云端分辨率和画幅');
  return { resolution, ratio };
}

export function fileDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error(`无法读取素材：${file.name}`));
    reader.readAsDataURL(file);
  });
}

async function cloudVideoDataUrl(file) {
  if (file.size > 384 * 1024 * 1024) throw new Error(`${file.name} 超过工作台可处理的 384 MiB 转码上限`);
  const dataUrl = await fileDataUrl(file);
  if (file.size <= 12 * 1024 * 1024) return dataUrl;
  const invoke = window.__TAURI__?.core?.invoke;
  if (!invoke) throw new Error('优云参考视频转码需要桌面工作台');
  const compact = await invoke('cloud_h3_transcode_video', {dataUrl});
  if (compact.size > 12 * 1024 * 1024) throw new Error(`${file.name} 转码后仍超过云端上传限制`);
  return compact.data_url;
}

export async function buildCloudPayload({prompt, resolution, duration, mode, references = [], frames = {}}) {
  if (!prompt.trim()) throw new Error('请输入提示词');
  if (Array.from(prompt).length > 7000) throw new Error('提示词超过 7000 字符');
  const spec = cloudSpec(resolution);
  const seconds = Number(duration);
  if (!Number.isInteger(seconds) || seconds < 4 || seconds > 30) throw new Error('云端时长须为 4–30 秒整数');
  const content = [{ type: 'text', text: prompt.trim() }];
  if (mode === 'references') {
    const counts = { image: 0, video: 0, audio: 0 };
    for (const item of references) {
      const kind = item.audio ? 'audio' : item.video ? 'video' : 'image';
      const field = `${kind}_url`;
      const role = kind === 'image' ? 'reference_image' : `reference_${kind}`;
      const max = kind === 'image' ? 30 : kind === 'video' ? 50 : 15;
      if (kind !== 'video' && item.file.size > max * 1024 * 1024) throw new Error(`${item.file.name} 超过云端 ${max} MiB 限制`);
      counts[kind]++;
      content.push({ type: field, [field]: { url: kind === 'video' ? await cloudVideoDataUrl(item.file) : await fileDataUrl(item.file) }, role });
    }
    if (counts.image > 9 || counts.video > 3 || counts.audio > 3 || Object.values(counts).reduce((a,b) => a+b, 0) > 12) throw new Error('参考素材超过云端数量限制');
    if (counts.audio && !counts.image && !counts.video) throw new Error('参考音频需要同时提供参考图片或视频');
  } else {
    for (const role of ['first_frame', 'last_frame']) {
      const item = frames[role];
      if (!item) continue;
      if (item.file.size > 30 * 1024 * 1024) throw new Error(`${item.file.name} 超过云端 30 MiB 限制`);
      content.push({type:'image_url', image_url:{url:await fileDataUrl(item.file)}, role});
    }
  }
  if (JSON.stringify(content).length > 72 * 1024 * 1024) throw new Error('素材请求体超过云端 72 MiB 限制，请减少或压缩素材');
  return {model:'MiniMax-H3',content,...spec,duration:seconds,use_context_ir:false,aigc_watermark:false};
}

function allCloudTasks() {
  try { const rows = JSON.parse(localStorage.getItem(TASKS_KEY) || '[]'); return Array.isArray(rows) ? rows : []; }
  catch { return []; }
}

export function savedCloudTasks() {
  const ownerId = typeof sessionStorage !== 'undefined' ? sessionStorage.getItem('minimax-platform-user-id') : null;
  const engine = localStorage.getItem('minimax-active-generation-engine');
  return allCloudTasks().filter(row => {
    if (row.provider === 'platform' && (!ownerId || row.ownerId !== ownerId)) return false;
    if (engine === 'platform_h3') return row.provider === 'platform';
    if (engine === 'compshare_h3') return row.provider !== 'platform';
    return true;
  });
}

export function mergeCloudTasks(disk, local) {
  const rows = new Map();
  for (const task of [...(Array.isArray(disk) ? disk : []), ...(Array.isArray(local) ? local : [])]) {
    if (!task?.id) continue;
    const previous = rows.get(task.id);
    if (!previous) { rows.set(task.id, task); continue; }
    rows.set(task.id, {
      ...previous, ...task,
      clone: Boolean(previous.clone || task.clone),
      cloneRequest: task.cloneRequest || previous.cloneRequest,
      filename: task.filename || previous.filename,
      localPath: task.localPath || previous.localPath,
      output: task.output || previous.output,
      created_at: task.created_at || previous.created_at,
    });
  }
  return [...rows.values()];
}

export function saveCloudTask(task) {
  const current = allCloudTasks();
  const previous = current.find(row => row.id === task.id);
  const rows = current.filter(row => row.id !== task.id);
  rows.unshift(previous ? mergeCloudTasks([previous], [task])[0] : task);
  persistTasks(rows.slice(0, 100));
}

export function removeCloudTask(id) {
  persistTasks(allCloudTasks().filter(row => row.id !== id));
}

export function cloudTaskNeedsRefresh(task) {
  return !['failed', 'error', 'canceled', 'cancelled'].includes(task.status) &&
    (task.status !== 'done' || !task.output || !task.localPath);
}

export function normalizeCloudTask(result, previous) {
  const task = result.task || result;
  // 云端实际还会返回 moderating 等中间阶段，界面统一按生成中展示并持续轮询。
  const status = ({succeeded:'done',failed:'failed',cancelled:'canceled',queued:'queued'})[task.status]
    || (task.status ? 'running' : previous.status);
  const output = task.content?.url || previous.output || '';
  return {...previous, status, output, output_available:!!output, error:task.error?.message || '',
    running_at:status === 'running' ? (previous.running_at || Date.now() / 1000) : previous.running_at,
    cloudStatus:task.status || previous.cloudStatus,
    message:task.estimated_remaining_seconds && status !== 'done' ? `预计剩余 ${task.estimated_remaining_seconds} 秒` : '',
    resolution:task.resolution || previous.resolution,ratio:task.ratio || previous.ratio,
    duration:task.duration || previous.duration,
    created_at:task.created_at || previous.created_at,
    completed_at:status === 'done' ? (task.updated_at || previous.completed_at) : previous.completed_at,
    elapsed_seconds:status === 'done' && task.updated_at && (task.created_at || previous.created_at)
      ? Math.max(0, task.updated_at - (task.created_at || previous.created_at)) : previous.elapsed_seconds};
}
