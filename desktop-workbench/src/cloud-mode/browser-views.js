import {buildCloudPayload} from '../cloud-h3.js';

const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const terminal = ['succeeded','failed','cancelled'];
let draftKey = crypto.randomUUID(), pendingPayload = null, submitting = false;

export function renderBrowserWorkbench(root, wallet) {
  root.innerHTML=`<div class="page-head"><div><span class="eyebrow">CLOUD CREATION</span><h1>视频创作</h1><p>上传素材、描述画面，云端完成 H3 视频生成。</p></div><span class="badge success">可用 ${Number(wallet.available).toLocaleString()} 积分</span></div>
  <form id="browserGenerate" class="panel creation-panel">
    <label class="field"><span>创作提示词</span><textarea name="prompt" maxlength="7000" rows="7" required placeholder="描述主体、动作、场景、运镜和声音；多参考素材可用 [图片1]、[视频1]、[音频1] 引用。"></textarea></label>
    <div class="creation-options"><label class="field"><span>生成模式</span><select name="mode"><option value="text">文生视频</option><option value="frames">首尾帧</option><option value="references">多参考素材</option></select></label>
    <label class="field"><span>分辨率</span><select name="resolution">${['480P','768P','1080P','2K','4K'].map(x=>`<option>${x}</option>`).join('')}</select></label>
    <label class="field"><span>画幅</span><select name="ratio">${['16:9','9:16','1:1','4:3','3:4','21:9'].map(x=>`<option>${x}</option>`).join('')}</select></label>
    <label class="field"><span>时长（秒）</span><input name="duration" type="number" min="4" max="30" value="5" step="1" required></label></div>
    <div class="creation-options" id="browserFrames" hidden><label class="field"><span>首帧图片</span><input name="first_frame" type="file" accept="image/png,image/jpeg,image/webp"></label><label class="field"><span>尾帧图片（可选）</span><input name="last_frame" type="file" accept="image/png,image/jpeg,image/webp"></label></div>
    <label class="field" id="browserReferences" hidden><span>参考素材（最多 9 张图片、3 段视频、3 段音频，总计 12 份）</span><input name="references" type="file" multiple accept="image/png,image/jpeg,image/webp,video/mp4,video/webm,audio/mpeg,audio/wav,audio/mp4"><small>视频不超过 50 MiB、音频不超过 15 MiB；所有素材合计受请求容量限制。</small></label>
    <div class="notice section-gap">提交时预占积分，失败或取消后释放；成功按实际规格结算。账号、充值、任务及参考素材保存在服务器。</div>
    <div class="button-row section-gap"><button class="btn primary" type="submit">提交云端生成</button><button class="btn ghost" type="button" data-open="works">查看我的任务</button><span id="browserQuote" class="subtext" role="status"></span></div>
    <p id="browserSubmission" class="subtext section-gap" role="status"></p>
  </form>`;
  const form=root.querySelector('form');
  form.addEventListener('input',()=>{if(!submitting){pendingPayload=null;draftKey=crypto.randomUUID()}});
  form.addEventListener('change',()=>{
    const mode=form.elements.mode.value;
    root.querySelector('#browserFrames').hidden=mode!=='frames';
    root.querySelector('#browserReferences').hidden=mode!=='references';
  });
}

export function updateBrowserQuote(root, rates) {
  const form=root.querySelector('#browserGenerate');if(!form)return;
  const update=()=>{
    const points=Number(rates?.[form.elements.resolution.value])*Number(form.elements.duration.value);
    root.querySelector('#browserQuote').textContent=Number.isFinite(points)?`预计预占 ${points} 积分`:'计费以服务端报价为准';
  };
  form.addEventListener('input',update);form.addEventListener('change',update);update();
}

