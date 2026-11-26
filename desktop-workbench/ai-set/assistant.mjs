import {studioFetch} from './service.mjs';
import {MAX_REFERENCE_IMAGES,mountAssistantReferences,referenceTag,resolveReferenceImages,storedImages} from './assistant-references.mjs';

const escapeHTML=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const makeId=()=>crypto.randomUUID();
const mention=/^【选中：[^\n]*】\n?/;
function programDetails(value={}){return {programs:(Array.isArray(value.programs)?value.programs:[]).slice(-3).map(p=>({code:String(p.code||'').slice(0,30000),status:p.status==='passed'?'passed':'failed',elapsedMs:Number(p.elapsedMs)||0,error:String(p.error||'').slice(0,3000),logs:(Array.isArray(p.logs)?p.logs:[]).slice(-10).map(v=>String(v).slice(0,500))})),verification:(Array.isArray(value.verification)?value.verification:[]).slice(0,100).map(c=>({type:String(c.type||''),id:String(c.id||''),passed:c.passed===true}))};}
function progressDetails(value={}){return {elapsedMs:Math.max(0,Number(value.elapsedMs)||0),progress:(Array.isArray(value.progress)?value.progress:[]).slice(-64).map(p=>({text:String(p.text||'').slice(0,1000),key:String(p.key||'').slice(0,100)}))};}
function progressHTML(message){if(message.status!=='working'&&!message.progress?.length)return '';return `<details class="assistant-progress" ${message.status==='working'?'open':''}><summary>${message.status==='working'?'正在处理':'查看处理进度'} · <span data-progress-elapsed>${Math.floor((message.elapsedMs||0)/1000)}秒</span></summary><p class="assistant-live-status" ${message.status==='working'?'':'hidden'}>${escapeHTML(message.progress?.at(-1)?.text||'请求已收到，正在连接片场助手…')}</p><ol>${(message.progress||[]).map(p=>`<li>${escapeHTML(p.text)}</li>`).join('')}</ol></details>`;}
function normalizeTask(task){
  const images=storedImages(task.images);
  return {
    id:task.id.slice(0,100),
    title:String(task.title||'新对话').slice(0,80),
    updated:Number(task.updated)||0,
    savedAt:Number(task.savedAt)||Number(task.updated)||0,
    draft:String(task.draft||'').slice(0,12000),
    images,
    nextImageNumber:Math.max(1,Number.isSafeInteger(task.nextImageNumber)?task.nextImageNumber:1,...images.map(image=>image.number+1)),
    messages:(Array.isArray(task.messages)?task.messages:[]).filter(m=>m&&['user','assistant'].includes(m.role)).map(m=>({
      id:String(m.id||makeId()).slice(0,100),role:m.role,
      text:String(m.status==='working'?'上次回复已中断，请再次编辑消息后重试。':m.status==='pending'?(m.text||'')+'（此方案尚未应用，请再次编辑后生成。）':m.text||'').slice(0,m.role==='user'?12000:6000),
      status:['working','pending'].includes(m.status)?'failed':String(m.status||'reply').slice(0,30),
      ...progressDetails(m),...programDetails(m),images:storedImages(m.images),
      selection:(Array.isArray(m.selection)?m.selection:[]).slice(0,100).filter(item=>item&&typeof item.id==='string')
        .map(item=>({id:item.id.slice(0,100),name:String(item.name||'').slice(0,200),kind:String(item.kind||'').slice(0,60)}))
    }))
  };
}

