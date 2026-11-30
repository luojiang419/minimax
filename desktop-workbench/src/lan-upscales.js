// 从服务器实际成片关联超分，不依赖服务器桌面的浏览器状态。
export function upscaleSourceName(filename) {
  return filename.replace(/-(?:dlss5?-[0-9]+(?:\.[0-9]{1,2})?x|2x)\.mp4$/i, '.mp4');
}
export function attachServerUpscales(jobs, works) {
  const bySource = new Map();
  for (const work of works) {
    const source = upscaleSourceName(work.filename);
    if (source !== work.filename && (!bySource.has(source) || work.created_at > bySource.get(source).created_at)) bySource.set(source, work);
  }
  return jobs.map(job => {
    const filename = decodeURIComponent((job.output || '').split('/').pop());
    const variant = bySource.get(filename);
    return variant ? {...job, upscale:{status:'done', output:variant.output, filename:variant.filename}} : job;
  });
}
export async function serverUpscaleWorks(api) {
  const items = [];
  let page;
  do {
    page = await api('/api/works/page?'+new URLSearchParams({media_type:'upscaled',limit:200,offset:items.length,order:'desc'}));
    items.push(...page.items);
  } while (page.has_more);
  return items;
}
