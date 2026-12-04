import {normalizeNodeAddress,probeNode,NODE_STORAGE_KEY} from './compute-node.js';

export const POOL_KEY = 'minimax-compute-pool-v1';
const PICK_KEY = 'minimax-compute-pool-assignments-v1';
const read = (storage,key,fallback) => {try{return JSON.parse(storage.getItem(key)||'null')||fallback;}catch{return fallback;}};
export function normalizedNodes(rows) {
  if(!Array.isArray(rows)||rows.length>100)throw new Error('最多配置 100 个算力节点');
  const seen=new Set(),sequences=new Set();
  return rows.map((row,index)=>{
    const address=normalizeNodeAddress(typeof row==='string'?row:row.address);
    if(seen.has(address))throw new Error('算力节点地址重复');seen.add(address);
    const sequence=Number(row.sequence||index+1);
    if(!Number.isSafeInteger(sequence)||sequence<1||sequences.has(sequence))throw new Error('节点编号无效');sequences.add(sequence);
    const name=typeof row.name==='string'?row.name.trim():'';
    if(name.length>60||/[\u0000-\u001f]/.test(name))throw new Error('节点名称最多 60 个字符');
    return {address,sequence,name:name||`N${String(sequence).padStart(3,'0')}`,enabled:row.enabled!==false};
  });
}

