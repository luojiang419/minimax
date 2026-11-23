// 浏览器以真实 HTTP 连通性判断 Web 服务；生成后端可以保持按需停止。
let pendingStatus;
let lastStatus;
let checkedAt = 0;
export async function browserServiceStatus(force = false) {
  if (pendingStatus) return pendingStatus;
  if (!force && lastStatus && Date.now() - checkedAt < 1200) return lastStatus;
  pendingStatus = (async () => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 3500);
    let running = false;
    try {
      let response = await fetch('/api/node-info', {cache:'no-store',signal:controller.signal});
      if (response.status === 404) response = await fetch('/api/config', {cache:'no-store',signal:controller.signal});
      running = response.ok;
    } catch { /* 网络中断也应显示未连接，不能继续宣称服务在线。 */ }
    finally { clearTimeout(timer); }
    checkedAt = Date.now();
    lastStatus = {running,web_url:location.origin,managed:false,
      message:running ? '已连接当前 Web 服务' : '当前 Web 服务未连接，请检查主机服务或网络'};
    return lastStatus;
  })();
  try { return await pendingStatus; } finally { pendingStatus = null; }
}
window.addEventListener('offline', () => { checkedAt = 0; });
window.addEventListener('online', () => { checkedAt = 0; });

let logDialog;
let requestController;
let requestRevision = 0;
export async function openServiceLog(path) {
  if (!logDialog) {
    logDialog = document.createElement('dialog');
    logDialog.className = 'service-log-dialog';
    logDialog.setAttribute('aria-label','服务诊断日志');
    logDialog.innerHTML = '<header><h2>服务诊断日志</h2><button type="button" data-log-refresh>刷新</button><button type="button" data-log-copy>复制</button><button type="button" data-log-close>关闭</button></header><p class="service-log-status" role="status" aria-live="polite"></p><pre class="service-log-content" tabindex="0"></pre>';
    document.querySelector('#minimax-plan').append(logDialog);
    logDialog.querySelector('[data-log-refresh]').onclick = () => loadLog();
    logDialog.querySelector('[data-log-close]').onclick = () => logDialog.close();
    logDialog.querySelector('[data-log-copy]').onclick = async () => {
      try { await navigator.clipboard.writeText(logDialog.querySelector('pre').textContent); logDialog.querySelector('[role=status]').textContent = '日志已复制'; }
      catch { logDialog.querySelector('[role=status]').textContent = '复制失败，可长按日志文字选择复制'; }
    };
    logDialog.addEventListener('close', () => { requestRevision++; requestController?.abort(); });
  }
  logDialog.dataset.path = path;
  if (!logDialog.open) logDialog.showModal();
  await loadLog();
}
async function loadLog() {
  const revision = ++requestRevision;
  requestController?.abort();
  requestController = new AbortController();
  const controller = requestController;
  const timer = setTimeout(() => controller.abort(), 10000);
  const status = logDialog.querySelector('[role=status]');
  const refresh = logDialog.querySelector('[data-log-refresh]');
  status.textContent = '正在读取最近的服务事件与故障记录…';
  refresh.disabled = true;
  try {
    const response = await fetch(logDialog.dataset.path, {cache:'no-store',signal:controller.signal});
    if (!response.ok) throw new Error(response.status === 401 || response.status === 403 ? '当前浏览器没有查看日志的权限，请在主机或已解锁的管理页面查看' : `日志读取失败 (${response.status})`);
    const log = await response.text();
    if (revision !== requestRevision) return;
    logDialog.querySelector('pre').textContent = log;
    status.textContent = '包含退出码、停止来源和最近服务日志；可手动刷新';
  } catch (error) {
    if (revision === requestRevision) status.textContent = error.name === 'AbortError' ? '读取超时，请检查网络后刷新' : error.message || '服务未连接，请检查主机服务或网络';
  } finally {
    clearTimeout(timer);
    if (revision === requestRevision) refresh.disabled = false;
  }
}
