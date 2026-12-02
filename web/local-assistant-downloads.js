// 独立本地助手模型下载页；下载任务在服务端运行，切换页面后仍可继续。
const ACTIVE = new Set(['downloading', 'verifying', 'cancelling']);
const STATES = {not_downloaded:'未下载', downloading:'下载中', verifying:'校验中', ready:'已校验',
  cancelling:'正在取消下载', cancelled:'已取消下载', interrupted:'下载中断', failed:'下载失败', unsupported:'待安装推理组件'};
const size = bytes => bytes >= 1024**3 ? `${(bytes/1024**3).toFixed(2)} GB` : `${(bytes/1024**2).toFixed(1)} MB`;
const VERSION_ORDER = ['Q2_K', 'UD-Q2_K_XL', 'Q3_K_M', 'IQ4_XS', 'Q4_K_M', 'Q5_K_M', 'Q6_K', 'Q8_0', 'F16', 'BF16'];
const VRAM_BADGES = {
  recommended: ['★', '推荐'],
  fits: ['✓', '显存充足'],
  tight: ['!', '显存紧张'],
  insufficient: ['!', '显存不足'],
};
const modelName = name => String(name).replace(/\s*·\s*推荐(?=\s*·|$)/g, '');

function versionPicker(title, current, base, versions, onSelect, showRecommendation) {
  const wrapper = document.createElement('div');
  wrapper.className = 'lad-variant';
  const label = document.createElement('span');
  label.textContent = '模型版本';
  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.setAttribute('aria-label', `${title} 模型版本 ${current.version}`);
  trigger.setAttribute('aria-haspopup', 'listbox');
  trigger.setAttribute('aria-expanded', 'false');
  const menu = document.createElement('dialog');
  menu.className = 'lad-variant-menu';
  menu.id = `lad-versions-${base.id}`;
  menu.setAttribute('role', 'listbox');
  menu.setAttribute('aria-label', `${title} 可选版本`);
  trigger.setAttribute('aria-controls', menu.id);

  function versionContent(variant, item, showRecommendation) {
    const version = document.createElement('span');
    version.className = 'lad-variant-name';
    version.textContent = variant.version;
    const state = (variant.downloaded ?? variant.ready) ? '已下载' : ACTIVE.has(variant.state) ? '下载处理中' : '';
    const details = [variant.id === base.id ? '默认' : '', state].filter(Boolean).join(' · ');
    if (details) {
      const hint = document.createElement('small');
      hint.textContent = details;
      version.append(hint);
    }
    item.append(version);
    const fit = variant.vram_fit?.status;
    if (VRAM_BADGES[fit] && (fit !== 'recommended' || showRecommendation)) {
      const [symbol, name] = VRAM_BADGES[fit];
      const badge = document.createElement('span');
      badge.className = 'lad-vram-badge';
      badge.dataset.fit = fit;
      badge.textContent = `${symbol} ${name}`;
      badge.title = `预计占用 ${size(variant.vram_fit.estimated_bytes)} 显存`;
      item.append(badge);
    }
    const bytes = document.createElement('span');
    bytes.className = 'lad-variant-size';
    bytes.textContent = size(variant.size);
    item.append(bytes);
  }
  versionContent(current, trigger, showRecommendation);
  const options = versions.map(variant => {
    const option = document.createElement('button');
    option.type = 'button';
    option.tabIndex = -1;
    option.setAttribute('role', 'option');
    option.setAttribute('aria-selected', String(variant.id === current.id));
    versionContent(variant, option, true);
    option.addEventListener('click', () => {
      closeMenu();
      onSelect(variant.id);
    });
    menu.append(option);
    return option;
  });
  function closeMenu() {
    menu.close();
    trigger.setAttribute('aria-expanded', 'false');
  }
  function openMenu() {
    const rect = trigger.getBoundingClientRect();
    const above = rect.top - 8;
    const below = window.innerHeight - rect.bottom - 8;
    const opensUp = below < 240 && above > below;
    menu.style.left = `${rect.left}px`;
    menu.style.width = `${rect.width}px`;
    menu.style.maxHeight = `${Math.min(340, Math.max(72, opensUp ? above : below))}px`;
    menu.style.top = opensUp ? 'auto' : `${rect.bottom + 4}px`;
    menu.style.bottom = opensUp ? `${window.innerHeight - rect.top + 4}px` : 'auto';
    menu.showModal();
    trigger.setAttribute('aria-expanded', 'true');
    options[versions.findIndex(variant => variant.id === current.id)]?.focus();
  }
  trigger.addEventListener('click', () => {
    if (menu.open) closeMenu();
    else openMenu();
  });
  trigger.addEventListener('keydown', event => {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    openMenu();
  });
  menu.addEventListener('cancel', event => {event.preventDefault();closeMenu();});
  menu.addEventListener('pointerdown', event => {
    const rect = menu.getBoundingClientRect();
    if (event.target === menu && (event.clientX < rect.left || event.clientX > rect.right
        || event.clientY < rect.top || event.clientY > rect.bottom)) {
      event.preventDefault();
      closeMenu();
    }
  });
  menu.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      closeMenu();
      trigger.focus();
      return;
    }
    if (event.key === 'Tab') {
      closeMenu();
      trigger.focus();
      return;
    }
    const index = options.indexOf(document.activeElement);
    const next = {ArrowDown: Math.min(index + 1, options.length - 1), ArrowUp: Math.max(index - 1, 0),
      Home: 0, End: options.length - 1}[event.key];
    if (next === undefined) return;
    event.preventDefault();
    options[next].focus();
  });
  wrapper.append(label, trigger, menu);
  return wrapper;
}

