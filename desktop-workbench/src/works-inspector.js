// 复用已有预览和操作节点，规范详情布局，不改变作品操作的调用路径。
export function bindWorkInspector({root, currentWork, changed}) {
  const panel = root.querySelector('.works-layout > .inspector');
  panel.classList.add('works-inspector');
  const header = panel.querySelector('.panel-head');
  const kind = document.createElement('span');
  kind.className = 'inspector-kind';
  header.querySelector('button')?.replaceWith(kind);
  const preview = panel.querySelector('.large-preview');
  preview.setAttribute('role', 'button');
  const title = panel.querySelector('.inspector-title');
  const subtitle = panel.querySelector('.inspector-subtitle');
  subtitle.hidden = true;
  const identity = document.createElement('div');
  identity.className = 'inspector-identity';
  const stars = document.createElement('span');
  stars.className = 'inspector-rating'; stars.hidden = true;
  stars.setAttribute('role', 'img');
  identity.append(title, subtitle, stars);
  const metadata = document.createElement('div');
  metadata.className = 'inspector-metadata';
  metadata.append(...panel.querySelectorAll('.detail-row'));
  const actions = panel.querySelector('.inline');
  actions.className = 'inspector-actions'; actions.removeAttribute('style');
  const danger = document.createElement('div');
  danger.className = 'inspector-danger';
  danger.append(actions.querySelector('[data-inspector-action="delete"]'));
  const body = document.createElement('div');
  body.className = 'inspector-body';
  body.append(preview, identity, metadata, actions, danger);
  panel.append(body);
  const id = panel.querySelector('[data-work-detail="id"]');
  id.parentElement.classList.add('inspector-id-row');
  const copy = document.createElement('button');
  copy.type = 'button'; copy.className = 'inspector-copy-id';
  const icon = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/></svg>';
  copy.innerHTML = icon;
  copy.title = '复制完整标识'; copy.setAttribute('aria-label', '复制作品标识');
  id.after(copy);
  let timer, shownId;
  copy.addEventListener('click', async () => {
    if (!currentWork()) return;
    try {
      await navigator.clipboard.writeText(id.textContent);
      copy.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>';
      copy.title = '已复制';
    } catch { copy.title = '复制失败，请手动复制标识'; }
    clearTimeout(timer);
    timer = setTimeout(() => { copy.innerHTML = icon; copy.title = '复制完整标识'; }, 1800);
  });

  function text(element, value) { if (element.textContent !== value) element.textContent = value; }
  function render() {
    const work = currentWork(), image = work?.media_type === 'image';
    panel.classList.toggle('is-empty', !work);
    panel.classList.toggle('has-generated-name', /^[a-f\d]{32}\.[a-z\d]+$/i.test(work?.filename || ''));
    const identifier = String(work?.id || '');
    if (shownId !== identifier) {
      clearTimeout(timer); copy.innerHTML = icon; copy.title = '复制完整标识'; shownId = identifier;
    }
    kind.hidden = !work;
    text(kind, image ? '图片' : '视频');
    title.title = work?.filename || title.textContent;
    id.title = work?.id || '';
    text(id.parentElement.querySelector('span'), String(work?.id || '').startsWith('file:') ? '文件标识' : '任务 ID');
    preview.tabIndex = work ? 0 : -1;
    preview.setAttribute('aria-disabled', String(!work));
    preview.setAttribute('aria-label', work ? `全屏查看${image ? '图片' : '视频'}` : '选择作品后预览');
    preview.title = work ? `全屏查看${image ? '图片' : '视频'}` : '';
    for (const button of panel.querySelectorAll('[data-inspector-action],.inspector-copy-id')) button.disabled = !work;
    const spec = panel.querySelector('[data-work-detail="spec"]');
    const mode = panel.querySelector('[data-work-detail="mode"]');
    const elapsed = panel.querySelector('[data-work-detail="elapsed"]');
    if (!work) {
      text(id, '—'); text(spec, '—'); text(mode, '—'); text(elapsed, '—');
    } else {
      const dimensions = String(work.resolution || '').match(/(\d{2,5})[x×](\d{2,5})/);
      const size = work.width && work.height ? `${work.width} × ${work.height}` : dimensions ? `${dimensions[1]} × ${dimensions[2]}` : work.resolution || '';
      const duration = !image && Number(work.duration) > 0 ? `${Number(work.duration)} 秒` : '';
      text(spec, [size,duration].filter(Boolean).join(' · ') || '暂无信息');
      const modes = {keyframes:'首尾帧',references:'多参考',lightweight:'轻量创作',segments:'分段创作'};
      text(mode, image ? '图片创作' : modes[work.mode] || work.mode || '未记录');
      if (!elapsed.textContent || elapsed.textContent === '--') text(elapsed, '未记录');
    }
    for (const value of metadata.querySelectorAll('[data-work-detail]')) value.title = value.textContent;
    changed();
  }
  const observer = new MutationObserver(render);
  for (const element of [title, ...metadata.querySelectorAll('[data-work-detail]')]) {
    observer.observe(element, {childList:true,subtree:true,characterData:true});
  }
  document.addEventListener('keydown', event => {
    if (event.target === preview && currentWork() && (event.code === 'Space' || event.key === 'Enter')) {
      event.preventDefault(); event.stopImmediatePropagation(); preview.click();
    }
  }, true);
  render();
}
