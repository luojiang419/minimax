// 桌面与同源 Web 管理端共用的账号操作、任务审核及播放器。
export function createUserTools({root,request,esc,date,toast,getUsers,reload,pageSize}){
  let owner=null,items=[],total=0,index=0,revision=0,listRevision=0,video=null,scale=1,endPan=null,pan={x:0,y:0};
  const time=value=>`${Math.floor((value||0)/60).toString().padStart(2,'0')}:${Math.floor((value||0)%60).toString().padStart(2,'0')}`;
  const labels={queued:'排队中',submitting:'提交中',running:'生成中',succeeded:'已完成',failed:'失败',cancelled:'已取消',cancel_requested:'取消中',needs_review:'待人工核对'};
  function actions(user){
    const videos=`<button class="btn small" data-user-tool="videos" data-owner="${esc(user.id)}">生成视频</button>`;
    if(!user.managed_account)return `${videos}<small class="legacy-account">旧账号仅开放视频查看</small>`;
    return `<button class="btn small" data-user-tool="credentials" data-owner="${esc(user.id)}">账号密码</button><button class="btn small" data-user-tool="reset" data-owner="${esc(user.id)}">重置密码</button><button class="btn ${user.active?'danger':'primary'} small" data-user-tool="status" data-owner="${esc(user.id)}">${user.active?'禁用账号':'恢复账号'}</button>${videos}`;
  }
  root.addEventListener('click',event=>{if(event.target.classList.contains('modal-backdrop')&&root.querySelector('[data-user-tool-panel]'))close()});
  function stopVideo(){endPan?.();if(video){video.pause();video.removeAttribute('src');video.load();video=null}scale=1;pan={x:0,y:0}}
  function close(){revision++;listRevision++;stopVideo();if(root.querySelector('[data-user-tool-panel]'))root.innerHTML='';owner=null;items=[]}
  function shell(title,body,className=''){
    stopVideo();root.innerHTML=`<div class="modal-backdrop"><section class="modal user-tool-panel ${className}" role="dialog" aria-modal="true" data-user-tool-panel><div class="modal-head"><div><h2>${esc(title)}</h2><p class="subtext section-gap">${esc(owner.name)} · ${esc(owner.email)}</p></div><button class="icon-btn" data-user-tool-close aria-label="关闭用户管理">×</button></div>${body}</section></div>`;
  }
  function accountDialog(action){
    const titles={credentials:'查看账号密码',reset:'重置用户密码',status:owner.active?'禁用账号':'恢复账号'};
    shell(titles[action],`<form id="userToolForm" data-action="${action}"><p class="notice section-gap">${action==='credentials'?'密码仅在本次窗口显示，请勿向无关人员提供。查看操作会记录在管理审计中。':action==='reset'?'重置后旧密码和已登录会话立即失效；请核实用户身份后再提供新密码。':owner.active?'禁用后不能登录或继续提交生成任务；已有任务和积分记录保留。':'恢复后用户可重新登录，原有会话不会恢复。'}</p>${action==='reset'?'<label class="field"><span>新密码（留空则自动生成，至少 4 位）</span><input id="newAccountPassword" type="password" minlength="4" maxlength="128" autocomplete="new-password"></label>':''}<label class="field"><span>操作原因（至少 2 字）</span><textarea id="accountActionReason" class="chat-input" minlength="2" maxlength="500" required></textarea></label><p id="userToolError" role="status" class="subtext section-gap"></p><div class="button-row section-gap"><button class="btn ${action==='status'&&owner.active?'danger':'primary'}" type="submit">${action==='credentials'?'查看密码':action==='reset'?'确认重置':owner.active?'确认禁用':'确认恢复'}</button><button class="btn ghost" type="button" data-user-tool-close>取消</button></div></form>`);
  }
  async function submitAccount(form){
    const button=form.querySelector('[type=submit]');if(button.disabled)return;
    const action=form.dataset.action,reason=form.querySelector('#accountActionReason').value.trim();
    if(reason.length<2)return toast('请填写至少 2 字的操作原因');
    const payload={reason};
    if(action==='reset')payload.new_password=form.querySelector('#newAccountPassword').value||null;
    if(action==='status')payload.active=!owner.active;
    button.disabled=true;
    const current=++revision,member=owner;
    try{
      const result=await request(`/admin/users/${encodeURIComponent(member.id)}/${action==='reset'?'reset-password':action==='status'?'status':'credentials'}`,{method:'POST',body:JSON.stringify(payload)});
      if(current!==revision||!form.isConnected)return;
      if(action==='status'){close();toast(result.active?'账号已恢复，用户可重新登录':'账号已禁用，旧会话已失效');await reload();return}
      shell(action==='reset'?'密码已重置':'账号与密码',`<p class="subtext section-gap">${action==='reset'?'旧会话已失效，请通过已核验的渠道将新密码交给用户。':'仅对本次上线后新注册的账号提供此功能。'}</p><label class="field"><span>登录账号</span><input value="${esc(result.username)}" readonly autocomplete="off"></label><label class="field"><span>${action==='reset'?'新密码':'当前密码'}</span><input id="accountPasswordValue" type="password" value="${esc(result.password)}" readonly autocomplete="off"></label><div class="button-row section-gap"><button class="btn" data-toggle-account-password>显示密码</button><button class="btn primary" data-user-tool-close>完成并关闭</button></div>`);
    }catch(error){if(current===revision&&form.isConnected){button.disabled=false;form.querySelector('#userToolError').textContent=error.message}}
  }
  async function showTasks(){
    revision++;
    shell('用户生成视频',`<div class="review-layout"><aside class="review-tasks"><div class="panel-head"><h3>生成任务</h3><button class="btn small" data-review-refresh>刷新</button></div><div id="reviewTaskRows" role="status" data-fit-list="reviewTasks" data-fit-max="50" data-fit-row-height="116">正在加载…</div><div id="reviewTaskPager"></div></aside><section class="review-player"><div id="reviewPlayerInfo" class="subtext">选择已完成的任务开始播放，可检查该用户生成的内容。</div><div class="review-stage" id="reviewStage"><span class="empty">尚未选择视频</span></div><div id="reviewControls"></div><p id="reviewPlaybackError" class="subtext" role="status"></p></section></div>`,'user-video-review');
    return loadTaskRows();
  }
  async function loadTaskRows(){
    const current=++listRevision,member=owner,limit=pageSize('reviewTasks');
    if(!member||!root.querySelector('.user-video-review'))return;
    try{
      const result=await request(`/admin/users/${encodeURIComponent(member.id)}/jobs?offset=${index*limit}&limit=${limit}`);
      if(current!==listRevision||owner?.id!==member.id||!root.querySelector('.user-video-review'))return;
      const last=Math.max(0,Math.ceil(result.total/limit)-1);
      if(index>last){index=last;return loadTaskRows()}
      items=result.items;total=result.total;
      root.querySelector('#reviewTaskRows').innerHTML=items.map(job=>`<article class="review-task"><strong>${esc(labels[job.status]||job.status)} · ${esc(job.resolution)} · ${job.duration} 秒</strong><small>${date(job.created_at)}</small><small title="${esc(job.id)}">${esc(job.id)}</small><small>${job.charged_points??job.quoted_points} 积分${job.error?' · '+esc(job.error):''}</small><button class="btn small ${job.status==='succeeded'?'primary':''}" data-review-play="${esc(job.id)}" ${job.status==='succeeded'?'':'disabled'}>${job.status==='succeeded'?'播放视频':'暂无视频'}</button></article>`).join('')||'<div class="empty">该用户暂无生成任务</div>';
      root.querySelector('#reviewTaskPager').innerHTML=`<div class="pager"><span>第 ${index+1} / ${Math.max(1,Math.ceil(total/limit))} 页 · ${total} 条</span><button class="btn small" data-review-page="-1" ${index===0?'disabled':''}>上一页</button><button class="btn small" data-review-page="1" ${(index+1)*limit>=total?'disabled':''}>下一页</button></div>`;
    }catch(error){if(current===listRevision&&root.querySelector('#reviewTaskRows'))root.querySelector('#reviewTaskRows').textContent=error.message}
  }
  function mediaView(){if(video)video.style.transform=`translate(${pan.x}px,${pan.y}px) scale(${scale})`}
  function updateControls(){
    if(!video)return;
    const toggle=root.querySelector('[data-review-toggle]'),progress=root.querySelector('#reviewProgress'),clock=root.querySelector('#reviewClock');
    if(!toggle)return;
    toggle.textContent=video.paused?'▶':'Ⅱ';toggle.setAttribute('aria-label',video.paused?'播放':'暂停');
    progress.value=Number.isFinite(video.duration)&&video.duration?video.currentTime/video.duration*100:0;
    clock.textContent=`${time(video.currentTime)} / ${time(video.duration)}`;
    root.querySelector('[data-review-mute]').textContent=video.muted?'取消静音':'静音';
  }
  async function toggle(){if(!video)return;if(video.paused)await video.play();else video.pause();updateControls()}
  async function fullscreen(){const player=root.querySelector('.review-player');if(document.fullscreenElement)await document.exitFullscreen();else await player?.requestFullscreen()}
  async function playJob(id){
    const job=items.find(job=>job.id===id);if(!job||job.status!=='succeeded')return;
    const current=++revision,member=owner;stopVideo();
    root.querySelector('#reviewStage').innerHTML='<span class="empty">正在读取视频…</span>';
    root.querySelector('#reviewControls').innerHTML='';root.querySelector('#reviewPlaybackError').textContent='';
    try{
      const result=await request(`/admin/users/${encodeURIComponent(member.id)}/jobs/${encodeURIComponent(id)}/playback`,{method:'POST'});
      if(current!==revision||!root.querySelector('#reviewStage'))return;
      const url=new URL(result.url);if(url.protocol!=='https:'||url.username||url.password)throw new Error('播放地址无效');
      video=document.createElement('video');video.playsInline=true;video.preload='metadata';video.src=result.url;video.setAttribute('aria-label','用户生成视频');
      root.querySelector('#reviewStage').replaceChildren(video);
      root.querySelector('#reviewPlayerInfo').textContent=`${job.resolution} · ${job.duration} 秒 · ${date(job.created_at)} · ${job.id}`;
      root.querySelector('#reviewControls').innerHTML='<div class="review-timeline"><input id="reviewProgress" aria-label="播放进度" type="range" min="0" max="100" step="0.1" value="0"><span id="reviewClock">00:00 / 00:00</span></div><div class="review-control-buttons"><button class="btn small" data-review-toggle aria-label="播放">▶</button><button class="btn small" data-review-mute>静音</button><input id="reviewVolume" type="range" min="0" max="1" step="0.05" value="1" aria-label="音量"><select id="reviewSpeed" aria-label="播放速度"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="1.5">1.5×</option><option value="2">2×</option></select><button class="btn small" data-review-fit>还原画面</button><button class="btn small" data-review-fullscreen>全屏</button></div>';
      for(const name of ['loadedmetadata','timeupdate','play','pause','ended'])video.addEventListener(name,updateControls);
      video.addEventListener('click',()=>toggle().catch(error=>toast(error.message)));
      video.addEventListener('dblclick',()=>fullscreen().catch(error=>toast(error.message)));
      video.addEventListener('error',()=>{if(current===revision)root.querySelector('#reviewPlaybackError').innerHTML='视频无法加载，地址可能已过期。<button class="btn small" data-review-play="'+esc(id)+'">刷新播放地址</button>'});
      video.addEventListener('wheel',event=>{event.preventDefault();scale=Math.min(4,Math.max(1,scale*(event.deltaY<0?1.1:1/1.1)));if(scale===1)pan={x:0,y:0};mediaView()},{passive:false});
      video.addEventListener('pointerdown',event=>{
        if(event.button!==1)return;event.preventDefault();endPan?.();const start={...pan};
        const move=e=>{pan={x:start.x+e.clientX-event.clientX,y:start.y+e.clientY-event.clientY};mediaView()};
        const stop=()=>{window.removeEventListener('pointermove',move);window.removeEventListener('pointerup',stop);endPan=null};endPan=stop;
        window.addEventListener('pointermove',move);window.addEventListener('pointerup',stop,{once:true});
      });
      updateControls();await video.play().catch(()=>{});
    }catch(error){if(current===revision&&root.querySelector('#reviewPlaybackError'))root.querySelector('#reviewPlaybackError').textContent=error.message}
  }
  document.addEventListener('submit',event=>{if(event.target.id==='userToolForm'){event.preventDefault();void submitAccount(event.target)}},true);
  document.addEventListener('click',async event=>{
    const button=event.target.closest('button');if(!button)return;
    const key=['userTool','userToolClose','toggleAccountPassword','reviewPage','reviewPlay','reviewRefresh','reviewToggle','reviewMute','reviewFit','reviewFullscreen'].find(key=>key in button.dataset);
    if(!key)return;event.stopImmediatePropagation();
    try{
      if(button.hasAttribute('data-user-tool-close'))return close();
      if(button.dataset.userTool){close();owner=getUsers().find(user=>user.id===button.dataset.owner);if(!owner||(button.dataset.userTool!=='videos'&&!owner.managed_account))return;index=0;return button.dataset.userTool==='videos'?showTasks():accountDialog(button.dataset.userTool)}
      if(button.hasAttribute('data-toggle-account-password')){const input=root.querySelector('#accountPasswordValue');input.type=input.type==='password'?'text':'password';button.textContent=input.type==='password'?'显示密码':'隐藏密码';return}
      if(button.hasAttribute('data-review-refresh'))return showTasks();
      if(button.dataset.reviewPage){index+=Number(button.dataset.reviewPage);return showTasks()}
      if(button.dataset.reviewPlay)return playJob(button.dataset.reviewPlay);
      if(button.hasAttribute('data-review-toggle'))return await toggle();
      if(button.hasAttribute('data-review-mute')){video.muted=!video.muted;return updateControls()}
      if(button.hasAttribute('data-review-fit')){scale=1;pan={x:0,y:0};return mediaView()}
      if(button.hasAttribute('data-review-fullscreen'))return await fullscreen();
    }catch(error){toast(error.message)}
  },true);
  document.addEventListener('input',event=>{
    if(!video)return;
    if(event.target.id==='reviewProgress'&&Number.isFinite(video.duration))video.currentTime=Number(event.target.value)/100*video.duration;
    if(event.target.id==='reviewVolume'){video.volume=Number(event.target.value);video.muted=video.volume===0}
    updateControls();
  });
  document.addEventListener('change',event=>{if(video&&event.target.id==='reviewSpeed')video.playbackRate=Number(event.target.value)});
  document.addEventListener('keydown',event=>{
    if(!root.querySelector('[data-user-tool-panel]')||['INPUT','TEXTAREA','SELECT'].includes(event.target.tagName))return;
    if(event.key==='Escape'&&!document.fullscreenElement){event.preventDefault();return close()}
    if(!video)return;
    if(event.code==='Space'){event.preventDefault();toggle().catch(error=>toast(error.message))}
    if(event.key==='ArrowLeft'||event.key==='ArrowRight'){event.preventDefault();video.currentTime=Math.max(0,Math.min(video.duration||0,video.currentTime+(event.key==='ArrowRight'?5:-5)))}
    if(event.key.toLowerCase()==='m'){video.muted=!video.muted;updateControls()}
    if(event.key.toLowerCase()==='f')fullscreen().catch(error=>toast(error.message));
  });
  return {resize(before,after){if(!owner||!root.querySelector('.user-video-review'))return;index=Math.floor(index*before/after);return loadTaskRows()},actions,close};
}
