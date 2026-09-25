const root=document.querySelector('#main'),dock=document.querySelector('#dock'),modalRoot=document.querySelector('#modalRoot');
const invoke=window.__TAURI__?.core?.invoke;
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const fmt=value=>Number(value||0).toLocaleString('zh-CN');
const date=value=>value?new Date(value).toLocaleString('zh-CN'):'—';
let serverUrl=localStorage.getItem('operator-server-url')||'https://115.231.35.105:8443';
let access='',refresh='',operator=null,page='overview',overview=null,orders=[],tickets=[],reviewJobs=[],resetRequests=[],selectedTicket='',socket=null,lastCounts=null,listPages=Object.create(null),rememberSession=false,closeBehavior='tray';

function toast(message){const box=document.querySelector('#toast');box.textContent=message;box.classList.add('visible');clearTimeout(toast.timer);toast.timer=setTimeout(()=>box.classList.remove('visible'),3500)}
function notify(title,body){invoke?.('operator_notify',{title,body}).catch(()=>{})}
function headers(extra={}){return {...extra,Authorization:`Bearer ${access}`}}
async function raw(path,options={}){
  const h={...(options.headers||{})};
  if(serverUrl.startsWith('https://')){
    let body=options.body||null;
    if(body instanceof FormData){
      const image=body.get('image');
      const dataUrl=image instanceof Blob?await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(new Error('读取截图失败'));reader.readAsDataURL(image)}):null;
      body=JSON.stringify({text:String(body.get('text')||''),image_data_url:dataUrl});
      path+='-json';
    }
    if(body)h['Content-Type']='application/json';
    const response=await invoke('operator_http',{baseUrl:serverUrl,devAccessKey:'',path,method:options.method||'GET',body,headers:h,responseType:options.responseType==='blob'?'base64':'json'});
    const data=options.responseType==='blob'&&response.status<400?new Blob([Uint8Array.from(atob(response.body.base64),c=>c.charCodeAt(0))],{type:response.body.mime}):response.body;
    if(response.status>=400){const error=new Error(typeof data?.detail==='string'?data.detail:`HTTP ${response.status}`);error.status=response.status;throw error}
    return data;
  }
  if(options.body&&!(options.body instanceof FormData))h['Content-Type']='application/json';
  const response=await fetch(serverUrl+path,{...options,headers:h});
  const type=response.headers.get('content-type')||'';
  const data=options.responseType==='blob'?await response.blob():type.includes('json')?await response.json():await response.text();
  if(!response.ok){const error=new Error(typeof data?.detail==='string'?data.detail:`HTTP ${response.status}`);error.status=response.status;throw error}
  return data;
}
async function request(path,options={}){
  try{return await raw(path,{...options,headers:headers(options.headers)})}
  catch(error){if(error.status!==401||!refresh)throw error;const tokens=await raw('/auth/refresh',{method:'POST',body:JSON.stringify({refresh_token:refresh})});access=tokens.access_token;refresh=tokens.refresh_token;if(rememberSession&&invoke)await invoke('operator_save_session',{baseUrl:serverUrl,refreshToken:refresh});return raw(path,{...options,headers:headers(options.headers)})}
}
function validateUrl(url){const parsed=new URL(url);if(parsed.username||parsed.password||parsed.pathname!=='/'&&parsed.pathname!==''||parsed.search||parsed.hash)throw new Error('请输入不含路径、账号或参数的服务地址');if(parsed.protocol!=='https:'&&!(parsed.protocol==='http:'&&parsed.hostname==='127.0.0.1'))throw new Error('远程服务必须使用 HTTPS；本机开发仅支持 127.0.0.1');return parsed.origin}
function status(value){const map={pending_review:['待核对','warn'],confirmed:['已到账','success'],unpaid:['未支付','error']};const [label,kind]=map[value]||[value,''];return `<span class="badge ${kind}">${label}</span>`}
function nav(){if(!operator){dock.innerHTML='';return}dock.innerHTML=[['overview','总览'],['orders','充值核对'],['review','异常任务'],['resets','密码找回'],['support','客服会话'],['pool','积分池'],['settings','设置']].map(([id,label])=>`<button data-page="${id}" class="${page===id?'active':''}">${label}${id==='orders'&&overview?.pending_orders.length?`<span class="count">${overview.pending_orders.length}</span>`:''}${id==='review'&&reviewJobs.length?`<span class="count">${reviewJobs.length}</span>`:''}${id==='resets'&&resetRequests.length?`<span class="count">${resetRequests.length}</span>`:''}</button>`).join('')}
function render(){root.dataset.page=operator?page:'login';nav();if(!operator)return renderLogin();if(page==='overview')return renderOverview();if(page==='orders')return renderOrders();if(page==='review')return renderReview();if(page==='resets')return renderResets();if(page==='support')return renderSupport();if(page==='pool')return renderPool();renderSettings()}
function renderLogin(){root.innerHTML=`<div class="login-wrap panel"><span class="eyebrow">OPERATIONS DESK</span><h1 style="font-size:24px;margin:8px 0">运营与客服登录</h1><p class="subtext">仅管理员账号可进入。远程连接使用 IP HTTPS 地址。</p><form id="loginForm"><label class="field"><span>云服务地址</span><input name="server" value="${esc(serverUrl)}" required></label><label class="field"><span>管理员账号名</span><input name="username" required autocomplete="username"></label><label class="field"><span>密码</span><input type="password" name="password" required autocomplete="current-password"></label><label class="field"><span>动态验证码</span><input name="totp" inputmode="numeric" maxlength="6" placeholder="生产环境需要"></label><label class="field section-gap"><span><input type="checkbox" name="remember" checked> 记住并自动登录（仅当前 Windows 用户加密保存）</span></label><button class="btn primary section-gap" type="submit">登录管理端</button></form></div>`}
function visibleRows(rows,key,size=4){
  const max=Math.max(0,Math.ceil(rows.length/size)-1);
  let index=listPages[key]??0;
  if(index<0)index=max;
  index=Math.min(index,max);
  listPages[key]=index;
  return rows.slice(index*size,(index+1)*size);
}
function pager(key,total,size=4){
  const pages=Math.ceil(total/size);
  if(pages<=1)return '';
  const index=listPages[key]??0;
  return `<div class="pager"><span>第 ${index+1} / ${pages} 页 · 共 ${total} 条</span><button class="btn small" data-list-page="${key}" data-step="-1" ${index===0?'disabled':''}>上一页</button><button class="btn small" data-list-page="${key}" data-step="1" ${index>=pages-1?'disabled':''}>下一页</button></div>`;
}
function orderTable(rows,key){const size=innerHeight<760?3:4;const shown=visibleRows(rows,key,size);return `<div class="table-wrap"><table class="table"><thead><tr><th>用户 / 单号</th><th>金额</th><th>积分</th><th>收款方式</th><th>申报时间</th><th>状态</th><th>操作</th></tr></thead><tbody>${shown.map(o=>`<tr><td><strong>${esc(o.user_name)}</strong><small title="${esc(o.id)}">${esc(o.id)}</small></td><td>¥${fmt(o.amount_yuan)}</td><td>${fmt(o.points)}</td><td>${o.method==='wechat'?'微信':'支付宝'}</td><td>${date(o.created_at)}</td><td>${status(o.status)}</td><td>${o.status==='pending_review'?`<div class="button-row"><button class="btn primary small" data-confirm="${esc(o.id)}">确认到账</button><button class="btn danger small" data-unpaid="${esc(o.id)}">未支付</button></div>`:'—'}</td></tr>`).join('')||'<tr><td colspan="7" class="empty">暂无记录</td></tr>'}</tbody></table></div>${pager(key,rows.length,size)}`}