export class ConversationStore{
  constructor(storage=globalThis.localStorage){
    this.storage=storage;
    this.key='';
    this.tasks=[];
    this.activeId='';
    this.selectedAt=0;
    this.persisted=true;
  }
  bind(account='local',node='standalone',{create=true}={}){
    this.key='minimax.ai-set.conversations.v1:'+JSON.stringify([account,node]);
    this.tasks=[];
    this.activeId='';
    this.selectedAt=0;
    this.persisted=true;
    try{this.merge(JSON.parse(this.storage?.getItem(this.key)||'{}'));}catch{}
    return this.current()||(create?this.create():null);
  }
  merge(snapshot){
    const tasks=new Map(this.tasks.map(task=>[task.id,task]));
    for(const entry of Array.isArray(snapshot?.tasks)?snapshot.tasks:[]){
      if(typeof entry?.id!=='string'||!entry.id)continue;
      const task=normalizeTask(entry);
      if(!tasks.has(task.id)||tasks.get(task.id).savedAt<task.savedAt)tasks.set(task.id,task);
    }
    this.tasks=[...tasks.values()];
    const selectedAt=Number(snapshot?.selectedAt)||0;
    if(tasks.has(snapshot?.activeId)&&(!this.activeId||selectedAt>this.selectedAt)){
      this.activeId=snapshot.activeId;
      this.selectedAt=selectedAt;
    }
    if(!this.current()&&this.tasks.length)this.activeId=this.tasks.reduce((a,b)=>a.updated>=b.updated?a:b).id;
  }
  current(){return this.tasks.find(task=>task.id===this.activeId);}
  create(){
    const task={id:makeId(),title:'新对话',updated:Date.now(),savedAt:0,messages:[],draft:'',images:[],nextImageNumber:1};
    this.tasks.push(task);
    this.select(task.id,task);
    return task;
  }
  select(id,newTask=null){
    if(!this.tasks.some(task=>task.id===id))return false;
    this.activeId=id;
    this.selectedAt=Math.max(Date.now(),this.selectedAt+1);
    this.save(newTask);
    return true;
  }
  serialize(tasks=this.tasks){
    return JSON.stringify({version:1,activeId:this.activeId,selectedAt:this.selectedAt,tasks},
      (key,value)=>key==='images'?storedImages(value):value);
  }
  cache(){
    try{this.storage?.setItem(this.key,this.serialize());this.persisted=!!this.storage;}catch{this.persisted=false;}
  }
  save(task=this.current()){
    if(!this.key)return;
    if(task)task.savedAt=Math.max(Date.now(),task.savedAt+1);
    this.cache();
    this.onSave?.(task);
  }
  begin(text,selection=[],images=[]){
    const task=this.current()||this.create();
    const conversation=task.messages.slice(-20).map(m=>({role:m.role,content:m.text+
      (m.selection?.length?'\n参考选中对象：'+JSON.stringify(m.selection):'')+
      (m.status==='discarded'?'\n（此方案已放弃，未应用）':m.status==='pending'?'\n（此方案尚未应用）':'')}));
    task.messages.push({id:makeId(),role:'user',text:text.slice(0,12000),status:'sent',images,
      selection:selection.map(item=>({id:item.id,name:item.name,kind:item.kind}))});
    task.updated=Date.now();
    task.draft='';
    if(task.title==='新对话')task.title=text.replace(mention,'').trim().slice(0,48)||'模型调整';
    this.save(task);
    return {taskId:task.id,conversation};
  }
  answer(taskId,text,status='reply',details={}){
    const task=this.tasks.find(entry=>entry.id===taskId);
    if(!task)return null;
    const pending=status==='working'?null:task.messages.find(m=>m.role==='assistant'&&m.status==='working');
    const message={id:pending?.id||makeId(),role:'assistant',text:String(text).slice(0,6000),status,
      ...progressDetails(pending||{}),...programDetails(details)};
    if(pending)Object.assign(pending,message);
    else task.messages.push(message);
    task.updated=Date.now();
    if(status!=='failed'&&status!=='cancelled')task.draft='';
    this.save(task);
    return {taskId,messageId:message.id};
  }
  resolve(token,status){
    const task=this.tasks.find(entry=>entry.id===token?.taskId);
    const message=task?.messages.find(m=>m.id===token.messageId);
    if(message){message.status=status;this.save(task);}
  }
}

