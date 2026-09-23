export const CLOUD_RESOLUTIONS = ['480P', '768P', '1080P', '2K', '4K'];
export const CLOUD_RATIOS = ['21:9', '16:9', '4:3', '1:1', '3:4', '9:16'];
const TASKS_KEY = 'minimax-cloud-h3-tasks';
function persistTasks(rows) {
  localStorage.setItem(TASKS_KEY, JSON.stringify(rows));
  window.__TAURI__?.core?.invoke('persist_workbench_state', {kind:'cloud-tasks',data:rows}).catch(() => {});
}

export function cloudOptions() {
  return CLOUD_RESOLUTIONS.flatMap(resolution => CLOUD_RATIOS.map(ratio => ({ value: `${resolution}|${ratio}`, label: `${resolution} · ${ratio}` })));
}

export function mapLocalResolution(value) {
  const name = String(value || '');
  const ratio = CLOUD_RATIOS.find(item => name.includes(` ${item} `)) || (name.startsWith('Square') ? '1:1' : '16:9');
  const dims = name.match(/(\d+)x(\d+)/);
  const shorter = dims ? Math.min(Number(dims[1]), Number(dims[2])) : 768;
  const resolution = shorter <= 480 ? '480P' : shorter <= 768 ? '768P' : shorter <= 1080 ? '1080P' : shorter <= 1440 ? '2K' : '4K';
  return `${resolution}|${ratio}`;
}

export function cloudSpec(value) {
  const [resolution, ratio] = String(value).split('|');
  if (!CLOUD_RESOLUTIONS.includes(resolution) || !CLOUD_RATIOS.includes(ratio)) throw new Error('请选择有效的云端分辨率和画幅');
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

export async function buildCloudPayload({prompt, resolution, duration, mode, references = [], frames = {}}) {
  const seconds = Number(duration);
  if (!Number.isInteger(seconds) || seconds < 4 || seconds > 30) throw new Error('优云智算时长须为 4–30 秒的整数');
  if (!prompt.trim()) throw new Error('请输入提示词');
  if (Array.from(prompt).length > 7000) throw new Error('提示词超过 7000 字符');
  const spec = cloudSpec(resolution);
  const content = [{ type: 'text', text: prompt.trim() }];
  if (mode === 'references') {
    const counts = { image: 0, video: 0, audio: 0 };
    for (const item of references) {
      const kind = item.audio ? 'audio' : item.video ? 'video' : 'image';
      const field = `${kind}_url`;
      const role = kind === 'image' ? 'reference_image' : `reference_${kind}`;
      const max = kind === 'image' ? 30 : kind === 'video' ? 50 : 15;
      if (item.file.size > max * 1024 * 1024) throw new Error(`${item.file.name} 超过云端 ${max} MiB 限制`);
      counts[kind]++;
      content.push({ type: field, [field]: { url: await fileDataUrl(item.file) }, role });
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

export function savedCloudTasks() {
  try { const rows = JSON.parse(localStorage.getItem(TASKS_KEY) || '[]'); return Array.isArray(rows) ? rows : []; }
  catch { return []; }
}

export function saveCloudTask(task) {
  const rows = savedCloudTasks().filter(row => row.id !== task.id);
  rows.unshift(task);
  persistTasks(rows.slice(0, 100));
}

export function removeCloudTask(id) {
  persistTasks(savedCloudTasks().filter(row => row.id !== id));
}

export function normalizeCloudTask(result, previous) {
  const task = result.task || result;
  const status = {succeeded:'done',failed:'failed',cancelled:'canceled'}[task.status] || task.status || previous.status;
  const output = task.content?.url || previous.output || '';
  return {...previous, status, output, output_available:!!output, error:task.error?.message || '',
    message:task.estimated_remaining_seconds ? `预计剩余 ${task.estimated_remaining_seconds} 秒` : '',
    resolution:task.resolution || previous.resolution,duration:task.duration || previous.duration};
}
