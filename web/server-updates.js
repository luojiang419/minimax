// Linux服务器更新入口；下载和重启由独立服务完成，关闭浏览器也会继续。
export function installServerUpdates(root,initial){
  const $=selector=>root.querySelector(selector);
  const title=$('.title-update-check'),check=$('.update-check'),install=$('.update-install');
  const policy=$('#updatePolicy'),pane=$('[data-setting-pane="update"]');
  pane.removeAttribute('data-browser-unavailable');
  pane.querySelector('.settings-pane-head h2').textContent='Linux服务器更新';
  policy.options[0].textContent='自动检查并在空闲时更新';
  policy.options[1].textContent='仅手动更新';
  const network=$('#updateNetworkMode');network.closest('.setting').hidden=true;
  $('.settings-proxy-setting').hidden=true;
  title.hidden=false;title.removeAttribute('data-browser-unavailable');title.style.setProperty('display','inline-flex','important');
  title.style.width='auto';title.style.padding='0 10px';title.style.gap='5px';title.style.borderRadius='6px';title.style.fontSize='12px';
  const label=document.createElement('span');label.textContent='检查更新';label.style.whiteSpace='nowrap';title.append(label);
  const brand=$('.brand span:not(.brand-mark):not(.brand-version)');
  if(brand?.textContent==='MiniMax Studio')brand.textContent='诗影 AI 工作台';
  if(document.title==='MiniMax Studio')document.title='诗影 AI 工作台';
  let state={currentVersion:initial.version,phase:'idle'},busy=false,reconnecting=false;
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
    const active=['queued','checking','downloading','installing','restarting','rolling_back'].includes(data.phase);
    title.classList.toggle('is-checking',active);title.classList.toggle('has-update',Boolean(data.available));
    title.title=data.message||'检查更新';title.setAttribute('aria-label',active?data.message:'检查更新');
    title.disabled=busy||active;check.disabled=busy||active;
    install.hidden=!data.downloaded||['waiting','installing','restarting'].includes(data.phase);
    install.textContent='更新并自动重启';
    if(data.settings)policy.value=data.settings.policy;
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
    if(busy)return;busy=true;
    try{render(await request(action,{}));}catch(error){$('.update-result').textContent=error.message;}
    finally{busy=false;await poll();}
  }
  title.onclick=()=>start('check');check.onclick=()=>start('check');install.onclick=()=>start('install');
  policy.onchange=async()=>{try{await request('settings',{policy:policy.value});await poll();}catch(error){$('.update-result').textContent=error.message;}};
  poll();setInterval(poll,5000);
}
