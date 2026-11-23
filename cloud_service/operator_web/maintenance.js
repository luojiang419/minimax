export function createMaintenance({invoke,modalRoot,toast,esc}){
  let settings=null,update=null,busy='',error='',flight=null,notified='';
  const badge=document.querySelector('#operatorUpdateBadge');
  const sourceLabel='魔塔 · 运营端稳定版';
  const action=(name,label,kind='')=>`<button type="button" class="btn ${kind}" data-maintenance-action="${name}" ${busy?'disabled':''}>${label}</button>`;
  function details(){
    if(!invoke)return '<p class="subtext">浏览器管理页随服务器发布更新。开机自启和软件更新请在 Windows 运营端中设置。</p>';
    if(!settings)return '<p class="subtext" role="status">正在读取此设备的启动与更新设置…</p>';
    if(settings.unavailable)return '<p class="subtext">此客户端尚不支持启动与更新设置，请安装最新桌面运营端。</p>';
    return `<div class="maintenance-options"><label class="maintenance-option"><span><strong>开机自启</strong><small>登录 Windows 后启动并驻留托盘；勾选登录页的“记住并自动登录”可恢复账号。</small></span><input type="checkbox" data-maintenance-pref="autostart" aria-label="开机自启" ${settings.autostart?'checked':''} ${busy?'disabled':''}></label><label class="maintenance-option"><span><strong>自动检查更新</strong><small>启动时及每 30 分钟检查，有新版时提醒；由你决定何时安装重启。</small></span><input type="checkbox" data-maintenance-pref="autoCheck" aria-label="自动检查更新" ${settings.autoCheck?'checked':''} ${busy?'disabled':''}></label></div><div class="maintenance-version"><div><strong>当前版本 ${esc(settings.currentVersion)}</strong><small>${sourceLabel}${update?.available?` · 最新 ${esc(update.latestVersion)}`:''}</small></div><div class="button-row">${action('check',busy==='check'?'正在检查…':'检查更新')}${update?.available?action('open',update.downloaded?'安装更新':'查看新版','primary'):''}</div></div><p class="subtext maintenance-status" role="status">${esc(error||busy==='download'&&'正在下载并校验安装包，请稍候…'||update?.message||settings.lastResult?.message||'保持软件运行即可接收新版提醒。')}</p>`;
  }
  function settingsHtml(){return `<div class="maintenance-settings" data-maintenance-settings>${details()}</div>`}
  function render(){
    document.querySelectorAll('[data-maintenance-settings]').forEach(node=>{node.innerHTML=details()});
    if(badge){badge.hidden=!invoke;badge.disabled=Boolean(busy);badge.classList.toggle('update-available',Boolean(update?.available));badge.textContent=busy==='download'?'正在下载更新…':busy==='install'?'正在准备重启…':busy==='check'?'正在检查…':update?.available?`新版本 ${update.latestVersion}`:'检查更新';}
    if(modalRoot.querySelector('[data-maintenance-modal]'))dialog();
  }
  function dialog(){
    if(!invoke)return;
    modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal maintenance-modal" role="dialog" aria-modal="true" aria-label="运营端软件更新" data-maintenance-modal><div class="modal-head"><h2>运营端软件更新</h2><button class="icon-btn" data-maintenance-action="close" aria-label="关闭更新窗口">×</button></div><p class="subtext section-gap">当前 ${esc(settings?.currentVersion||'')} · ${sourceLabel}</p><h3>${update?.available?`发现新版本 ${esc(update.latestVersion)}`:esc(error||update?.message||'检查管理端更新')}</h3>${update?.notes?`<p class="maintenance-notes">${esc(update.notes)}</p>`:''}<p class="subtext maintenance-status" role="status">${esc(error||busy==='download'&&'正在下载安装包，完成后校验大小与 SHA-256…'||busy==='install'&&'正在交接独立更新器，管理端即将退出并重启…'||update?.available&&(update.downloaded?'安装包校验通过。安装时会退出并重启管理端，登录状态与设置保留。':'下载校验通过后，你可以选择安装并重启。')||'可手动检查，或开启自动检查接收新版提醒。')}</p><div class="button-row section-gap">${update?.available?(update.downloaded?action('install','安装更新并重启','primary'):action('download',busy==='download'?'正在下载…':'下载更新','primary')):action('check','重新检查','primary')}${action('close','稍后再说','ghost')}</div></section></div>`;
  }
  async function check(manual=false){
    if(!invoke||flight||busy)return flight;
    busy='check';error='';render();
    flight=(async()=>{
      try{
        const result=await invoke('operator_check_update');
        if(!result?.currentVersion)throw new Error('当前客户端暂不支持更新，请安装新版运营端');
        update=result;
        if(update.available&&notified!==update.latestVersion){
          notified=update.latestVersion;
          toast(`发现管理端新版 ${update.latestVersion}`);
          if(!manual)await invoke('operator_notify',{title:'运营端发现新版本',body:`${update.latestVersion} 已发布，可在软件内下载安装。`}).catch(()=>{});
        }else if(manual)toast(update.message);
      }catch(e){error=String(e);if(manual)toast(error)}
      finally{busy='';flight=null;render();if(manual)dialog()}
    })();
    return flight;
  }
  document.addEventListener('click',async event=>{
    const button=event.target.closest('[data-maintenance-action]');if(!button)return;
    event.preventDefault();const name=button.dataset.maintenanceAction;
    if(name==='close'){modalRoot.innerHTML='';return}
    if(busy)return;
    if(name==='open'){dialog();return}
    if(name==='check'){if(update?.available&&button.id==='operatorUpdateBadge'){dialog();return}return check(true)}
    if(!update?.available)return;
    const expectedVersion=update.latestVersion;
    busy=name==='download'?'download':'install';error='';render();
    try{
      if(name==='download')update=await invoke('operator_prepare_update',{expectedVersion});
      else{await invoke('operator_install_update',{expectedVersion});toast('更新器已启动，管理端即将重新打开')}
    }catch(e){error=String(e);toast(error)}
    finally{busy='';render()}
  });
  document.addEventListener('change',async event=>{
    const input=event.target.closest('[data-maintenance-pref]');if(!input||!settings||busy)return;
    const key=input.dataset.maintenancePref,previous=Boolean(settings[key]);input.disabled=true;
    try{
      settings[key]=await invoke(key==='autostart'?'operator_set_autostart':'operator_set_auto_check',{enabled:input.checked});
      toast(key==='autostart'?(settings[key]?'已开启开机自启，将驻留托盘':'已关闭开机自启'):(settings[key]?'已开启自动检查更新':'已关闭自动检查，仍可手动检查'));
      if(key==='autoCheck'&&settings[key])void check();
    }catch(e){settings[key]=previous;error=String(e);toast(error)}
    finally{render()}
  });
  async function start(){
    if(!invoke)return render();
    try{
      settings=await invoke('operator_get_maintenance_settings')||{unavailable:true};render();
      if(settings.lastResult?.success===false)toast(settings.lastResult.message);
      if(settings.autoCheck)void check();
      setInterval(()=>{if(settings?.autoCheck&&!flight)void check()},30*60*1000);
    }catch(e){error=String(e);settings={unavailable:true};render();toast(error)}
  }
  return {settingsHtml,start};
}
