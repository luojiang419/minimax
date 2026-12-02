const groups = {
  '服务与作品': [
    ['GET', '/api/node-info', '节点能力'],
    ['GET', '/api/config', '生成参数与分辨率'],
    ['GET', '/api/status', '队列与运行状态'],
    ['GET', '/api/works/page', '分页查询作品'],
  ],
  'H3 视频': [
    ['POST', '/api/generate', '提交生成任务'],
    ['POST', '/api/generate-upload', '上传参考素材并生成'],
    ['GET', '/api/jobs/{job_id}', '查询生成进度'],
    ['GET', '/api/jobs/{job_id}/download', '下载成片'],
  ],
  'Qwen 图片': [
    ['GET', '/qwen/v1/models', '查询可用模型'],
    ['POST', '/qwen/v1/images/generations', '同步生成图片'],
    ['POST', '/qwen/v1/images/edits', '上传并编辑图片'],
    ['POST', '/qwen/api/jobs', '提交图片任务'],
    ['GET', '/qwen/api/jobs/{id}', '查询图片任务'],
    ['GET', '/qwen/api/images/{id}/file', '下载原图'],
  ],
  '视频超分与克隆': [
    ['POST', '/api/upscale', '开始视频超分'],
    ['GET', '/api/upscale/{task_id}', '查询超分结果'],
    ['POST', '/api/clone/assets', '上传克隆素材'],
    ['POST', '/api/clone/tasks/{kind}', '创建克隆任务'],
    ['GET', '/api/clone/tasks/{id}', '查询克隆进度'],
  ],
};

const dialog = document.querySelector('#api-catalog');
const list = dialog.querySelector('.api-groups');
for (const [name, endpoints] of Object.entries(groups)) {
  const section = document.createElement('section');
  const title = document.createElement('h3');
  title.textContent = name;
  const items = document.createElement('ul');
  section.append(title, items);
  for (const [method, path, label] of endpoints) {
    const row = document.createElement('li');
    const badge = document.createElement('b');
    badge.textContent = method;
    badge.className = method.toLowerCase();
    const route = document.createElement('code');
    route.textContent = path;
    const description = document.createElement('span');
    description.textContent = label;
    row.append(badge, route, description);
    items.append(row);
  }
  list.append(section);
}
const trigger = document.querySelector('#open-api-catalog');
trigger.addEventListener('click', () => dialog.showModal());
dialog.addEventListener('close', () => trigger.focus());
window.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || !dialog.open) return;
  event.preventDefault();
  event.stopPropagation();
  dialog.close();
}, {capture: true});
