import {cloudErrorText} from './cloud-error-zh.js';
// 上游终态以普通文字展示；长审核原因可以滚动、复制，不执行其中的 HTML。
export class CloudErrorCenter {
  seen = new Set();
  pending = [];
  constructor() {
    try {this.seen=new Set(JSON.parse(localStorage.getItem('minimax-cloud-failure-notices-v1')||'[]'));} catch {}
  }
  show(job, force = false) {
    const reason = cloudErrorText(job.error || job.message || '云端任务生成失败，平台未返回具体原因。', {code:job.error_code});
    let hash=2166136261;
    for (const char of reason) hash=Math.imul(hash^char.codePointAt(0),16777619)>>>0;
    const key = `${job.id}:${job.status}:${hash}`;
    if (!force && this.seen.has(key)) return;
    this.seen.add(key);
    try {localStorage.setItem('minimax-cloud-failure-notices-v1',JSON.stringify([...this.seen].slice(-500)));} catch {}
    this.pending.push({job,reason});
    this.next();
  }
  next() {
    if (this.dialog?.open || !this.pending.length) return;
    const {job,reason} = this.pending.shift();
    if (!this.dialog) {
      const dialog = document.createElement('dialog');
      dialog.className = 'cloud-error-dialog';
      dialog.setAttribute('aria-labelledby','cloud-error-title');
      const title = document.createElement('h2');
      title.id = 'cloud-error-title';
      const task = document.createElement('p');
      task.className = 'cloud-error-task';
      const detail = document.createElement('div');
      detail.className = 'cloud-error-reason';
      const actions = document.createElement('div');
      actions.className = 'cloud-error-actions';
      const copy = document.createElement('button');
      copy.type = 'button'; copy.textContent = '复制原因';
      copy.onclick = async () => {
        try { await navigator.clipboard.writeText(detail.textContent); copy.textContent = '已复制'; }
        catch { copy.textContent = '请手动选择文字复制'; }
      };
      const close = document.createElement('button');
      close.type = 'button'; close.textContent = '关闭'; close.onclick = () => dialog.close();
      actions.append(copy,close); dialog.append(title,task,detail,actions);
      dialog.addEventListener('close',()=>this.next());
      document.body.append(dialog);
      this.dialog = dialog;
    }
    this.dialog.querySelector('h2').textContent = job.cloudStatus === 'needs_review' ? '任务需要核对' : '生成失败';
    this.dialog.querySelector('.cloud-error-task').textContent = `任务 ${job.id}`;
    this.dialog.querySelector('.cloud-error-reason').textContent = reason;
    this.dialog.querySelector('button').textContent = '复制原因';
    this.dialog.showModal();
  }
}
