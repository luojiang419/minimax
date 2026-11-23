import {createMaintenance} from './maintenance.js?v=operator-219';
import {createRevenue} from './revenue.js?v=operator-219';
import {createScreenLayout,preserveForm} from './screen-layout.js?v=operator-219';
import {createUserTools} from './user-tools.js?v=operator-219';
const root=document.querySelector('#main'),dock=document.querySelector('#dock'),modalRoot=document.querySelector('#modalRoot');
const invoke=window.__TAURI__?.core?.invoke;
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const fmt=value=>Number(value||0).toLocaleString('zh-CN');
const date=value=>value?new Date(value).toLocaleString('zh-CN'):'—';
const cloudUrl='https://129.204.32.182:8443';
let serverUrl=!invoke&&location.pathname.startsWith('/admin')?location.origin:cloudUrl;
const maintenance=createMaintenance({invoke,modalRoot,toast,esc});
let access='',refresh='',operator=null,page='revenue',overview=null,orders=[],tickets=[],reviewJobs=[],resetRequests=[],selectedTicket='',socket=null,lastCounts=null,listPages=Object.create(null),rememberSession=false,closeBehavior='tray';
let refreshFlight=null,sessionEpoch=0,reloadFlight=null;
const authExclusive=run=>navigator.locks?navigator.locks.request('minimax-operator-auth',run):run();
let users={items:[],total:0},userQuery='',userRequest=0,userLoading=false,userHistory=[],manualPricing=null;
const screenLayout=createScreenLayout({roots:[root,modalRoot],onResize(key,before,after){
  if(key==='reviewTasks')return userTools.resize(before,after);
  if(key.startsWith('revenue'))return revenueView.resize(key,before,after);
  listPages[key]=Math.floor(Math.max(0,listPages[key]||0)*before/after);
  if(key==='users'&&page==='users')return void loadUsers();
  if(key==='userHistory'&&document.querySelector('#userHistoryRows'))return renderUserHistory();
  if(key==='tickets'&&page==='support')return renderTicketList();
  if(key===page&&operator)render();
}});
const userTools=createUserTools({root:modalRoot,request,esc,date,toast,getUsers:()=>users.items,reload,pageSize:screenLayout.size});
const revenueView=createRevenue({root,request,esc,fmt,date,pageSize:screenLayout.size,isActive:()=>Boolean(operator)&&page==='revenue'});

