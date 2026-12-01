const host = document.querySelector('.depth-tool');
const field = id => host.querySelector('#depth-' + id);
const original = field('original');
const resultVideo = field('result');
const defaults = {far_point:0, near_point:100, midtone:0, contrast:100, brightness:0, smooth:0, invert:false};
const sliders = [
  ['far_point', '远景黑点', 0, 99],
  ['near_point', '近景白点', 1, 100],
  ['midtone', '中间调', -100, 100],
  ['contrast', '对比度', 0, 300],
  ['brightness', '亮度', -100, 100],
  ['smooth', '平滑', 0, 50],
];
const example = new URL('/_depth-preview/example.mp4', location.origin).href;
let sourceFile = null;
let originalUrl = new URL('/_depth-preview/source.mp4', location.origin).href;
let applied = {url:example, start:0, end:6, version:1, controls:{...defaults}, example:true};
let baseUrl = example;
let controls = {...defaults};
let busy = false;
let playing = false;

for (const [key, name, min, max] of sliders) {
  const label = document.createElement('label');
  label.className = 'depth-slider';
  const title = document.createElement('span');
  title.textContent = name;
  const value = document.createElement('output');
  const input = document.createElement('input');
  Object.assign(input, {id:'depth-control-' + key, type:'range', min, max, value:defaults[key]});
  input.dataset.control = key;
  value.htmlFor = input.id;
  input.setAttribute('aria-label', name);
  label.append(title, value, input);
  field('sliders').append(label);
}
const adjustmentInputs = [...field('sliders').querySelectorAll('input')];
const dirty = () => applied && Object.keys(defaults).some(key => controls[key] !== applied.controls[key]);
const range = () => ({start:Number(field('in').value), end:Number(field('out').value)});
const timeline = () => applied ?? range();
const view = value => {
  host.querySelector('.depth-media-grid').dataset.view = value;
  host.querySelectorAll('button[data-view]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.view === value)));
};
const status = (message, error = false) => {
  field('status').textContent = message;
  field('status').dataset.error = String(error);
};
const clock = value => {
  const centiseconds = Math.round(Math.max(0, value) * 100);
  const pad = number => String(number).padStart(2,'0');
  return pad(Math.floor(centiseconds / 6000)) + ':' + pad(Math.floor(centiseconds / 100) % 60) + '.' + pad(centiseconds % 100);
};

function choosePane(pane) {
  for (const button of host.querySelectorAll('[data-depth-pane]')) button.setAttribute('aria-pressed', String(button.dataset.depthPane === pane));
  field('extract-pane').hidden = pane !== 'extract';
  field('adjust-pane').hidden = pane !== 'adjust';
}

function pause() {
  playing = false;
  original.pause();
  resultVideo.pause();
  field('play').textContent = '▶';
  field('play').setAttribute('aria-label','播放');
}

function seek(value) {
  const {start, end} = timeline();
  const seconds = Math.min(Math.max(value, 0), Math.max(0, end - start));
  if (original.readyState) original.currentTime = start + seconds;
  if (resultVideo.readyState && applied) resultVideo.currentTime = Math.min(seconds, resultVideo.duration);
  field('seek').value = seconds;
  field('current').textContent = clock(seconds);
}

function updateRange() {
  const {start, end} = range();
  field('range-info').textContent = '选中 ' + Math.max(0, end - start).toFixed(1) + ' 秒';
  const span = timeline();
  const duration = Math.max(0, span.end - span.start);
  field('seek').max = duration;
  field('end').textContent = clock(duration);
  field('extract').disabled = busy || !original.readyState || !field('in').value || !field('out').value || end <= start || start < 0 || end > original.duration;
}

function syncControls() {
  for (const input of adjustmentInputs) {
    const value = controls[input.dataset.control];
    input.value = value;
    input.previousElementSibling.textContent = value;
  }
  field('invert').checked = controls.invert;
}

function update() {
  const draft = dirty();
  const url = draft ? baseUrl : applied?.url;
  if (url && resultVideo.src !== url) {
    pause();
    resultVideo.src = url;
  } else if (!url && resultVideo.hasAttribute('src')) {
    resultVideo.removeAttribute('src');
    resultVideo.load();
  }
  const spread = Math.max(1, controls.near_point - controls.far_point);
  const contrast = controls.contrast / spread;
  const brightness = Math.max(.05, 1 + (controls.brightness + controls.midtone * .4 + 50 - (controls.near_point + controls.far_point) / 2) / 100);
  resultVideo.style.filter = draft ? 'contrast(' + contrast + ') brightness(' + brightness + ') blur(' + (controls.smooth / 13) + 'px) invert(' + Number(controls.invert) + ')' : '';
  field('preview-label').textContent = draft ? '调参预览' : '深度视频';
  field('result-empty').hidden = Boolean(applied);
  field('result-title').textContent = applied ? (applied.example ? '示例深度视频' : '当前深度视频') : '等待提取';
  field('result-details').textContent = applied
    ? '版本 ' + applied.version + '  ·  ' + (applied.end - applied.start).toFixed(1) + ' 秒  ·  ' + (draft ? '有未应用的调整' : '可作为视频参考')
    : '提取完成后可调参，并发送为视频参考。';
  host.querySelector('[data-depth-pane="adjust"]').disabled = !applied || busy;
  field('apply').disabled = !draft || busy;
  field('send').disabled = !applied || draft || busy;
  field('save').disabled = field('send').disabled || Boolean(applied?.saved);
  field('save').textContent = applied?.saved ? '已保存到作品管理' : '保存到作品管理';
  field('extract').textContent = busy && !field('extract-pane').hidden ? '正在提取…' : applied ? '重新提取' : '提取深度视频';
  field('file').disabled = busy;
  updateRange();
}

async function call(action, options, body) {
  const query = new URLSearchParams(options);
  const response = await fetch('/_depth-preview/' + action + '?' + query, {method:'POST', body});
  if (!response.ok) throw new Error((await response.json()).detail);
  return response;
}

function run(message, action) {
  return async () => {
    pause();
    busy = true;
    status(message);
    update();
    try {
      await action();
    } catch (error) {
      status(error.message, true);
    } finally {
      busy = false;
      update();
    }
  };
}

function replaceApplied(blob, settings) {
  if (applied?.url.startsWith('blob:') && applied.url !== baseUrl) URL.revokeObjectURL(applied.url);
  applied = {...settings, url:URL.createObjectURL(blob), version:(applied?.version || 0) + 1, example:false, saved:false};
}

field('extract').onclick = run('正在为所选区间准备演示深度视频…', async () => {
  const clip = range();
  const response = await call('extract', {...clip, mode:field('mode').value, model:field('model').value}, sourceFile);
  const blob = await response.blob();
  if (baseUrl?.startsWith('blob:')) URL.revokeObjectURL(baseUrl);
  controls = {...defaults};
  replaceApplied(blob, {...clip, controls:{...defaults}});
  baseUrl = applied.url;
  syncControls();
  view('compare');
  seek(0);
  status('提取完成。可调整深度参数、保存到作品管理或发送为视频参考。');
});

field('apply').onclick = run('正在应用深度参数…', async () => {
  const next = {...controls};
  const body = baseUrl === example ? null : await (await fetch(baseUrl)).arrayBuffer();
  const response = await call('adjust', next, body);
  const blob = await response.blob();
  replaceApplied(blob, {...applied, controls:next});
  status('参数已应用到版本 ' + applied.version + '。保存和发送将使用此版本。');
});

function appliedFilename() {
  const stem = field('file-name').textContent.replace(/\.[^.]+$/, '');
  return stem + '・深度-v' + applied.version + '.mp4';
}

async function appliedFile() {
  const response = await fetch(applied.example ? '/_depth-preview/example/data' : applied.url);
  return new Blob([await response.arrayBuffer()], {type:'video/mp4'});
}

field('save').onclick = run('正在保存深度视频…', async () => {
  const blob = await appliedFile();
  const {videoWidth, videoHeight} = resultVideo;
  const response = await call('works', {
    filename:appliedFilename(),
    duration:(applied.end - applied.start).toFixed(2),
    resolution:videoWidth ? videoWidth + 'x' + videoHeight : '',
  }, blob);
  applied.saved = await response.json();
  status('版本 ' + applied.version + ' 已保存，可在作品管理中查看。');
});

field('send').onclick = run('正在把已应用版本加入视频创作…', async () => {
  const blob = await appliedFile();
  const filename = appliedFilename();
  document.querySelector('.dock [data-target="workbench"]').click();
  document.querySelector('[data-work-mode="references"]').click();
  const transfers = new DataTransfer();
  transfers.items.add(new File([blob], filename,{type:'video/mp4'}));
  const grid = document.querySelector('.asset-grid');
  grid.dispatchEvent(new DragEvent('drop',{bubbles:true, cancelable:true, dataTransfer:transfers}));
  if (![...grid.querySelectorAll('[title]')].some(item => item.title === filename)) {
    const summary = document.querySelector('.asset-summary').textContent;
    if (summary.includes('超出数量限制')) {
      document.querySelector('[data-tool-target="depth-video"]').click();
      throw new Error('视频参考已满。移除一段后再发送。');
    }
  }
  status('深度视频版本 ' + applied.version + ' 已加入视频创作的多参考素材。');
});

field('file').onchange = event => {
  const file = event.target.files[0];
  if (!file) return;
  pause();
  if (originalUrl.startsWith('blob:')) URL.revokeObjectURL(originalUrl);
  if (applied?.url.startsWith('blob:')) URL.revokeObjectURL(applied.url);
  if (baseUrl?.startsWith('blob:') && baseUrl !== applied?.url) URL.revokeObjectURL(baseUrl);
  sourceFile = file;
  originalUrl = URL.createObjectURL(file);
  original.src = originalUrl;
  applied = null;
  baseUrl = null;
  controls = {...defaults};
  field('file-name').textContent = file.name;
  field('source-details').textContent = '正在读取预览';
  field('in').value = 0;
  field('out').value = '';
  view('compare');
  choosePane('extract');
  update();
  status('请选择提取区间。');
};

original.onloadedmetadata = () => {
  field('source-empty').hidden = true;
  field('out').max = original.duration;
  if (sourceFile) field('out').value = Math.min(15, Math.floor(original.duration * 10) / 10);
  field('source-details').textContent = (sourceFile ? '' : '样片 · ') + original.videoWidth + ' × ' + original.videoHeight + ' · ' + original.duration.toFixed(1) + ' 秒';
  seek(Number(field('seek').value));
  updateRange();
};
original.onerror = () => {
  field('source-empty').hidden = false;
  status('原片无法播放，请换一段视频。', true);
};
resultVideo.onloadedmetadata = () => {
  resultVideo.currentTime = Math.min(Number(field('seek').value), resultVideo.duration);
};
original.ontimeupdate = () => {
  if (!playing) return;
  const {start, end} = timeline();
  const seconds = original.currentTime - start;
  if (original.currentTime + .02 >= end) {
    pause();
    seek(end - start);
    return;
  }
  field('seek').value = Math.max(0, seconds);
  field('current').textContent = clock(seconds);
  if (resultVideo.readyState > 1 && Math.abs(resultVideo.currentTime - seconds) > .20) {
    resultVideo.currentTime = Math.min(Math.max(seconds, 0), resultVideo.duration);
  }
};
field('play').onclick = async () => {
  if (playing) return pause();
  const position = Number(field('seek').value);
  seek(position >= Number(field('seek').max) - .02 ? 0 : position);
  try {
    await original.play();
    if (applied && resultVideo.readyState) await resultVideo.play();
    playing = true;
    field('play').textContent = 'Ⅱ';
    field('play').setAttribute('aria-label','暂停');
  } catch (error) {
    pause();
    status(error.message, true);
  }
};
field('seek').oninput = event => {
  pause();
  seek(Number(event.target.value));
};
for (const id of ['in','out']) field(id).oninput = () => {
  pause();
  updateRange();
  if (!applied) seek(0);
};
for (const button of host.querySelectorAll('button[data-view]')) button.onclick = () => view(button.dataset.view);
for (const button of host.querySelectorAll('[data-depth-pane]')) button.onclick = () => choosePane(button.dataset.depthPane);
for (const input of adjustmentInputs) input.oninput = () => {
  controls[input.dataset.control] = Number(input.value);
  input.previousElementSibling.textContent = input.value;
  update();
};
field('invert').onchange = () => {
  controls.invert = field('invert').checked;
  update();
};
field('reset').onclick = () => {
  controls = {...defaults};
  syncControls();
  update();
};
document.querySelector('.dock').addEventListener('click', pause);
original.src = originalUrl;
syncControls();
update();
