import {cloudErrorText,cloudErrorRaw} from './cloud-error-zh.js';
// 公网 HTTP 不提供 randomUUID/Web Locks，IndexedDB 和安全随机数仍可用。
if (!crypto.randomUUID) crypto.randomUUID = () => '10000000-1000-4000-8000-100000000000'.replace(/[018]/g,
  value => (Number(value) ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> Number(value)/4).toString(16));
const OWNER_ID = '__minimax_queue_owner__';
const LEASE_MS = 120000;
const queueBusy = '另一窗口正在处理此生成队列，请回到该窗口添加任务';
// pagehide 中的异步 IDB 删除可能被导航中断，使用仅含随机所有者标识的
// 同步释放提示支持刷新；最终所有权仍由 IDB 事务决定，不用 localStorage 抢锁。
const releaseKey = owner => `minimax-submission-released-${owner}`;
const wasReleased = owner => { try { return localStorage.getItem(releaseKey(owner)) === '1'; } catch { return false; } };
const clearReleased = owner => { try { localStorage.removeItem(releaseKey(owner)); } catch {} };
// 返回浏览器的页面缓存时重新恢复持久化队列，不复用已经释放的所有者。
window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
// IndexedDB 保留 File/Blob 快照；准备与提交串行，生成交给各引擎已有队列。
// 页面可设置调度钩子：gate(data,context) 在开始准备前等待资源（例如本地助手等上一条生成完成）；
// canPrefetch(data)/prefetch(data,context) 让不占本机 GPU 的 API 助手提前并发准备后续任务，
// 返回的字段写回快照，轮到该任务时直接提交，不再重复优化。
export class SubmissionQueue {
  constructor(name, run, changed = () => {}, submitted = () => {}) {
    this.name = window.MinimaxCloudPortal||window.parent?.MinimaxCloudPortal
      ? `${name}-${sessionStorage.getItem('minimax-platform-user-id')||'signed-out'}` : name;
    this.run = run;
    this.changed = changed;
    this.submitted = submitted;
    this.items = [];
    this.controllers = new Map();
    this.prefetching = new Map();
    this.prefetchLimit = 3;
    this.current = null;
    this.busy = false;
    this.operations = 0;
    this.owned = false;
    this.channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel(`minimax-submissions-${this.name}`) : null;
    if (this.channel) this.channel.onmessage = () => this.refresh().catch(() => {});
    this.ready = this.open().catch(error => { this.release().catch(() => {}); throw error; });
    this.onPageHide = () => { this.release().catch(() => {}); };
    window.addEventListener('pagehide', this.onPageHide, {once:true});
    // 无队列锁的窗口仍可浏览；真正提交时保留 ready 的错误，避免重复任务。
    this.ready.catch(() => {});
  }

