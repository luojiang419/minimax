import {lanTemplate} from './lan-template.js';
import {formatBytes} from './media-upload.js';

export function bindLanSettings(root, {base, prepare, onChange, invoke, showGroup, showWorks, activateLocal}) {
  const pane = root.querySelector('[data-setting-pane="lan"]');
  const shadow = pane.attachShadow({mode:'open'});
  shadow.innerHTML = `<link rel="stylesheet" href="${new URL('./lan-settings.css', import.meta.url)}">${lanTemplate}`;
  const $ = selector => shadow.querySelector(selector);
  const serverTemplate = $('#own-server').cloneNode(true);
  const nodeTemplate = $('.node-card').cloneNode(true);
  const taskTemplate = $('.task').cloneNode(true);
  const serverParent = $('.server-card').parentElement;
  shadow.querySelectorAll('.server-card').forEach(card => card.remove());
  $('.node-grid').replaceChildren();
  $('.task-grid').replaceChildren();
  $('#device-name').value='';$('#access-code').value='';
  $('.device-address strong').textContent='等待本机服务';
  $('#local-status').textContent='正在读取设备配置';$('.network-tag').textContent='正在连接本机服务';
  $('#compute-toggle').setAttribute('aria-checked','false');$('#compute-toggle').disabled=true;
  $('#server-toggle').disabled=true;$('#save-device').disabled=true;
  $('#compute-badge').textContent='未读取';$('#compute-badge').classList.remove('green');$('#server-badge').textContent='未读取';
  $('.discovery-heading .count').textContent='0';$('.discovery-heading p').textContent='读取本机服务后显示在线设备';
  $('.queue .section-heading>.muted').textContent='暂无协作任务';
  $('#route-title').textContent='等待设备配置';$('#route-description').textContent='连接本机工作台服务后显示任务去向';
  $('#route-badge').hidden=true;
  let state = null, signature = '', busy = false, filter = 'all', selectedServer = null;
  let toastTimer;

  async function request(path, options={}) {
    await prepare();
    const response = await fetch(base() + path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `请求失败 (${response.status})`);
    return data;
  }
  const post = (path, body={}) => request(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  function notify(message) {
    $('#toast').textContent = message; $('#toast').hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {$('#toast').hidden = true;}, 3200);
  }
  function info(title, message) {
    $('#info-title').textContent = title; $('#info-copy').textContent = message; $('#info-dialog').showModal();
  }
  function action(run) {
    return async () => {try {await run();} catch(error) {notify(error.message);}};
  }
  function renderDevices() {
    const nodes = $('.node-grid');
    const old = new Map([...shadow.querySelectorAll('.server-card, .node-grid > .node-card')].map(card => [card.dataset.deviceKey, card]));
    let serverIndex = 0, nodeIndex = 0;
    const own = {...state.self, self:true, base_url:'', shared_directory:state.shared_directory};
    const devices = [...(own.server_enabled ? [own] : []), ...state.devices];
    let visible = 0;
    const query = $('#device-search').value.toLowerCase().trim();
    for (const device of devices) {
      const server = device.server_enabled;
      if (filter === 'server' && !server || filter === 'compute' && (!device.compute_enabled || server)) continue;
      if (query && !`${device.device_name} ${device.address || ''} ${device.base_url}`.toLowerCase().includes(query)) continue;
      visible++;
      const key = JSON.stringify([server, device.device_id || device.base_url || device.address]);
      const existing = old.get(key);
      old.delete(key);
      if (server) {
        const card = existing || serverTemplate.cloneNode(true); card.dataset.deviceKey = key; card.removeAttribute('id'); card.hidden = false;
        card.querySelector('h3').textContent = device.device_name;
        card.querySelector('.server-title .badge').textContent = device.self ? '我的服务器' : '服务器';
        card.querySelector('.server-address').textContent = device.base_url || '本机 · 统一接收团队任务';
        card.querySelector('.server-path code').textContent = device.shared_directory || '连接后读取服务器作品共享路径';
        card.querySelector('.server-capacity strong').textContent = device.busy ? '忙碌' : '空闲';
        card.querySelector('.server-capacity small').textContent = '服务器状态';
        const button = card.querySelector('.primary');
        const connected = state.server?.device_id === device.device_id;
        button.textContent = device.self ? '管理集群节点' : connected ? '已连接' : '连接服务器';
        button.disabled = !device.self && (Boolean(state.server) || state.server_enabled);
        button.onclick = device.self ? () => showGroup('cluster') : () => {
          selectedServer = device;
          $('#connect-dialog p').textContent = `${device.device_name} · ${device.base_url}`;
          $('#remote-code').value = ''; $('#connect-dialog').showModal();
        };
        card.querySelector('.server-connect small').textContent = device.self ? (state.cluster_only ? '任务全部交给集群节点' : '优先使用已添加的集群节点') : connected ? '本机任务由此服务器处理' : '连接后由服务器统一处理任务';
        const next = serverParent.querySelectorAll('.server-card')[serverIndex++] || nodes;
        if (next !== card) serverParent.insertBefore(card, next);
      } else {
        const card = existing || nodeTemplate.cloneNode(true); card.dataset.deviceKey = key;
        card.querySelector('h3').textContent = device.device_name;
        card.querySelector('.node-heading p').textContent = device.compute_enabled?device.base_url:device.address;
        const status = card.querySelector('.status');
        status.classList.toggle('amber', Boolean(device.busy));
        status.classList.toggle('muted', !device.compute_enabled);
        status.replaceChildren();
        const dot = document.createElement('span'); dot.className='dot';
        status.append(dot, device.busy ? '忙碌' : device.compute_enabled ? '空闲' : '在线');
        card.querySelector('.node-hardware').textContent = device.assistant_available ? '已配置 AI 助手' : '未配置 AI 助手';
        const badge = card.querySelector('footer .badge');
        badge.textContent = device.compute_enabled ? '算力节点' : '普通设备';
        badge.classList.toggle('green', Boolean(device.compute_enabled));
        card.querySelector('footer>span:last-child').textContent = device.busy ? '本机任务优先' : device.compute_enabled ? '空闲时可接收任务' : '未共享算力';
        const next = nodes.children[nodeIndex++];
        if (next !== card) nodes.insertBefore(card, next || null);
      }
    }
    for (const card of old.values()) card.remove();
    nodes.hidden = !nodes.children.length;
    $('#empty-devices').hidden = visible > 0;
    $('.discovery-heading .count').textContent = state.devices.length + 1;
    $('.discovery-heading p').textContent = `已发现 ${state.devices.filter(device=>device.server_enabled).length + Number(state.server_enabled)} 台服务器 · 共 ${state.devices.length + 1} 台在线设备（含本机）`;
    $('.network-tag').textContent = state.server_error?'服务器暂不可用，保留绑定配置':state.discovery_error || '局域网自动发现已开启';
  }
  function renderState() {
    const connected = Boolean(state.server);
    const clusterOnly = state.server_enabled && Boolean(state.cluster_only);
    $('#server-toggle').disabled=connected;$('#save-device').disabled=false;$('#route-badge').hidden=false;
    pane.classList.toggle('local-server', state.server_enabled);
    if (!shadow.activeElement?.matches('input')) {
      $('#device-name').value = state.device_name;
      $('#access-code').value = state.access_code;
    }
    $('.device-address strong').textContent = state.self.address||(state.native_client?'客户端模式 · 自动发现':'未连接局域网');
    $('#code-help').textContent=state.native_client?'启用本机服务器后，其他设备可凭访问码连接':'其他设备连接时需输入访问码';
    $('#compute-toggle').setAttribute('aria-checked', String(state.compute_enabled && !connected && !clusterOnly));
    $('#compute-toggle').disabled = connected || state.server_enabled;
    $('#server-toggle').setAttribute('aria-checked', String(state.server_enabled));
    $('#cluster-only-role').hidden = !state.server_enabled;
    $('#cluster-only-toggle').setAttribute('aria-checked', String(clusterOnly));
    $('#compute-badge').textContent = connected ? '本机不计算' : clusterOnly ? '本机算力停用' : state.server_enabled ? '备用算力' : state.compute_enabled ? '已加入算力池' : '未共享';
    $('#compute-badge').classList.toggle('green',state.compute_enabled&&!connected&&!clusterOnly);
    $('#server-badge').textContent = state.server_enabled ? '已开启' : '未开启';
    $('#server-badge').classList.toggle('green', state.server_enabled);
    $('#compute-description').textContent = connected ? '任务和提示词优化均使用服务器，本机助手不可选、本机不计算。' : clusterOnly ? '服务器只调度任务，本机算力已停用。' : state.server_enabled ? '优先使用集群节点，节点无空闲算力时使用本机。' : '仅在本机空闲时接收其他设备的任务，本机任务优先。';
    $('#local-status').textContent = connected ? '客户端 · 本机不参与计算' : state.self.busy ? '本机忙碌 · 暂不接单' : state.server_enabled ? '服务器在线' : state.compute_enabled ? '空闲 · 可接收任务' : '在线 · 未共享算力';
    $('#route-title').textContent = connected ? `已连接 · ${state.server.device_name}` : state.server_enabled ? `服务器模式 · ${state.device_name}` : '自主计算 · 空闲算力自动协作';
    $('#route-description').textContent = connected ? '所有任务由服务器调度；客户机只使用服务器助手，提示词优化由服务器分配给节点助手。' : clusterOnly ? '本机与团队任务均由集群节点执行，无可用节点时自动排队。' : state.server_enabled ? '优先分配给空闲集群节点，本机可在空闲时补充算力。' : '本机任务优先，多个任务自动分配给局域网内的空闲设备。';
    $('#route-badge').textContent = clusterOnly ? '仅集群节点' : state.server_enabled ? '集群优先' : '本机参与计算';
    $('#disconnect').hidden = !connected;
    $('#shared-works').hidden = !(connected || state.server_enabled);
    $('#works-path').textContent = (connected ? state.server.shared_directory : state.shared_directory) || '尚未配置共享访问路径';
    $('#queue-source').textContent = connected ? state.server.device_name : state.server_enabled ? '我的服务器' : '局域网算力池';
    renderDevices();
  }
  async function renderQueue() {
    const {items} = await request('/api/lan/queue');
    const grid = $('.task-grid');
    const old = new Map([...grid.children].map(card => [card.dataset.taskKey, card]));
    let index = 0;
    for (const task of items.slice(0, 6)) {
      const key = String(task.id);
      const card = old.get(key) || taskTemplate.cloneNode(true);
      old.delete(key);
      card.dataset.taskKey = key;
      const status = ({queued:'排队中',running:'生成中',done:'已完成',completed:'已完成',error:'失败',failed:'失败',canceled:'已取消'})[task.status] || task.status;
      card.querySelector('h3').textContent = `${status} · ${task.device_name}`;
      card.querySelector('p').textContent = task.kind.startsWith('image') ? '图片创作' : ['clone','generate'].includes(task.kind) ? '克隆创作' : task.kind==='upscale'?'视频超分':'视频创作';
      card.querySelector('.progress').hidden = task.status !== 'running';
      card.querySelector('.progress i').style.width = `${Math.max(0, Math.min(100, Number(task.progress) || 0))}%`;
      card.querySelector('footer small').textContent = task.execution_device ? `执行：${task.execution_device}` : `前方 ${task.jobs_ahead || 0} 个任务`;
      card.querySelector('footer span').textContent = task.user_name;
      const next = grid.children[index++];
      if (next !== card) grid.insertBefore(card, next || null);
    }
    if (items.length || grid.firstElementChild?.dataset.taskKey !== undefined) {
      for (const card of old.values()) card.remove();
    }
    if (!items.length && !grid.children.length) {const empty=document.createElement('p');empty.className='muted';empty.textContent='当前没有协作任务';grid.append(empty);}
    $('.queue .section-heading>.muted').textContent = `${items.filter(task=>task.status==='running').length} 个生成中 · ${items.filter(task=>task.status==='queued').length} 个排队中`;
  }
  async function apply(next) {
    state = next;
    renderState();
    const nextSignature = JSON.stringify([state.server, state.server_enabled, state.compute_enabled, state.cluster_only, state.assistant]);
    if (nextSignature !== signature) {signature=nextSignature; await onChange(state);}
    await renderQueue();
  }
  async function load() {
    if (busy) return;
    busy=true;
    try {await apply(await request('/api/lan/local/state'));}
    catch(error) {$('.page-foot').textContent=error.message;}
    finally {busy=false;}
  }
  $('#save-device').onclick = action(async()=>{
    await apply(await post('/api/lan/local/settings',{device_name:$('#device-name').value,access_code:$('#access-code').value}));
    notify('设备设置已保存');
  });
  $('#compute-toggle').onclick = action(async()=>{if(state.native_client&&!state.compute_enabled&&activateLocal)await activateLocal();await apply(await post('/api/lan/local/settings',{compute_enabled:!state.compute_enabled}));});
  $('#server-toggle').onclick = action(async()=>{if(state.native_client&&!state.server_enabled&&activateLocal)await activateLocal();await apply(await post('/api/lan/local/settings',{server_enabled:!state.server_enabled}));});
  $('#cluster-only-toggle').onclick = action(async()=>{
    const toggle=$('#cluster-only-toggle');
    toggle.disabled=true;
    try {await apply(await post('/api/lan/local/settings',{cluster_only:!state.cluster_only}));}
    finally {toggle.disabled=false;}
  });
  $('#disconnect').onclick = action(async()=>apply(await post('/api/lan/local/disconnect')));
  $('#reveal-code').onclick = () => {const reveal=$('#access-code').type==='password';$('#access-code').type=reveal?'text':'password';$('#reveal-code').textContent=reveal?'隐藏':'显示';};
  $('#connect-form').onsubmit = async event => {
    event.preventDefault();
    try {const next=await post('/api/lan/local/connect',{base_url:selectedServer.base_url,access_code:$('#remote-code').value});$('#connect-dialog').close();await apply(next);notify('已连接服务器，使用服务器算力和助手');}
    catch(error) {$('.demo-note').textContent=error.message;}
  };
  $('#cancel-connect').onclick=()=>$('#connect-dialog').close();
  $('#close-info').onclick=()=>$('#info-dialog').close();
  $('#refresh').onclick=load;
  $('#device-search').oninput=()=>state&&renderDevices();
  shadow.querySelectorAll('[data-filter]').forEach(button=>button.onclick=()=>{
    filter=button.dataset.filter;
    shadow.querySelectorAll('[data-filter]').forEach(item=>{item.classList.toggle('selected',item===button);item.setAttribute('aria-pressed',String(item===button));});
    if(state)renderDevices();
  });
  $('#open-path').onclick=action(async()=>{
    const path=state.server?state.server.shared_directory:state.works_directory||state.effective_works_directory;
    if(!path)throw new Error('服务器尚未配置共享访问路径，请先设置作品保存位置');
    if(window.MinimaxBrowser)info('作品共享路径',path);else await invoke('open_collaboration_path',{path});
  });
  $('#my-works').onclick=showWorks;
  const timer=setInterval(()=>{if((pane.classList.contains('active')||state?.server||state?.server_enabled)&&!document.hidden)load();},4000);
  window.addEventListener('pagehide',()=>clearInterval(timer),{once:true});

  const storage=root.querySelector('[data-setting-pane="works-storage"]');
  const loadStorage=storage && bindWorksStorageSettings(storage,{request,post,invoke,load});
  const loadCache=bindUploadCache(root.querySelector('[data-setting-pane="upload-cache"]'),request);
  return {load,loadStorage,loadCache,state:()=>state};
}