function renderOverview(){const pending=overview.pending_orders,balance=overview.upstream,liability=Math.ceil((overview.wallet_available+overview.wallet_reserved)/2);root.innerHTML=`<div class="page-head"><div><span class="eyebrow">OPERATIONS DESK</span><h1>运营总览</h1><p>待核对充值置顶；新客服消息通过桌面通知提醒。</p></div><span class="badge success">实时连接</span></div><div class="grid four"><div class="metric"><span>待核对充值</span><strong>${pending.length}</strong><small>用户申报，尚未入账</small></div><div class="metric"><span>申报金额</span><strong>¥${fmt(pending.reduce((n,o)=>n+o.amount_yuan,0))}</strong><small>仅统计待核对</small></div><div class="metric"><span>优云算力池总积分</span><strong>${fmt(balance.total_points)}</strong><small>可用 ${fmt(balance.available_points)} · 预占 ${fmt(balance.reserved_points)}${balance.mock?' · 本地模拟':' · API 实时查询'}</small></div><div class="metric"><span>用户权益折算</span><strong>${fmt(liability)}</strong><small>可用＋预占积分折算</small></div></div><section class="panel section-gap"><div class="panel-head"><h2>充值申报 · 优先处理</h2><span class="badge ${pending.length?'warn':'success'}">${pending.length} 笔待核对</span></div>${orderTable(pending,'overviewOrders')}</section><div class="grid two section-gap"><section class="panel"><div class="panel-head"><h2>客服会话</h2><button class="btn ghost small" data-page="support">查看全部 →</button></div><div class="list">${tickets.filter(t=>t.status==='open').slice(0,2).map(t=>`<div class="list-row"><div><strong>${esc(t.user_name)} · ${esc(t.subject)}</strong><small>${date(t.created_at)}</small></div><button class="btn small" data-ticket="${esc(t.id)}">回复</button></div>`).join('')||'<div class="empty">暂无会话</div>'}</div></section><section class="panel"><div class="panel-head"><h2>池与账本健康度</h2><span class="badge ${balance.total_points>=liability?'success':'error'}">${balance.total_points>=liability?'覆盖充足':'覆盖不足'}</span></div><div class="list-row"><strong>上游总积分</strong><strong>${fmt(balance.total_points)}</strong></div><div class="list-row section-gap"><strong>用户权益折算</strong><strong>${fmt(liability)}</strong></div><p class="subtext section-gap">充值只更新本平台内部账本，不会向优云账户创建用户子额度。</p></section></div>`}
function renderOrders(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">PAYMENT REVIEW</span><h1>充值核对</h1><p>确认前须核对独立的真实收款记录与交易流水号。</p></div></div><section class="panel">${orderTable(orders,'orders')}</section>`}
function renderReview(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">JOB RECONCILIATION</span><h1>异常任务</h1><p>先核对优云任务记录，再关联任务或释放预占积分。每次处理须记录核对依据。</p></div><span class="badge ${reviewJobs.length?'warn':'success'}">${reviewJobs.length} 个待核对</span></div><section class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>用户 / 任务</th><th>规格</th><th>预占积分</th><th>异常原因</th><th>上游任务 ID</th><th>时间</th><th>操作</th></tr></thead><tbody>${visibleRows(reviewJobs,'review').map(j=>`<tr><td><strong>${esc(j.user_name)}</strong><small style="display:block;color:var(--muted)">${esc(j.id)}</small></td><td>${esc(j.resolution)} · ${esc(j.ratio)} · ${fmt(j.duration)} 秒</td><td>${fmt(j.quoted_points)}</td><td title="${esc(j.error||'原因未记录')}"><span class="clamp">${esc(j.error||'原因未记录')}</span></td><td>${esc(j.upstream_id||'待核对')}</td><td>${date(j.updated_at)}</td><td><button class="btn small" data-review="${esc(j.id)}">处理</button></td></tr>`).join('')||'<tr><td colspan="7" class="empty">暂无异常任务</td></tr>'}</tbody></table></div>${pager('review',reviewJobs.length)}</section>`}
function renderResets(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">ACCOUNT RECOVERY</span><h1>密码找回</h1><p>仅在通过独立渠道人工核验身份后发放一次性验证码。</p></div><span class="badge ${resetRequests.length?'warn':'success'}">${resetRequests.length} 个待核验</span></div><section class="panel"><div class="table-wrap"><table class="table"><thead><tr><th>账号</th><th>登记邮箱</th><th>申请时间</th><th>操作</th></tr></thead><tbody>${visibleRows(resetRequests,'resets').map(row=>`<tr><td>${esc(row.username)}</td><td>${esc(row.email)}</td><td>${date(row.requested_at)}</td><td><button class="btn small" data-reset-user="${esc(row.user_id)}">核验申请</button></td></tr>`).join('')||'<tr><td colspan="4" class="empty">暂无找回申请</td></tr>'}</tbody></table></div>${pager('resets',resetRequests.length)}</section>`}
function resetDialog(userId){const row=resetRequests.find(item=>item.user_id===userId);if(!row)return;modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>人工核验密码找回</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">${esc(row.username)} · ${esc(row.email)}。仅凭这两项不能证明身份，请先通过独立渠道核实。</p><label class="field"><span>核验依据（至少 8 字）</span><textarea id="resetEvidence" class="chat-input" maxlength="500" placeholder="记录联系渠道和已核对的信息，不要记录完整密码"></textarea></label><div class="button-row section-gap"><button class="btn primary" data-reset-action="approve" data-user-id="${esc(userId)}">已核验，生成验证码</button><button class="btn danger" data-reset-action="reject" data-user-id="${esc(userId)}">驳回申请</button><button class="btn ghost" data-close>取消</button></div></section></div>`}
function renderSupport(){if(!selectedTicket||!tickets.some(t=>t.id===selectedTicket)){selectedTicket=tickets.find(t=>t.status==='open')?.id||'';listPages.messages=-1}const active=tickets.find(t=>t.id===selectedTicket);root.innerHTML=`<div class="page-head"><div><span class="eyebrow">SUPPORT DESK</span><h1>客服会话</h1><p>消息在服务器保存，通过实时通道提醒桌面端。</p></div><span class="badge success">${tickets.filter(t=>t.status==='open').length} 个待处理</span></div><div class="sidebar-layout"><section class="panel"><div class="panel-head"><h2>会话列表</h2></div><div class="ticket-list">${visibleRows(tickets,'tickets',5).map(t=>`<button data-ticket="${esc(t.id)}" class="${t.id===selectedTicket?'active':''}"><strong>${esc(t.user_name)}</strong><small>${esc(t.subject)}</small><small>${t.status==='open'?'处理中':'已结束'} · ${date(t.created_at)}</small></button>`).join('')||'<div class="empty">暂无会话</div>'}</div>${pager('tickets',tickets.length,5)}</section><section class="panel"><div class="panel-head"><h2>${active?`${esc(active.user_name)} · ${esc(active.subject)}`:'选择会话'}</h2>${active?`<span class="badge ${active.status==='open'?'success':''}">${active.status==='open'?'处理中':'已结束'}</span>`:''}</div>${active?`<div class="chat-body" id="chatBody"></div><div id="messagePager"></div><textarea class="chat-input" id="replyText" placeholder="输入回复内容" ${active.status==='open'?'':'disabled'}></textarea><div class="button-row"><button class="btn primary" data-action="reply" ${active.status==='open'?'':'disabled'}>发送回复</button><button class="btn ghost" data-action="close-ticket" ${active.status==='open'?'':'disabled'}>结束会话</button></div>`:'<div class="empty">暂无待处理会话</div>'}</section></div>`;if(active)loadMessages(active.id)}
async function loadMessages(ticketId){try{const rows=await request(`/support/tickets/${ticketId}/messages`);if(ticketId!==selectedTicket)return;const box=document.querySelector('#chatBody');if(!box)return;box.innerHTML=visibleRows(rows,'messages',2).map(m=>`<div class="bubble ${m.sender_id===operator.id?'mine':''}" title="${esc(m.text)}">${esc(m.text)}${m.has_image?`<img data-image="${esc(m.id)}" alt="故障截图">`:''}<small>${m.sender_id===operator.id?'客服':'用户'} · ${date(m.created_at)}</small></div>`).join('')||'<div class="empty">等待用户消息</div>';document.querySelector('#messagePager').innerHTML=pager('messages',rows.length,2);for(const image of box.querySelectorAll('[data-image]')){const blob=await request(`/support/messages/${image.dataset.image}/image`,{responseType:'blob'});image.src=URL.createObjectURL(blob)}}catch(error){toast(String(error))}}
function renderPool(){const balance=overview.upstream;root.innerHTML=`<div class="page-head"><div><span class="eyebrow">POOL & SETTINGS</span><h1>积分池</h1><p>优云平台主账号余额与内部用户权益分开核对。</p></div></div><div class="grid two"><section class="panel"><div class="panel-head"><h2>上游总池</h2><span class="badge ${balance.mock?'warn':'success'}">${balance.mock?'模拟环境':'真实 API'}</span></div><div class="list-row"><strong>总积分</strong><strong>${fmt(balance.total_points)}</strong></div><div class="list-row section-gap"><strong>可用积分</strong><strong>${fmt(balance.available_points)}</strong></div><div class="list-row section-gap"><strong>上游预占</strong><strong>${fmt(balance.reserved_points)}</strong></div></section><section class="panel"><div class="panel-head"><h2>内部账本</h2></div><div class="list-row"><strong>用户可用积分</strong><strong>${fmt(overview.wallet_available)}</strong></div><div class="list-row section-gap"><strong>任务预占积分</strong><strong>${fmt(overview.wallet_reserved)}</strong></div><div class="notice section-gap">上游余额不足时停止新增充值核销和新任务，避免超过总池。</div></section></div>`}
function renderSettings(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">OPERATOR SETTINGS</span><h1>运营端设置</h1><p>关闭主窗口的行为和此设备的登录状态。</p></div></div><section class="panel" style="max-width:720px"><label class="field"><span>关闭主窗口时</span><select id="operatorCloseBehavior"><option value="tray">隐藏到系统托盘，继续接收提醒</option><option value="taskbar">最小化到任务栏，继续接收提醒</option><option value="quit">完全退出程序</option></select></label><p class="subtext section-gap">${rememberSession?'已为当前 Windows 用户加密保存登录状态；重启程序会自动登录。':'本次登录没有保存；退出程序后需重新登录。'}</p><div class="button-row section-gap"><button class="btn danger" data-action="logout">退出当前账号并清除保存的登录</button></div></section>`;document.querySelector('#operatorCloseBehavior').value=closeBehavior}
async function reload(){if(!operator)return;try{const [a,o,t,r,p]=await Promise.all([request('/admin/overview'),request('/admin/recharge-orders'),request('/support/tickets'),request('/admin/jobs/needs-review'),request('/admin/password-resets')]);reviewJobs=r;resetRequests=p;const next={orders:a.pending_orders.length,messages:a.message_count||0,reviews:r.length,resets:p.length};if(lastCounts){if(next.orders>lastCounts.orders){const note=`新增 ${next.orders-lastCounts.orders} 笔充值申报`;notify('待核对充值',note);toast(note)}if(next.messages>lastCounts.messages){const note=`收到 ${next.messages-lastCounts.messages} 条新消息`;notify('客服新消息',note);toast(note)}if(next.reviews>lastCounts.reviews){const note=`新增 ${next.reviews-lastCounts.reviews} 个异常任务待核对`;notify('异常任务',note);toast(note)}if(next.resets>lastCounts.resets){const note=`新增 ${next.resets-lastCounts.resets} 个密码找回申请`;notify('密码找回',note);toast(note)}}lastCounts=next;overview=a;orders=o;tickets=t;document.querySelector('#connection').textContent='云服务已连接';if(page==='support'&&document.activeElement?.id==='replyText'){nav();loadMessages(selectedTicket)}else render()}catch(error){document.querySelector('#connection').textContent='连接异常';toast(String(error))}}
function connectRealtime(){if(socket||!operator||serverUrl.startsWith('https://'))return;socket=new WebSocket(serverUrl.replace(/^http/,'ws')+'/realtime');socket.onopen=()=>socket.send(JSON.stringify({access_token:access}));socket.onmessage=()=>reload();socket.onclose=()=>{socket=null;if(operator)setTimeout(connectRealtime,5000)}}
function confirmDialog(id){const order=orders.find(x=>x.id===id);modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>确认充值到账</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">${esc(order?.user_name)} · ¥${order?.amount_yuan} · ${order?.points} 积分。请先在独立收款记录中核实。</p><label class="field"><span>真实付款流水号（不可重复）</span><input id="paymentReference" maxlength="100" placeholder="填写微信或支付宝交易流水号"></label><div class="button-row section-gap"><button class="btn primary" data-confirm-submit="${esc(id)}">已核对真实到账</button><button class="btn ghost" data-close>取消</button></div></section></div>`}
function reviewDialog(id){const job=reviewJobs.find(x=>x.id===id);if(!job)return;modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>核对异常任务</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">${esc(job.user_name)} · ${esc(job.id)} · 预占 ${fmt(job.quoted_points)} 积分</p><div class="notice">${esc(job.error||'原因未记录')}。关联前确认上游任务属于此请求；释放前确认上游未产生可计费结果。</div><label class="field"><span>上游任务 ID（关联时必填）</span><input id="reviewUpstreamId" maxlength="128" value="${esc(job.upstream_id||'')}" placeholder="优云任务 ID"></label><label class="field"><span>核对依据（至少 8 字）</span><textarea id="reviewEvidence" class="chat-input" maxlength="500" placeholder="记录上游任务状态、查询时间及核对结果"></textarea></label><div class="button-row section-gap"><button class="btn primary" data-review-action="link" data-job-id="${esc(id)}">核实并关联</button><button class="btn danger" data-review-action="release" data-job-id="${esc(id)}">确认无消耗并释放积分</button><button class="btn ghost" data-close>取消</button></div></section></div>`}
document.addEventListener('click',async event=>{
  const button=event.target.closest('button[data-review],button[data-review-action]');
  if(!button)return;
  event.stopPropagation();
  if(button.dataset.review){reviewDialog(button.dataset.review);return}
  const action=button.dataset.reviewAction;
  const evidence=document.querySelector('#reviewEvidence')?.value.trim()||'';
  const upstreamId=document.querySelector('#reviewUpstreamId')?.value.trim()||'';
  if(evidence.length<8)return toast('请填写至少 8 字的核对依据');
  if(action==='link'&&!upstreamId)return toast('请填写上游任务 ID');
  if(action==='release'&&!window.confirm('已核实上游没有可计费结果？确认后将释放该任务预占的积分。'))return;
  button.disabled=true;
  try{
    await request(`/admin/jobs/${encodeURIComponent(button.dataset.jobId)}/resolve`,{method:'POST',body:JSON.stringify({action,evidence,upstream_id:upstreamId||null})});
    modalRoot.innerHTML='';
    toast(action==='link'?'已关联上游任务':'已释放预占积分');
    await reload();
  }catch(error){button.disabled=false;toast(String(error))}
},true);
document.addEventListener('click',async event=>{
  const button=event.target.closest('button[data-reset-user],button[data-reset-action]');
  if(!button)return;
  event.stopPropagation();
  if(button.dataset.resetUser){resetDialog(button.dataset.resetUser);return}
  const userId=button.dataset.userId,action=button.dataset.resetAction;
  const evidence=document.querySelector('#resetEvidence')?.value.trim()||'';
  if(evidence.length<8)return toast('请记录至少 8 字的人工核验依据');
  if(action==='reject'&&!window.confirm('确认驳回该密码找回申请？'))return;
  button.disabled=true;
  try{
    const result=await request(`/admin/password-resets/${encodeURIComponent(userId)}/${action}`,{
      method:'POST',body:JSON.stringify({evidence})});
    await reload();
    if(action==='approve'){
      modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>一次性找回验证码</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">仅显示这一次；请通过已核验的独立渠道交给用户，10 分钟内有效。不要记录在客服聊天或日志中。</p><label class="field"><span>验证码</span><input readonly value="${esc(result.code)}" aria-label="一次性找回验证码"></label><div class="button-row section-gap"><button class="btn primary" data-close>完成</button></div></section></div>`;
    }else{modalRoot.innerHTML='';toast('已驳回找回申请')}
  }catch(error){button.disabled=false;toast(String(error))}
},true);
document.addEventListener('submit',async event=>{if(event.target.id!=='loginForm')return;event.preventDefault();const data=new FormData(event.target);try{serverUrl=validateUrl(String(data.get('server')).trim());const result=await raw('/auth/login',{method:'POST',body:JSON.stringify({username:data.get('username'),password:data.get('password'),totp_code:data.get('totp')||null})});if(result.user.role!=='admin')throw new Error('该账号没有管理权限');access=result.access_token;refresh=result.refresh_token;operator=result.user;rememberSession=Boolean(data.get('remember'))&&Boolean(invoke);localStorage.setItem('operator-server-url',serverUrl);if(rememberSession)await invoke('operator_save_session',{baseUrl:serverUrl,refreshToken:refresh});else await invoke?.('operator_clear_session');await reload();connectRealtime()}catch(error){toast(String(error))}});
document.addEventListener('click',async event=>{const b=event.target.closest('button');if(!b)return;try{if(b.dataset.close!==undefined){modalRoot.innerHTML='';return}if(b.dataset.listPage){listPages[b.dataset.listPage]=(listPages[b.dataset.listPage]||0)+Number(b.dataset.step);return b.dataset.listPage==='messages'?loadMessages(selectedTicket):render()}if(b.dataset.page){page=b.dataset.page;return render()}if(b.dataset.ticket){selectedTicket=b.dataset.ticket;listPages.messages=-1;page='support';return render()}if(b.dataset.confirm)return confirmDialog(b.dataset.confirm);if(b.dataset.confirmSubmit){const ref=document.querySelector('#paymentReference').value.trim();if(ref.length<6)return toast('请输入至少 6 位的真实付款流水号');await request(`/admin/recharge-orders/${b.dataset.confirmSubmit}/confirm`,{method:'POST',body:JSON.stringify({payment_reference:ref})});modalRoot.innerHTML='';toast('已入账');return reload()}if(b.dataset.unpaid){await request(`/admin/recharge-orders/${b.dataset.unpaid}/mark-unpaid`,{method:'POST'});toast('已标记未支付');return reload()}if(b.dataset.action==='reply'){const text=document.querySelector('#replyText').value.trim();if(!text)return toast('请输入回复内容');const form=new FormData();form.set('text',text);await request(`/support/tickets/${selectedTicket}/messages`,{method:'POST',body:form});document.querySelector('#replyText').value='';listPages.messages=-1;return loadMessages(selectedTicket)}if(b.dataset.action==='close-ticket'){await request(`/admin/support/tickets/${selectedTicket}/close`,{method:'POST'});return reload()}if(b.dataset.action==='logout'){try{if(refresh)await request('/auth/logout',{method:'POST',body:JSON.stringify({refresh_token:refresh})})}catch{}await invoke?.('operator_clear_session');access='';refresh='';operator=null;rememberSession=false;overview=null;orders=[];tickets=[];reviewJobs=[];resetRequests=[];lastCounts=null;listPages=Object.create(null);socket?.close();socket=null;page='overview';document.querySelector('#connection').textContent='未登录';return render()}if(b.id==='themeBtn'){const next=document.documentElement.dataset.theme==='ivory'?'night':'ivory';document.documentElement.dataset.theme=next;localStorage.setItem('operator-theme',next)}}catch(error){toast(String(error))}});
document.addEventListener('change',async event=>{if(event.target.id!=='operatorCloseBehavior')return;try{const value=event.target.value;if(invoke)await invoke('operator_set_close_behavior',{value});closeBehavior=value;toast('关闭行为已保存')}catch(error){event.target.value=closeBehavior;toast(String(error))}});
async function bootstrap(){
  document.documentElement.dataset.theme=localStorage.getItem('operator-theme')||'night';
  if(invoke){
    try{
      closeBehavior=await invoke('operator_get_close_behavior')||'tray';
      const saved=await invoke('operator_load_session');
      if(saved?.refresh_token){
        serverUrl=validateUrl(saved.base_url);
        const tokens=await raw('/auth/refresh',{method:'POST',body:JSON.stringify({refresh_token:saved.refresh_token})});
        access=tokens.access_token;refresh=tokens.refresh_token;
        const account=await request('/me');
        if(account.role!=='admin')throw new Error('保存的账号已失去管理员权限');
        operator=account;rememberSession=true;
        await invoke('operator_save_session',{baseUrl:serverUrl,refreshToken:refresh});
        await reload();connectRealtime();return;
      }
    }catch(error){
      if(error.status===401||String(error).includes('保存的登录状态无效'))await invoke('operator_clear_session').catch(()=>{});
      access='';refresh='';operator=null;rememberSession=false;
      render();toast(`自动登录未恢复：${String(error)}`);return;
    }
  }
  render();
}
bootstrap();setInterval(()=>{if(operator)reload()},2500);
