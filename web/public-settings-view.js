const yesNo = value => value === true ? '已启用' : value === false ? '已停用' : '—';

const accelerationNames = {
  standard:'标准注意力', sage_attention:'SageAttention', turbo_8step:'Turbo LoRA',
  turbo_8step_sage:'Turbo LoRA + SageAttention', vsa_4step:'FastH3 VSA',
};
const upscaleNames = {
  realesrgan:'Real-ESRGAN', seedvr2:'SeedVR2', moody_fps:'Moody 放大与补帧', dlss:'NVIDIA DLSS', topaz:'Topaz Video AI',
};

function summary(root, pane, title, rows) {
  const container = root.querySelector(`[data-setting-pane="${pane}"]`);
  if (!container) return;
  const previous = container.querySelector('.public-settings-summary');
  previous?.remove();
  const content = document.createElement('div');
  content.className = 'public-settings-summary';
  const head = document.createElement('header');
  head.className = 'settings-pane-head';
  const heading = document.createElement('h2');
  heading.textContent = title;
  const mode = document.createElement('p');
  mode.textContent = '服务器设置 · 只读';
  head.append(heading, mode);
  const section = document.createElement('section');
  section.className = 'settings-section';
  for (const [label,value] of rows) {
    const row = document.createElement('div');
    row.className = 'setting';
    const name = document.createElement('strong');
    name.textContent = label;
    const description = document.createElement('span');
    description.textContent = value ?? '—';
    row.append(name, description);
    section.append(row);
  }
  content.append(head, section);
  container.dataset.publicSummary = 'true';
  container.append(content);
}

export function displayPublicSettings(root, boot) {
  const settings = boot.settings || {};
  const upscale = boot.upscale || {};
  const version = `Web 工作台 v${boot.version}`;
  const managed = '由服务器管理';
  const panes = {
    performance: ['生成设置', [
      ['推理加速', accelerationNames[settings.acceleration_mode] || settings.acceleration_mode],
      ['默认采样步数', settings.default_steps],
      ['生成前检查', yesNo(settings.preflight_enabled)],
      ['任务失败后释放显存', yesNo(settings.free_gpu_cache_after_task)],
    ]],
    upscale: ['视频超分', [
      ['当前引擎',upscaleNames[upscale.engine] || upscale.engine],
      ['生成完毕自动超分',yesNo(upscale.auto_upscale)],
    ]],
    service: ['连接与服务', [['工作台地址',location.origin],['版本',version]]],
    cluster: ['集群服务器', [['当前服务',location.origin],['集群配置',managed]]],
    lan: ['局域网节点', [['节点类型','MiniMax 算力节点'],['协作配置',managed]]],
    assistant: ['AI 助手', [['助手状态',yesNo(boot.providers?.some(provider => provider.enabled))]]],
    'api-config': ['API 配置', [['生成接口',location.origin],['服务端接口配置',managed]]],
    'qwen-api': ['API Key', [['密钥',managed]]],
    'assistant-models': ['助手模型下载', [['助手模型资源',managed]]],
    workflows: ['工作流预设', [['生成工作流',managed]]],
    'model-composer': ['工作流编辑', [['工作流参数',managed]]],
    'model-downloads': ['模型资源', [['模型文件',managed]]],
    storage: ['文件与缓存', [['下载方式','浏览器下载'],['服务端目录',managed]]],
    'works-storage': ['作品保存位置', [['服务器作品目录',managed]]],
    'upload-cache': ['缓存管理', [['服务器素材缓存',managed]]],
    about: ['关于与诊断', [['工作台版本',version],['当前服务',location.origin]]],
  };
  for (const [pane,[title,rows]] of Object.entries(panes)) summary(root, pane, title, rows);
  // 独立的算力节点可通过现有公网状态接口查看节点名称和服务角色。
  fetch('/api/lan/info', {signal:AbortSignal.timeout(5000)}).then(response => response.ok ? response.json() : null).then(info => {
    if (!info) return;
    const role = info.cluster_only ? '仅集群调度' : info.server_enabled ? '服务器模式' : '独立算力节点';
    summary(root, 'lan', '局域网节点', [['设备名称',info.device_name],['当前角色',role],['协作配置',managed]]);
  }).catch(() => {});
}