function bindUploadCache(cache,request) {
  const style=document.createElement('link');
  style.rel='stylesheet';
  style.href=new URL('./upload-cache-settings.css',import.meta.url).href;
  document.head.append(style);
  cache.innerHTML=`
    <header class="settings-pane-head upload-cache-heading">
      <div>
        <h2>缓存管理</h2>
        <p>查看上传素材占用的本机空间。</p>
      </div>
    </header>
    <section class="upload-cache-card" aria-labelledby="upload-cache-title">
      <h3 id="upload-cache-title">上传素材缓存</h3>
      <dl class="upload-cache-metrics">
        <div>
          <dt>占用空间</dt>
          <dd data-cache-bytes>—</dd>
        </div>
        <div>
          <dt>缓存文件</dt>
          <dd data-cache-count>—</dd>
        </div>
      </dl>
      <footer class="upload-cache-footer">
        <div>
          <p>清理只移除上传缓存，原始素材和已保存作品会保留。</p>
          <p data-cache-status role="status"></p>
        </div>
        <div class="upload-cache-actions">
          <button class="secondary" type="button" data-cache-refresh>刷新用量</button>
          <button class="secondary" type="button" data-cache-clear disabled>清理上传缓存</button>
        </div>
      </footer>
    </section>`;
  const size=cache.querySelector('[data-cache-bytes]');
  const files=cache.querySelector('[data-cache-count]');
  const message=cache.querySelector('[data-cache-status]');
  const refresh=cache.querySelector('[data-cache-refresh]');
  const clear=cache.querySelector('[data-cache-clear]');
  let count=0;
  let pending=false;

  async function update(method) {
    if (pending) return;
    const clearing=method==='DELETE';
    pending=true;
    refresh.disabled=clear.disabled=true;
    message.dataset.result='';
    message.textContent=clearing ? '正在清理…' : '正在读取用量…';
    try {
      const data=await request('/api/lan/local/cache',{method});
      count=data.count;
      size.textContent=formatBytes(data.bytes);
      files.textContent=`${count.toLocaleString('zh-CN')} 个`;
      message.dataset.result=clearing ? 'success' : '';
      message.textContent=clearing ? '上传缓存已清理。' : count===0 ? '当前没有上传缓存。' : '';
    } catch(error) {
      message.dataset.result='error';
      message.textContent=error.message;
    } finally {
      pending=false;
      refresh.disabled=false;
      clear.disabled=count===0;
    }
  }
  const loadCache=()=>update('GET');
  refresh.onclick=loadCache;
  clear.onclick=()=>update('DELETE');
  return loadCache;
}