export class ComputePool {
  constructor({storage=localStorage,fetcher=fetch,persist=async nodes=>nodes,changed=()=>{}}={}) {
    Object.assign(this,{storage,fetcher:(...args)=>fetcher(...args),persist,changed});this.states=new Map();this.turn=0;this.refreshing=null;
    try{this.nodes=normalizedNodes(read(storage,POOL_KEY,[]));}catch{this.nodes=[];}
    if(!this.nodes.length){const old=storage.getItem(NODE_STORAGE_KEY);if(old){try{this.nodes=normalizedNodes([old]);}catch{}}}
    this.assignments=read(storage,PICK_KEY,{});
    this.serial=Promise.resolve();
  }
  snapshot(){return this.nodes.map(node=>({...node,...this.states.get(node.address)}));}
  async restore(rows,legacy='',configured=false) {
    // 原生配置为主；旧单节点与已升级前的浏览器列表仅迁移一次。
    if(rows?.length||configured)this.nodes=normalizedNodes(rows||[]);
    else if(!this.nodes.length&&legacy)this.nodes=normalizedNodes([legacy]);
    if(!configured&&!rows?.length&&this.nodes.length)await this.persist(this.nodes);
    this.cache();this.changed();return this.snapshot();
  }
  cache(){this.storage.setItem(POOL_KEY,JSON.stringify(this.nodes));this.storage.setItem(PICK_KEY,JSON.stringify(this.assignments));}
  async save(nodes){
    nodes=normalizedNodes(nodes);
    const previous=this.nodes;
    try{await this.persist(nodes);this.nodes=nodes;this.cache();this.changed();}
    catch(error){this.nodes=previous;throw error;}
    return this.snapshot();
  }
  async add(text){
    const values=String(text).split(/[\n,，;；]+/).map(s=>s.trim()).filter(Boolean);
    if(!values.length)throw new Error('请输入算力节点地址');
    const nodes=this.nodes.map(n=>({...n}));let sequence=Math.max(0,...nodes.map(n=>n.sequence))+1;
    for(const value of values){const address=normalizeNodeAddress(value);if(!nodes.some(n=>n.address===address))nodes.push({address,sequence:sequence++,enabled:true});}
    return this.save(nodes);
  }
  async refresh(force=false){
    if(this.refreshing)return this.refreshing;
    const nodes=this.nodes.filter(n=>n.enabled);
    this.refreshing=Promise.all(nodes.map(async node=>{
      const previous=this.states.get(node.address);
      if(!force&&previous&&Date.now()-previous.checkedAt<3000)return;
      try{
        await probeNode(node.address,this.fetcher);
        const response=await this.fetcher(node.address+'/api/status',{signal:AbortSignal.timeout(5000),cache:'no-store'});
        if(!response.ok)throw new Error(`状态读取失败 (${response.status})`);
        const status=await response.json();
        let active=[];
        const r=await this.fetcher(node.address+'/api/jobs',{signal:AbortSignal.timeout(5000),cache:'no-store'});
        if(r.ok)active=(await r.json()).items||[];
        const running=Number(status.queue?.running_count)||active.filter(j=>j.status==='running').length;
        const queued=Number(status.queue?.queued_count)||active.filter(j=>j.status==='queued').length;
        const activeIds=new Set(active.map(j=>j.id));
        for(const [id,pick] of Object.entries(this.assignments))if(pick.address===node.address&&activeIds.has(id))pick.observed=true;
        // 已观察任务退出活动队列后不再为它预留负载；未知提交仍固定来源。
        // 等待空闲分配的任务在提交前持续占用节点（节点助手正在优化），提交后按原规则 30 秒过期。
        const reservations=Object.values(this.assignments).filter(p=>p.address===node.address&&!p.observed&&(p.hold||Date.now()-p.at<30000)).length;
        this.states.set(node.address,{online:true,ready:status.ready===true,running,queued,reservations,checkedAt:Date.now(),status});
      }catch(error){this.states.set(node.address,{online:false,ready:false,checkedAt:Date.now(),error:error.message});}
    })).then(()=>{this.cache();this.changed();return this.snapshot();}).finally(()=>{this.refreshing=null;});
    return this.refreshing;
  }
  async primary(preferred='') {
    await this.refresh();
    const available=this.snapshot().filter(n=>n.enabled&&n.online);
    const selected=available.find(n=>n.address===preferred)||available.find(n=>n.ready)||available[0];
    if(!selected)throw new Error('没有在线的算力节点');
    return selected.address;
  }
  async select(requestId) {
    const action=async()=>{
      const previous=this.assignments[requestId];
      if(previous)return previous.address;
      await this.refresh();
      const available=this.snapshot().filter(n=>n.enabled&&n.online&&n.ready);
      if(!available.length)throw new Error('没有可用的算力节点');
      const score=n=>(n.running||0)+(n.queued||0)+(n.reservations||0);
      available.sort((a,b)=>score(a)-score(b)||a.sequence-b.sequence);
      const best=available.filter(n=>score(n)===score(available[0]));
      const selected=best[this.turn++%best.length];
      this.assignments[requestId]={address:selected.address,at:Date.now(),observed:false};
      const state=this.states.get(selected.address);state.reservations=(state.reservations||0)+1;
      this.cache();this.changed();return selected.address;
    };
    const pending=this.serial.then(action,action);this.serial=pending.catch(()=>{});return pending;
  }
  // 等到有空闲节点（无运行、排队及刚分配的任务）才分配；节点上的 AI 助手和 GPU 都不与其他任务争用。
  async acquireIdle(requestId,{check=()=>{},waiting=()=>{},interval=3000}={}) {
    let notified=false;
    for(;;){
      check();
      const action=async()=>{
        const previous=this.assignments[requestId];
        if(previous)return previous.address;
        await this.refresh();
        const available=this.snapshot().filter(n=>n.enabled&&n.online&&n.ready);
        if(!available.length)throw new Error('没有可用的算力节点');
        const idle=available.filter(n=>!(n.running||0)&&!(n.queued||0)&&!(n.reservations||0)).sort((a,b)=>a.sequence-b.sequence);
        if(!idle.length)return '';
        const selected=idle[this.turn++%idle.length];
        this.assignments[requestId]={address:selected.address,at:Date.now(),observed:false,hold:true};
        const state=this.states.get(selected.address);state.reservations=(state.reservations||0)+1;
        this.cache();this.changed();return selected.address;
      };
      const pending=this.serial.then(action,action);this.serial=pending.catch(()=>{});
      const address=await pending;
      if(address)return address;
      if(!notified){notified=true;await waiting();}
      await new Promise(resolve=>setTimeout(resolve,interval));
    }
  }
  settle(requestId){const pick=this.assignments[requestId];if(pick?.hold){pick.hold=false;pick.at=Date.now();this.cache();}}
  release(requestId){const pick=this.assignments[requestId];if(!pick)return;const state=this.states.get(pick.address);if(state)state.reservations=Math.max(0,(state.reservations||0)-1);delete this.assignments[requestId];this.cache();}
  label(base){return this.nodes.find(n=>n.address===base)?.name||base;}
}

