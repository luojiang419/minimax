const upscaleSchemes = {
  dlss5:'DLSS 5', dlss:'DLSS', seedvr2:'SeedVR2', vosr2:'VOSR 2.0',
  topaz:'Topaz Video', moody_fps:'Moody + RIFE', realesrgan:'Real-ESRGAN',
};

export function comparisonUpscaleScheme(path) {
  const name = String(path || '').split(/[?#]/, 1)[0].toLowerCase();
  const tagged = /-(dlss5?|seedvr2|vosr2)-[\d.]+x\.mp4$/.exec(name);
  if (tagged) return tagged[1];
  if (/-topaz-[a-z\d-]+-2x\.mp4$/.test(name)) return 'topaz';
  if (/-moody-[\d.]+x-\d+fps-s[\d.]+\.mp4$/.test(name)) return 'moody_fps';
  return /-2x\.mp4$/.test(name) ? 'realesrgan' : undefined;
}

export function comparisonResultLabel(upscaled, scheme) {
  if (!upscaled) return '生成视频';
  return ['生成视频', '超分', upscaleSchemes[scheme]].filter(Boolean).join(' · ');
}

export function renderComparisonPairs(select, hasSource, hasUpscale, selected) {
  const pairs = [];
  if (hasSource || !hasUpscale) pairs.push(['source-generated', '源视频 / 生成视频']);
  if (hasUpscale) {
    pairs.push(['generated-upscaled', '生成视频 / 超分视频']);
    if (hasSource) pairs.push(['source-upscaled', '源视频 / 超分视频']);
  }
  if (!pairs.some(([key]) => key === selected)) {
    selected = hasUpscale ? (hasSource ? 'source-upscaled' : 'generated-upscaled') : 'source-generated';
  }
  select.replaceChildren(...pairs.map(([key, label]) => new Option(label, key, false, selected === key)));
  return selected;
}

export function bindComparisonZoom(stage, select, source, result) {
  const view = {scale:1, x:0, y:0};
  const custom = select.querySelector('option[data-custom-zoom]');
  function apply() {
    const limit = (view.scale - 1) / 2;
    view.x = Math.max(-limit, Math.min(limit, view.x));
    view.y = Math.max(-limit, Math.min(limit, view.y));
    for (const video of [source, result]) {
      video.style.transform = `translate(${view.x * 100}%, ${view.y * 100}%) scale(${view.scale})`;
    }
    stage.classList.toggle('is-zoomed', view.scale > 1);
    const preset = [1, 2, 4, 6, 8].includes(view.scale);
    custom.hidden = preset;
    custom.textContent = `${Number(view.scale.toFixed(2))}×`;
    select.value = preset ? String(view.scale) : custom.value;
  }
  function reset(scale = 1) {
    Object.assign(view, {scale, x:0, y:0});
    stage.classList.remove('is-panning');
    apply();
  }
  select.addEventListener('change', () => { if (select.value !== custom.value) reset(Number(select.value)); });
  stage.addEventListener('wheel', event => {
    if (event.target.closest('button') || !event.deltaY) return;
    const bounds = (event.target.closest('.video-compare-pane') || source.parentElement).getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    event.preventDefault();
    const x = (event.clientX - bounds.left) / bounds.width - .5;
    const y = (event.clientY - bounds.top) / bounds.height - .5;
    const scale = Math.max(1, Math.min(8, view.scale * (event.deltaY < 0 ? 1.15 : 1 / 1.15)));
    view.x = x - (x - view.x) * scale / view.scale;
    view.y = y - (y - view.y) * scale / view.scale;
    view.scale = scale;
    apply();
  }, {passive:false});
  return {view, apply, reset, snapshot() {
    const {width, height} = result.getBoundingClientRect();
    const aspect = width && height ? Math.max(.05, Math.min(10, width / height)) : null;
    return {...view, aspect};
  }};
}

// 复用旧克隆页的双屏联动、划像、缩放、拖动和时间轴交互。
export function bindCloneComparison({getApiBase,onError,exportComparison}) {
const $=id=>document.getElementById(id), toast=onError;
const compareDialog = $("videoCompareDialog");
const compareSource = $("videoCompareSource");
const compareResult = $("videoCompareResult");
const compareSeek = $("videoCompareSeek");
const compareStage = $("videoCompareStage");
const zoom = bindComparisonZoom(compareStage, $('videoCompareZoom'), compareSource, compareResult);
const compareView = zoom.view;
let compareSeeking = false;
let compareJob = null;
let compareVariant = 'original';
let exporting = false;
function setCompareVariant(variant) {
  if (!compareJob) return;
  const result = compareJob.result;
  compareVariant = variant === 'upscaled' && result.upscaled_video ? 'upscaled' : 'original';
  const variants = $('videoCompareVariants');
  if (variants) variants.hidden = !result.upscaled_video;
  for (const [id, value] of [['videoCompareOriginal', 'original'], ['videoCompareUpscaled', 'upscaled']]) {
    const button = $(id);
    if (!button) continue;
    button.classList.toggle('active', compareVariant === value);
    button.setAttribute('aria-pressed', String(compareVariant === value));
  }
  $('videoCompareSourceLabel').textContent = compareJob.upscaleOnly ? '原片 · 未超分' : '源视频';
  $('videoCompareResultLabel').textContent = comparisonResultLabel(compareVariant === 'upscaled',
    compareJob.upscaleScheme || comparisonUpscaleScheme(result.upscaled_video));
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
let compareDrag = null;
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
}
function applyCompareWipe() {
  const split = Number($("videoCompareWipe").value);
  $("videoCompareStage").style.setProperty("--compare-split", `${split}%`);
}
function closeVideoCompare() {
  compareDrag = null;
  zoom.reset();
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
function setCompareJob(job, variant) {
  compareJob = job;
  const sourceUrl = job.source_url || (!job.allow_empty_source
    ? getApiBase()+'/api/clone/openjutsu/tasks/'+encodeURIComponent(job.id)+'/source'
    : '');
  if (sourceUrl && compareSource.getAttribute('src') !== sourceUrl) compareSource.src = sourceUrl;
  if (!sourceUrl && compareSource.hasAttribute('src')) {
    compareSource.removeAttribute('src');
    compareSource.load();
  }
  compareStage.classList.toggle('without-source', !sourceUrl);
  $('exportVideoCompare').disabled = exporting || !sourceUrl;
  compareDialog.querySelectorAll('[data-compare-mode]').forEach(button => button.disabled = !sourceUrl);
  setCompareVariant(variant);
}
async function openVideoCompare(job) {
  if (!job.result?.video || !(job.source_url||job.request?.source_id||job.request?.depth_id||job.allow_empty_source)) {toast('原参考视频或生成视频不可用，无法对比');return;}
  closeVideoCompare();
  document.querySelector('#resultVideo')?.pause(); document.querySelector('#sourceVideo')?.pause();
  compareSource.muted=true;
  setCompareJob(job, job.variant || (job.result.upscaled_video?'upscaled':'original'));
  $('videoCompareTitle').textContent=job.title||`复刻 ${job.id.slice(0,6)} · ${job.request?.source_name||'参考视频'}`;
  compareSeek.value=0;$('videoCompareWipe').value=50;applyCompareWipe();setCompareMode('split');
  $('videoComparePlay').textContent='播放';syncCompareFrame();compareDialog.showModal();$('videoComparePlay').focus();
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
$("videoCompareOriginal")?.addEventListener("click", () => setCompareVariant('original'));
$("videoCompareUpscaled")?.addEventListener("click", () => setCompareVariant('upscaled'));
$("videoCompareWipe").addEventListener("input", applyCompareWipe);
compareStage.addEventListener('pointerdown', event => {
  if (event.button !== 0 || event.target.closest('button')) return;
  const bounds = compareStage.getBoundingClientRect();
  const splitX = bounds.left + bounds.width * Number($("videoCompareWipe").value) / 100;
  const wipe = compareStage.classList.contains('wipe') && Math.abs(event.clientX - splitX) < 24;
  if (!wipe && compareView.scale === 1) return;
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
    zoom.apply();
  }
});
function stopCompareDrag() { compareDrag = null; compareStage.classList.remove('is-panning'); }
compareStage.addEventListener('pointerup', stopCompareDrag);
compareStage.addEventListener('pointercancel', stopCompareDrag);
$("videoComparePlay").addEventListener("click", toggleVideoCompare);
$("exportVideoCompare").addEventListener("click", async () => {
  if (!compareJob || exporting || !compareSource.getAttribute('src')) return;
  const button = $("exportVideoCompare");
  exporting = true;
  button.disabled = true;
  button.textContent = "正在导出…";
  try {
    await exportComparison(compareJob, compareVariant, zoom.snapshot());
  } catch (error) { toast(error.message); }
  finally { exporting = false; button.disabled = !compareSource.getAttribute('src'); button.textContent = "导出对比视频"; }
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
compareSource.addEventListener('loadedmetadata', () => {
  compareSource.currentTime = Math.min(compareResult.currentTime, compareSource.duration || compareResult.currentTime);
  if (!compareResult.paused) compareSource.play().catch(() => {});
});
compareSource.addEventListener("error", () => toast("原参考视频无法加载，请检查任务素材"));
compareResult.addEventListener("error", () => toast("生成视频无法加载，请检查任务文件"));
return {open:openVideoCompare,close:closeVideoCompare,update:job=>{
  if(compareJob?.id===job.id) setCompareJob(job, job.variant || compareVariant);
}};
}