function syncHistory(store,workspace,notify){
  const url='/api/ai-set/assistant/history/'+encodeURIComponent(workspace);
  const dirty=new Map();
  let timer,inFlight,enabled=false,selectedAt=0;
  async function load(){
    try{
      const response=await studioFetch(url,{cache:'no-store',signal:AbortSignal.timeout(1800)});
      const snapshot=response.ok?await response.json():null;
      if(snapshot?.version!==1||!Array.isArray(snapshot.tasks))return;
      const remote=new Map(snapshot.tasks.map(task=>[task.id,task.savedAt]));
      store.merge(snapshot);
      for(const task of store.tasks){
        if(!remote.has(task.id)||task.savedAt>remote.get(task.id))dirty.set(task.id,task);
      }
      store.cache();
      selectedAt=snapshot.selectedAt||0;
      enabled=true;
      store.onSave=task=>{
        if(task)dirty.set(task.id,task);
        clearTimeout(timer);
        timer=setTimeout(flush,250);
      };
      if(dirty.size||store.selectedAt>snapshot.selectedAt)store.onSave();
    }catch{}
  }
  async function flush(){
    clearTimeout(timer);
    if(!enabled)return;
    while(inFlight)await inFlight;
    if(!dirty.size&&store.selectedAt<=selectedAt)return;
    const batch=[...dirty.values()];
    dirty.clear();
    const completed=new Set();
    inFlight=(async()=>{
      try{
        // 按会话提交，长历史不会占用其他会话的单次请求容量。
        for(const task of batch.length?batch:[null]){
          const selectionStamp=store.selectedAt;
          const response=await studioFetch(url,{method:'PUT',headers:{'Content-Type':'application/json'},
            body:store.serialize(task?[task]:[]),signal:AbortSignal.timeout(1800)});
          if(!response.ok||(await response.json()).saved!==true)throw new Error('保存会话失败');
          selectedAt=selectionStamp;
          if(task)completed.add(task.id);
        }
      }catch{
        for(const task of batch)if(!completed.has(task.id)&&!dirty.has(task.id))dirty.set(task.id,task);
      }
      notify(dirty.size===0&&selectedAt>=store.selectedAt);
    })().finally(()=>{inFlight=null;});
    await inFlight;
  }
  return {load,flush};
}

