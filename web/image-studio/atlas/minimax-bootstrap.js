(() => {
  const send = (type, payload = {}) => parent.postMessage({type, ...payload}, location.origin);
  const button = document.createElement('button');
  button.type = 'button'; button.className = 'btn'; button.id = 'minimaxAtlasBack';
  button.textContent = '返回工作台';
  document.querySelector('.flowbar .actions').append(button);
  for (const [selector, text] of [
    ['label[for="templateInput"]', '添加一张或多张图片作为原图，也可将图片拖入画布'],
    ['#atlasToolRail [data-tool="select"]', '选择标定（V）：点击标定区进行局部编辑，拖动边角调整范围'],
    ['#atlasToolRail [data-tool="hand"], #panModeBtn', '手形（H）：拖动画布平移，也可按住空格键＋鼠标左键、中键或 Ctrl 拖拽'],
    ['#atlasToolRail [data-tool="zoom"]', '缩放（Z）：点击放大，按住 Alt 点击缩小，也可使用滚轮缩放'],
    ['#atlasToolRail [data-tool="fit"], #fitViewBtn', '适配画布：恢复全图显示'],
  ]) document.querySelectorAll(selector).forEach(control => {control.title = text;});
  let closing = false, saving = Promise.resolve();
  async function close() {
    if (closing) return;
    closing = true; button.disabled = true;
    try {
      await window.minimaxAtlasReady;
      await window.AtlasLayers?.flush();
      await window.atlasLocalEditor?.flushAll();
      if (window.atlasLocalHost?.getDocument()) await window.atlasLocalHost.saveDocument();
      clearTimeout(timer);
      await saving;
      await publishWork();
      send('minimax-atlas-closed');
    } catch (error) {
      window.atlasLocalHost?.notify('尚未保存，已保留当前编辑：' + error.message);
    } finally {closing = false; button.disabled = false;}
  }
  button.onclick = close;
  window.addEventListener('message', event => {
    if (event.source !== parent || event.origin !== location.origin) return;
    if (event.data?.type === 'minimax-atlas-close') void close();
    if (event.data?.type === 'minimax-atlas-visible') {
      requestAnimationFrame(() => requestAnimationFrame(() => window.AtlasWorkspace?.resizeView()));
    }
  });
  let timer;
  async function publishWork() {
    const identifier = window.atlasLocalHost?.getDocument()?.document_id;
    if (!identifier) return;
    const response = await fetch('/api/image-studio/atlas/documents/' + identifier + '/save-work', {method:'POST'});
    if (!response.ok) throw Error('作品同步失败，请重试');
    const image = await response.json();
    if (image) send('minimax-atlas-result', {image});
  }
  document.addEventListener('atlas-local-updated', () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      saving = saving.catch(() => {}).then(publishWork).catch(error => window.atlasLocalHost.notify(error.message));
    }, 200);
  });
  (async () => {
    await window.minimaxAtlasReady;
    const sources = [...new Set(new URLSearchParams(location.search).getAll('source'))];
    const documents = [], errors = [];
    for (const source of sources) {
      try {
        const response = await fetch('/api/image-studio/atlas/sources/' + encodeURIComponent(source), {method:'POST'});
        const data = await response.json();
        if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '原图加载失败');
        documents.push(data);
      } catch (error) {errors.push(error.message);}
    }
    if (!documents.length) throw Error(errors[0] || '请选择要编辑的图片');
    await window.atlasLocalHost.openDocuments(documents);
    if (errors.length) window.atlasLocalHost.notify(`已载入 ${documents.length} 张图片，${errors.length} 张未载入：${errors[0]}`);
    if (matchMedia('(max-width: 690px)').matches) window.AtlasWorkspace?.show(null);
    send('minimax-atlas-ready');
  })().catch(error => {window.atlasLocalHost?.notify(error.message); send('minimax-atlas-error', {message:error.message});});
})();
