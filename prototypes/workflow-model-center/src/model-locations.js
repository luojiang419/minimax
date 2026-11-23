export async function loadBackendModelDirectory() {
  const response = await fetch('/api/demo/backend-defaults');
  const result = await response.json();
  if (!response.ok || !result.modelDirectory) throw new Error('无法获取后端默认模型目录，请重试或手动选择下载位置。');
  return result.modelDirectory;
}
export const isAbsoluteModelPath = value => /^(?:[a-z]:[\\/]|\\\\[^\\]+\\|\/)/i.test(value || '');
export const pathKey = value => /^[a-z]:|^\\\\/i.test(value || '') ? value.replaceAll('/', '\\').toLowerCase() : value;
export function parentDirectory(value) {
  const index = Math.max((value || '').lastIndexOf('/'), (value || '').lastIndexOf('\\'));
  if (index === 0) return value[0];
  if (index === 2 && /^[a-z]:/i.test(value)) return value.slice(0, 3);
  return index > 0 ? value.slice(0, index) : '';
}
export const fileName = value => (value || '').split(/[\\/]/).pop();
export function joinLocation(directory, name) {
  return directory.replace(/[\\/]+$/, '') + (/^[a-z]:|\\/i.test(directory) ? '\\' : '/') + name;
}
export function modelFileName(model) {
  if (model.fileName) return model.fileName;
  const extension = model.category === '节点依赖' ? '.zip' : model.category === '工作流文件' ? '.json' : model.category === '提示词资源' ? '.txt' : '.safetensors';
  return model.id + extension;
}
export function downloadDirectoryFor(model, customDirectory, backendDirectory) {
  if (model.downloadDirectory?.trim()) return model.downloadDirectory.trim();
  if (customDirectory?.trim()) return customDirectory.trim();
  if (!backendDirectory) throw new Error('后端默认模型目录尚未就绪。');
  const subdirectories = {'图片主模型':'diffusion_models','视频主模型':'diffusion_models','超分模型':'diffusion_models',
    '文本编码器':'text_encoders','VAE':'vae','音频 VAE':'vae','LoRA':'loras','工作流文件':'workflows','提示词资源':'prompts'};
  return subdirectories[model.category] ? joinLocation(backendDirectory, subdirectories[model.category]) : backendDirectory;
}
export function withInitialLocations(resources, backendDirectory = '') {
  return resources.map(model => {
    const directory = backendDirectory && ['已下载','下载中'].includes(model.state) ? downloadDirectoryFor(model,'',backendDirectory) : '';
    return {...model,location:model.location || (directory ? joinLocation(directory,modelFileName(model)) : ''),
      downloadDirectory:model.downloadDirectory || (model.state==='下载中' ? directory : '')};
  });
}
export const modelStatus = model => model.external ? (model.state === '已下载' ? '已引用' : '未引用') : model.state;

export async function inspectModel(path) {
  const response = await fetch('/api/demo/inspect-model', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ path }) });
  const file = await response.json();
  if (!response.ok) throw new Error(file.error || '无法读取模型原文件。');
  return file;
}
export function referenceRecord(file, family, category, name) {
  return { id: 'local-' + crypto.randomUUID(), name: name?.trim() || file.name, category, family,
    version: '本地原文件', source: '本地', external: true, customName: !!name?.trim(), location: file.path, fileName: file.name,
    fileBytes: file.size, size: file.size / 1e9, state: '已下载', percent: 100,
    note: '已核对文件存在和大小，直接引用原路径；架构与推理兼容性尚未在演示中验证。' };
}

// Files are never uploaded or read into browser memory. Native desktop runtimes may provide File.path.
export function droppedModelReference(transfer, registeredModels) {
  const internal = transfer.getData('application/x-shiyin-model');
  if (internal) {
    try { const data = JSON.parse(internal); if (isAbsoluteModelPath(data.path)) return { path: data.path }; } catch { /* Try other supported payloads. */ }
  }
  const raw = transfer.getData('text/uri-list') || transfer.getData('text/plain');
  if (raw) {
    let path = raw.split(/\r?\n/).find(line => line.trim() && !line.startsWith('#'))?.trim().replace(/^["']|["']$/g, '') || '';
    if (/^file:\/\//i.test(path)) {
      try {
        const url = new URL(path);
        path = decodeURIComponent(url.pathname);
        if (url.hostname && url.hostname !== 'localhost') path = '\\\\' + url.hostname + path.replaceAll('/', '\\');
        else if (/^\/[a-z]:\//i.test(path)) path = path.slice(1).replaceAll('/', '\\');
      } catch { return { error: '无法识别拖入的文件路径。' }; }
    }
    if (isAbsoluteModelPath(path)) return { path };
  }
  const files = Array.from(transfer.files || []);
  if (files.length > 1) return { error: '请每次向该位置拖入一个模型文件。多个 LoRA 可逐个添加。' };
  if (files.length) {
    const file = files[0];
    if (isAbsoluteModelPath(file.path)) return { path: file.path };
    const matches = registeredModels.filter(model => model.location && fileName(model.location) === file.name && model.fileBytes === file.size);
    if (matches.length === 1) return { path: matches[0].location };
    return { name: file.name, needsLocation: true };
  }
  return { error: '请拖入本地模型文件或完整文件路径。' };
}
