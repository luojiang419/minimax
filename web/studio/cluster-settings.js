export function clusterLabel(work, nodes = []) {
  const fields = [work?.source_node, work?.sourceBase, work?.source_name, work?.source_code]
    .filter(Boolean);
  const isAddress = value => /^https?:\/\//i.test(value);
  const addresses = new Set(fields.filter(isAddress).map(value => value.replace(/\/+$/, '')));
  const configured = nodes.find(node => addresses.has(node.address));
  return configured?.name || [work?.source_code, work?.source_name, work?.source_node]
    .find(value => value && !isAddress(value)) || (addresses.size ? '算力节点' : '');
}

export function bindClusterSettings(root, base, {pool=null}={}) {
  const pane = root.querySelector('[data-setting-pane="cluster"]');
  if (!pane) return {load:async()=>{}};
  const list = pane.querySelector('[data-cluster-list]');
  const state = pane.querySelector('[data-cluster-state]');
  const editor = pane.querySelector('[data-cluster-editor]');
  const batch = pane.querySelector('[data-cluster-batch]');
  const removal = pane.querySelector('[data-cluster-removal]');
  let rows = [], busy = false, editing = null, deleting = null;
  const element = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  async function request(payload) {
    if (pool) {
      if (payload?.action === 'add') await pool.add(payload.addresses.join('\n'));
      if (payload?.action === 'edit') await pool.save(pool.nodes.map(node => node.address === payload.id
        ? {...node,name:payload.name,address:payload.public_url,enabled:payload.enabled} : node));
      if (payload?.action === 'delete') await pool.save(pool.nodes.filter(node => node.address !== payload.id));
      // 本机配置无需本地服务在线；状态探测也与概览共用缓存。
      render(poolData());
      await pool.refresh(true);
      return poolData();
    }
    const response = await fetch(`${base()}/api/cluster/servers`, {
      credentials:'include', ...(payload ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)} : {}),
      signal:AbortSignal.timeout(30000),
    });
    const data = await response.json().catch(()=>({}));
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : response.status === 404 ? '集群未启用' : '读取失败');
    return data;
  }
  function poolData() {
    return {items:pool.snapshot().map(node=>({
      id:node.address,code:`N${String(node.sequence).padStart(3,'0')}`,name:node.name,
      public_url:node.address,enabled:node.enabled,online:node.online,checkedAt:node.checkedAt,
      running:node.running,queued:node.queued,error:node.error,
    }))};
  }
  function setText(element, value) {
    const label = String(value ?? '');
    if (element.textContent !== label) element.textContent = label;
  }
  const cards = new Map();
  function createCard(initial) {
    let row = initial;
    const card = element('article',null,'cluster-server-row');
    card.dataset.serverId = row.id;
    const code = element('strong',null,'cluster-code');
    const identity = element('div',null,'cluster-identity');
    const name = element('strong'), address = element('span',null,'cluster-address');
    identity.append(name,address);
    const status = element('span',null,'cluster-online');
    card.append(code,identity,status);
    const counts = ['生成','运行','排队'].map(label => {
      const count = element('div',null,'cluster-count'), value = element('strong');
      count.append(element('span',label),value);
      card.append(count);
      return value;
    });
    const actions = element('div',null,'cluster-actions');
    const edit = element('button','编辑','secondary'); edit.type='button';
    edit.addEventListener('click',()=>{
      editing = row.id;
      editor.querySelector('[data-cluster-code]').textContent = row.code;
      editor.querySelector('[name="name"]').value = row.name;
      editor.querySelector('[name="public_url"]').value = row.public_url;
      editor.querySelector('[name="enabled"]').checked = row.enabled;
      editor.querySelector('[role="status"]').textContent='';
      editor.showModal();
    });
    const remove = element('button','删除','secondary');remove.type='button';
    remove.addEventListener('click',()=>{
      deleting = row.id;
      removal.querySelector('[data-cluster-delete-name]').textContent = `${row.code} · ${row.name}`;
      removal.querySelector('[role="status"]').textContent='';
      removal.showModal();
    });
    actions.append(edit,remove);
    card.append(actions);
    return {card, update(next) {
      row = next;
      setText(code,row.code);
      setText(name,row.name);
      setText(address,row.public_url);
      setText(status,!row.enabled ? '已停用' : row.online ? '在线' : pool && !row.checkedAt ? '检查中' : '离线');
      if (status.title !== (row.error || '')) status.title = row.error || '';
      status.classList.toggle('is-online',Boolean(row.online && row.enabled));
      [pool ? '—' : row.generated_count || 0,row.running || 0,row.queued || 0].forEach((value,i)=>setText(counts[i],value));
      if (remove.disabled !== Boolean(row.coordinator)) remove.disabled = Boolean(row.coordinator);
    }};
  }
  function render(data) {
    rows = data.items || [];
    const ids = new Set(rows.map(row => row.id));
    for (const [id, entry] of cards) {
      if (!ids.has(id)) { entry.card.remove(); cards.delete(id); }
    }
    const empty = list.querySelector('.cluster-empty');
    if (!rows.length) {
      if (!empty) list.append(element('div','暂无服务器','cluster-empty'));
      return;
    }
    empty?.remove();
    rows.forEach((row, index) => {
      const id = row.id;
      if (!cards.has(id)) cards.set(id,createCard(row));
      const entry = cards.get(id);
      entry.update(row);
      if (list.children[index] !== entry.card) list.insertBefore(entry.card,list.children[index] || null);
    });
  }
  async function load() {
    if (busy) return;
    busy = true;
    try { render(await request());state.textContent=''; }
    catch (error) { state.textContent=error.message; }
    finally { busy=false; }
  }
  async function save(payload, dialog) {
    if (busy) return;
    busy = true;
    const status = dialog.querySelector('[role="status"]');
    const submit = dialog.querySelector('[type="submit"]');submit.disabled=true;
    try { render(await request(payload));dialog.close();state.textContent='已保存'; }
    catch (error) { status.textContent=error.message; }
    finally { busy=false;submit.disabled=false; }
  }
  pane.querySelector('[data-cluster-refresh]').addEventListener('click',load);
  pane.querySelector('[data-cluster-add]').addEventListener('click',()=>{
    batch.querySelector('textarea').value='';batch.querySelector('[role="status"]').textContent='';batch.showModal();
  });
  pane.querySelectorAll('[data-cluster-close]').forEach(button=>button.addEventListener('click',()=>button.closest('dialog').close()));
  batch.querySelector('form').addEventListener('submit',event=>{
    event.preventDefault();
    const addresses=batch.querySelector('textarea').value.split(/[\n,，;；]+/).map(v=>v.trim()).filter(Boolean);
    if (!addresses.length) {batch.querySelector('[role="status"]').textContent='请输入服务器地址';return;}
    save({action:'add',addresses},batch);
  });
  editor.querySelector('form').addEventListener('submit',event=>{
    event.preventDefault();
    save({action:'edit',id:editing,name:editor.querySelector('[name="name"]').value,
      public_url:editor.querySelector('[name="public_url"]').value,enabled:editor.querySelector('[name="enabled"]').checked},editor);
  });
  removal.querySelector('form').addEventListener('submit',event=>{event.preventDefault();save({action:'delete',id:deleting},removal);});
  const timer=setInterval(()=>{if(pane.classList.contains('active')&&!document.hidden)load();},5000);
  if (pool) {
    const previous = pool.changed;
    pool.changed = () => {previous();if(pane.classList.contains('active'))render(poolData());};
  }
  window.addEventListener('pagehide',()=>clearInterval(timer),{once:true});
  return {load};
}