export async function submitBrowserJob(form, api, toast, sync) {
  if(submitting)return;
  submitting=true;
  const button=form.querySelector('[type=submit]'),status=form.querySelector('#browserSubmission');
  const owner=api.userId();
  const controls=[...form.elements];controls.forEach(el=>el.disabled=true);
  button.textContent='准备并上传素材…';
  status.textContent='正在准备生成请求，请保留页面。';
  try {
    if(!pendingPayload){
      const mode=form.elements.mode.value;
      const files=[...form.elements.references.files];
      const frames={};
      for(const role of ['first_frame','last_frame']){const file=form.elements[role].files[0];if(file)frames[role]={file};}
      if(mode==='frames'&&!frames.first_frame)throw new Error('请选择首帧图片');
      pendingPayload=await buildCloudPayload({prompt:form.elements.prompt.value,resolution:`${form.elements.resolution.value}|${form.elements.ratio.value}`,duration:form.elements.duration.value,mode:mode==='text'?'frames':mode,
        frames:mode==='frames'?frames:{},references:files.map(file=>({file,video:file.type.startsWith('video/'),audio:file.type.startsWith('audio/')}))});
    }
    if(owner!==api.userId())throw new Error('登录账号已变化，请重新提交');
    // 报价只依赖规格；素材在正式提交时上传一次，避免手机重复传输大文件。
    const quotePayload={...pendingPayload,content:pendingPayload.content.filter(item=>item.type==='text')};
    const quote=await api.request('/jobs/quote',{method:'POST',body:JSON.stringify({payload:quotePayload})});
    button.textContent=`提交中 · ${quote.points} 积分`;
    const result=await api.submit(pendingPayload,draftKey);
    // 保留已成功请求的编号；网络不确定或重复点击时由服务端幂等返回同一任务。
    status.textContent=`任务已提交：${result.task_id}。请在“我的作品”查看进度；修改内容后可创建新任务。`;
    toast('任务已提交，生成记录已保存在服务器');
    await sync();
  } catch(error) {
    status.textContent=error.message||String(error);
    toast(error);
  } finally {
    submitting=false;controls.forEach(el=>el.disabled=false);button.textContent='提交云端生成';
  }
}

export function renderBrowserWorks(root,jobs,statusBadge,when) {
  const rows=[...jobs].sort((a,b)=>new Date(b.created_at)-new Date(a.created_at));
  root.innerHTML=`<div class="page-head"><div><span class="eyebrow">MY CREATIONS</span><h1>我的作品</h1><p>从服务器读取当前账号最近 100 条生成任务，换设备登录也能查看。</p></div><button class="btn primary" data-open="workbench">＋ 创作视频</button></div><section class="panel"><div class="list">${rows.map(job=>`<div class="list-row"><div><strong>${esc(job.resolution)} · ${esc(job.ratio)} · ${job.duration} 秒</strong><small>${when(job.created_at)} · ${esc(job.id)}</small>${job.error?`<p class="job-error">${esc(job.error)}</p>`:''}<small>${terminal.includes(job.status)?`实际扣费 ${job.charged_points||0}`:`预占 ${job.quoted_points||0}`} 积分</small></div><div class="button-row">${statusBadge(job.status)}${job.status==='succeeded'?`<button class="btn small" data-browser-play="${esc(job.id)}">播放 / 下载</button>`:['queued','running','submitting'].includes(job.status)?`<button class="btn small" data-cancel="${esc(job.id)}">取消</button>`:''}</div></div>`).join('')||'<div class="empty">还没有生成任务，开始你的第一段创作。</div>'}</div></section>`;
}

export async function playBrowserJob(id,api,modal,toast) {
  const owner=api.userId();
  const job=await api.request(`/jobs/${encodeURIComponent(id)}`);
  if(owner!==api.userId())return;
  let url;
  try{url=new URL(job.result_url);if(url.protocol!=='https:')throw new Error();}catch{return toast('成片地址暂不可用，请稍后刷新重试');}
  modal(`<div class="modal-head"><h2>云端作品</h2><button class="icon-btn" data-close aria-label="关闭">×</button></div><video class="browser-video" controls playsinline src="${esc(url.href)}"></video><div class="button-row section-gap"><a class="btn primary" href="${esc(url.href)}" target="_blank" rel="noopener noreferrer" download>打开 / 下载原片</a><span class="subtext">如浏览器直接播放，可在视频菜单中保存。</span></div>`,'wide');
}
