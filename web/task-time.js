// 各页面统一使用生成实际开始时间，不把排队与素材上传计入生成耗时。
export function taskSeconds(job, now = Date.now()/1000) {
  if (!job || job.pendingSubmission || job.status === 'queued') return null;
  const timestamp = value => {
    if (value == null || value === '') return 0;
    const number = Number(value);
    return Number.isFinite(number) ? number : Date.parse(value)/1000 || 0;
  };
  const active = ['running','processing'].includes(job.status);
  const start = timestamp(job.running_at || job.started_at);
  const end = active ? now : timestamp(job.completed_at || job.finished_at);
  const recorded = job.elapsed_seconds ?? job.run_seconds;
  if (active && start > 0) return Math.max(0,now-start);
  if (recorded != null && recorded !== '' && Number.isFinite(Number(recorded))) return Math.max(0,Number(recorded));
  return start > 0 && end >= start ? end-start : null;
}

export function durationText(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return '--';
  const total=Math.max(0,Math.floor(seconds)),hours=Math.floor(total/3600),minutes=Math.floor(total%3600/60);
  return `${hours?`${hours} 时 `:''}${hours||minutes?`${minutes} 分 `:''}${total%60} 秒`;
}

export function taskTimeLabel(job) {
  if (job.pendingSubmission || job.status === 'queued') return '';
  return `${['running','processing'].includes(job.status)?'已用':'耗时'} ${durationText(taskSeconds(job))}`;
}
