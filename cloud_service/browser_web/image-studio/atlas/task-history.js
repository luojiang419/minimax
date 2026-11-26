(() => {
  'use strict';
  const upload=document.querySelector('label[for="templateInput"]');
  if(!upload||!window.atlasLocalHost)return;
  const host=window.atlasLocalHost;
  const button=document.createElement('button');button.type='button';button.className='btn';button.id='atlasRecentTasks';button.textContent='最近任务';upload.before(button);
  const style=document.createElement('style');style.textContent=`
    .atlas-history-dialog{width:min(720px,calc(100vw - 32px));max-height:80vh;padding:0;border:1px solid var(--sy-line-strong);border-radius:16px;background:var(--sy-panel);color:var(--sy-text);box-shadow:0 24px 80px #0006}
    .atlas-history-dialog::backdrop{background:#0008;backdrop-filter:blur(4px)}
    .atlas-history-dialog header{display:flex;align-items:center;justify-content:space-between;padding:18px 20px;border-bottom:1px solid var(--sy-line)}
    .atlas-history-dialog h2{margin:0;font-size:17px}.atlas-history-dialog p{margin:12px 20px;color:var(--sy-muted);font-size:12px;line-height:1.7}
    .atlas-history-list{display:grid;gap:8px;padding:0 16px 18px;max-height:56vh;overflow:auto}
    .atlas-history-task{display:flex;align-items:center;gap:14px;padding:12px;border:1px solid var(--sy-line);border-radius:10px;background:var(--sy-control);color:var(--sy-text);text-align:left;cursor:pointer}
    .atlas-history-task:hover,.atlas-history-task:focus-visible{border-color:var(--sy-accent);outline:1px solid var(--sy-accent)}
    .atlas-history-task img{width:64px;height:64px;border-radius:6px;object-fit:contain;background:var(--sy-stage)}
    .atlas-history-task span{min-width:0}.atlas-history-task b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}.atlas-history-task small{display:block;margin-top:6px;color:var(--sy-muted);font-size:11px}
  `;document.head.append(style);
  const dialog=document.createElement('dialog');dialog.id='atlasRecentTasksDialog';dialog.className='atlas-history-dialog';dialog.setAttribute('aria-labelledby','atlasRecentTasksTitle');
  dialog.innerHTML='<header><h2 id="atlasRecentTasksTitle">最近任务</h2><button class="btn" type="button" aria-label="关闭最近任务">关闭</button></header><p role="status"></p><div class="atlas-history-list"></div>';
  document.body.append(dialog);
  const note=dialog.querySelector('p'),list=dialog.querySelector('.atlas-history-list');
  const labels={'none':'不保存','7d':'七天','30d':'一个月','forever':'永久'};
  const client=crypto.randomUUID();let pending=false;
  async function api(path,options={}){
    const response=await fetch('/api/image-studio/atlas/history'+path,{cache:'no-store',...options});
    const value=await response.json();if(!response.ok)throw Error(value.detail||'任务历史读取失败');return value;
  }
  async function heartbeat(){
    if(pending || !host.getDocuments().length)return;pending=true;
    try{await api('/lease',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({client_id:client,document_ids:host.getDocuments().map(item=>item.id)})});}
    catch(error){if(dialog.open)note.textContent=error.message;}finally{pending=false;}
  }
  button.onclick=async()=>{
    if(document.querySelector('#templateInput').disabled)return;
    dialog.showModal();list.replaceChildren();note.textContent='正在加载最近任务…';
    try{
      await heartbeat();
      const data=await api('/tasks');
      note.textContent=data.retention==='none'?'当前设置为不保存历史任务，可在设置页调整。':`当前保留${labels[data.retention]}的任务，点击继续编辑。可在设置页调整保留时间和清理缓存。`;
      if(!data.tasks.length&&data.retention!=='none')note.textContent+=' 暂无可恢复任务。';
      for(const task of data.tasks){
        const row=document.createElement('button');row.type='button';row.className='atlas-history-task';row.dataset.documentId=task.document_id;
        const image=new Image();image.src=task.thumbnail_url;image.alt='';image.loading='lazy';
        const copy=document.createElement('span'),title=document.createElement('b'),detail=document.createElement('small');
        title.textContent=task.name;detail.textContent=`${new Date(task.updated_at*1000).toLocaleString('zh-CN')} · ${task.width}×${task.height} · ${task.slot_count} 个标定`;
        copy.append(title,detail);row.append(image,copy);list.append(row);
        row.onclick=async()=>{row.disabled=true;try{await host.openDocument(task.document_id);dialog.close();await heartbeat();}catch(error){note.textContent=error.message;}finally{row.disabled=false;}};
      }
    }catch(error){note.textContent=error.message;}
  };
  dialog.querySelector('header button').onclick=()=>dialog.close();
  dialog.addEventListener('click',event=>{if(event.target===dialog){const box=dialog.getBoundingClientRect();if(event.clientX<box.left||event.clientX>box.right||event.clientY<box.top||event.clientY>box.bottom)dialog.close();}});
  document.addEventListener('atlas-document-changed',()=>void heartbeat());
  document.addEventListener('atlas-tabs-changed',()=>void heartbeat());
  setInterval(heartbeat,45000);
  window.addEventListener('pagehide',()=>{void fetch('/api/image-studio/atlas/history/lease',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({client_id:client,document_ids:[]})}).catch(()=>{});});
})();
