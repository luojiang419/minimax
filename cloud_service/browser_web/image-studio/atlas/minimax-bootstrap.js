(() => {
  const send = (type, payload = {}) => parent.postMessage({type, ...payload}, location.origin);
  const button = document.createElement('button');
  button.type = 'button'; button.className = 'btn'; button.id = 'minimaxAtlasBack';
  button.textContent = '返回工作台';
  document.querySelector('.flowbar .actions').append(button);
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
    const source = new URLSearchParams(location.search).get('source');
    const response = await fetch('/api/image-studio/atlas/sources/' + encodeURIComponent(source), {method:'POST'});
    const data = await response.json();
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '原图加载失败');
    await window.atlasLocalHost.openDocument(data.document_id);
    if (matchMedia('(max-width: 690px)').matches) window.AtlasWorkspace?.show(null);
    send('minimax-atlas-ready');
  })().catch(error => {window.atlasLocalHost?.notify(error.message); send('minimax-atlas-error', {message:error.message});});
})();