export function bindLocalAssistantDownloads(root, {call, navigate, onUse}) {
  const pane = document.createElement('section');
  pane.className='settings-pane local-assistant-downloads'; pane.dataset.settingPane='assistant-models';
  pane.innerHTML=`<div class="settings-pane-head"><div><h2>助手模型下载</h2><p>为图片和视频提示词优化选择本地模型，下载完成后直接使用。</p></div><button type="button" data-lad-refresh>刷新</button></div>
    <div class="lad-summary"><strong data-lad-summary>正在读取模型…</strong><span>支持断点续传，下载后自动校验完整性。</span></div>
    <div class="lad-toolbar"><label>搜索模型<input type="search" data-lad-search placeholder="搜索 Qwen、GLM…"></label>
      <label>筛选<select data-lad-filter><option value="all">全部模型</option><option value="recommended">推荐模型</option><option value="vision">支持看图</option><option value="downloaded">已下载</option><option value="components">运行与视觉组件</option></select></label></div>
    <p class="lad-hint">视觉模型会一并下载配套视觉组件，用于理解参考图和视频抽帧；缺少推理组件时也会自动补齐。上下文长度可在 AI 助手中设置，自动模式最高 128K，受模型自身上限约束。</p>
    <p data-lad-location></p><p data-lad-status role="status" aria-live="polite"></p>
    <div class="lad-grid" data-lad-grid></div><button type="button" class="lad-back" data-lad-back>返回 AI 助手设置</button>`;
  root.querySelector('[data-setting-pane="assistant"]').after(pane);
  const nav=document.createElement('button');nav.type='button';nav.dataset.setting='assistant-models';nav.textContent='助手模型下载';
  root.querySelector('[data-setting="assistant"]').after(nav);
  const q = key => pane.querySelector(`[data-lad-${key}]`);
  if (!call) {
    pane.classList.remove('local-assistant-downloads');
    pane.replaceChildren(pane.querySelector('.settings-pane-head'));
    q('refresh').remove();
    nav.addEventListener('click', () => navigate('assistant-models'));
    return;
  }
  let data, timer, loading, notice='', disposed=false;
  const pending = new Set();
  const selectedVersions = new Map();
  const visible = () => pane.classList.contains('active') && root.querySelector('[data-page="settings"]')?.classList.contains('active');
  function parts(row) {
    const ids=[row.id,...(row.dependencies||[])];
    if(row.engine==='llama'&&!data.runtime.ready)ids.push(data.runtime.asset_id||'llama-runtime');
    return [...new Set(ids)].map(id=>data.models.find(item=>item.id===id)).filter(Boolean);
  }
  const downloaded = row => Boolean(row.downloaded ?? row.ready);
  function card(row, base = row, versions = [], showRecommendation = false) {
    const related=parts(row),total=related.reduce((n,item)=>n+item.size,0);
    const running=row.download_requested??(ACTIVE.has(row.state)&&row.state!=='cancelling');
    const cancelling=!running&&related.some(item=>item.state==='cancelling');
    const shared=!running&&!cancelling&&ACTIVE.has(row.state);
    const continuing=Boolean(row.received||downloaded(row));
    const received=related.filter(item=>item===row||running||continuing)
      .reduce((n,item)=>n+(downloaded(item)?item.size:Math.min(item.received||0,item.size)),0);
    const complete=related.every(downloaded);
    const failed=related.find(item=>item.error&&(item===row||running||continuing));
    const article=document.createElement('article');article.className='lad-card';article.dataset.modelId=row.id;
    article.dataset.modelFamily=base.id;
    const head=document.createElement('div');head.className='lad-card-head';
    const title=document.createElement('h3');title.textContent=modelName(data.families?.[base.id] || row.name);
    const badge=document.createElement('span');badge.className='lad-badge';badge.textContent=showRecommendation&&base.recommended?'推荐':row.engine==='projector'?'视觉组件':row.engine==='runtime'?'推理组件':row.supports_vision?'文字 + 看图':'文字优化';
    head.append(title,badge);
    const description=document.createElement('p');description.textContent=row.description||'';
    const meta=document.createElement('p');meta.className='lad-meta';
    meta.textContent=`${size(row.size)}${row.dependencies?.length?` · 含配套组件共 ${size(total)}`:''} · ${row.license||'本地模型'}`;
    const progress=document.createElement('progress');progress.max=Math.max(total,1);progress.value=received;progress.setAttribute('aria-label',`${row.name}下载进度`);
    const status=document.createElement('p');status.className='lad-progress-label';
    const state=running?(related.some(item=>item.state==='verifying')?'正在校验文件':'下载中'):
      row.state==='cancelling'?STATES.cancelling:shared?'等待文件处理完成':failed?'下载失败':complete?'下载完成，校验通过':STATES[row.state]||'未下载';
    status.textContent=`${state} · ${size(received)} / ${size(total)}${running?` · ${Math.min(100,Math.floor(received/Math.max(total,1)*100))}%`:''}`;
    article.append(head,description,meta,progress,status);
    if(row.dependencies?.length){
      const list=document.createElement('ul');list.className='lad-parts';
      for(const item of related){
        const li=document.createElement('li');
        const otherDownload=item!==row&&!running&&ACTIVE.has(item.state);
        li.textContent=`${modelName(item.name)} · ${otherDownload?'由其他任务下载':downloaded(item)?'已校验':STATES[item.state]||'未下载'}`;
        list.append(li);
      }
      article.append(list);
    }
    if(failed){const error=document.createElement('p');error.className='lad-error';error.textContent=failed.error;article.append(error)}
    const actions=document.createElement('div');actions.className='la-actions';
    if (versions.length > 1) {
      article.append(versionPicker(title.textContent, row, base, versions, selected => {
        selectedVersions.set(base.id, selected);
        render();
        q('grid').querySelector(`[data-model-family="${CSS.escape(base.id)}"] .lad-variant button`)?.focus();
      }, showRecommendation));
    }
    const download=document.createElement('button');download.type='button';download.dataset.ladAction='download';
    download.textContent=running?'取消下载':cancelling?'等待取消完成':shared?'等待文件处理':complete?'已下载':continuing?'继续下载':row.dependencies?.length?'下载模型与配套组件':'下载';
    download.disabled=pending.has(row.id)||(!running&&(complete||shared||cancelling));
    download.addEventListener('click',()=>{
      if (!running && data.vram && ['tight', 'insufficient'].includes(row.vram_fit?.status)) {
        const {status, estimated_bytes} = row.vram_fit;
        const message = `${row.name} 预计需要 ${size(estimated_bytes)} 显存，本机显卡共有 ${size(data.vram.total_bytes)}。\n`
          + (status === 'insufficient' ? '本机可能无法加载此版本。' : '显存余量较少，较长上下文可能无法加载。');
        if (!window.confirm(`${message}\n仍要下载吗？`)) return;
      }
      action(row.id,async()=>{
        await call({action:running?'cancel':'download',id:row.id,include_dependencies:true});
        notice=running?'已请求取消下载，保留下载断点。':'下载已开始，切换页面后任务仍会继续。';
        await refreshAfterCommand();
      });
    });
    actions.append(download);
    if(row.engine==='llama'){
      const use=document.createElement('button');use.type='button';use.dataset.ladAction='use';use.textContent=row.supports_vision&&!complete?'使用文字优化':'使用此模型';
      use.disabled=!row.ready||pending.has(row.id)||running;
      use.addEventListener('click',()=>action(row.id,()=>onUse(row)));actions.append(use);
    }
    if(row.managed_copy&&row.deletable&&row.engine==='llama'){
      const remove=document.createElement('button');remove.type='button';remove.dataset.ladAction='delete';remove.textContent='删除模型';
      remove.disabled=pending.has(row.id);
      remove.addEventListener('click',()=>{
        if(!window.confirm(`删除「${row.name}」的本地模型文件和下载断点？删除后可以重新下载。`))return;
        action(row.id,async()=>{
          await call({action:'delete',id:row.id});
          notice=`已删除「${row.name}」，可重新下载。`;
          if(q('filter').value==='downloaded')q('filter').value='all';
          await refreshAfterCommand();
        });
      });
      actions.append(remove);
    }
    if(row.source_url){
      const source=document.createElement('a');source.textContent=row.download_source==='优先魔塔'?'查看上游来源':`来源：${row.download_source||'模型仓库'}`;
      source.href=row.source_url;source.target='_blank';source.rel='noopener noreferrer';actions.append(source);
    }
    article.append(actions);return article;
  }
  function render() {
    if(!data)return;
    const models=data.models.filter(row=>row.downloadable);
    const weights=models.filter(row=>row.engine==='llama');
    const groups = new Map();
    for (const row of weights) {
      const group = row.version_group || row.id;
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(row);
    }
    const count=Array.from(groups.values()).filter(versions=>versions.some(row=>row.ready&&parts(row).every(downloaded))).length;
    q('summary').textContent=`${groups.size} 款可下载模型 · ${count} 款已就绪 · ${models.filter(row=>ACTIVE.has(row.state)).length} 个文件下载或校验中`;
    const vram = data.vram ? ` · ${data.vram.device_name} · 总显存 ${size(data.vram.total_bytes)}（按当前上下文估算）` : '';
    q('location').textContent=`下载位置：${data.directory||'本机模型目录'} · 推理组件：${data.runtime.source}${vram}`;
    q('status').textContent=notice;
    const search=q('search').value.trim().toLocaleLowerCase(),filter=q('filter').value;
    const matches = row => `${row.name} ${row.description || ''} ${row.version || ''}`.toLocaleLowerCase().includes(search);
    const shown = [];
    if (filter === 'components') {
      for (const row of models) {
        if (row.engine !== 'llama' && matches(row)) shown.push(card(row));
      }
    } else {
      const families = Array.from(groups, ([id, versions]) => ({
        base: versions.find(row => row.id === id) || versions[0],
        versions: versions.sort((a,b) => VERSION_ORDER.indexOf(a.version) - VERSION_ORDER.indexOf(b.version)),
      })).sort((a,b) => Number(Boolean(b.base.recommended)) - Number(Boolean(a.base.recommended)));
      const recommendedFamily = families[0]?.base.id;
      for (const {base, versions} of families) {
        if (filter === 'recommended' && !base.recommended) continue;
        const eligible = versions.filter(row => (filter !== 'vision' || row.supports_vision)
          && (filter !== 'downloaded' || downloaded(row)));
        const matching = eligible.filter(matches);
        if (!matching.length) continue;
        const row = eligible.find(item => item.id === selectedVersions.get(base.id))
          || matching.find(item => item.id === base.id) || matching[0];
        shown.push(card(row, base, eligible, base.id === recommendedFamily));
      }
    }
    q('grid').replaceChildren(...shown);
    if(!shown.length){const empty=document.createElement('p');empty.textContent='没有符合条件的模型，请调整搜索或筛选。';q('grid').append(empty)}
  }
  function schedule() {
    clearTimeout(timer);
    if(!disposed&&visible()&&data?.models.some(row=>ACTIVE.has(row.state)))timer=setTimeout(()=>load(),1500);
  }
  function load(refresh=false) {
    if(disposed)return;
    if(loading)return loading;
    q('refresh').disabled=true;
    loading=Promise.resolve().then(async()=>{
      try{
        if (!pane.querySelector('.lad-variant-menu[open]')) {
          data=await call({action:'catalog',refresh});
          if (!pane.querySelector('.lad-variant-menu[open]')) render();
        }
      }
      catch(error){notice=`读取模型失败：${error.message||error}，可点击刷新重试。`;q('status').textContent=notice}
      finally{loading=undefined;q('refresh').disabled=false;schedule()}
    });
    return loading;
  }
  async function refreshAfterCommand() {
    await loading;
    await load();
  }
  async function action(id,work) {
    if(pending.has(id))return;
    pending.add(id);render();
    try{await work()}
    catch(error){notice=String(error.message||error);q('status').textContent=notice}
    finally{pending.delete(id);render();schedule()}
  }
  function open(){navigate('assistant-models');load(true)}
  nav.addEventListener('click',open);
  q('refresh').addEventListener('click',()=>load(true));
  q('search').addEventListener('input',render);q('filter').addEventListener('change',render);
  q('back').addEventListener('click',()=>navigate('assistant'));
  const observer=new MutationObserver(()=>{if(visible())load();else clearTimeout(timer)});
  observer.observe(pane,{attributes:true,attributeFilter:['class']});
  observer.observe(root.querySelector('[data-page="settings"]'),{attributes:true,attributeFilter:['class']});
  window.addEventListener('pagehide',()=>{disposed=true;clearTimeout(timer);observer.disconnect()},{once:true});
  return {open};
}
