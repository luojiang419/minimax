import {cloudErrorText} from '../cloud-error-zh.js';
import {platformApi as api} from '../platform-api.js';
import {renderBrowserWorkbench,updateBrowserQuote,submitBrowserJob,renderBrowserWorks,playBrowserJob} from './browser-views.js';
const browserPortal=Boolean(window.MinimaxCloudPortal || window.parent?.MinimaxCloudPortal);
let browserRates={};

const root=document.querySelector('#main'),dock=document.querySelector('#dock'),modalRoot=document.querySelector('#modalRoot');
const embedded=document.documentElement.classList.contains('embedded');
const $=s=>document.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>Number(n||0).toLocaleString('zh-CN'),money=cents=>(Number(cents)/100).toFixed(2),when=x=>x?new Date(x).toLocaleString('zh-CN'):'—';
let page='overview',listModal=null,member=null,wallet={available:0,reserved:0},orders=[],gifts=[],jobs=[],tickets=[],authTab='login',resetPhase=false,resetUsername='',resetEmail='',remembered=null,amount=1,rechargeLimit=10000,customRechargeLimit=500,rechargePackages=[],pointsPerYuan=50,rechargeStep='amount',rechargeRequestKey='',payMethod='wechat',activeTicket=null,pasteFile=null,socket=null,development=false,paymentReady=false,serviceBase='';
function toast(message){const box=$('#toast');box.textContent=cloudErrorText(message);box.classList.add('visible');clearTimeout(toast.timer);toast.timer=setTimeout(()=>box.classList.remove('visible'),3500)}
function releaseModalImages(){modalRoot.querySelectorAll('img[src^="blob:"]').forEach(image=>URL.revokeObjectURL(image.src))}
function modal(html,className='',list=null){releaseModalImages();const existing=modalRoot.querySelector('.modal');if(list&&listModal===list&&existing&&!existing.parentElement.inert){existing.innerHTML=html;return}listModal=list;modalRoot.innerHTML=`<div class="modal-backdrop"><section class="modal ${className}" role="dialog" aria-modal="true">${html}</section></div>`}
function closeModal(){releaseModalImages();const layer=modalRoot.firstElementChild;listModal=null;pasteFile=null;if(layer){if(globalThis.WorkbenchMotion)WorkbenchMotion.remove(layer);else layer.remove()}}
function maybeShowUnpaid(){
  if(modalRoot.firstElementChild)return;
  const order=orders.find(item=>item.status==='unpaid'&&sessionStorage.getItem('minimax-unpaid-seen')!==item.id);
  if(!order)return;
  sessionStorage.setItem('minimax-unpaid-seen',order.id);
  modal(`<div class="modal-head"><div><span class="eyebrow">PAYMENT NOTICE</span><h2>未支付</h2></div><button class="icon-btn" data-close>×</button></div><p class="subtext section-gap">订单 ${esc(order.id)}（¥${money(order.amount_cents??Math.round(order.amount_yuan*100))}）暂未核对到付款。请完成原订单付款后重新提交核对；若已付款，请联系客服并提供付款时间。</p><div class="button-row section-gap"><button class="btn primary" data-recheck="${esc(order.id)}">已补付，重新核对</button><button class="btn ghost" data-action="support">联系客服</button></div>`);
}
function openLocal(target){if(browserPortal&&!embedded){if(!member)return toast('请先登录');page=target==='clone'?'workbench':target;closeModal();render();return}parent.postMessage({type:'platform-open',page:target},'*')}
function openRecentJob(jobId){if(browserPortal&&!embedded)return playBrowserJob(jobId,api,modal,toast).catch(toast);parent.postMessage({type:'platform-open-task',jobId},'*')}
async function sync(){if(!member)return;try{const [w,o,j,t,g]=await Promise.all([api.request('/wallet'),api.request('/recharge-orders'),api.request('/jobs'),api.request('/support/tickets'),api.request('/wallet/entries?kind=gift')]);wallet=w;orders=o;gifts=Array.isArray(g)?g.filter(entry=>entry.kind==='gift'):[];jobs=j;tickets=t;$('#statusMessage').textContent='云端服务已连接';parent.postMessage({type:'platform-balance',available:wallet.available},'*');if(page!=='recharge'&&(!browserPortal||page!=='workbench'))render();if(listModal==='tasks')renderTasks();else if(listModal==='orders')renderOrders();if(activeTicket&&$('.chat-body'))await renderChat(activeTicket);else maybeShowUnpaid()}catch(error){$('#statusMessage').textContent=cloudErrorText(error);toast(String(error))}}
function connect(){if(socket||!member)return;api.baseUrl().then(base=>{if(browserPortal||base.startsWith('https://'))return;socket=new WebSocket(base.replace(/^http/,'ws')+'/realtime');socket.onopen=()=>socket.send(JSON.stringify({access_token:sessionStorage.getItem('minimax-platform-access')}));socket.onmessage=()=>sync();socket.onclose=()=>{socket=null;if(member)setTimeout(connect,5000)}}).catch(()=>{})}
function nav(){
  if(embedded||!member||page==='recharge'){dock.innerHTML='';return}
  const items=[
    ['overview','概览','<path d="M4 13h6V4H4v9Zm10 7h6V11h-6v9ZM4 20h6v-3H4v3Zm10-13h6V4h-6v3Z"/>'],
    ['workbench',browserPortal?'视频创作':'工作台','<path d="M4 5h16v14H4zM8 9h8M8 13h5"/>'],
    ['clone','克隆中心','<rect x="4" y="7" width="11" height="10" rx="2"/><path d="M8 4h8a2 2 0 0 1 2 2v8M8 11h4M10 9l2 2-2 2M16 16h4m0 0-2-2m2 2-2 2"/>'],
    ['works',browserPortal?'我的作品':'作品管理','<path d="M4 6h16v12H4zM8 3h8M9 10l6 3-6 3v-6Z"/>'],
    ['settings','设置','<circle cx="12" cy="12" r="3"/><path d="M19 12a7 7 0 0 0-.1-1l2-1.5-2-3.4-2.4 1A7 7 0 0 0 15 6l-.3-2.6h-4L10.5 6A7 7 0 0 0 9 7.1l-2.4-1-2 3.4 2 1.5a7 7 0 0 0 0 2l-2 1.5 2 3.4 2.4-1A7 7 0 0 0 10.5 18l.2 2.6h4L15 18a7 7 0 0 0 1.5-1.1l2.4 1 2-3.4-2-1.5c.1-.3.1-.7.1-1Z"/>']
  ];
  dock.innerHTML=items.filter(([key])=>!browserPortal||key!=='clone').map(([key,label,icon])=>`<button type="button" ${['workbench','clone','works'].includes(key)?`data-open="${key}"`:`data-page="${key}"`} class="${page===key?'active':''}" aria-pressed="${page===key}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" aria-hidden="true">${icon}</svg><span>${label}</span></button>`).join('')+'<i class="dock-divider"></i><span class="mini-status" aria-hidden="true">●</span>';
}
function render(){const requestedModal=['tasks','orders'].includes(page)?page:null;if(requestedModal)page='overview';if(member)globalThis.WorkbenchMotion?.page(root,page);nav();document.body.classList.toggle('recharging',Boolean(member)&&page==='recharge');root.classList.toggle('cloud-overview',Boolean(member)&&page==='overview');if(parent!==window)parent.postMessage({type:'platform-page',page},'*');if(!member)return renderAuth();if(page==='recharge')return renderRecharge();if(browserPortal&&page==='workbench'){renderBrowserWorkbench(root,wallet);updateBrowserQuote(root,browserRates);return}if(browserPortal&&page==='works')return renderBrowserWorks(root,jobs,statusBadge,when);if(page==='overview'){renderOverview();bindOverviewRecentRows();if(browserPortal&&!embedded)root.querySelectorAll('[data-open=clone]').forEach(el=>el.remove())}else renderSettings();if(requestedModal==='tasks')renderTasks();else if(requestedModal==='orders')renderOrders()}
function bindOverviewRecentRows(){
  const panel=[...root.querySelectorAll('.panel')].find(item=>item.querySelector('h2')?.textContent==='最近任务');
  if(!panel)return;
  [...panel.querySelectorAll('.list-row')].forEach((row,index)=>{
    const job=jobs[index];
    if(!job)return;
    row.classList.add('recent-job');
    row.tabIndex=0;
    row.setAttribute('role','button');
    row.setAttribute('aria-label',`查看任务 ${job.id}${job.status==='succeeded'?' 并播放作品':' 的状态'}`);
    row.addEventListener('click',()=>openRecentJob(job.id));
    row.addEventListener('keydown',event=>{
      if(!['Enter',' '].includes(event.key))return;
      event.preventDefault();
      openRecentJob(job.id);
    });
  });
}
function renderAuth(){
  globalThis.WorkbenchMotion?.page(root,`auth:${authTab}:${resetPhase}`);
  const reset=authTab==='reset';
  root.innerHTML=`<div class="auth-wrap"><section class="auth-art"><span class="eyebrow">MINIMAX STUDIO · CLOUD</span><h1>让创作继续，<br>让算力留在云端。</h1><p>${browserPortal?'打开浏览器即可创作。账号、积分、充值记录和生成任务统一保存在服务器。':'云端 H3 负责生成；深度视频预处理、剪辑和本地 2× 超分继续由你的电脑完成。'}</p><div class="orb">✦</div></section><section class="panel auth-card"><div class="tabs"><button data-auth="login" class="${authTab==='login'?'active':''}">登录</button><button data-auth="register" class="${authTab==='register'?'active':''}">注册账号</button>${reset?'<button class="active">重置密码</button>':''}</div>${reset?(resetPhase?`<form id="resetComplete"><p class="subtext">申请已提交，请联系管理员核验身份并取得一次性验证码；核发后 10 分钟有效。</p><label class="field"><span>管理员提供的验证码</span><input name="code" maxlength="6" inputmode="numeric" required></label><label class="field"><span>新密码（至少 4 位）</span><input type="password" name="password" minlength="4" maxlength="128" required></label><button class="btn primary section-gap" type="submit">重置密码</button></form>`:`<form id="resetStart"><label class="field"><span>账号名</span><input name="username" required></label><label class="field"><span>注册时填写的邮箱</span><input type="email" name="email" required></label><button class="btn primary section-gap" type="submit">提交找回申请</button><button class="btn ghost section-gap" type="button" data-action="have-reset-code">我已有管理员验证码</button></form>`):`<form id="authForm"><label class="field"><span>账号名</span><input name="username" required autocomplete="username" value="${authTab==='login'?esc(remembered?.username||''):''}"></label>${authTab==='register'?'<label class="field"><span>邮箱地址（找回密码使用）</span><input type="email" name="email" autocomplete="email" required></label>':''}<label class="field"><span>密码（至少 4 位）</span><input type="password" name="password" minlength="${authTab==='register'?4:1}" maxlength="128" required autocomplete="${authTab==='register'?'new-password':'current-password'}" value="${authTab==='login'?esc(remembered?.password||''):''}"></label>${authTab==='login'?'<div class="check-row"><label><input type="checkbox" name="remember" '+(remembered?'checked':'')+'> '+(browserPortal?'记住账号':'记住密码')+'</label><label><input type="checkbox" name="auto"> 自动登录</label></div>':'<p class="subtext section-gap">注册无需邮箱验证码。忘记密码时需提交申请并由管理员人工核验。</p>'}<button class="btn primary section-gap" type="submit">${authTab==='register'?'创建账号':'登录云端'}</button></form>`}${authTab==='login'?'<button class="btn ghost section-gap" data-auth="reset">忘记密码？</button>':''}<p class="subtext section-gap">${browserPortal?'浏览器仅记住账号名；刷新凭据由安全 Cookie 保存，不保存密码。':'“记住密码”使用 Windows 用户加密存储；'}自动登录使用可撤销令牌。</p></section></div>`;
}function statusBadge(status){const mapping={pending_review:['待核对','warn'],unpaid:['未支付','error'],confirmed:['已到账','success'],queued:['排队中','warn'],running:['生成中','warn'],succeeded:['已完成','success'],failed:['失败','error'],cancelled:['已取消','error'],needs_review:['待人工核对','warn'],cancel_requested:['取消中','warn'],submitting:['提交中','warn']};const [text,cls]=mapping[status]||[status,''];return `<span class="badge ${cls}">${text}</span>`}
function renderOverview(){const pending=orders.filter(o=>o.status==='pending_review').length,unpaid=orders.filter(o=>o.status==='unpaid');root.innerHTML=`<div class="page-head"><div><span class="eyebrow">CLOUD WORKSPACE</span><h1>云端概览</h1><p>欢迎回来，${esc(member.name)}。任务和账户状态集中在这里。</p></div><div class="button-row"><button class="btn ghost" data-page="settings">账号设置</button><button class="btn primary" data-open="workbench">＋ 新建生成</button></div></div>${unpaid.length?`<div class="notice" style="margin-bottom:14px"><strong>未支付：</strong>有 ${unpaid.length} 笔充值申报尚未核对到款项。请到充值记录重新提交核对或联系客服。</div>`:''}<div class="hero"><section class="panel hero-main"><span class="eyebrow">MINIMAX H3 ON CLOUD</span><h1>灵感到来时，<br>云端算力已经就绪。</h1><p>${browserPortal?'从文字、首尾帧或多参考素材开始创作，云端完成生成，无需安装本地模型。':'视频生成提交到平台云端。深度视频处理与成片本地超分仍在你的电脑执行。'}</p><div class="button-row"><button class="btn primary" data-open="workbench">开始视频生成</button><button class="btn" data-open="clone">深度视频复刻</button></div></section><section class="panel balance-card"><div><span class="eyebrow">ACCOUNT BALANCE</span><div class="value">${fmt(wallet.available)} <small>积分</small></div><p class="subtext">${esc(member.name)} · 已预占 ${fmt(wallet.reserved)} 积分</p></div><div class="button-row"><button class="btn primary" data-action="recharge">＋ 充值积分</button><button class="btn ghost" data-page="orders">充值记录</button></div></section></div><div class="grid four section-gap"><div class="metric"><span>进行中任务</span><strong>${jobs.filter(j=>['queued','submitting','running','cancel_requested'].includes(j.status)).length}</strong><small>云端排队与生成</small></div><div class="metric"><span>已完成视频</span><strong>${jobs.filter(j=>j.status==='succeeded').length}</strong><small>可下载到本机</small></div><div class="metric"><span>待核对充值</span><strong>${pending}</strong><small>确认后才可使用</small></div><div class="metric"><span>联系客服</span><strong style="font-size:17px">在线留言</strong><small>可粘贴故障截图</small></div></div><div class="grid two section-gap"><section class="panel"><div class="panel-head"><h2>最近任务</h2><button class="btn ghost small" data-page="tasks">全部任务 →</button></div><div class="list">${jobs.slice(0,3).map(j=>`<div class="list-row"><div><strong>${esc(j.resolution)} · ${j.duration} 秒</strong><small>${when(j.created_at)} · ${j.quoted_points} 积分</small></div>${statusBadge(j.status)}</div>`).join('')||'<div class="empty">还没有生成任务</div>'}</div></section><section class="panel"><div class="panel-head"><h2>快捷直达</h2><span class="badge success">常用功能</span></div><div class="quick-grid"><button class="quick" data-open="workbench"><span><b>✦</b>视频生成</span>→</button><button class="quick" data-open="clone"><span><b>◈</b>深度视频</span>→</button><button class="quick" data-open="works"><span><b>▣</b>作品管理</span>→</button><button class="quick" data-action="support"><span><b>◌</b>联系客服</span>→</button></div><p class="subtext section-gap">${browserPortal?'云端 1080P、2K、4K 的超分包含在生成积分中；所有任务和扣费记录可在账号内查询。':'云端 1080P、2K、4K 的超分包含在生成积分中；下载后的本地 2× 超分不扣云端积分。'}</p></section></div>`}
function renderTasks(){modal(`<div class="modal-head"><div><h2>云端任务</h2><p class="subtext">任务状态与最终扣费</p></div><button class="icon-btn" data-close aria-label="关闭">×</button></div><div class="list section-gap">${jobs.map(j=>`<div class="list-row"><div><strong>${esc(j.resolution)} · ${j.duration} 秒 · ${esc(j.ratio)}</strong><small>${when(j.created_at)} · 预占 ${j.quoted_points} / 实扣 ${j.charged_points??'—'} 积分</small></div><div class="button-row">${statusBadge(j.status)}${['queued','running'].includes(j.status)?`<button class="btn ghost small" data-cancel="${esc(j.id)}">取消</button>`:''}${j.status==='succeeded'?'<button class="btn small" data-open="works">查看作品</button>':''}</div></div>`).join('')||'<div class="empty">暂无任务</div>'}</div><div class="button-row"><button class="btn primary" data-open="workbench">新建生成</button></div>`,'wide list-modal','tasks')}
function renderOrders(){
  const records=[...orders.map(order=>({...order,type:'recharge'})),...gifts.map(entry=>({id:entry.source_id,type:'gift',points:entry.available_delta,created_at:entry.created_at,status:'confirmed'}))]
    .sort((a,b)=>new Date(b.created_at)-new Date(a.created_at)||a.id.localeCompare(b.id));
  modal(`<div class="modal-head"><div><h2>充值中心</h2><p class="subtext">充值、赠送积分与到账状态</p></div><button class="icon-btn" data-close aria-label="关闭">×</button></div><div class="list section-gap">${records.map(o=>`<div class="list-row" data-credit-source="${esc(o.id)}"><div><strong>${o.type==='gift'?`收到赠送积分 · +${fmt(o.points)} 积分`:`¥${money(o.amount_cents??Math.round(o.amount_yuan*100))} · ${fmt(o.points)} 积分`}</strong><small>${o.type==='gift'?'管理员赠送':o.method==='wechat'?'微信':'支付宝'} · ${when(o.created_at)} · ${esc(o.id)}</small></div><div class="button-row">${statusBadge(o.status)}${o.type==='recharge'&&o.status==='unpaid'?`<button class="btn small" data-recheck="${esc(o.id)}">已补付，重新核对</button>`:''}</div></div>`).join('')||'<div class="empty">暂无充值或赠送记录</div>'}</div><div class="button-row"><button class="btn primary" data-action="recharge">＋ 充值</button></div>`,'wide list-modal','orders');
}
function renderSettings(){root.innerHTML=`<div class="page-head"><div><span class="eyebrow">CLOUD SETTINGS</span><h1>云端设置</h1><p>保留与云端账号、任务和下载相关的设置。</p></div></div><div class="grid two"><section class="panel"><div class="panel-head"><h2>账号与登录</h2><button class="btn small" data-open="assistant">AI 助手设置</button><span class="badge success">已登录</span></div><div class="settings-list"><div class="setting-row"><div><strong>当前账号</strong><small>${esc(member.name)} · ${esc(member.email)}</small></div><button class="btn small" data-action="logout">退出登录</button></div><div class="setting-row"><div><strong>自动登录</strong><small>${browserPortal?'使用安全 Cookie 保存的可撤销令牌':'使用 Windows 加密保存的可撤销令牌'}</small></div><input type="checkbox" id="autoLogin" ${localStorage.getItem('minimax-platform-auto-login')==='true'?'checked':''}></div><div class="setting-row"><div><strong>${browserPortal?'作品与下载':'下载与本地超分'}</strong><small>${browserPortal?'跨设备查看生成任务，直接预览或下载成片':'生成作品下载后沿用工作台本地能力'}</small></div><button class="btn small" data-open="works">作品管理</button></div><div class="setting-row"><div><strong>外观</strong><small>${browserPortal?'选择适合你的页面主题':'与本地模式使用同一主题'}</small></div><button class="btn small" id="settingsTheme">切换主题</button></div></div></section><section class="panel"><div class="panel-head"><h2>生成与计费</h2></div><div class="list-row"><div><strong>云端 H3 视频</strong><small>480P / 768P / 1080P / 2K / 4K，4–30 秒</small></div><span class="badge success">已接入平台</span></div><div class="notice section-gap">${browserPortal?'账号登录后即可使用云端生成，积分及充值记录与桌面端共用。':'本地服务、显存、采样器和模型下载等设置仅在本地模式出现。普通云端用户无需填写优云 API Key。'}</div></section></div>`}
function rechargeQuote(value){
  const yuan=Number(value),cents=Math.round(yuan*100);
  if(!Number.isFinite(yuan)||cents<100||cents>rechargeLimit*100||Math.abs(yuan*100-cents)>0.00001)return null;
  const selected=rechargePackages.find(item=>item.amount_cents===cents);
  if(selected)return {cents,points:selected.points};
  return cents%100===0&&cents<=customRechargeLimit*100?{cents,points:cents/100*pointsPerYuan}:null;
}
function updateRechargeSelection(){
  const input=$('#amount');if(!input)return;
  const quote=rechargeQuote(input.value);
  amount=Number(input.value);
  document.querySelectorAll('[data-amount]').forEach(button=>button.classList.toggle('selected',quote?.cents===Number(button.dataset.amount)*100));
  document.querySelectorAll('[data-package-cents]').forEach(button=>button.classList.toggle('selected',quote?.cents===Number(button.dataset.packageCents)));
  $('#rechargeQuote').textContent=quote?`本次支付 ¥${money(quote.cents)}，核对到账后获得 ${fmt(quote.points)} 积分。`:'请输入整数金额，或选择上方套餐档位。';
  $('#rechargeQuote').classList.toggle('invalid',!quote);
  $('[data-action="show-payment"]').disabled=!paymentReady||!quote;
}
async function recharge(){closeModal();amount=1;payMethod='wechat';rechargeStep='amount';rechargeRequestKey=crypto.randomUUID();page='recharge';render()}
function rechargeScreen(title,content,actions){releaseModalImages();root.querySelectorAll('img[src^="blob:"]').forEach(image=>URL.revokeObjectURL(image.src));root.innerHTML=`<section class="recharge-screen"><header class="recharge-header"><div><span class="eyebrow">RECHARGE</span><h1>${title}</h1></div><button class="btn ghost" data-action="leave-recharge">返回概览</button></header><div class="recharge-content">${content}</div><footer class="recharge-footer">${actions}</footer></section>`}
function renderRecharge(){
  if(rechargeStep==='payment')return renderRechargePayment();
  const packageCards=rechargePackages.map(item=>`<button data-package-cents="${item.amount_cents}" class="${Math.round(amount*100)===item.amount_cents?'selected':''}"><strong>${fmt(item.points)} 积分</strong><small>¥${money(item.amount_cents)}</small></button>`).join('');
  rechargeScreen('充值积分',`<p class="subtext section-gap">${rechargeLimit===1?'验收阶段仅开放 ¥1 = 50 积分，付款后由管理员核对到账。':`${browserPortal?'¥9.90 体验档发放 500 积分，其他套餐按页面标价兑换。':'¥9.90 体验档发放 500 积分；优云六档按参考价翻倍，积分数保持不变。'}自定义 ¥1–${customRechargeLimit} 整数金额，每元兑换 ${pointsPerYuan} 积分。`}</p>${packageCards?`<div class="recharge-section-label">快捷充值套餐</div><div class="package-grid">${packageCards}</div>`:''}<div class="recharge-section-label">自定义充值 · 整数金额</div><div class="amount-grid">${[1,10,30,50,100,200,500].filter(a=>a<=customRechargeLimit).map(a=>`<button data-amount="${a}" class="${a===amount?'selected':''}"><strong>¥${a}</strong>${fmt(a*pointsPerYuan)} 积分</button>`).join('')}</div><label class="field"><span>金额（元）</span><input id="amount" type="number" min="1" max="${rechargeLimit}" step="0.01" value="${amount}"></label>`,'<p id="rechargeQuote" class="subtext"></p><button class="btn primary recharge-primary" data-action="show-payment">充值</button>');
  updateRechargeSelection();
}
function renderRechargePayment(){
  const quote=rechargeQuote(amount);
  if(!quote){rechargeStep='amount';return renderRecharge()}
  const paymentCard=(method,label)=>`<button class="payment-card ${payMethod===method?'selected':''}" data-pay="${method}" aria-pressed="${payMethod===method}"><strong>${label}</strong><span class="payment-image">${development?'<span class="payment-placeholder">开发占位码<br>不可真实支付</span>':`<img data-qr="${method}" alt="${label}收款二维码">`}</span><small>${payMethod===method?'当前付款方式':'点此选择为付款方式'}</small></button>`;
  rechargeScreen('扫码付款',`<p class="subtext">本次支付 ¥${money(quote.cents)}；确认付款后请点击下方“充值确认”，管理员核对到账后发放 ${fmt(quote.points)} 积分。</p><div class="payment-grid">${paymentCard('wechat','微信支付')}${paymentCard('alipay','支付宝')}</div><div class="notice"><strong>付款后请点击“充值确认”：</strong>请选中实际付款方式；确认按钮会提交充值申报，管理员核实收款后积分到账。</div>`,`<div><strong>¥${money(quote.cents)} · ${fmt(quote.points)} 积分</strong><p class="subtext">付款后点击充值确认，避免漏报</p></div><div class="button-row payment-actions"><button class="btn ghost" data-action="cancel-payment">返回修改金额</button><button class="btn primary recharge-primary recharge-confirm" data-action="submit-order"><i aria-hidden="true"></i>充值确认</button></div>`);
}
async function loadRechargeQr(){
  if(development)return;
  await Promise.all(['wechat','alipay'].map(async method=>{
    const image=root.querySelector(`[data-qr="${method}"]`);
    if(!image)return;
    try{
      const blob=await api.request(`/payment-methods/${method}/qr`,{responseType:'blob'});
      if(!image.isConnected)return;
      image.src=URL.createObjectURL(blob);
    }catch(error){if(image.isConnected)image.replaceWith(document.createTextNode('收款码暂不可用'))}
  }));
}
async function support(){let ticket=tickets.find(t=>t.status==='open');if(!ticket){ticket=await api.request('/support/tickets',{method:'POST',body:JSON.stringify({subject:'云端使用咨询'})});tickets.unshift(ticket)}activeTicket=ticket.id;await renderChat(ticket.id)}
async function renderChat(id){const messages=await api.request(`/support/tickets/${id}/messages`);modal(`<div class="modal-head"><div><span class="eyebrow">CUSTOMER SERVICE</span><h2>联系客服</h2></div><button class="icon-btn" data-close>×</button></div><div class="chat-body" id="chatBody">${messages.map(m=>`<div class="bubble ${m.sender_id===member.id?'mine':''}">${esc(m.text)}${m.has_image?`<img data-image="${esc(m.id)}" alt="故障截图">`:''}<small>${m.sender_id===member.id?'我':'客服'} · ${when(m.created_at)}</small></div>`).join('')||'<div class="empty">描述问题，也可以粘贴截图。</div>'}</div><textarea class="chat-input" id="chatText" placeholder="输入消息，Ctrl+V 粘贴故障截图"></textarea><div id="pastePreview"></div><div class="button-row"><button class="btn primary" data-action="send-chat">发送消息</button><span class="subtext">截图最大 5 MiB</span></div>`);$('#chatBody').scrollTop=100000;for(const el of document.querySelectorAll('[data-image]')){try{const blob=await api.request(`/support/messages/${el.dataset.image}/image`,{responseType:'blob'});el.src=URL.createObjectURL(blob)}catch{el.alt='截图读取失败'}}}
document.addEventListener('submit',async event=>{
  event.preventDefault();
  const form=event.target;if(browserPortal&&form.id==='browserGenerate')return submitBrowserJob(form,api,toast,sync);const data=new FormData(form);
  try{
    if(form.id==='resetStart'){
      resetUsername=String(data.get('username')).trim();
      resetEmail=String(data.get('email')).trim();
      const result=await api.raw('/auth/password-reset/start',{method:'POST',body:JSON.stringify({username:resetUsername,email:resetEmail})});
      resetPhase=true;renderAuth();
      toast(result.status||'找回申请已提交，请联系管理员核验身份');
      return;
    }
    if(form.id==='resetComplete'){
      await api.raw('/auth/password-reset/complete',{method:'POST',body:JSON.stringify({username:resetUsername,email:resetEmail,code:data.get('code'),new_password:data.get('password')})});
      resetPhase=false;authTab='login';remembered=null;renderAuth();toast('密码已重置，请重新登录');return;
    }
    if(form.id!=='authForm')return;
    const username=String(data.get('username')).trim(),password=String(data.get('password'));
    if(authTab==='register'){
      await api.raw('/auth/register',{method:'POST',body:JSON.stringify({username,email:data.get('email'),password})});
      authTab='login';renderAuth();toast('账号创建成功，请登录');return;
    }
    const result=await api.login(username,password,data.has('auto'));
    await api.rememberLogin(username,password,data.has('remember'));
    member=result.user;await sync();connect();
  }catch(error){toast(String(error))}
});document.addEventListener('click',async event=>{const b=event.target.closest('button');if(!b)return;try{if(browserPortal&&b.dataset.browserPlay)return await playBrowserJob(b.dataset.browserPlay,api,modal,toast);if(b.dataset.close!==undefined)return closeModal();if(b.dataset.action==='have-reset-code'){const form=document.querySelector('#resetStart');const username=form?.querySelector('[name=username]')?.value.trim();const email=form?.querySelector('[name=email]')?.value.trim();if(!username||!email)return toast('请先填写账号和注册邮箱');resetUsername=username;resetEmail=email;resetPhase=true;return renderAuth()}if(b.dataset.auth){authTab=b.dataset.auth;resetPhase=false;return renderAuth()}if(b.dataset.page){page=b.dataset.page;return render()}if(b.dataset.open)return openLocal(b.dataset.open);if(b.dataset.amount){$('#amount').value=b.dataset.amount;return updateRechargeSelection()}if(b.dataset.packageCents){$('#amount').value=money(Number(b.dataset.packageCents));return updateRechargeSelection()}if(b.dataset.pay){payMethod=b.dataset.pay;document.querySelectorAll('.payment-card').forEach(x=>{const selected=x===b;x.classList.toggle('selected',selected);x.setAttribute('aria-pressed',String(selected));x.querySelector('small').textContent=selected?'当前付款方式':'点此选择为付款方式'});return}if(b.id==='settingsTheme'||b.id==='themeBtn'){const themes=['night','ivory','pure'];const current=document.documentElement.dataset.theme;const next=themes[(themes.indexOf(current)+1)%themes.length];document.documentElement.dataset.theme=next;localStorage.setItem('minimax-theme',next);if(parent!==window)parent.postMessage({type:'platform-theme-change',theme:next},'*');return}if(b.dataset.recheck){await api.request(`/recharge-orders/${encodeURIComponent(b.dataset.recheck)}/recheck`,{method:'POST'});closeModal();toast('已重新提交核对');return sync()}if(b.dataset.cancel){await api.cancel(b.dataset.cancel);toast('已提交取消');return sync()}switch(b.dataset.action){case'recharge':return recharge();case'leave-recharge':releaseModalImages();root.querySelectorAll('img[src^="blob:"]').forEach(image=>URL.revokeObjectURL(image.src));page='overview';return render();case'show-payment':{const quote=rechargeQuote($('#amount').value);if(!quote)return toast('请选择有效的充值金额');amount=quote.cents/100;rechargeStep='payment';renderRecharge();return loadRechargeQr()}case'cancel-payment':rechargeStep='amount';return renderRecharge();case'support':return support();case'logout':await api.logout();member=null;wallet={available:0,reserved:0};orders=[];gifts=[];jobs=[];tickets=[];socket?.close();socket=null;parent.postMessage({type:'platform-logout'},'*');return render();case'send-chat':{const text=$('#chatText').value.trim();if(!text&&!pasteFile)return toast('请输入消息或粘贴截图');const form=new FormData();form.set('text',text);if(pasteFile)form.set('image',pasteFile,pasteFile.name);await api.request(`/support/tickets/${activeTicket}/messages`,{method:'POST',body:form});pasteFile=null;await renderChat(activeTicket);return}case'submit-order':{if(b.disabled)return;const quote=rechargeQuote(amount);if(!quote)return toast('请输入有效的整数金额，或选择上方套餐档位');b.disabled=true;try{await api.request('/recharge-orders',{method:'POST',headers:{'Idempotency-Key':rechargeRequestKey},body:JSON.stringify({amount_yuan:quote.cents/100,method:payMethod})});closeModal();page='orders';await sync();return toast('充值申报已提交，等待人工核对')}finally{if(b.isConnected)b.disabled=false}}}}catch(error){toast(String(error))}});
document.addEventListener('input',event=>{if(event.target.id==='amount')updateRechargeSelection()});
document.addEventListener('change',async event=>{if(event.target.id==='autoLogin')try{await api.setAutoLogin(event.target.checked)}catch(error){toast(error)}});
document.addEventListener('paste',event=>{if(event.target.id!=='chatText')return;const item=[...(event.clipboardData?.items||[])].find(x=>x.type.startsWith('image/'));if(!item)return;const file=item.getAsFile();if(!file)return;if(file.size>5*1024*1024)return toast('截图超过 5 MiB');pasteFile=new File([file],'fault-image.png',{type:file.type});$('#pastePreview').innerHTML='<span class="badge success">已粘贴截图，发送消息时一并上传</span>'});
window.addEventListener('message',event=>{
  if(event.source!==parent)return;
  if(event.data?.type==='platform-sync')sync();
  if(event.data?.type==='platform-theme')document.documentElement.dataset.theme=event.data.theme;
  if(event.data?.type==='platform-navigate'&&['overview','settings'].includes(event.data.page)&&page!==event.data.page){
    page=event.data.page;
    render();
  }
});
async function init(){document.documentElement.dataset.theme=['night','ivory','pure'].includes(localStorage.getItem('minimax-theme'))?localStorage.getItem('minimax-theme'):'night';try{serviceBase=await api.baseUrl();remembered=await api.rememberedLogin()}catch{}try{member=await api.bootstrap()}catch{}try{const health=await api.raw('/health');const pricing=await api.raw('/pricing');browserRates=pricing.rates_per_second||{};rechargeLimit=Number(pricing.max_recharge_yuan)||10000;customRechargeLimit=Number(pricing.max_custom_recharge_yuan)||Math.min(rechargeLimit,500);pointsPerYuan=Number(pricing.points_per_yuan)||50;rechargePackages=Array.isArray(pricing.recharge_packages)?pricing.recharge_packages:[];development=health.upstream_mode==='mock';paymentReady=health.payment_ready;$('#statusMessage').textContent='云端服务已连接'}catch{$('#statusMessage').textContent='云服务未连接'}if(member){await sync();connect()}else render()}
init();setInterval(()=>{if(member&&!document.hidden&&(browserPortal||serviceBase.startsWith('https://')||!socket))sync()},2500);
