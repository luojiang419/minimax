// 本文件仅驱动布局演示；不调用发现、生成、上传、删除或文件系统接口。
const $ = selector => document.querySelector(selector);
let connected = false;
let serving = false;
let sharing = true;
let activeFilter = 'all';
let toastTimer;

function toast(message) {
  $('#toast').textContent = message;
  $('#toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 2800);
}

function info(title, copy) {
  $('#info-title').textContent = title;
  $('#info-copy').textContent = copy;
  $('#info-dialog').showModal();
}

function renderMode() {
  document.body.classList.toggle('local-server', serving);
  $('#server-toggle').setAttribute('aria-checked', String(serving));
  $('#compute-toggle').setAttribute('aria-checked', String(sharing && !connected));
  $('#compute-toggle').disabled = connected || serving;
  $('#server-badge').textContent = serving ? '已开启' : '未开启';
  $('#server-badge').classList.toggle('green', serving);
  $('#compute-badge').textContent = connected ? '本机不计算' : serving ? '服务器算力' : sharing ? '已加入算力池' : '未共享';
  $('#compute-badge').classList.toggle('green', sharing && !connected);
  $('#compute-description').textContent = connected ? '已连接服务器，所有生成任务交由服务器处理，本机不参与计算。' : serving ? '服务器包含本机算力，本机忙碌时由其他节点接单或排队。' : '仅在本机空闲时接收其他设备的任务，本机任务优先。';
  $('#disconnect').hidden = !connected;
  $('#shared-works').hidden = !(connected || serving);
  $('#connect-server').disabled = serving || connected;
  $('#connect-server').textContent = connected ? '已连接' : serving ? '本机服务器运行中' : '连接服务器';
  $('#connect-caption').textContent = serving ? '关闭本机服务器后可连接其他服务器' : connected ? '本机任务已交由此服务器处理' : '连接后由服务器统一处理任务';
  $('#local-status').textContent = connected ? '客户端 · 本机不参与计算' : serving ? '服务器在线 · 正在接收任务' : sharing ? '空闲 · 可接收任务' : '在线 · 未共享算力';
  $('#route-title').textContent = connected ? '已连接 · 工作室共享服务器' : serving ? '服务器模式 · ' + $('#device-name').value : '自主计算 · 空闲算力自动协作';
  $('#route-description').textContent = connected ? '所有任务由服务器调度，本机不计算；作品集中保存，支持共享路径访问。' : serving ? '本机及已添加的集群节点共同处理团队任务，超出容量自动排队。' : '任务优先使用本机，多个任务可分配给局域网内的空闲算力节点。';
  $('#route-badge').textContent = serving ? '本机 + 集群节点' : '本机参与计算';
  $('#queue-source').textContent = connected ? '工作室共享服务器' : serving ? '我的服务器' : '局域网算力池';
  $('#works-path').textContent = serving ? '\\\\192.168.1.18\\团队作品' : '\\\\192.168.1.10\\团队作品';
  $('#shared-works strong').textContent = serving ? '我的服务器作品目录' : '服务器作品目录';
  $('#own-server-name').textContent = $('#device-name').value;
  $('#own-server').dataset.search = $('#device-name').value + ' 192.168.1.18';
  $('.discovery-heading p').textContent = serving ? '已发现 2 台服务器（含本机）、3 台其他设备' : '已发现 1 台服务器、3 台其他设备和本机';
  filterDevices();
}

function filterDevices() {
  const query = $('#device-search').value.trim().toLowerCase();
  let visible = 0;
  document.querySelectorAll('[data-device]').forEach(card => {
    const matches = (card.id !== 'own-server' || serving) && (activeFilter === 'all' || card.dataset.device === activeFilter) && card.dataset.search.toLowerCase().includes(query);
    card.hidden = !matches;
    if (matches) visible++;
  });
  $('#empty-devices').hidden = visible > 0;
  $('.node-grid').hidden = ![...document.querySelectorAll('.node-card')].some(card => !card.hidden);
}

$('#compute-toggle').addEventListener('click', () => { sharing = !sharing; renderMode(); });
$('#server-toggle').addEventListener('click', () => {
  if (!serving && connected) {
    info('请先断开当前服务器', '当前任务由共享服务器处理。断开连接后，可以开启本机服务器，为其他设备接收任务。');
    return;
  }
  serving = !serving;
  if (serving) sharing = true;
  renderMode();
  toast(serving ? '预览：本机已切换为服务器' : '预览：已关闭本机服务器');
});
$('#connect-server').addEventListener('click', () => { $('#remote-code').value = ''; $('#connect-dialog').showModal(); });
$('#cancel-connect').addEventListener('click', () => $('#connect-dialog').close());
$('#connect-form').addEventListener('submit', event => {
  event.preventDefault();
  connected = true;
  $('#connect-dialog').close();
  renderMode();
  toast('预览：已连接服务器，本机不参与计算');
});
$('#disconnect').addEventListener('click', () => { connected = false; renderMode(); toast('预览：已恢复自主计算'); });
$('#reveal-code').addEventListener('click', () => {
  const reveal = $('#access-code').type === 'password';
  $('#access-code').type = reveal ? 'text' : 'password';
  $('#reveal-code').textContent = reveal ? '隐藏' : '显示';
  $('#reveal-code').setAttribute('aria-label', reveal ? '隐藏访问码' : '显示访问码');
});
$('#save-device').addEventListener('click', () => {
  if (!$('#device-name').value.trim()) { $('#device-name').focus(); return; }
  if (!/^[0-9]+$/.test($('#access-code').value)) { $('#access-code').focus(); toast('请输入任意数字作为访问码'); return; }
  renderMode();
  toast('预览：设备设置已更新，仅用于当前页面展示');
});
$('#refresh').addEventListener('click', () => toast('预览：已发现 5 台在线设备（示例数据）'));
$('#device-search').addEventListener('input', filterDevices);
document.querySelectorAll('[data-filter]').forEach(button => button.addEventListener('click', () => {
  activeFilter = button.dataset.filter;
  document.querySelectorAll('[data-filter]').forEach(item => {
    item.classList.toggle('selected', item === button);
    item.setAttribute('aria-pressed', String(item === button));
  });
  filterDevices();
}));
document.querySelectorAll('[data-placeholder]').forEach(button => button.addEventListener('click', () => {
  const descriptions = {
    '作品保存位置': '后续在此配置本地磁盘、网络驱动器或 UNC 共享目录，并设置其他设备可访问的共享路径。当前仅确认局域网节点页布局。',
    '缓存管理': '后续在此查看本地上传缓存占用并清理缓存。当前仅确认局域网节点页布局。',
    '集群服务器': '沿用现有集群服务器页面。服务器模式可将这里添加的算力节点纳入任务调度。当前仅展示新页面的导航位置。',
  };
  info(button.dataset.placeholder, descriptions[button.dataset.placeholder] || '这是局域网节点页面的独立布局预览，其他设置页沿用现有工作台。');
}));
$('#close-info').addEventListener('click', () => $('#info-dialog').close());
$('#open-path').addEventListener('click', () => info('打开共享路径', '正式功能将打开 ' + $('#works-path').textContent + '，直接复制使用作品。此预览不访问真实共享目录。'));
$('#my-works').addEventListener('click', () => info('我的作品', '正式功能将打开作品管理的“我的作品”标签，按发起用户筛选图片和视频，并提供设为参考、下载和打开共享路径操作。'));
renderMode();
