import {uploadJson, uploadText} from './media-upload.js';

export function bindDepthTool(host, {getBase, request, sendReference, onSaved}) {
  const field = id => host.querySelector('#depth-' + id);
  const mediaGrid = host.querySelector('.depth-media-grid');
  const original = field('original');
  const resultVideo = field('result');
  const waitProgress = field('wait-progress');
  const defaults = {far_point:0, near_point:100, midtone:0, contrast:100, brightness:0, smooth:0, invert:false};
  const sliders = [
    ['far_point', '远景黑点', 0, 99],
    ['near_point', '近景白点', 1, 100],
    ['midtone', '中间调', -100, 100],
    ['contrast', '对比度', 0, 300],
    ['brightness', '亮度', -100, 100],
    ['smooth', '平滑', 0, 50],
  ];
  let sourceFile = null;
  let originalUrl = '';
  let uploaded = null;
  let applied = null;
  let baseUrl = '';
  let controls = {...defaults};
  let busy = '';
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
    mediaGrid.dataset.view = value;
    host.querySelectorAll('button[data-view]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.view === value)));
  };
  const status = (message, error = false) => {
    field('status').textContent = message;
    field('status').dataset.error = String(error);
  };
  const reportProgress = (message, percent) => {
    const progress = percent > 0 ? Math.round(percent) : null;
    const label = progress === null ? message : message + ' · ' + progress + '%';
    status(label);
    if (busy !== 'depth-extract') return;
    field('wait-stage').textContent = label;
    if (progress === null) waitProgress.removeAttribute('value');
    else waitProgress.value = progress;
  };
  const clock = value => {
    const centiseconds = Math.round(Math.max(0, value) * 100);
    const pad = number => String(number).padStart(2,'0');
    return pad(Math.floor(centiseconds / 6000)) + ':' + pad(Math.floor(centiseconds / 100) % 60) + '.' + pad(centiseconds % 100);
  };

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
    const valid = Boolean(field('in').value && field('out').value) && start >= 0
      && end <= original.duration + .02 && end - start >= 2 && end - start <= 15;
    field('range-info').textContent = valid ? '选中 ' + (end - start).toFixed(1) + ' 秒' : '请选择 2–15 秒的有效区间';
    const span = timeline();
    const duration = Math.max(0, span.end - span.start);
    field('seek').max = duration;
    field('end').textContent = clock(duration);
    field('extract').disabled = Boolean(busy) || !original.readyState || !valid;
    field('play').disabled = !original.readyState || duration <= 0;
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
    const extracting = busy === 'depth-extract';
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
    field('preview-label').textContent = draft && !extracting ? '调参预览' : '深度视频';
    field('result-empty').hidden = Boolean(applied) || extracting;
    field('wait').hidden = !extracting;
    field('result-title').textContent = applied ? '当前深度视频' : '等待提取';
    field('result-details').textContent = applied
      ? '版本 ' + applied.version + '  ·  ' + (applied.end - applied.start).toFixed(1) + ' 秒  ·  ' + (draft ? '有未应用的调整' : '可作为视频参考')
      : '提取完成后可调参，并发送为视频参考。';
    field('adjust-fields').disabled = !applied || Boolean(busy);
    field('adjust-help').textContent = applied
      ? '拖动滑块预览变化，点击「应用参数」更新当前结果。'
      : '提取完成后即可调整深度参数。';
    field('apply').disabled = !draft || busy;
    field('send').disabled = !applied || draft || busy;
    field('save').disabled = field('send').disabled || Boolean(applied?.saved);
    field('save').textContent = applied?.saved ? '已保存到作品管理' : '保存到作品管理';
    field('extract').textContent = extracting ? '正在提取…' : applied ? '重新提取' : '提取深度视频';
    field('file').disabled = Boolean(busy);
    for (const id of ['in','out','mode','model','mask']) field(id).disabled = Boolean(busy);
    updateRange();
  }

  const clone = '/api/clone';
  const taskPath = id => clone + '/tasks/' + encodeURIComponent(id);

  async function submitDepth(base, payload) {
    let task = await post(base, clone + '/tasks/depth', payload);
    while (task.status === 'queued' || task.status === 'running') {
      reportProgress(task.message, task.percent);
      await new Promise(resolve => setTimeout(resolve, 1000));
      task = await request(base, taskPath(task.id), {cache:'no-store'});
    }
    if (task.status !== 'done') throw new Error(task.error || task.message || '深度任务未完成');
    reportProgress('正在载入深度视频预览');
    const response = await fetch(base + task.result.video + '?download=true');
    if (!response.ok) throw new Error('深度结果读取失败');
    return {id:task.id, base, duration:task.result.duration, blob:new Blob([await response.arrayBuffer()], {type:'video/mp4'})};
  }

  function post(base, path, payload) {
    return request(base, path, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload),
    });
  }

  function run(message, action) {
    return async event => {
      pause();
      busy = event.currentTarget.id;
      reportProgress(message);
      update();
      try {
        await action();
      } catch (error) {
        status(error.message, true);
      } finally {
        busy = '';
        update();
      }
    };
  }

  function replaceApplied(result, start, settings) {
    if (applied?.url && applied.url !== baseUrl) URL.revokeObjectURL(applied.url);
    applied = {
      ...result, start, end:start + result.duration, controls:settings,
      url:URL.createObjectURL(result.blob), version:(applied?.version || 0) + 1, saved:false,
    };
  }

  field('extract').onclick = run('正在连接深度视频服务…', async () => {
    if (mediaGrid.dataset.view === 'source') view('compare');
    const clip = range();
    const base = await getBase();
    if (uploaded?.base !== base) {
      const data = new FormData();
      data.append('file', sourceFile);
      data.append('kind', 'video');
      const asset = await uploadJson(base + clone + '/assets', {
        body:data,
        onProgress:progress => reportProgress('上传原片 · ' + uploadText(progress)),
      });
      uploaded = {base, id:asset.id};
    }
    const result = await submitDepth(base, {
      ...clip, source_id:uploaded.id, depth_mode:field('mode').value, depth_model:field('model').value,
      remove_background:field('mode').value === 'portrait' && field('mask').checked,
    });
    if (baseUrl) URL.revokeObjectURL(baseUrl);
    controls = {...defaults};
    replaceApplied(result, clip.start, {...defaults});
    baseUrl = applied.url;
    syncControls();
    view('compare');
    seek(0);
    status('深度视频已提取。可调参、保存到作品管理或发送为视频参考。');
  });

  field('apply').onclick = run('正在应用深度参数…', async () => {
    const next = {...controls};
    const result = await submitDepth(applied.base, {adjusted_from:applied.id, controls:next});
    replaceApplied(result, applied.start, next);
    status('参数已应用到版本 ' + applied.version + '。保存和发送将使用此版本。');
  });

  field('save').onclick = run('正在保存深度视频…', async () => {
    await post(applied.base, taskPath(applied.id) + '/save-work', {});
    applied.saved = true;
    onSaved();
    status('版本 ' + applied.version + ' 已保存，可在作品管理中查看。');
  });

  field('send').onclick = run('正在把已应用版本加入视频创作…', async () => {
    const stem = sourceFile.name.replace(/\.[^.]+$/, '');
    const file = new File([applied.blob], stem + '・深度-v' + applied.version + '.mp4', {type:'video/mp4'});
    sendReference(file);
    status('深度视频版本 ' + applied.version + ' 已加入视频创作的多参考素材。');
  });

  field('file').onchange = event => {
    const file = event.target.files[0];
    if (!file) return;
    pause();
    if (originalUrl) URL.revokeObjectURL(originalUrl);
    if (applied?.url.startsWith('blob:')) URL.revokeObjectURL(applied.url);
    if (baseUrl?.startsWith('blob:') && baseUrl !== applied?.url) URL.revokeObjectURL(baseUrl);
    sourceFile = file;
    uploaded = null;
    field('file-label').textContent = '更换视频';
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
    syncControls();
    update();
    status('请选择提取区间。');
  };

  original.onloadedmetadata = () => {
    field('source-empty').hidden = true;
    field('out').max = original.duration;
    field('out').value = Number(Math.min(15, original.duration).toFixed(2));
    field('source-details').textContent = original.videoWidth + ' × ' + original.videoHeight + ' · ' + original.duration.toFixed(1) + ' 秒';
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
  field('mode').onchange = () => { field('mask-row').hidden = field('mode').value !== 'portrait'; };
  for (const id of ['in','out']) field(id).oninput = () => {
    pause();
    updateRange();
    if (!applied) seek(0);
  };
  for (const button of host.querySelectorAll('button[data-view]')) button.onclick = () => view(button.dataset.view);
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
  syncControls();
  update();
  return {pause};
}