function bindWorksStorageSettings(storage,{request,post,invoke,load}) {
  const storageStyle=document.createElement('link');
  storageStyle.rel='stylesheet';
  storageStyle.href=new URL('./works-storage.css',import.meta.url).href;
  document.head.append(storageStyle);
  storage.innerHTML=String.raw`
    <header class="settings-pane-head works-storage-heading">
      <div>
        <h2>作品保存位置</h2>
        <p>设置新作品存放的位置，以及协作设备打开作品时使用的路径。</p>
      </div>
    </header>
    <form class="works-storage-form">
      <div class="works-storage-locations">
        <section class="setting works-storage-location">
          <label for="works-storage-directory"><strong>本机保存目录</strong></label>
          <p id="works-storage-directory-help">支持本地磁盘、网络驱动器和局域网共享目录。</p>
          <div class="works-storage-input-row">
            <input id="works-storage-directory" name="works_directory" type="text" dir="ltr"
              aria-describedby="works-storage-directory-help" autocomplete="off" spellcheck="false"
              placeholder="D:\作品">
            <div class="works-storage-path-actions">
              <button class="secondary" type="button" data-pick-storage aria-label="更换本机保存目录">更换路径</button>
              <button class="secondary" type="button" data-open-storage aria-label="打开本机保存目录">打开路径</button>
            </div>
          </div>
        </section>
        <section class="setting works-storage-location">
          <label for="works-storage-shared-directory"><strong>其他设备访问路径</strong></label>
          <p id="works-storage-shared-help">选择团队可访问的网络共享文件夹，可与本机保存目录不同。</p>
          <div class="works-storage-input-row">
            <input id="works-storage-shared-directory" name="shared_directory" type="text" dir="ltr"
              aria-describedby="works-storage-shared-help" autocomplete="off" spellcheck="false"
              placeholder="\\192.168.1.10\团队作品">
            <div class="works-storage-path-actions">
              <button class="secondary" type="button" data-pick-storage aria-label="更换其他设备访问路径">更换路径</button>
              <button class="secondary" type="button" data-open-storage aria-label="打开其他设备访问路径" disabled>打开路径</button>
            </div>
          </div>
        </section>
      </div>
      <footer class="works-storage-actions">
        <p class="works-storage-status" role="status">保存位置仅影响之后生成的作品。</p>
        <button class="primary" type="submit" data-save-storage>保存位置</button>
      </footer>
    </form>`;
  const storageForm=storage.querySelector('form');
  const storageStatus=storageForm.querySelector('[role=status]');
  function status(message,result='') {
    storageStatus.dataset.result=result;
    storageStatus.textContent=message;
  }
  const fields=[...storageForm.querySelectorAll('input')];
  for (const input of fields) {
    const row=input.closest('.works-storage-input-row');
    const open=row.querySelector('[data-open-storage]');
    const shared=input.name==='shared_directory';
    input.addEventListener('input',()=>{
      open.disabled=shared && !input.value.trim();
    });
    row.querySelector('[data-pick-storage]').onclick=async()=>{
      try {
        const path=await invoke('pick_works_storage_directory',{currentPath:input.value.trim(),shared});
        if (path) {
          input.value=path;
          input.dispatchEvent(new Event('input'));
          status('已选择路径，点击「保存位置」应用。');
        }
      } catch(error) {
        status(String(error.message || error),'error');
      }
    };
    open.onclick=async()=>{
      try {
        const path=input.value.trim();
        if (path) await invoke('open_collaboration_path',{path});
        else await invoke('open_generated_directory');
      } catch(error) {
        status(String(error.message || error),'error');
      }
    };
  }
  storageForm.onsubmit=async event=>{
    event.preventDefault();
    status('正在保存…');
    try {
      await post('/api/lan/local/storage',Object.fromEntries(new FormData(storageForm)));
      status('已保存，新作品将使用更新后的目录。','success');
      await load();
    } catch(error) {
      status(String(error.message || error),'error');
    }
  };
  return async()=>{
    const values=await request('/api/lan/local/storage');
    for (const input of fields) {
      input.value=values[input.name] || '';
      input.dispatchEvent(new Event('input'));
    }
  };
}
