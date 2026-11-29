import {LatestRequest, combineAbortSignals} from './performance.js';

// 同一来源的轮询合并；切换来源或手工刷新必须能抢占尚未返回的旧请求。
export class StatusRefresh {
  requests = new LatestRequest();
  key = '';
  pending = null;
  run(key, work, {force = false} = {}) {
    if (this.pending && this.key === key && !force) return this.pending;
    const request = this.requests.begin();
    this.key = key;
    const pending = Promise.resolve().then(() => work(request));
    this.pending = pending;
    pending.finally(() => { if (this.pending === pending) this.pending = null; }).catch(() => {});
    return pending;
  }
}

// Tauri IPC不能取消底层调用，但不能让慢本机状态永久锁住远端刷新。
export function boundedStatus(promise, signal, timeout = 8000) {
  return new Promise((resolve, reject) => {
    let timer;
    const finish = (callback, value) => {clearTimeout(timer);signal?.removeEventListener('abort', abort);callback(value);};
    const abort = () => finish(reject, new DOMException('状态请求已取消', 'AbortError'));
    Promise.resolve(promise).then(value => finish(resolve, value), error => finish(reject, error));
    if (signal?.aborted) {abort();return;}
    signal?.addEventListener('abort', abort, {once:true});
    timer = setTimeout(() => finish(reject, new DOMException('服务状态读取超时，请重试', 'TimeoutError')), timeout);
  });
}

export async function fetchStatusJson(base, path, signal, timeout = 8000) {
  let response;
  try {
    response = await fetch(`${base}${path}`, {cache:'no-store',signal:combineAbortSignals([signal, AbortSignal.timeout(timeout)].filter(Boolean))});
  } catch (error) {
    if (error.name === 'TimeoutError' && !signal?.aborted) throw new Error('状态读取超时，请稍后刷新；可继续停止或重启服务');
    throw error;
  }
  let data;
  try {data = await response.json();}
  catch {throw new Error('状态接口返回无效 JSON');}
  if (!response.ok) throw new Error(data.detail || `状态接口返回 HTTP ${response.status}`);
  return data;
}
