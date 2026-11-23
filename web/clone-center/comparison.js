// 复用旧克隆页的双屏联动、划像、缩放、拖动和时间轴交互。
export function bindCloneComparison({getApiBase,onError,exportComparison,onVariant=()=>{}}) {
const $=id=>document.getElementById(id), toast=onError;
const compareDialog = $("videoCompareDialog");
const compareSource = $("videoCompareSource");
const compareResult = $("videoCompareResult");
const compareSeek = $("videoCompareSeek");
const compareStage = $("videoCompareStage");
let compareSeeking = false;
let compareJob = null;
let compareVariant = 'original';
function setCompareVariant(variant) {
  if (!compareJob) return;
  const result = compareJob.result;
  onVariant(variant);
  compareVariant = variant === 'upscaled' && result.upscaled_video ? 'upscaled' : 'original';
  $("videoCompareVariants").hidden = !result.upscaled_video;
  for (const [id, value] of [['videoCompareOriginal', 'original'], ['videoCompareUpscaled', 'upscaled']]) {
    const button = $(id);
    button.classList.toggle('active', compareVariant === value);
    button.setAttribute('aria-pressed', String(compareVariant === value));
  }
  $("videoCompareResultLabel").textContent = compareVariant === 'upscaled' ? '生成视频 · 超分' : '生成视频 · 未超分';
  const src = new URL(compareVariant === 'upscaled' ? result.upscaled_video : result.original_video || result.video, getApiBase()+'/').href;
  if (compareResult.getAttribute('src') === src) return;
  const position = compareResult.currentTime || 0;
  const resume = !compareResult.paused && Boolean(compareResult.getAttribute('src'));
  compareResult.pause();
  compareSource.pause();
  compareResult.onloadedmetadata = () => {
    compareResult.onloadedmetadata = null;
    compareResult.currentTime = Math.min(position, compareResult.duration || position);
    compareSource.currentTime = Math.min(compareResult.currentTime, compareSource.duration || compareResult.currentTime);
    syncCompareFrame();
    if (resume) {
      compareResult.play().catch(() => {});
      compareSource.play().catch(() => {});
    }
  };
  compareResult.src = src;
}
const compareView = {scale:1, x:0, y:0};
let compareDrag = null;
function applyCompareView() {
  for (const video of [compareSource, compareResult]) {
    const bounds = video.parentElement.getBoundingClientRect();
    video.style.transform = `translate(${compareView.x * bounds.width}px, ${compareView.y * bounds.height}px) scale(${compareView.scale})`;
  }
  compareStage.classList.toggle('is-zoomed', compareView.scale > 1);
}
function resetCompareView() {
  Object.assign(compareView, {scale:1, x:0, y:0});
  compareStage.classList.remove('is-panning');
  applyCompareView();
}
function compareTime(seconds) {
  const value = Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : 0;
  return `${Math.floor(value / 60)}:${String(value % 60).padStart(2, "0")}`;
}
function syncCompareFrame() {
  const duration = Number.isFinite(compareResult.duration) ? compareResult.duration : 0;
  if (!compareSeeking) compareSeek.value = duration ? Math.round(compareResult.currentTime / duration * 1000) : 0;
  $("videoCompareTime").textContent = `${compareTime(compareResult.currentTime)} / ${compareTime(duration)}`;
  if (compareSource.readyState && Math.abs(compareSource.currentTime - compareResult.currentTime) > 0.12) {
    compareSource.currentTime = Math.min(compareResult.currentTime, compareSource.duration || compareResult.currentTime);
  }
}
function setCompareMode(mode) {
  const wipe = mode === "wipe";
  $("videoCompareStage").classList.toggle("wipe", wipe);
  $("videoCompareWipe").hidden = !wipe;
  $("videoCompareDivider").hidden = !wipe;
  compareDialog.querySelectorAll("[data-compare-mode]").forEach(button => {
    button.classList.toggle("active", button.dataset.compareMode === mode);
    button.setAttribute("aria-pressed", String(button.dataset.compareMode === mode));
  });
  applyCompareView();
}
function applyCompareWipe() {
  const split = Number($("videoCompareWipe").value);
  $("videoCompareStage").style.setProperty("--compare-split", `${split}%`);
}
function closeVideoCompare() {
  compareDrag = null;
  resetCompareView();
  compareResult.pause();
  compareSource.pause();
  compareResult.onloadedmetadata = null;
  if (!compareJob?.source_url && compareSource.getAttribute('src')?.startsWith('blob:')) URL.revokeObjectURL(compareSource.src);
  compareResult.removeAttribute("src");
  compareSource.removeAttribute("src");
  compareResult.load();
  compareSource.load();
  compareJob = null;
  if (compareDialog.open) compareDialog.close();
}
async function openVideoCompare(job) {
  if (!job.result?.video || !(job.source_url||job.request?.source_id||job.request?.depth_id||job.allow_empty_source)) {toast('原参考视频或生成视频不可用，无法对比');return;}
  closeVideoCompare(); compareJob=job;
  document.querySelector('#resultVideo')?.pause(); document.querySelector('#sourceVideo')?.pause();
  if(job.source_url)compareSource.src=job.source_url;else if(!job.allow_empty_source)compareSource.src=getApiBase()+'/api/clone/openjutsu/tasks/'+encodeURIComponent(job.id)+'/source';
  compareStage.classList.toggle('without-source',!compareSource.getAttribute('src'));
  $('exportVideoCompare').disabled=!compareSource.getAttribute('src');
  compareDialog.querySelectorAll('[data-compare-mode]').forEach(button=>button.disabled=!compareSource.getAttribute('src'));
  compareSource.muted=true; setCompareVariant(job.result.upscaled_video?'upscaled':'original');
  $('videoCompareTitle').textContent=job.title||`复刻 ${job.id.slice(0,6)} · ${job.request?.source_name||'参考视频'}`;
  compareSeek.value=0;$('videoCompareWipe').value=50;applyCompareWipe();setCompareMode('split');
  $('videoComparePlay').textContent='播放';syncCompareFrame();compareDialog.showModal();resetCompareView();$('videoComparePlay').focus();
}
function toggleVideoCompare() {
  if (compareResult.paused) {
    compareSource.currentTime = Math.min(compareResult.currentTime, compareSource.duration || compareResult.currentTime);
    compareResult.play().catch(() => {});
    compareSource.play().catch(() => {});
  } else {
    compareResult.pause();
    compareSource.pause();
  }
}
compareDialog.querySelectorAll("[data-compare-mode]").forEach(button => button.addEventListener("click", () => setCompareMode(button.dataset.compareMode)));
$("videoCompareOriginal").addEventListener("click", () => setCompareVariant('original'));
$("videoCompareUpscaled").addEventListener("click", () => setCompareVariant('upscaled'));
$("videoCompareWipe").addEventListener("input", applyCompareWipe);
compareStage.addEventListener('wheel', event => {
  if (event.target.closest('button')) return;
  event.preventDefault();
  const pane = event.target.closest('.video-compare-pane') || compareStage.querySelector('.video-compare-pane.source');
  const bounds = pane.getBoundingClientRect();
  const px = (event.clientX - bounds.left - bounds.width / 2) / bounds.width;
  const py = (event.clientY - bounds.top - bounds.height / 2) / bounds.height;
  const nextScale = Math.max(1, Math.min(5, compareView.scale * (event.deltaY < 0 ? 1.15 : 1 / 1.15)));
  compareView.x = px - (px - compareView.x) * nextScale / compareView.scale;
  compareView.y = py - (py - compareView.y) * nextScale / compareView.scale;
  compareView.scale = nextScale;
  if (nextScale === 1) compareView.x = compareView.y = 0;
  applyCompareView();
}, {passive:false});
compareStage.addEventListener('pointerdown', event => {
  if (event.button !== 0 || event.target.closest('button')) return;
  const bounds = compareStage.getBoundingClientRect();
  const splitX = bounds.left + bounds.width * Number($("videoCompareWipe").value) / 100;
  const wipe = compareStage.classList.contains('wipe') && Math.abs(event.clientX - splitX) < 24;
  event.preventDefault();
  compareDrag = {kind:wipe ? 'wipe' : 'pan', startX:event.clientX, startY:event.clientY, x:compareView.x, y:compareView.y, width:bounds.width, height:bounds.height};
  compareStage.setPointerCapture(event.pointerId);
  if (!wipe) compareStage.classList.add('is-panning');
});
compareStage.addEventListener('pointermove', event => {
  if (!compareDrag) return;
  if (compareDrag.kind === 'wipe') {
    const bounds = compareStage.getBoundingClientRect();
    $("videoCompareWipe").value = Math.max(0, Math.min(100, Math.round((event.clientX - bounds.left) / bounds.width * 100)));
    applyCompareWipe();
  } else {
    const paneWidth = compareStage.classList.contains('wipe') ? compareDrag.width : compareDrag.width / 2;
    compareView.x = compareDrag.x + (event.clientX - compareDrag.startX) / paneWidth;
    compareView.y = compareDrag.y + (event.clientY - compareDrag.startY) / compareDrag.height;
    applyCompareView();
  }
});
function stopCompareDrag() { compareDrag = null; compareStage.classList.remove('is-panning'); }
compareStage.addEventListener('pointerup', stopCompareDrag);
compareStage.addEventListener('pointercancel', stopCompareDrag);
$("videoComparePlay").addEventListener("click", toggleVideoCompare);
$("exportVideoCompare").addEventListener("click", async () => {
  if (!compareJob) return;
  const button = $("exportVideoCompare");
  button.disabled = true;
  button.textContent = "正在导出…";
  try {
    await exportComparison(compareJob, compareVariant);
  } catch (error) { toast(error.message); }
  finally { button.disabled = false; button.textContent = "导出对比视频"; }
});
$("closeVideoCompare").addEventListener("click", closeVideoCompare);
compareDialog.addEventListener("close", () => { if (!compareDialog.open) closeVideoCompare(); });
compareDialog.addEventListener("click", event => { if (event.target === compareDialog) closeVideoCompare(); });
compareDialog.addEventListener("keydown", event => {
  if (event.code !== "Space" || event.repeat || event.target.matches("input[type=text], textarea, select") || event.target.isContentEditable) return;
  event.preventDefault();
  event.stopPropagation();
  toggleVideoCompare();
}, true);
compareSeek.addEventListener("pointerdown", () => { compareSeeking = true; });
compareSeek.addEventListener("input", () => {
  const duration = compareResult.duration || compareSource.duration || 0;
  const target = duration * Number(compareSeek.value) / 1000;
  compareResult.currentTime = target;
  compareSource.currentTime = Math.min(target, compareSource.duration || target);
  syncCompareFrame();
});
compareSeek.addEventListener("change", () => { compareSeeking = false; syncCompareFrame(); });
compareResult.addEventListener("timeupdate", syncCompareFrame);
compareResult.addEventListener("durationchange", syncCompareFrame);
compareResult.addEventListener("play", () => { $("videoComparePlay").textContent = "暂停"; $("videoComparePlay").setAttribute("aria-label", "暂停"); });
compareResult.addEventListener("pause", () => { compareSource.pause(); $("videoComparePlay").textContent = "播放"; $("videoComparePlay").setAttribute("aria-label", "播放"); });
compareResult.addEventListener("ended", () => compareSource.pause());
compareSource.addEventListener("error", () => toast("原参考视频无法加载，请检查任务素材"));
compareResult.addEventListener("error", () => toast("生成视频无法加载，请检查任务文件"));
return {open:openVideoCompare,close:closeVideoCompare,update:job=>{if(compareJob?.id===job.id){compareJob=job;setCompareVariant(compareVariant);}}};
}