const poolCapacity=()=>overview?.allocatable_user_points??Math.max(0,Math.min((overview?.upstream.available_points||0)*2-(overview?.wallet_available||0),(overview?.upstream.total_points||0)*2-(overview?.wallet_available||0)-(overview?.wallet_reserved||0)));
async function loadUsers(){
  const requestId=++userRequest;
  userLoading=true;
  try{
    const limit=screenLayout.size('users');
    const rows=await request(`/admin/users?q=${encodeURIComponent(userQuery)}&offset=${(listPages.users||0)*limit}&limit=${limit}`);
    if(requestId!==userRequest||!operator)return;
    const last=Math.max(0,Math.ceil(rows.total/limit)-1);
    if((listPages.users||0)>last){listPages.users=last;return loadUsers()}
    users=rows;userLoading=false;
    if(page==='users')renderUsers();
  }catch(error){if(requestId===userRequest){userLoading=false;if(page==='users')renderUsers();toast(String(error))}}
}
function renderUsers(){
  preserveForm(root,()=>{root.innerHTML=`<div class="page-head"><div><span class="eyebrow">USER MANAGEMENT</span><h1>用户管理</h1><p>已注册 ${fmt(users.total)} 位用户 · 池内可分配 ${fmt(poolCapacity())} 用户积分</p></div></div><section class="panel"><form id="userSearchForm" class="button-row user-search"><input id="userSearch" aria-label="搜索用户名或邮箱" maxlength="40" placeholder="搜索用户名或邮箱" value="${esc(userQuery)}"><button class="btn" type="submit">搜索</button><button class="btn ghost" type="button" data-users-clear>重置</button></form><div class="table-wrap" data-fit-list="users"><table class="table"><thead><tr><th style="width:20%">用户 / 邮箱</th><th>注册时间</th><th>可用积分</th><th>预占积分</th><th title="成功生成的视频数量">生成数量</th><th>状态</th><th style="width:40%">操作</th></tr></thead><tbody>${users.items.map(u=>`<tr><td><strong>${esc(u.name)}</strong><small title="${esc(u.email)}">${esc(u.email)}</small></td><td>${date(u.created_at)}</td><td>${fmt(u.available)}</td><td>${fmt(u.reserved)}</td><td data-generated-count title="成功生成的视频数量">${fmt(u.generated_count)}</td><td><span class="badge ${u.active?'success':'error'}">${u.active?'正常':'停用'}</span></td><td><div class="button-row user-actions"><button class="btn small" data-user-history="${esc(u.id)}">积分流水</button><button class="btn primary small" data-manual-recharge-user="${esc(u.id)}" ${u.active?'':'disabled'}>人工充值</button><button class="btn small" data-gift-user="${esc(u.id)}" ${u.active?'':'disabled'}>赠送积分</button>${userTools.actions(u)}</div></td></tr>`).join('')||`<tr><td colspan="7" class="empty">${userLoading?'正在加载用户…':'暂无匹配用户'}</td></tr>`}</tbody></table></div>${pager('users',users.total)}</section>`;});
}
function giftDialog(id){
  const member=users.items.find(u=>u.id===id);if(!member)return;
  modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>赠送用户积分</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">${esc(member.name)} · ${esc(member.email)} · 当前可用 ${fmt(member.available)} 积分</p><div class="notice section-gap">池内可分配 ${fmt(poolCapacity())} 用户积分。赠送从此额度扣除，2 用户积分占用 1 上游积分；最终以服务端实时校验为准。</div><form id="giftForm" data-user-id="${esc(id)}" data-request-key="${crypto.randomUUID()}"><label class="field"><span>赠送积分（正整数）</span><input id="giftPoints" type="number" min="1" max="2000000000" step="1" required></label><label class="field"><span>赠送原因（至少 2 字）</span><textarea id="giftReason" class="chat-input" minlength="2" maxlength="500" required></textarea></label><p id="giftError" class="subtext" role="status"></p><div class="button-row section-gap"><button class="btn primary" type="submit">确认赠送</button><button class="btn ghost" type="button" data-close>取消</button></div></form></section></div>`;
}
async function manualRechargeDialog(id){
  const member=users.items.find(u=>u.id===id);if(!member)return;
  manualPricing=await request('/pricing');
  const pending=orders.filter(o=>o.user_id===id&&['pending_review','preallocated','unpaid'].includes(o.status));
  modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>人工充值入账</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">${esc(member.name)} · ${esc(member.email)}</p><div class="notice section-gap">仅用于已核实真实收款的充值补录。积分按实收金额折算，并从积分池分配；此操作属于充值，不是赠送。</div><form id="manualRechargeForm" data-user-id="${esc(id)}" data-request-key="${crypto.randomUUID()}"><label class="field"><span>对应充值订单</span><select id="manualOrder"><option value="">自动匹配；没有申报时新建充值记录</option>${pending.map(o=>`<option value="${esc(o.id)}">¥${o.amount_yuan} · ${o.method==='wechat'?'微信':'支付宝'} · ${esc(o.id)}</option>`).join('')}</select></label><div class="grid two"><label class="field"><span>实收金额（元）</span><input id="manualAmount" type="number" min="1" max="${Number(manualPricing.max_recharge_yuan)}" step="0.01" required></label><label class="field"><span>实际付款方式</span><select id="manualMethod"><option value="wechat">微信</option><option value="alipay">支付宝</option></select></label></div><p class="subtext section-gap">系统自动生成唯一记账编号，无需填写付款流水号。</p><p id="manualRechargeQuote" class="subtext section-gap">请输入实收金额，自动计算充值积分。</p><p id="manualRechargeError" class="subtext" role="status"></p><div class="button-row section-gap"><button class="btn primary" type="submit">已核实收款，确认入账</button><button class="btn ghost" type="button" data-close>取消</button></div></form></section></div>`;
}
function updateManualRechargeQuote(){
  const input=document.querySelector('#manualAmount');if(!input||!manualPricing)return;
  const amount=Number(input.value),cents=Math.round(amount*100);
  const pack=manualPricing.recharge_packages.find(p=>p.amount_cents===cents);
  const points=pack?.points||(Number.isInteger(amount)&&amount>=1&&amount<=manualPricing.max_custom_recharge_yuan?amount*manualPricing.points_per_yuan:0);
  document.querySelector('#manualRechargeQuote').textContent=points?`实收 ¥${amount.toFixed(2)}，入账 ${fmt(points)} 充值积分。`:'请选择充值套餐金额，或输入允许范围内的整数金额。';
}
document.addEventListener('input',event=>{if(event.target.id==='manualAmount')updateManualRechargeQuote()});
document.addEventListener('change',event=>{
  if(event.target.id!=='manualOrder')return;
  const order=orders.find(o=>o.id===event.target.value);
  if(order){document.querySelector('#manualAmount').value=order.amount_yuan;document.querySelector('#manualMethod').value=order.method;updateManualRechargeQuote()}
});
document.addEventListener('submit',async event=>{
  const form=event.target;if(form.id!=='manualRechargeForm')return;
  event.preventDefault();const button=form.querySelector('[type="submit"]');if(button.disabled)return;
  const payload={amount_yuan:form.querySelector('#manualAmount').value,method:form.querySelector('#manualMethod').value,order_id:form.querySelector('#manualOrder').value||null};
  button.disabled=true;form.querySelectorAll('input,select').forEach(el=>el.disabled=true);
  try{
    await request(`/admin/users/${encodeURIComponent(form.dataset.userId)}/recharge`,{method:'POST',headers:{'Idempotency-Key':form.dataset.requestKey},body:JSON.stringify(payload)});
    if(form.isConnected)modalRoot.innerHTML='';toast('人工充值已入账');await reload();
  }catch(error){button.disabled=false;form.querySelector('#manualRechargeError').textContent=`${error.message}。可用原表单重试，勿重复补录同一付款。`;if(error.status&&error.status<500)form.querySelectorAll('input,select').forEach(el=>el.disabled=false)}
});
async function showUserHistory(id){
  const member=users.items.find(u=>u.id===id);if(!member)return;
  const rows=await request(`/admin/users/${encodeURIComponent(id)}/wallet-entries`);
  if(!operator||page!=='users')return;
  userHistory=rows;listPages.userHistory=0;
  modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal wide history-modal"><div class="modal-head"><h2>${esc(member.name)} · 积分流水</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">最近 100 条记录；预占积分用于进行中的任务。</p><div id="userHistoryRows"></div></section></div>`;
  renderUserHistory();
}
function renderUserHistory(){
  const labels={gift:'管理员赠送',recharge:'充值确认',recharge_provisional:'充值预分配',recharge_revoke:'未实收收回',reserve:'任务预占',settle:'任务结算',release:'积分释放'};
  document.querySelector('#userHistoryRows').innerHTML=`<div class="table-wrap" data-fit-list="userHistory"><table class="table"><thead><tr><th>时间 / 类型</th><th>可用变动</th><th>预占变动</th><th>操作人 / 原因</th></tr></thead><tbody>${visibleRows(userHistory,'userHistory').map(e=>`<tr><td>${date(e.created_at)}<small>${esc(labels[e.kind]||e.kind)}</small></td><td>${e.available_delta>0?'+':''}${fmt(e.available_delta)}</td><td>${e.reserved_delta>0?'+':''}${fmt(e.reserved_delta)}</td><td title="${esc(e.reason)}">${esc(e.operator_name||'—')}<small>${esc(e.reason)}</small></td></tr>`).join('')||'<tr><td colspan="4" class="empty">暂无积分流水</td></tr>'}</tbody></table></div>${pager('userHistory',userHistory.length)}`;
}
document.addEventListener('submit',async event=>{
  const form=event.target;
  if(form.id==='userSearchForm'){event.preventDefault();userQuery=form.querySelector('input').value.trim();listPages.users=0;return loadUsers()}
  if(form.id!=='giftForm')return;
  event.preventDefault();
  const button=form.querySelector('[type="submit"]');if(button.disabled)return;
  const points=Number(form.querySelector('#giftPoints').value),reason=form.querySelector('#giftReason').value.trim();
  if(!Number.isSafeInteger(points)||points<=0||points>2000000000||reason.length<2)return toast('请填写正整数积分和至少 2 字的赠送原因');
  button.disabled=true;form.querySelectorAll('input,textarea').forEach(el=>el.disabled=true);
  try{
    await request(`/admin/users/${encodeURIComponent(form.dataset.userId)}/gift-points`,{method:'POST',headers:{'Idempotency-Key':form.dataset.requestKey},body:JSON.stringify({points,reason})});
    if(form.isConnected)modalRoot.innerHTML='';toast(`已赠送 ${fmt(points)} 积分`);await reload();
  }catch(error){
    button.disabled=false;
    form.querySelector('#giftError').textContent=`${error.message}。可重试本次赠送，重复请求不会重复入账。`;
    if(error.status&&error.status<500)form.querySelectorAll('input,textarea').forEach(el=>el.disabled=false);
  }
});

function toast(message){const box=document.querySelector('#toast');box.textContent=message;box.classList.add('visible');clearTimeout(toast.timer);toast.timer=setTimeout(()=>box.classList.remove('visible'),3500)}
function notify(title,body){if(invoke)invoke('operator_notify',{title,body}).catch(()=>{});else if(window.Notification&&Notification.permission==='granted')new Notification(title,{body,icon:'./operator-icon.png'})}
function headers(extra={}){return {...extra,Authorization:`Bearer ${access}`}}
async function raw(path,options={}){
  if(!invoke&&['/auth/login','/auth/refresh','/auth/logout'].includes(path))path='/admin/session/'+path.split('/').pop();
  const h={...(options.headers||{})};
  if(serverUrl.startsWith('https://')&&invoke){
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
async function refreshSession(){
  if(refreshFlight)return refreshFlight;
  const epoch=sessionEpoch;
  refreshFlight=authExclusive(async()=>{
    if(epoch!==sessionEpoch)throw new Error('登录状态已变化');
    const tokens=await raw('/auth/refresh',{method:'POST',body:JSON.stringify({refresh_token:refresh||'cookie'})});
    if(epoch!==sessionEpoch)throw new Error('登录状态已变化');
    access=tokens.access_token;refresh=tokens.refresh_token;
    if(rememberSession&&invoke)await invoke('operator_save_session',{baseUrl:serverUrl,refreshToken:refresh});
  }).finally(()=>{refreshFlight=null});
  return refreshFlight;
}
async function request(path,options={}){
  const sentAccess=access,epoch=sessionEpoch;
  try{return await raw(path,{...options,headers:headers(options.headers)})}
  catch(error){
    if(error.status!==401||(!refresh&&invoke)||epoch!==sessionEpoch)throw error;
    if(access===sentAccess)await refreshSession();
    if(epoch!==sessionEpoch)throw new Error('登录状态已变化');
    return raw(path,{...options,headers:headers(options.headers)});
  }
}
function validateUrl(url){const parsed=new URL(url);if(parsed.username||parsed.password||parsed.pathname!=='/'&&parsed.pathname!==''||parsed.search||parsed.hash)throw new Error('请输入不含路径、账号或参数的服务地址');if(parsed.protocol!=='https:'&&!(parsed.protocol==='http:'&&parsed.hostname==='127.0.0.1'))throw new Error('远程服务必须使用 HTTPS；本机开发仅支持 127.0.0.1');return invoke?cloudUrl:parsed.origin}
function status(value){const map={preallocated:['已预分配 · 待核对','warn'],pending_review:['待核对','warn'],confirmed:['已确认实收','success'],unpaid:['未实收','error']};const [label,kind]=map[value]||[value,''];return `<span class="badge ${kind}">${label}</span>`}
function nav(){if(!operator){dock.innerHTML='';return}dock.innerHTML=[['revenue','营收'],['orders','充值核对'],['users','用户管理'],['review','异常任务'],['resets','密码找回'],['support','客服会话'],['pool','积分池'],['settings','设置']].map(([id,label])=>`<button data-page="${id}" class="${page===id?'active':''}">${label}${id==='orders'&&overview?.pending_orders.length?`<span class="count">${overview.pending_orders.length}</span>`:''}${id==='review'&&reviewJobs.length?`<span class="count">${reviewJobs.length}</span>`:''}${id==='resets'&&resetRequests.length?`<span class="count">${resetRequests.length}</span>`:''}</button>`).join('')}
function render(){root.dataset.page=operator?page:'login';nav();if(!operator)return renderLogin();if(page==='revenue')return revenueView.mount();if(page==='orders')return renderOrders();if(page==='users')return renderUsers();if(page==='review')return renderReview();if(page==='resets')return renderResets();if(page==='support')return renderSupport();if(page==='pool')return renderPool();renderSettings()}
function renderLogin(){root.innerHTML=`<div class="login-wrap panel"><span class="eyebrow">OPERATIONS DESK</span><h1 style="font-size:24px;margin:8px 0">运营与客服登录</h1><p class="subtext">仅管理员账号可进入。远程连接使用 IP HTTPS 地址。</p><form id="loginForm"><label class="field"><span>云服务地址</span><input name="server" value="${esc(serverUrl)}" ${invoke?'readonly':''} required></label><label class="field"><span>管理员账号名</span><input name="username" required autocomplete="username"></label><label class="field"><span>密码</span><input type="password" name="password" required autocomplete="current-password"></label><label class="field"><span>动态验证码</span><input name="totp" inputmode="numeric" maxlength="6" placeholder="生产环境需要"></label>${invoke?'<label class="field section-gap"><span><input type="checkbox" name="remember" checked> 记住并自动登录（仅当前 Windows 用户加密保存）</span></label>':'<p class="subtext section-gap">安全保存此浏览器会话，刷新页面自动恢复；可与其他设备及桌面管理端同时在线。</p>'}<button class="btn primary section-gap" type="submit">登录管理端</button></form></div>`}
function visibleRows(rows,key,size=screenLayout.size(key)){
  const max=Math.max(0,Math.ceil(rows.length/size)-1);
  let index=listPages[key]??0;
  if(index<0)index=max;
  index=Math.min(index,max);
  listPages[key]=index;
  return rows.slice(index*size,(index+1)*size);
}
function pager(key,total,size=screenLayout.size(key)){
  const pages=Math.max(1,Math.ceil(total/size));

  const index=listPages[key]??0;
  return `<div class="pager"><span>第 ${index+1} / ${pages} 页 · 共 ${total} 条</span><button class="btn small" data-list-page="${key}" data-step="-1" ${index===0?'disabled':''}>上一页</button><button class="btn small" data-list-page="${key}" data-step="1" ${index>=pages-1?'disabled':''}>下一页</button></div>`;
}
function orderTable(rows,key){const size=screenLayout.size(key);const shown=visibleRows(rows,key,size);return `<div class="table-wrap" data-fit-list="${key}"><table class="table"><thead><tr><th>用户 / 单号</th><th>金额</th><th>积分</th><th>收款方式</th><th>申报时间</th><th>状态</th><th>操作</th></tr></thead><tbody>${shown.map(o=>`<tr><td><strong>${esc(o.user_name)}</strong><small title="${esc(o.id)}">${esc(o.record_no||o.id)}</small></td><td>¥${fmt(o.amount_yuan)}</td><td>${fmt(o.points)}</td><td>${o.method==='wechat'?'微信':'支付宝'}</td><td>${date(o.created_at)}</td><td>${status(o.status)}</td><td>${['pending_review','preallocated'].includes(o.status)?`<div class="button-row"><button class="btn primary small" data-confirm="${esc(o.id)}">确认到账</button><button class="btn danger small" data-unpaid="${esc(o.id)}">${o.status==='preallocated'?'未到账，收回积分':'未到账'}</button></div>`:'—'}</td></tr>`).join('')||'<tr><td colspan="7" class="empty">暂无记录</td></tr>'}</tbody></table></div>${pager(key,rows.length,size)}`}

function renderOrders(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">PAYMENT REVIEW</span><h1>充值核对</h1><p>用户申报后即时预分配积分；核实实收后一键确认，未到账可收回。记账编号自动生成，预分配不计收入。</p></div></div><section class="panel">${orderTable(orders,'orders')}</section>`}
function renderReview(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">JOB RECONCILIATION</span><h1>异常任务</h1><p>先核对优云任务记录，再关联任务或释放预占积分。每次处理须记录核对依据。</p></div><span class="badge ${reviewJobs.length?'warn':'success'}">${reviewJobs.length} 个待核对</span></div><section class="panel"><div class="table-wrap" data-fit-list="review"><table class="table"><thead><tr><th>用户 / 任务</th><th>规格</th><th>预占积分</th><th>异常原因</th><th>上游任务 ID</th><th>时间</th><th>操作</th></tr></thead><tbody>${visibleRows(reviewJobs,'review').map(j=>`<tr><td><strong>${esc(j.user_name)}</strong><small style="display:block;color:var(--muted)">${esc(j.id)}</small></td><td>${esc(j.resolution)} · ${esc(j.ratio)} · ${fmt(j.duration)} 秒</td><td>${fmt(j.quoted_points)}</td><td title="${esc(j.error||'原因未记录')}"><span class="clamp">${esc(j.error||'原因未记录')}</span></td><td>${esc(j.upstream_id||'待核对')}</td><td>${date(j.updated_at)}</td><td><button class="btn small" data-review="${esc(j.id)}">处理</button></td></tr>`).join('')||'<tr><td colspan="7" class="empty">暂无异常任务</td></tr>'}</tbody></table></div>${pager('review',reviewJobs.length)}</section>`}
function renderResets(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">ACCOUNT RECOVERY</span><h1>密码找回</h1><p>仅在通过独立渠道人工核验身份后发放一次性验证码。</p></div><span class="badge ${resetRequests.length?'warn':'success'}">${resetRequests.length} 个待核验</span></div><section class="panel"><div class="table-wrap" data-fit-list="resets"><table class="table"><thead><tr><th>账号</th><th>登记邮箱</th><th>申请时间</th><th>操作</th></tr></thead><tbody>${visibleRows(resetRequests,'resets').map(row=>`<tr><td>${esc(row.username)}</td><td>${esc(row.email)}</td><td>${date(row.requested_at)}</td><td><button class="btn small" data-reset-user="${esc(row.user_id)}">核验申请</button></td></tr>`).join('')||'<tr><td colspan="4" class="empty">暂无找回申请</td></tr>'}</tbody></table></div>${pager('resets',resetRequests.length)}</section>`}
function resetDialog(userId){const row=resetRequests.find(item=>item.user_id===userId);if(!row)return;modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>人工核验密码找回</h2><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">${esc(row.username)} · ${esc(row.email)}。仅凭这两项不能证明身份，请先通过独立渠道核实。</p><label class="field"><span>核验依据（至少 8 字）</span><textarea id="resetEvidence" class="chat-input" maxlength="500" placeholder="记录联系渠道和已核对的信息，不要记录完整密码"></textarea></label><div class="button-row section-gap"><button class="btn primary" data-reset-action="approve" data-user-id="${esc(userId)}">已核验，生成验证码</button><button class="btn danger" data-reset-action="reject" data-user-id="${esc(userId)}">驳回申请</button><button class="btn ghost" data-close>取消</button></div></section></div>`}
function ticketRows(){return visibleRows(tickets,'tickets').map(t=>`<button data-ticket="${esc(t.id)}" class="${t.id===selectedTicket?'active':''}"><strong>${esc(t.user_name)}</strong><small>${esc(t.subject)}</small><small>${t.status==='open'?'处理中':'已结束'} · ${date(t.created_at)}</small></button>`).join('')||'<div class="empty">暂无会话</div>'}
function renderTicketList(){
  const list=root.querySelector('.ticket-list');if(!list)return;
  list.innerHTML=ticketRows();root.querySelector('#ticketPager').innerHTML=pager('tickets',tickets.length);
}
function renderSupport(){
  if(!selectedTicket||!tickets.some(t=>t.id===selectedTicket))selectedTicket=tickets.find(t=>t.status==='open')?.id||'';
  const active=tickets.find(t=>t.id===selectedTicket);
  preserveForm(root,()=>{root.innerHTML=`<div class="page-head"><div><span class="eyebrow">SUPPORT DESK</span><h1>客服会话</h1><p>消息在服务器保存，通过实时通道提醒桌面端。</p></div><span class="badge success">${tickets.filter(t=>t.status==='open').length} 个待处理</span></div><div class="sidebar-layout"><section class="panel"><div class="panel-head"><h2>会话列表</h2></div><div class="ticket-list" data-fit-list="tickets" data-fit-row-height="70">${ticketRows()}</div><div id="ticketPager">${pager('tickets',tickets.length)}</div></section><section class="panel"><div class="panel-head"><h2>${active?`${esc(active.user_name)} · ${esc(active.subject)}`:'选择会话'}</h2>${active?`<span class="badge ${active.status==='open'?'success':''}">${active.status==='open'?'处理中':'已结束'}</span>`:''}</div>${active?`<div class="chat-body" id="chatBody" tabindex="0" role="log" aria-label="会话消息"></div><textarea class="chat-input" id="replyText" placeholder="输入回复内容" ${active.status==='open'?'':'disabled'}></textarea><div class="button-row"><button class="btn primary" data-action="reply" ${active.status==='open'?'':'disabled'}>发送回复</button><button class="btn ghost" data-action="close-ticket" ${active.status==='open'?'':'disabled'}>结束会话</button></div>`:'<div class="empty">暂无待处理会话</div>'}</section></div>`;});
  if(active)void loadMessages(active.id);
}
let messageRequest=0,messageRevision=0,messageSignature='',messageTicket='',supportImages=[];
async function loadMessages(ticketId){
  const requestId=++messageRequest;
  try{
    const rows=await request(`/support/tickets/${ticketId}/messages`);
    const box=root.querySelector('#chatBody');
    if(requestId!==messageRequest||ticketId!==selectedTicket||!operator||!box)return;
    const signature=JSON.stringify(rows);
    if(messageTicket===ticketId&&messageSignature===signature&&box.children.length)return;
    const revision=++messageRevision;
    const follow=messageTicket!==ticketId||box.scrollHeight-box.clientHeight-box.scrollTop<36,scrollTop=box.scrollTop;
    supportImages.forEach(url=>URL.revokeObjectURL(url));supportImages=[];
    box.innerHTML=rows.map(m=>`<div class="bubble ${m.sender_id===operator.id?'mine':''}">${esc(m.text)}${m.has_image?`<img data-image="${esc(m.id)}" alt="故障截图" loading="lazy">`:''}<small>${m.sender_id===operator.id?'客服':'用户'} · ${date(m.created_at)}</small></div>`).join('')||'<div class="empty">等待用户消息</div>';
    messageSignature=signature;messageTicket=ticketId;
    box.scrollTop=follow?box.scrollHeight:scrollTop;
    for(const image of box.querySelectorAll('[data-image]')){
      const blob=await request(`/support/messages/${image.dataset.image}/image`,{responseType:'blob'});
      if(revision!==messageRevision||!image.isConnected)return;
      const url=URL.createObjectURL(blob);supportImages.push(url);image.src=url;
      if(follow)image.onload=()=>{box.scrollTop=box.scrollHeight};
    }
  }catch(error){if(requestId===messageRequest)toast(String(error))}
}
function renderPool(){const balance=overview.upstream;root.innerHTML=`<div class="page-head"><div><span class="eyebrow">POOL & SETTINGS</span><h1>积分池</h1><p>优云平台主账号余额与内部用户权益分开核对。</p></div></div><div class="grid two"><section class="panel"><div class="panel-head"><h2>上游总池</h2><span class="badge ${balance.mock?'warn':'success'}">${balance.mock?'模拟环境':'真实 API'}</span></div><div class="list-row"><strong>总积分</strong><strong>${fmt(balance.total_points)}</strong></div><div class="list-row section-gap"><strong>可用积分</strong><strong>${fmt(balance.available_points)}</strong></div><div class="list-row section-gap"><strong>上游预占</strong><strong>${fmt(balance.reserved_points)}</strong></div></section><section class="panel"><div class="panel-head"><h2>内部账本</h2></div><div class="list-row"><strong>用户可用积分</strong><strong>${fmt(overview.wallet_available)}</strong></div><div class="list-row section-gap"><strong>任务预占积分</strong><strong>${fmt(overview.wallet_reserved)}</strong></div><div class="list-row section-gap"><strong>可分配用户积分</strong><strong>${fmt(poolCapacity())}</strong></div><div class="notice section-gap">充值和赠送均从可分配额度扣除。2 用户积分对应 1 上游积分；实际生成时消耗上游余额。</div></section></div>`}
function renderSettings(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">OPERATOR SETTINGS</span><h1>运营端设置</h1><p>此设备的在线提醒与登录状态。支持网页和桌面多端同时在线。</p></div></div><section class="panel settings-panel">${maintenance.settingsHtml()}${!invoke?'<button class="btn" data-enable-notifications>开启此浏览器的消息提醒</button><p class="subtext section-gap">保持页面打开即可自动刷新；后台通知取决于浏览器和系统设置。</p>':''}<label class="field"><span>关闭主窗口时</span><select id="operatorCloseBehavior"><option value="tray">隐藏到系统托盘，继续接收提醒</option><option value="taskbar">最小化到任务栏，继续接收提醒</option><option value="quit">完全退出程序</option></select></label><p class="subtext section-gap">${rememberSession?invoke?'已为当前 Windows 用户加密保存登录状态；重启程序会自动登录。':'此浏览器使用安全 Cookie 自动恢复登录；与其他设备独立在线。':'本次登录没有保存；退出程序后需重新登录。'}</p><div class="button-row section-gap"><button class="btn danger" data-action="logout">退出当前账号并清除保存的登录</button></div></section>`;document.querySelector('#operatorCloseBehavior').value=closeBehavior}
async function reload(){if(!operator)return;if(reloadFlight)return reloadFlight;reloadFlight=reloadData().finally(()=>{reloadFlight=null});return reloadFlight}
async function reloadData(){if(!operator)return;const epoch=sessionEpoch;try{const [a,o,t,r,p]=await Promise.all([request('/admin/overview'),request('/admin/recharge-orders'),request('/support/tickets'),request('/admin/jobs/needs-review'),request('/admin/password-resets')]);if(epoch!==sessionEpoch||!operator)return;reviewJobs=r;resetRequests=p;const next={orders:a.pending_orders.length,messages:a.message_count||0,reviews:r.length,resets:p.length};if(lastCounts){if(next.orders>lastCounts.orders){const note=`新增 ${next.orders-lastCounts.orders} 笔充值申报`;notify('待核对充值',note);toast(note)}if(next.messages>lastCounts.messages){const note=`收到 ${next.messages-lastCounts.messages} 条新消息`;notify('客服新消息',note);toast(note)}if(next.reviews>lastCounts.reviews){const note=`新增 ${next.reviews-lastCounts.reviews} 个异常任务待核对`;notify('异常任务',note);toast(note)}if(next.resets>lastCounts.resets){const note=`新增 ${next.resets-lastCounts.resets} 个密码找回申请`;notify('密码找回',note);toast(note)}}lastCounts=next;overview=a;orders=o;tickets=t;document.querySelector('#connection').textContent='云服务已连接';if(page==='users'){nav();if(document.activeElement?.id!=='userSearch')await loadUsers()}else if(page==='support'&&root.querySelector('#chatBody')){nav();renderTicketList();loadMessages(selectedTicket)}else render()}catch(error){document.querySelector('#connection').textContent='连接异常';toast(String(error))}}
function connectRealtime(){if(socket||!operator||serverUrl.startsWith('https://'))return;socket=new WebSocket(serverUrl.replace(/^http/,'ws')+'/realtime');socket.onopen=()=>socket.send(JSON.stringify({access_token:access}));socket.onmessage=()=>reload();socket.onclose=()=>{socket=null;if(operator)setTimeout(connectRealtime,5000)}}
async function confirmReceipt(id,button){
  if(button.disabled)return;button.disabled=true;
  try{await request(`/admin/recharge-orders/${encodeURIComponent(id)}/confirm`,{method:'POST',body:'{}'});toast('已确认实收');await reload()}
  finally{if(button.isConnected)button.disabled=false}
}
function unpaidDialog(id){
  const order=orders.find(item=>item.id===id);if(!order)return;
  modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>未实收处理</h2><button class="icon-btn" data-close>×</button></div><p class="notice section-gap">${esc(order.user_name)} · ¥${order.amount_yuan}。${order.status==='preallocated'?`将收回 ${fmt(order.points)} 积分；已使用部分会记为欠额，后续入账优先抵扣。`:'将标记为未实收。'}请核实收款记录后操作。</p><div class="button-row section-gap"><button class="btn danger" data-unpaid-submit="${esc(id)}">确认未到账${order.status==='preallocated'?'并收回积分':''}</button><button class="btn ghost" data-close>取消</button></div></section></div>`;
}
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
document.addEventListener('submit',async event=>{if(event.target.id!=='loginForm')return;event.preventDefault();const data=new FormData(event.target);try{serverUrl=validateUrl(String(data.get('server')).trim());sessionEpoch++;const result=await authExclusive(()=>raw('/auth/login',{method:'POST',body:JSON.stringify({username:data.get('username'),password:data.get('password'),totp_code:data.get('totp')||null})}));if(result.user.role!=='admin')throw new Error('该账号没有管理权限');access=result.access_token;refresh=result.refresh_token;operator=result.user;rememberSession=invoke?Boolean(data.get('remember')):true;localStorage.setItem('operator-server-url',serverUrl);if(rememberSession&&invoke)await invoke('operator_save_session',{baseUrl:serverUrl,refreshToken:refresh});else await invoke?.('operator_clear_session');await reload();connectRealtime()}catch(error){toast(String(error))}});
document.addEventListener('click',async event=>{const b=event.target.closest('button');if(!b)return;try{if(b.hasAttribute('data-enable-notifications')){if(!window.Notification)return toast('此浏览器不支持系统提醒');const result=await Notification.requestPermission();return toast(result==='granted'?'已开启消息提醒':'未开启系统提醒，页面仍会自动刷新')}if(b.dataset.close!==undefined){modalRoot.innerHTML='';return}if(b.dataset.manualRechargeUser)return await manualRechargeDialog(b.dataset.manualRechargeUser);if(b.dataset.giftUser)return giftDialog(b.dataset.giftUser);if(b.dataset.userHistory)return await showUserHistory(b.dataset.userHistory);if(b.dataset.usersClear!==undefined){userQuery='';listPages.users=0;const input=document.querySelector('#userSearch');if(input)input.value='';return loadUsers()}if(b.dataset.listPage){listPages[b.dataset.listPage]=(listPages[b.dataset.listPage]||0)+Number(b.dataset.step);if(b.dataset.listPage==='users')return loadUsers();if(b.dataset.listPage==='userHistory')return renderUserHistory();return b.dataset.listPage==='messages'?loadMessages(selectedTicket):render()}if(b.dataset.page){page=b.dataset.page;render();if(page==='users')await loadUsers();return}if(b.dataset.ticket){messageRevision++;messageSignature='';selectedTicket=b.dataset.ticket;const input=root.querySelector('#replyText');if(input)input.value='';page='support';return render()}if(b.dataset.confirm)return confirmReceipt(b.dataset.confirm,b);if(b.dataset.unpaid)return unpaidDialog(b.dataset.unpaid);if(b.dataset.unpaidSubmit){if(b.disabled)return;b.disabled=true;try{await request(`/admin/recharge-orders/${encodeURIComponent(b.dataset.unpaidSubmit)}/mark-unpaid`,{method:'POST'});modalRoot.innerHTML='';toast('已标记未实收，预分配积分已收回');return await reload()}finally{if(b.isConnected)b.disabled=false}}if(b.dataset.action==='reply'){const text=document.querySelector('#replyText').value.trim();if(!text)return toast('请输入回复内容');const form=new FormData();form.set('text',text);await request(`/support/tickets/${selectedTicket}/messages`,{method:'POST',body:form});document.querySelector('#replyText').value='';listPages.messages=-1;return loadMessages(selectedTicket)}if(b.dataset.action==='close-ticket'){await request(`/admin/support/tickets/${selectedTicket}/close`,{method:'POST'});return reload()}if(b.dataset.action==='logout'){userTools.close();revenueView.reset();sessionEpoch++;try{await authExclusive(()=>raw('/auth/logout',{method:'POST',headers:headers(),body:JSON.stringify({refresh_token:refresh||'cookie'})}))}catch{}await invoke?.('operator_clear_session');access='';refresh='';operator=null;rememberSession=false;overview=null;users={items:[],total:0};userQuery='';userHistory=[];userRequest++;orders=[];tickets=[];reviewJobs=[];resetRequests=[];lastCounts=null;listPages=Object.create(null);socket?.close();socket=null;page='revenue';document.querySelector('#connection').textContent='未登录';return render()}if(b.id==='themeBtn'){const next=document.documentElement.dataset.theme==='ivory'?'night':'ivory';document.documentElement.dataset.theme=next;localStorage.setItem('operator-theme',next)}}catch(error){toast(String(error))}});
document.addEventListener('change',async event=>{if(event.target.id!=='operatorCloseBehavior')return;try{const value=event.target.value;if(invoke)await invoke('operator_set_close_behavior',{value});closeBehavior=value;toast('关闭行为已保存')}catch(error){event.target.value=closeBehavior;toast(String(error))}});
async function bootstrap(){
  document.documentElement.dataset.theme=localStorage.getItem('operator-theme')||'night';
  if(!invoke){
    try{await refreshSession();operator=await request('/me');if(operator.role!=='admin')throw new Error('账号没有管理权限');rememberSession=true;await reload();connectRealtime();return}catch{access='';refresh='';operator=null}
  }
  if(invoke){
    try{
      closeBehavior=await invoke('operator_get_close_behavior')||'tray';
      const saved=await invoke('operator_load_session');
      if(saved?.refresh_token){
        serverUrl=cloudUrl;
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
maintenance.start();bootstrap();setInterval(()=>{if(operator)reload()},2500);