export function mountAssistant({appearance,status=()=>{},busy=()=>false,hasDraft=()=>false}={}){
  const root=document.documentElement,panel=document.querySelector('#ai-assistant-panel'),launcher=document.querySelector('#ai-assistant-launcher'),input=document.querySelector('#instruction'),inspector=document.querySelector('.inspector'),properties=document.querySelector('#inspector-content'),home=document.createComment('assistant-home'),store=new ConversationStore();panel.before(home);let dock='right',active='properties',selection=[],selectionSignature='',bound=false,connectedImages=[],remote=null,disposed=false,remoteSaved=false;
  const dockKey='minimax.ai-set.assistant-dock.v1';try{dock=localStorage.getItem(dockKey)==='floating'?'floating':'right';}catch{}
  const right=document.createElement('section');
  const inspectorTitle=inspector.querySelector('.panel-title');
  right.id='inspector-assistant';right.hidden=true;properties.after(right);
  document.querySelector('#ai-settings').insertAdjacentHTML('afterbegin','<label class="assistant-dock-setting">停靠区域<select id="assistant-dock" aria-label="片场助手停靠区域"><option value="floating">当前位置</option><option value="right">右侧面板</option></select></label>');
  panel.querySelector('.ai-input').insertAdjacentHTML('beforebegin','<div class="assistant-history"><div class="assistant-history-heading"><button data-assistant-action="history" aria-controls="assistant-history" aria-expanded="true">历史会话</button><button data-assistant-action="new" title="开始新的对话">新对话</button></div><div id="assistant-history" class="assistant-history-list" aria-label="历史会话"></div></div><div id="assistant-chat" class="assistant-chat" role="log" aria-live="polite" hidden></div><div id="assistant-selected" class="assistant-selected" hidden></div><div id="assistant-memory-status" class="muted" role="status" hidden>当前对话未能保存到本机，请保留此窗口。</div>');
  const history=panel.querySelector('#assistant-history'),log=panel.querySelector('#assistant-chat'),selected=panel.querySelector('#assistant-selected'),draftActions=panel.querySelector('#draft-actions');let draftToken=null,running=null,progressFlush=null,elapsedTimer=null;const actionHome=document.createElement('div');actionHome.hidden=true;panel.append(actionHome);actionHome.append(draftActions);const composer=document.createElement('div');composer.className='assistant-compose';selected.before(composer);composer.append(selected,panel.querySelector('#assistant-memory-status'),panel.querySelector('.ai-input'),panel.querySelector('#status'));input.maxLength=12000;
  const references=mountAssistantReferences({composer,input,task:()=>store.current(),locked:()=>!bound||busy()||hasDraft(),onChange:()=>{store.save();memoryStatus();setState();},onUploadState:setState,status});
  function syncConnectedImages(){
    const task=store.current();
    const before=JSON.stringify(storedImages(task.images));
    const previous=new Map(task.images.filter(image=>image.canvas).map(image=>[image.url,image.number]));
    const canvas=connectedImages.map(image=>({...image,canvas:true,number:previous.get(image.url)||task.nextImageNumber++}));
    task.images=storedImages([...task.images.filter(image=>!image.canvas),...canvas],{allowInline:true}).sort((a,b)=>a.number-b.number);
    if(JSON.stringify(storedImages(task.images))!==before)store.save(task);
  }
  function prefix(){return selection.length?'【选中：'+selection.map(s=>s.name.replace(/\s+/g,' ')).join('、')+'】\n':'';}
  function saveDraft(){if(!bound)return;const task=store.current();if(task&&task.draft!==input.value){task.draft=input.value;remoteSaved=false;store.save(task);}memoryStatus();}
  function memoryStatus(){panel.querySelector('#assistant-memory-status').hidden=store.persisted||remoteSaved;}
  function render({restore=false}={}){actionHome.append(draftActions);draftActions.hidden=true;const task=store.current();history.innerHTML=store.tasks.slice().sort((a,b)=>b.updated-a.updated).map(t=>`<button class="assistant-history-card" data-assistant-action="select" data-task-id="${escapeHTML(t.id)}" aria-current="${t.id===store.activeId}" title="${escapeHTML(t.title)}">${escapeHTML(t.title)}</button>`).join('');const names={working:'正在处理',pending:'待应用',applied:'已应用',discarded:'已放弃',cancelled:'已取消',failed:'未完成',reply:'回复'};log.innerHTML=(task?.messages||[]).map(m=>`<article class="assistant-message ${m.role}" data-chat-message="${escapeHTML(m.id)}"><div><b>${m.role==='user'?'你':'片场助手'}</b>${m.role==='assistant'?`<small>${escapeHTML(names[m.status]||'回复')}</small>`:`<button data-assistant-action="rewrite" data-message-id="${escapeHTML(m.id)}">再次编辑</button>`}</div><p ${m.status==='working'?'hidden':''}>${escapeHTML(m.text)}</p>${m.role==='user'&&m.images?.length?`<div class="assistant-message-images">${m.images.map(image=>`<span title="${escapeHTML(image.name)}">${referenceTag(image)} · ${escapeHTML(image.name)}</span>`).join('')}</div>`:''}${progressHTML(m)}${m.programs?.length?`<details class="assistant-program"><summary>查看执行过程 · ${m.programs.filter(p=>p.status==='passed').length}段程序已运行</summary><p class="muted">基础数据已校验，${m.verification?.length||0}项关系校验通过；修改仍以应用状态为准。</p>${m.programs.map(p=>`<div><b>${p.status==='passed'?'已执行到草稿':'执行后修复'} · ${p.elapsedMs||0}ms</b>${p.error?`<p>${escapeHTML(p.error)}</p>`:''}<pre><code>${escapeHTML(p.code)}</code></pre>${p.logs?.length?`<pre>${escapeHTML(p.logs.join('\n'))}</pre>`:''}</div>`).join('')}</details>`:''}</article>`).join('');log.hidden=!task?.messages.length;if(restore){const content=(task?.draft||'').replace(mention,'');input.value=content?prefix()+content:'';}if(draftToken?.taskId===task?.id){const message=task.messages.find(m=>m.id===draftToken.messageId&&m.status==='pending');if(message){log.querySelector(`[data-chat-message="${CSS.escape(message.id)}"]`).append(draftActions);draftActions.hidden=false;}}log.scrollTop=log.scrollHeight;references.render();setState();memoryStatus();}
  function refreshProgress(){progressFlush=null;if(!running)return;const message=store.current()?.messages.find(m=>m.id===running.messageId);const bubble=log.querySelector(`[data-chat-message="${CSS.escape(running.messageId)}"]`);if(!message||!bubble)return;message.elapsedMs=performance.now()-running.started;const details=bubble.querySelector('.assistant-progress');if(!details)return;const follow=log.scrollHeight-log.scrollTop-log.clientHeight<48;details.querySelector('[data-progress-elapsed]').textContent=Math.floor(message.elapsedMs/1000)+'秒';details.querySelector('.assistant-live-status').textContent=message.progress.at(-1)?.text||'请求已收到，正在连接片场助手…';details.querySelector('ol').innerHTML=message.progress.map(p=>`<li>${escapeHTML(p.text)}</li>`).join('');if(follow)log.scrollTop=log.scrollHeight;}
  function progress(run,text,{key='event-'+makeId()}={}){if(!running||run?.messageId!==running.messageId||run?.taskId!==running.taskId)return false;const message=store.current()?.messages.find(m=>m.id===run.messageId&&m.status==='working');if(!message)return false;const value=String(text||'').slice(0,1000);if(!value)return true;const existing=message.progress.find(p=>p.key===key);if(existing)existing.text=value;else{message.progress.push({key,text:value});message.progress=message.progress.slice(-64);}if(progressFlush===null)progressFlush=setTimeout(refreshProgress,60);return true;}
  function endProgress(){if(running){const message=store.current()?.messages.find(m=>m.id===running.messageId);if(message)message.elapsedMs=performance.now()-running.started;}clearTimeout(progressFlush);clearInterval(elapsedTimer);progressFlush=null;elapsedTimer=null;running=null;}
  function syncLayout(){
    root.dataset.assistantDock=dock;
    const opened=dock==='right'&&active==='assistant';
    right.hidden=!opened;
    properties.hidden=opened;
    inspectorTitle.hidden=opened;
    inspector.classList.toggle('assistant-mode',opened);
    if(dock==='right'){
      if(panel.parentElement!==right)right.append(panel);
      panel.hidden=!opened;
      launcher.hidden=false;
    }else{
      if(panel.parentElement!==home.parentElement)home.after(panel);
      panel.hidden=root.dataset.assistantCollapsed==='true';
      launcher.hidden=!panel.hidden;
    }
    launcher.setAttribute('aria-label',dock==='right'?'打开右侧片场助手':'展开片场助手');
    launcher.title=launcher.getAttribute('aria-label');
    launcher.setAttribute('aria-expanded',String(dock==='right'?opened:!panel.hidden));
    const close=panel.querySelector('[data-action=toggle-assistant]');
    close.setAttribute('aria-expanded',String(!panel.hidden));
    close.setAttribute('aria-label',opened?'关闭片场助手，返回属性面板':'收纳片场助手');
    close.title=close.getAttribute('aria-label');
    document.querySelector('#assistant-dock').value=dock;
  }
  function open(){
    if(dock==='right'){
      active='assistant';
      if(root.dataset.inspectorCollapsed==='true')appearance.toggle('inspector');
      syncLayout();
    }else if(root.dataset.assistantCollapsed==='true')appearance.toggle('assistant');
    requestAnimationFrame(()=>{log.scrollTop=log.scrollHeight;if(!input.disabled)input.focus({preventScroll:true});});
  }
  function toggle(){
    if(dock==='right'){
      if(active==='assistant'){active='properties';syncLayout();launcher.focus({preventScroll:true});}
      else open();
    }else appearance.toggle('assistant');
  }
  function setDock(value,{persist=true}={}){dock=value==='right'?'right':'floating';active='assistant';if(persist)try{localStorage.setItem(dockKey,dock);}catch{}open();syncLayout();}
  function setSelection(items){const signature=JSON.stringify(items);if(signature===selectionSignature)return;selectionSignature=signature;selection=items.filter(s=>s?.id&&s.name).slice(0,100);const content=input.value.replace(mention,'');input.value=content?prefix()+content:'';selected.hidden=!selection.length;selected.textContent=selection.length?'已选 '+selection.map(s=>s.name).join('、')+' · Ctrl/Cmd+单击可多选':'';saveDraft();}
  function setState(){const locked=!bound||busy()||hasDraft()||references.uploading();panel.querySelectorAll('[data-assistant-action=new],[data-assistant-action=rewrite],[data-assistant-action=select]').forEach(e=>e.disabled=locked);panel.querySelector('[data-action=run-ai]').disabled=locked;}
  function click(event){const button=event.target.closest('[data-assistant-action]');if(!button)return;event.stopImmediatePropagation();const action=button.dataset.assistantAction;if(action==='history'){history.hidden=!history.hidden;button.setAttribute('aria-expanded',String(!history.hidden));return;}if(!bound||busy()||hasDraft()||references.uploading()){status('请先完成当前操作。',true);return;}saveDraft();if(action==='new'){store.create();syncConnectedImages();render({restore:true});input.focus();}if(action==='select'&&store.select(button.dataset.taskId)){syncConnectedImages();render({restore:true});input.focus();}if(action==='rewrite'){const message=store.current()?.messages.find(m=>m.id===button.dataset.messageId&&m.role==='user');if(message){
      const task=store.current();
      if(message.images){const saved=storedImages(message.images,{allowInline:true});task.images=[...task.images.filter(image=>image.canvas&&!saved.some(item=>item.number===image.number)),...saved];syncConnectedImages();references.render();}
      input.value=selection.length?prefix()+message.text.replace(mention,''):message.text;saveDraft();input.focus();}}}
  function change(event){if(event.target.id==='assistant-dock')setDock(event.target.value);}
  function inputKey(event){if(references.keydown(event))return;if(event.key!=='Enter'||event.shiftKey||event.isComposing||event.keyCode===229)return;event.preventDefault();if(!busy()&&!hasDraft()&&!references.uploading())panel.querySelector('[data-action=run-ai]').click();}
  function storage(event){if(event.storageArea===localStorage&&(event.key===dockKey||event.key===null)){try{dock=localStorage.getItem(dockKey)==='floating'?'floating':'right';}catch{}active='properties';syncLayout();}}
  document.addEventListener('click',click);document.addEventListener('change',change);input.addEventListener('input',saveDraft);input.addEventListener('keydown',inputKey);input.title='输入 @ 引用参考图，Enter 发送，Shift+Enter 换行';window.addEventListener('storage',storage);syncLayout();setState();
  return {syncLayout,toggle,open,setDock,setState(){setState();references.render();},setSelection,isOpen:()=>dock==='right'&&active==='assistant',async bind(session){
    const account=session?.accountId||'local',workspace=session?.instanceId||'standalone';
    store.bind(account,workspace,{create:false});
    if(session?.instanceId||parent===window){
      remote=syncHistory(store,workspace,saved=>{remoteSaved=saved;memoryStatus();});
      await remote.load();
    }
    if(disposed)return;
    if(!store.current())store.create();
    connectedImages=[...new Map((session?.references||[]).filter(item=>item.kind==='image'&&item.url).map(item=>[item.url,item])).values()].slice(0,MAX_REFERENCE_IMAGES);
    syncConnectedImages();
    bound=true;
    render({restore:true});
  },async flush(){saveDraft();await remote?.flush();},referenceImages(text){if(references.uploading())throw new Error('请等待参考图添加完成。');return resolveReferenceImages(text,store.current()?.images||[]);},progress,report(text){return running?progress(running,text):false;},begin(text,images){const run=store.begin(text,selection,images),token=store.answer(run.taskId,'','working');running={...run,...token,started:performance.now()};input.value='';panel.querySelector('#status').hidden=true;render();elapsedTimer=setInterval(refreshProgress,1000);return {...run,...token};},answer(run,text,state,details={}){if(running?.messageId!==run.messageId)return null;endProgress();const token=store.answer(run.taskId,text,state,details);if(state==='pending')draftToken=token;render();return token;},resolve(token,state){store.resolve(token,state);if(draftToken?.messageId===token?.messageId)draftToken=null;render();},dispose(){disposed=true;references.dispose();endProgress();saveDraft();void remote?.flush();document.removeEventListener('click',click);document.removeEventListener('change',change);input.removeEventListener('input',saveDraft);input.removeEventListener('keydown',inputKey);window.removeEventListener('storage',storage);}};
}
