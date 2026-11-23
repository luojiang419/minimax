// Linux服务器更新入口；下载和重启由独立服务完成，关闭浏览器也会继续。
export function installServerUpdates(root,initial){
  const $=selector=>root.querySelector(selector);
  const title=$('.title-update-check'),check=$('.update-check'),install=$('.update-install');
  const policy=$('#updatePolicy'),pane=$('[data-setting-pane="update"]');
  pane.removeAttribute('data-browser-unavailable');
  pane.querySelector('.settings-pane-head h2').textContent='Linux服务器更新';
  policy.options[0].textContent='自动检查并提示更新';
  policy.options[1].textContent='仅手动更新';
  const network=$('#updateNetworkMode');network.closest('.setting').hidden=true;
  $('.settings-proxy-setting').hidden=true;
  title.hidden=false;title.removeAttribute('data-browser-unavailable');title.style.setProperty('display','inline-flex','important');
  title.style.width='auto';title.style.padding='0 10px';title.style.gap='5px';title.style.borderRadius='6px';title.style.fontSize='12px';
  const label=document.createElement('span');label.textContent='检查更新';label.style.whiteSpace='nowrap';title.append(label);
  const brand=$('.brand span:not(.brand-mark):not(.brand-version)');
  if(brand?.textContent==='MiniMax Studio')brand.textContent='诗影 AI 工作台';
  if(document.title==='MiniMax Studio')document.title='诗影 AI 工作台';
  let state={currentVersion:initial.version,phase:'idle'},busy=false,reconnecting=false,manualReview=false,deferred=null;
  const snoozeKey='minimax-linux-update-reminder-v1',reminderInterval=6*60*60*1000;
  const dialog=document.createElement('dialog');
  dialog.className='workbench-update-dialog linux-server-update-dialog';
  dialog.setAttribute('aria-labelledby','linuxUpdateHeading');
  dialog.innerHTML='<h2 id="linuxUpdateHeading">发现新版本</h2><p class="version"></p><p class="notes"></p><p>更新将在当前生成和上传任务结束后安装，自动重启服务并刷新页面。</p><p class="activity" role="status"></p><div class="actions"><button type="button" class="later">下次更新</button><button type="button" class="primary apply">立即更新</button></div>';
  document.body.append(dialog);
  function defer(){
    deferred={version:state.latestVersion,until:Date.now()+reminderInterval};
    try{localStorage.setItem(snoozeKey,JSON.stringify(deferred));}catch{}
    manualReview=false;dialog.close();
  }
  dialog.querySelector('.later').onclick=defer;
  dialog.addEventListener('cancel',event=>{event.preventDefault();if(!busy)defer();});
  function promptUpdate(force=false){
    if(!state.available||!state.downloaded||state.phase!=='downloaded')return;
    if(!force){
      if(state.settings?.policy!=='automatic')return;
      let saved=deferred;
      try{saved=JSON.parse(localStorage.getItem(snoozeKey)||'null')||saved;}catch{}
      if(saved?.version===state.latestVersion&&saved.until>Date.now())return;
    }
    dialog.querySelector('.version').textContent=`Linux ${state.currentVersion} → ${state.latestVersion}`;
    dialog.querySelector('.notes').textContent=state.notes||'包含最新功能与问题修复。';
    dialog.querySelector('.activity').textContent='';
    if(!dialog.open)dialog.showModal();
    manualReview=false;
  }
  dialog.querySelector('.apply').onclick=async()=>{
    const apply=dialog.querySelector('.apply'),later=dialog.querySelector('.later');
    apply.disabled=true;later.disabled=true;
    const accepted=await start('install');
    if(accepted){manualReview=false;dialog.close();}
    else dialog.querySelector('.activity').textContent=$('.update-result').textContent;
    apply.disabled=false;later.disabled=false;
  };
  async function request(path,body){
    const response=await fetch('/api/server-updates/'+path,{cache:'no-store',...(body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
    const data=await response.json();if(!response.ok)throw new Error(data.detail||'服务器更新请求失败');return data;
  }
  function render(data){
    state=data;
    $('.update-version').textContent=`Linux 当前版本 ${data.currentVersion} · 最新版本 ${data.latestVersion||'待检查'}`;
    $('.update-notes').textContent=data.notes||'';
    $('.update-state').textContent=data.message;
    $('.update-result').textContent=data.message;
    const active=['queued','checking','downloading','waiting','installing','restarting','rolling_back'].includes(data.phase);
    title.classList.toggle('is-checking',active);title.classList.toggle('has-update',Boolean(data.available));
    title.title=data.message||'检查更新';title.setAttribute('aria-label',active?data.message:'检查更新');
    title.disabled=busy||active;check.disabled=busy||active;
    install.hidden=!data.downloaded||data.phase!=='downloaded';
    install.textContent='立即更新';
    if(data.settings)policy.value=data.settings.policy;
    if(!data.available||['waiting','installing','restarting','complete'].includes(data.phase)){if(dialog.open)dialog.close();}
    if(['latest','failed'].includes(data.phase))manualReview=false;
    promptUpdate(manualReview);
    if(data.phase==='complete'&&data.currentVersion!==initial.version){
      $('.update-result').textContent='更新成功，正在刷新页面以加载新功能';
      location.reload();
    }
  }
  async function poll(){
    try{const data=await request('status');reconnecting=false;render(data);}
    catch(error){
      if(['installing','restarting','rolling_back','waiting'].includes(state.phase)){
        reconnecting=true;$('.update-result').textContent='服务器正在应用更新，正在等待重新连接…';
      }else if(!reconnecting){$('.update-result').textContent=error.message;}
    }
  }
  async function start(action){
    if(busy)return false;busy=true;
    try{render(await request(action,{}));return true;}
    catch(error){manualReview=false;$('.update-result').textContent=error.message;return false;}
    finally{busy=false;}
  }
  function checkUpdate(){
    manualReview=true;
    if(state.phase==='downloaded'&&state.available)promptUpdate(true);
    else start('check');
  }
  title.onclick=checkUpdate;check.onclick=checkUpdate;install.onclick=()=>start('install');
  policy.onchange=async()=>{try{await request('settings',{policy:policy.value});await poll();}catch(error){$('.update-result').textContent=error.message;}};
  poll();setInterval(poll,5000);
}
