// 星级以当前服务的文件名为标识，数字快捷键优先标记全屏当前作品。
export function bindWorkRatings({root, api, selectedWorks, currentWork, playerWork, reload, filterChanged, rated, cacheRatings = async () => {}}) {
  const $ = selector => root.querySelector(selector);
  const values = new Map(), confirmed = new Map(), pending = new Map(), overrides = new Map();
  let sequence = 0, saves = Promise.resolve(), noticeTimer;
  const filename = work => {
    if (work?.media_type === 'whitebox') return '';
    if (work?.filename) return work.filename;
    try { return decodeURIComponent(String(work?.output || '').split('/').pop().split(/[?#]/)[0]); }
    catch { return ''; }
  };
  const filter = document.createElement('select');
  filter.className = 'filter-select works-rating-filter';
  filter.setAttribute('aria-label', '筛选星级');
  filter.title = '选中作品后按 1–5 标星，0 清除星级';
  for (const [value, label] of [['','全部星级'],['-1','已标星'],['5','5 星'],['4','4 星'],['3','3 星'],['2','2 星'],['1','1 星'],['0','未标星']]) {
    filter.add(new Option(label, value));
  }
  $('.works-view-controls').prepend(filter);
  filter.addEventListener('change', () => filterChanged());
  const notice = document.createElement('p');
  notice.className = 'works-rating-notice'; notice.hidden = true;
  notice.setAttribute('role', 'status'); notice.setAttribute('aria-live', 'polite');
  root.append(notice);

  function notify(text, error = false) {
    clearTimeout(noticeTimer);
    notice.textContent = text; notice.classList.toggle('is-error', error); notice.hidden = false;
    noticeTimer = setTimeout(() => { notice.hidden = true; }, error ? 6000 : 2200);
  }

  function badge(parent, name, player = false) {
    let element = parent.querySelector('.work-rating-badge');
    if (!element) {
      element = document.createElement('span');
      element.className = `work-rating-badge${player ? ' player-rating-badge' : ''}`;
      element.setAttribute('role', 'img');
      parent.append(element);
    }
    const value = values.get(name) || 0;
    element.hidden = !value;
    element.textContent = '★'.repeat(value) + '☆'.repeat(5 - value);
    element.setAttribute('aria-label', `${value} 星`);
    element.title = `${value} 星`;
    element.dataset.rating = String(value);
  }

  function paint() {
    for (const card of root.querySelectorAll('.work-card[data-rating-filename]')) {
      badge(card.querySelector('.work-image'), card.dataset.ratingFilename);
    }
    const work = playerWork();
    if (work && $('.player-modal')?.classList.contains('open')) badge($('.fullscreen-stage'), filename(work), true);
    const inspector = $('.inspector-rating'), selected = currentWork();
    if (inspector) {
      const value = selected ? values.get(filename(selected)) || 0 : 0;
      inspector.hidden = !value;
      inspector.textContent = '★'.repeat(value) + '☆'.repeat(5 - value);
      inspector.setAttribute('aria-label', `${value} 星`);
    }
  }

  function seed(work) {
    const name = filename(work);
    if (!name || pending.has(name)) return;
    const value = Number(work.rating) || 0;
    if (overrides.has(name)) {
      if (overrides.get(name) !== value) return;
      overrides.delete(name);
    }
    values.set(name, value); confirmed.set(name, value);
  }

  function setRating(works, rating) {
    const names = [...new Set(works.map(filename).filter(Boolean))];
    if (!names.length) return;
    const version = ++sequence;
    for (const name of names) { pending.set(name, version); values.set(name, rating); }
    paint();
    // 串行保存使快速连续按键在服务端也保持最后一次设置；旧响应不覆盖新外观。
    saves = saves.catch(() => {}).then(async () => {
      try {
        await api('/api/works/ratings', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({filenames:names, rating})});
        let cacheError;
        try { await cacheRatings(names, rating); } catch (error) { cacheError = error; }
        for (const name of names) {
          confirmed.set(name, rating);
          if (pending.get(name) === version) {
            pending.delete(name); values.set(name, rating); overrides.set(name, rating);
          }
        }
        if (version === sequence) notify(cacheError ? `星级已保存，本机缓存更新失败：${cacheError.message || cacheError}` : rating ? `已将 ${names.length} 个作品标为 ${rating} 星` : `已清除 ${names.length} 个作品的星级`, Boolean(cacheError));
        rated(names, rating);
        await reload();
      } catch (error) {
        for (const name of names) if (pending.get(name) === version) {
          pending.delete(name);
          const previous = confirmed.get(name) || 0;
          values.set(name, previous); overrides.set(name, previous);
        }
        notify(`星级保存失败：${error.message || error}`, true);
      } finally { paint(); }
    });
  }

  document.addEventListener('keydown', event => {
    const key = /^[0-5]$/.test(event.key) ? event.key : /^Numpad[0-5]$/.test(event.code) ? event.code.slice(-1) : '';
    if (event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey || key === '') return;
    if (event.target.closest('input:not([type="checkbox"]):not([type="range"]),textarea,select,[contenteditable="true"]')) return;
    if (root.querySelector('dialog[open],.prompt-modal.open,.prompt-dialog.open')) return;
    const fullscreen = $('.player-modal')?.classList.contains('open');
    let works;
    if (fullscreen) works = [playerWork()].filter(Boolean);
    else if ($('[data-page="works"]').classList.contains('active')) {
      works = selectedWorks();
      if (!works.length) works = [currentWork()].filter(Boolean);
    } else return;
    works = works.filter(work => work.media_type !== 'whitebox');
    if (!works.length) return;
    event.preventDefault(); event.stopImmediatePropagation();
    setRating(works, Number(key));
  }, true);

  return {
    refresh: paint,
    params: () => filter.value === '' ? {} : {rating:Number(filter.value)},
    scope: () => filter.value,
    scopeLabel: () => filter.value === '' ? '' : filter.selectedOptions[0].textContent,
    decorate(card, work) {
      seed(work); card.dataset.ratingFilename = filename(work);
      badge(card.querySelector('.work-image'), filename(work));
    },
    update(items) { items.forEach(seed); paint(); },
    playerChanged(work) {
      if (work) {
        const name = filename(work);
        if (!values.has(name)) seed(work);
        badge($('.fullscreen-stage'), name, true);
        if (work.rating == null && name) {
          api(`/api/works/page?${new URLSearchParams({limit:200,media_type:'all',query:name})}`).then(data => {
            const saved = data.items?.find(item => item.filename === name);
            if (saved) { seed(saved); paint(); }
          }).catch(() => {});
        }
      }
    },
  };
}