  async open() {
    this.db = await new Promise((resolve, reject) => {
      const request = indexedDB.open(`minimax-submissions-${this.name}`, 1);
      request.onupgradeneeded = () => request.result.createObjectStore('tasks', {keyPath:'id'});
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    await this.load();
  }

  async load(recover = false) {
    this.items = await new Promise((resolve, reject) => {
      const request = this.db.transaction('tasks').objectStore('tasks').getAll();
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    this.items = this.items.filter(item => item.id !== OWNER_ID);
    this.items.sort((a, b) => a.order - b.order);
    for (const item of this.items) {
      if (!recover || item.status !== 'running') continue;
      if (item.phase === 'submitting' && item.status === 'running') {
        Object.assign(item, {status:'error', message:'上次提交结果未确认，请先检查生成记录再重新提交', error:'上次提交结果未确认，请先检查生成记录再重新提交'});
      } else if (item.status === 'running') {
        Object.assign(item, {status:'queued', phase:'queued', message:'等待准备提示词'});
      }
      await this.write(item);
    }
  }

  // 空闲页面只读快照；实际修改或执行时才占用同一把跨窗口锁。
  async acquire() {
    if (this.releasing) await this.releasing;
    if (this.closed || this.lockError) throw this.lockError || new Error('生成队列已关闭，请刷新后重试');
    if (this.owned) return true;
    if (this.claiming) return this.claiming;
    this.claiming = (async () => {
      if (navigator.locks?.request) {
        const acquired = await new Promise((resolve, reject) => {
          navigator.locks.request(`minimax-submissions-${this.name}`, {ifAvailable:true}, async lock => {
            if (!lock) { resolve(false); return; }
            await new Promise(release => { this.unlockNative = release; resolve(true); });
          }).catch(reject);
        });
        if (!acquired) return false;
      } else {
        const owner = this.owner = crypto.randomUUID();
        try { await this.leaseWrite(undefined, false, true); }
        catch (error) { this.owner = null; if (error.queueLockLost) return false; throw error; }
        this.leaseTimer = setInterval(() => {
          this.leaseWrite().catch(error => { if (this.owned && this.owner === owner) this.loseLease(error); });
        }, 20000);
      }
      this.owned = true;
      try {
        if (this.closed) throw new Error('生成队列已关闭，请刷新后重试');
        // 旧页面的内存快照可能已由其他页处理，取得锁后必须重新读取。
        await this.load(true);
        return true;
      } catch (error) { await this.releaseOwnership(); throw error; }
    })();
    try { return await this.claiming; } finally { this.claiming = null; }
  }

  async withOwnership(action, required = true) {
    await this.ready;
    this.operations++;
    try {
      if (!await this.acquire()) {
        if (required) throw new Error(queueBusy);
        return;
      }
      return await action();
    } finally { this.operations--; await this.releaseIdle(); }
  }

  async refresh() {
    await this.ready;
    if (this.closed || this.lockError || this.owned || this.busy || this.operations) return;
    await this.load(); this.changed(); this.drain();
  }

  notify() { try { this.channel?.postMessage('changed'); } catch { /* 页面关闭时通道可能已释放。 */ } }

  async releaseIdle() {
    if (this.closed || !this.owned || this.busy || this.operations) return;
    if (this.items.some(item => item.status === 'running' || item.status === 'queued' && (!this.canRun || this.canRun(item.data)))) return;
    await this.releaseOwnership();
  }

  // 租约和任务快照使用同一个 readwrite 事务：旧窗口即使从冻结中恢复，
  // 也不能越过 submitting 持久化边界重复发送生成请求。
  leaseWrite(item, remove = false, acquire = false) {
    const owner = this.owner;
    return new Promise((resolve, reject) => {
      if (this.closed || this.lockError) { reject(this.lockError || new Error('生成队列已关闭，请刷新后重试')); return; }
      const transaction = this.db.transaction('tasks', 'readwrite');
      const store = transaction.objectStore('tasks');
      let conflict, previousOwner;
      const request = store.get(OWNER_ID);
      request.onsuccess = () => {
        const previous = request.result;
        previousOwner = previous?.owner;
        if (acquire ? previous && previous.owner !== owner && previous.expiresAt > Date.now() && !wasReleased(previous.owner) : previous?.owner !== owner) {
          conflict = new Error(acquire ? queueBusy : '生成队列已由另一窗口接管，请刷新后重试');
          conflict.queueLockLost = true;
          transaction.abort(); return;
        }
        store.put({id:OWNER_ID, owner, expiresAt:Date.now() + LEASE_MS});
        if (item) { if (remove) store.delete(item.id); else store.put(item); }
      };
      transaction.oncomplete = () => { if (acquire && previousOwner) clearReleased(previousOwner); if (item) this.notify(); resolve(); };
      transaction.onabort = () => reject(conflict || transaction.error || new Error('任务快照保存失败'));
      transaction.onerror = () => {};
    });
  }

  loseLease(error) {
    this.lockError = error;
    clearInterval(this.leaseTimer);
    for (const controller of this.controllers.values()) controller.abort();
  }

  async releaseOwnership() {
    if (this.releasing) return this.releasing;
    this.releasing = (async () => {
      const owner = this.owner, unlock = this.unlockNative;
      this.owned = false; this.owner = null; this.unlockNative = null;
      clearInterval(this.leaseTimer);
      if (owner) { try { localStorage.setItem(releaseKey(owner), '1'); } catch {} }
      try {
      if (owner && this.db) await new Promise((resolve, reject) => {
        const transaction = this.db.transaction('tasks', 'readwrite');
        const store = transaction.objectStore('tasks');
        const request = store.get(OWNER_ID);
        request.onsuccess = () => { if (request.result?.owner === owner) store.delete(OWNER_ID); };
        transaction.oncomplete = resolve;
        transaction.onabort = () => reject(transaction.error);
      });
      if (owner) clearReleased(owner);
      } finally { unlock?.(); this.notify(); }
    })();
    try { await this.releasing; } finally { this.releasing = null; }
  }

  async release() {
    this.closed = true;
    window.removeEventListener('pagehide', this.onPageHide);
    for (const controller of this.controllers.values()) controller.abort();
    await this.releaseOwnership();
    this.channel?.close();
    this.db?.close();
  }

  write(item, remove = false) {
    if (this.closed || this.lockError) return Promise.reject(this.lockError || new Error('生成队列已关闭，请刷新后重试'));
    if (!this.owned) return Promise.reject(new Error('生成队列未取得提交锁'));
    if (this.owner) return this.leaseWrite(item, remove).catch(error => {
      if (error.queueLockLost) this.loseLease(error);
      throw error;
    });
    return new Promise((resolve, reject) => {
      const transaction = this.db.transaction('tasks', 'readwrite');
      const store = transaction.objectStore('tasks');
      if (remove) store.delete(item.id); else store.put(item);
      transaction.oncomplete = () => { this.notify(); resolve(); };
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error || new Error('任务快照保存失败'));
    });
  }

  rows() { return this.items.map(({data, order, ...job}) => ({...job, pendingSubmission:true,...(job.cloud ? {provider:data.engine==='platform_h3'?'platform':'personal',ownerId:data.ownerId,personalScope:data.personalScope,localReceipt:true}: {})})); }
  snapshot(id) { return structuredClone(this.items.find(item => item.id === id)?.data); }

  async add(data, metadata = {}) {
    const snapshot = structuredClone(data);
    const details = structuredClone(metadata);
    return this.withOwnership(async () => {
      const item = { ...details, id:`prepare-${crypto.randomUUID()}`, order:Math.max(Date.now(), (this.items.at(-1)?.order || 0) + 1),
        created_at:Date.now()/1000, status:'queued', phase:'queued', message:'等待准备提示词', data:snapshot};
      await this.write(item);
      this.items.push(item);
      this.changed();
      if (this.busy) this.schedulePrefetch();
      this.drain();
      return item;
    });
  }

  async cancel(id) {
    return this.withOwnership(async () => {
      const item = this.items.find(row => row.id === id);
      if (!item || !['queued','running'].includes(item.status)) return;
      if (item.phase === 'submitting') throw new Error('正在确认生成提交结果，请稍后在生成队列中取消');
      Object.assign(item, {status:'canceled', message:'已取消', completed_at:Date.now()/1000});
      this.controllers.get(id)?.abort();
      await this.write(item);
      this.changed();
    });
  }

  async reconcile(receipts) {
    return this.withOwnership(async () => {
      for(const item of [...this.items]){
        const job=receipts.find(row=>row.requestId===item.id);
        if(item.phase==='submitting' && job){await this.submitted(item,job);await this.write(item,true);this.items=this.items.filter(row=>row!==item);}
      }
    }, false);
  }

  async start() { await this.ready; this.changed(); this.drain(); }

  async retry(id) {
    return this.withOwnership(async () => {
      const item=this.items.find(row=>row.id===id);
      if (!item || !['error','canceled'].includes(item.status)) return;
      if (item.phase==='submitting') throw new Error('提交结果未确认，请先检查服务端生成记录，避免重复任务');
      Object.assign(item,{status:'queued',phase:'queued',message:'等待重新准备素材',error:null,upload:null,completed_at:null,prepared:false});
      await this.write(item);this.changed();this.drain();
    });
  }

  async remove(id) {
    return this.withOwnership(async () => {
      const item=this.items.find(row=>row.id===id);
      if (!item) return;
      if (['queued','running'].includes(item.status)) throw new Error('请先取消任务');
      await this.write(item,true);this.items=this.items.filter(row=>row!==item);this.changed();
    });
  }

  async clearAbnormal(predicate) {
    return this.withOwnership(async () => {
      const removed=[];
      for (const item of [...this.items]) {
        if (!predicate(this.rows().find(row=>row.id===item.id))) continue;
        await this.write(item,true);
        this.items=this.items.filter(row=>row!==item);removed.push(item.id);
      }
      this.changed();return removed;
    });
  }

  // API 助手不占本机 GPU：串行提交的同时提前并发准备后续任务，结果写回快照。
  schedulePrefetch() {
    if (!this.prefetch || !this.busy || !this.owned || this.closed || this.lockError) return;
    for (const item of this.items) {
      if (this.prefetching.size >= this.prefetchLimit) return;
      if (item === this.current || item.status !== 'queued' || item.prepared || this.prefetching.has(item.id)) continue;
      if ((this.canRun && !this.canRun(item.data)) || !this.canPrefetch?.(item.data)) continue;
      const task = this.prefetchItem(item).finally(() => { this.prefetching.delete(item.id); this.schedulePrefetch(); });
      this.prefetching.set(item.id, task);
    }
  }

  async prefetchItem(item) {
    const controller = new AbortController();
    this.controllers.set(item.id, controller);
    const check = () => {
      if (this.lockError) throw this.lockError;
      if (this.closed) throw new Error('生成队列已关闭，请刷新后重试');
      if (item.status !== 'queued') throw new Error('任务已取消');
    };
    try {
      Object.assign(item, {phase:'prompt', message:'正在提前准备提示词'});
      await this.write(item); this.changed();
      const patch = await this.prefetch(item.data, {check, signal:controller.signal, requestId:item.id});
      check();
      if (patch) Object.assign(item.data, patch);
      Object.assign(item, {prepared:true, phase:'queued', message:patch ? '提示词已准备，等待提交生成' : '等待提交生成'});
      await this.write(item);
    } catch {
      // 提前准备失败不改变任务状态；轮到该任务时按正常流程重新准备并报告错误。
      if (item.status === 'queued' && !this.closed && !this.lockError) {
        Object.assign(item, {prepared:true, phase:'queued', message:'等待准备提示词'});
        await this.write(item).catch(() => {});
      }
    } finally {
      if (this.controllers.get(item.id) === controller) this.controllers.delete(item.id);
      this.changed();
    }
  }

  async drain() {
    if (this.busy || this.closed || this.lockError) return;
    if (!this.items.some(item => ['queued','running'].includes(item.status))) return;
    this.busy = true;
    try {
      await this.ready;
      if (!await this.acquire()) return;
      let item;
      while ((item = this.items.find(row => row.status === 'queued' && (!this.canRun || this.canRun(row.data))))) {
        this.current = item;
        // 正在提前准备的任务等其完成，避免同一任务重复调用助手。
        if (this.prefetching.has(item.id)) { await this.prefetching.get(item.id); continue; }
        this.schedulePrefetch();
        const controller = new AbortController();
        this.controllers.set(item.id, controller);
        const check = () => {
          if (this.lockError) throw this.lockError;
          if (this.closed) throw new Error('生成队列已关闭，请刷新后重试');
          if (item.status === 'canceled') throw new Error('任务已取消');
        };
        const stage = async (phase,message) => {
          check();Object.assign(item,{phase,message});await this.write(item);this.changed();
        };
        try {
          Object.assign(item, {status:'running', phase:'prompt', message:'正在准备提示词', started_at:Date.now()/1000});
          await this.write(item);
          check(); this.changed();
          // 例如本地助手与生成共用 GPU：等上一条生成完成后再开始优化，避免中途被卸载。
          if (this.gate) {
            await this.gate(item.data, {check, signal:controller.signal, requestId:item.id, stage});
            check();
            if (item.phase === 'waiting') await stage('prompt', '正在准备提示词');
          }
          let submissionStarted=false;
          const result = await this.run(item.data, {
            check,
            signal:controller.signal,
            requestId:item.id,
            stage,
            submitting:async () => {
              check();
              submissionStarted=true;
              Object.assign(item, {phase:'submitting', message:'正在上传素材并提交生成'});
              await this.write(item);
              this.changed();
            },
            progress:stats => {
              if (item.status === 'canceled') return;
              Object.assign(item,{upload:stats,phase:submissionStarted ? 'submitting' : 'uploading'});
              this.progressed?.(this.rows().find(row=>row.id===item.id));
            },
          });
          if (this.owner) await this.leaseWrite();
          await this.submitted(item, result);
          await this.write(item, true);
          this.items = this.items.filter(row => row !== item);

        } catch (error) {
          if (item.status !== 'canceled') Object.assign(item, {status:'error', completed_at:Date.now()/1000, error_raw:cloudErrorRaw(error), error:cloudErrorText(error), message:cloudErrorText(error)});
          // 不让单个任务的错误或取消阻塞后续任务。
          await this.write(item);
        } finally {
          this.controllers.delete(item.id);
        }
        this.changed();
      }
    } catch (error) {
      if (!this.lockError && !this.closed) throw error;
    } finally {
      this.current = null;
      // 写回提前准备结果仍需持有队列锁。
      await Promise.allSettled([...this.prefetching.values()]);
      this.busy = false; await this.releaseIdle();
    }
  }
}