export function bindComputePool(root,pool,{activate}={}) {
  const dialog=root.querySelector('.compute-node-dialog');
  const list=dialog.querySelector('[data-compute-list]'),state=dialog.querySelector('.compute-node-dialog-status');
  const input=dialog.querySelector('.compute-node-dialog-address');
  const editor=root.querySelector('[data-compute-editor]');let editing='';
  const text=(tag,value,cls)=>{const e=document.createElement(tag);e.textContent=value;if(cls)e.className=cls;return e;};
  function setText(element, value) {
    const label = String(value ?? '');
    if (element.textContent !== label) element.textContent = label;
  }
  const cards = new Map();
  function createCard(initial) {
    let node = initial;
    const card=document.createElement('article');card.className='compute-pool-row';card.dataset.address=node.address;
    const identity=document.createElement('div');identity.className='compute-pool-identity';
    const name=text('strong','');identity.append(name,text('small',node.address));
    const health=text('span','','compute-pool-health'), count=text('span','','compute-pool-load');
    const actions=document.createElement('div');actions.className='compute-pool-actions';
    const edit=text('button','编辑','secondary');edit.type='button';edit.onclick=()=>{
      editing=node.address;editor.querySelector('[name=name]').value=node.name;editor.querySelector('[name=address]').value=node.address;
      editor.querySelector('[name=enabled]').checked=node.enabled;editor.querySelector('[role=status]').textContent='';editor.showModal();};
    const remove=text('button','删除','secondary');remove.type='button';remove.onclick=async()=>{try{await pool.save(pool.nodes.filter(n=>n.address!==node.address));render();}catch(error){state.textContent=error.message;}};
    actions.append(edit,remove);
    card.append(identity,health,count,actions);
    return {card, update(next) {
      node = next;
      setText(name,node.name);
      setText(health,!node.enabled ? '已停用' : node.online ? '在线' : node.checkedAt ? '离线' : '检查中');
      if (health.title !== (node.error || '')) health.title = node.error || '';
      health.classList.toggle('online',Boolean(node.online && node.enabled));
      setText(count,`运行 ${node.running||0} · 排队 ${node.queued||0}`);
    }};
  }
  function render() {
    const rows = pool.snapshot();
    const ids = new Set(rows.map(node => node.address));
    for (const [id, entry] of cards) {
      if (!ids.has(id)) { entry.card.remove(); cards.delete(id); }
    }
    const empty = list.querySelector('.compute-pool-empty');
    if (!rows.length) {
      if (!empty) list.append(text('div','暂无算力节点','compute-pool-empty'));
      return;
    }
    empty?.remove();
    rows.forEach((node, index) => {
      const id = node.address;
      if (!cards.has(id)) cards.set(id,createCard(node));
      const entry = cards.get(id);
      entry.update(node);
      if (list.children[index] !== entry.card) list.insertBefore(entry.card,list.children[index] || null);
    });
  }
  const previous=pool.changed;pool.changed=()=>{previous();if(dialog.open)render();};
  async function open(){render();state.textContent='';dialog.showModal();pool.refresh(true).catch(error=>{state.textContent=error.message;});}
  dialog.querySelector('.compute-node-dialog-cancel').onclick=()=>dialog.close();
  dialog.querySelector('[data-compute-add]').onclick=async()=>{
    try{await pool.add(input.value);input.value='';render();await pool.refresh(true);state.textContent='';}catch(error){state.textContent=error.message;}};
  dialog.querySelector('[data-compute-refresh]').onclick=()=>pool.refresh(true);
  dialog.querySelector('form').onsubmit=async event=>{
    event.preventDefault();const button=dialog.querySelector('.compute-node-dialog-confirm');button.disabled=true;
    try{if(input.value.trim()){await pool.add(input.value);input.value='';}await activate(await pool.primary());dialog.close();}
    catch(error){state.textContent=error.message;}finally{button.disabled=false;}};
  editor.querySelector('[data-compute-close]').onclick=()=>editor.close();
  editor.querySelector('form').onsubmit=async event=>{
    event.preventDefault();
    try{await pool.save(pool.nodes.map(n=>n.address===editing?{...n,name:editor.querySelector('[name=name]').value,address:editor.querySelector('[name=address]').value,enabled:editor.querySelector('[name=enabled]').checked}:n));editor.close();render();pool.refresh(true);}
    catch(error){editor.querySelector('[role=status]').textContent=error.message;}};
  const timer=setInterval(()=>{if(dialog.open&&!document.hidden)pool.refresh();},5000);
  window.addEventListener('pagehide',()=>clearInterval(timer),{once:true});
  return {open,render};
}
