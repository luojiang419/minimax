import {preserveForm} from './screen-layout.js?v=screen-217';
// 营收金额由服务端聚合；前端仅负责范围、明细分页和图表展示。
export function createRevenue({root, request, esc, fmt, date, isActive, pageSize}) {
  let data=null, revision=0, fetchedAt=0, offset=0, packagePage=0, tab='orders', range='7';
  let start='', end='', query='', pending=false;
  let chartObserver=null;
  const money=value=>value==null?'待核对':`¥${(value/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})}`;
  const day=delta=>new Date(Date.now()+8*3600000+delta*86400000).toISOString().slice(0,10);
  function dates(){
    if(range==='custom')return {start,end};
    const last=range==='yesterday'?-1:0, count=range==='today'||range==='yesterday'?1:Number(range);
    return {start:day(last-count+1),end:day(last)};
  }
  function reset(){revision++;chartObserver?.disconnect();data=null;pending=false;fetchedAt=0;offset=0;packagePage=0;query='';}
  async function load(){
    if(!isActive())return;
    const current=++revision, selected=dates();pending=true;
    const params=new URLSearchParams({start_date:selected.start,end_date:selected.end,offset:String(offset),limit:String(pageSize('revenueOrders')),q:query});
    try{
      const result=await request('/admin/revenue?'+params);
      if(current!==revision||!isActive())return;
      const limit=pageSize('revenueOrders'),last=Math.max(0,Math.ceil(result.details.total/limit)-1)*limit;
      if(offset>last){offset=last;return load()}
      data=result;fetchedAt=Date.now();pending=false;render();
    }catch(error){
      if(current!==revision||!isActive())return;
      pending=false;
      const status=root.querySelector('#revenueStatus');
      if(status)status.textContent=`读取营收失败：${error.message}，可点击刷新重试。`;
    }
  }
  function mount(){
    if(root.querySelector('[data-revenue-view]')){if(!pending&&Date.now()-fetchedAt>30000&&!root.querySelector('input:focus'))void load();return;}
    render();void load();
  }
  function metric(label,value,note,extra=''){
    return `<article class="metric rev-metric ${extra}"><span>${label}</span><strong>${value}</strong><small>${note}</small></article>`;
  }
  function chart(width=720,height=175){
    const rows=data.trend.items, top=12, bottom=Math.max(25,height-24), left=50, right=width-15;
    const maximum=Math.max(100,...rows.map(row=>row.recharge_cents)), step=(right-left)/rows.length;
    const y=value=>bottom-(bottom-top)*value/maximum;
    let svg='';
    for(let i=0;i<=3;i++){
      const value=maximum*i/3, line=y(value);
      svg+=`<line x1="${left}" y1="${line}" x2="${right}" y2="${line}" class="rev-grid-line"/><text x="${left-9}" y="${line+3}" text-anchor="end">¥${(value/100).toLocaleString('zh-CN',{maximumFractionDigits:1})}</text>`;
    }
    const nodes=rows.map((row,i)=>[left+step*(i+.5),y(row.recharge_cents)]);
    if(rows.length>=30){
      const path=nodes.map(([x,y],i)=>`${i?'L':'M'}${x},${y}`).join(' ');
      svg+=`<path d="${path} L${nodes.at(-1)[0]},${bottom} L${nodes[0][0]},${bottom} Z" class="rev-area"/><path d="${path}" class="rev-line"/>`;
    }
    rows.forEach((row,i)=>{
      const [x,valueY]=nodes[i], title=esc(`${row.date} · 到账 ${money(row.recharge_cents)} · ${row.order_count} 笔`);
      if(rows.length<30){
        const barWidth=Math.min(44,step*.55), height=bottom-valueY;
        svg+=`<rect x="${x-barWidth/2}" y="${height?valueY:bottom-1}" width="${barWidth}" height="${Math.max(1,height)}" rx="4" class="rev-bar" tabindex="0"><title>${title}</title></rect>`;
      }else svg+=`<circle cx="${x}" cy="${valueY}" r="3" class="rev-dot" tabindex="0"><title>${title}</title></circle>`;
      if(i===rows.length-1||i%Math.ceil(rows.length/8)===0)svg+=`<text x="${x}" y="${height-4}" text-anchor="middle">${row.date.slice(5)}</text>`;
    });
    return `<svg class="rev-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="到账充值趋势，${data.trend.start_date} 至 ${data.trend.end_date}">${svg}</svg>`;
  }
  function poolView(){
    const pool=data.pool;
    if(!pool.available)return `<div class="empty">${esc(pool.error)}</div>`;
    const percent=pool.initial_points?pool.consumed_points/pool.initial_points*100:0;
    return `<div class="rev-pool-body"><div class="rev-ring" style="--used:${percent}%" role="img" aria-label="云端实际扣除 ${fmt(pool.consumed_points)} 积分"><div><strong>${fmt(pool.consumed_points)}</strong><small>实际已扣积分</small></div></div><div class="rev-pool-values"><span>剩余积分 <b>${fmt(pool.remaining_points)}</b></span><span>当前可用 <b>${fmt(pool.available_points)}</b></span><span>进行中预占 <b>${fmt(pool.reserved_points)}</b></span><span>初始额度合计 <b>${fmt(pool.initial_points)}</b></span></div></div>`;
  }
  function detailView(){
    if(tab==='packages'){
      const limit=pageSize('revenuePackages'),packages=data.pool.packages;
      packagePage=Math.min(packagePage,Math.max(0,Math.ceil(packages.length/limit)-1));
      const shown=packages.slice(packagePage*limit,(packagePage+1)*limit);
      return `<div class="table-wrap" data-fit-list="revenuePackages" data-fit-max="50" data-fit-row-height="34"><table class="table rev-table"><thead><tr><th>积分包 / 状态</th><th>采购实付</th><th>初始积分</th><th>实际已扣</th><th>剩余积分</th><th>消耗成本</th></tr></thead><tbody>${shown.map(p=>`<tr><td><strong title="${esc(p.name)}">${esc(p.name)}</strong><small>${({active:'生效中',exhausted:'已用完',expired:'已过期'})[p.status]||esc(p.status)}</small></td><td>${money(p.purchase_cents)}</td><td>${fmt(p.total_points)}</td><td>${fmt(p.consumed_points)}</td><td>${fmt(p.remaining_points)}</td><td>${money(p.consumed_cost_cents)}</td></tr>`).join('')||'<tr><td colspan="6" class="empty">暂无已激活积分包</td></tr>'}</tbody></table></div>${pager(packagePage,packages.length,'packages')}`;
    }
    const details=data.details;
    return `<div class="table-wrap" data-fit-list="revenueOrders" data-fit-max="50" data-fit-row-height="34"><table class="table rev-table"><thead><tr><th>到账时间</th><th>用户 / 邮箱</th><th>充值金额</th><th>获得积分</th><th>收款方式</th></tr></thead><tbody>${details.items.map(order=>`<tr><td title="${esc(order.id)}">${esc(date(order.paid_at))}</td><td><strong>${esc(order.user_name)}</strong><small title="${esc(order.user_email)}">${esc(order.user_email)}</small></td><td class="rev-income">${money(order.amount_cents)}</td><td>${fmt(order.points)}</td><td>${order.method==='wechat'?'微信':'支付宝'}</td></tr>`).join('')||'<tr><td colspan="5" class="empty">当前日期或搜索范围内暂无到账充值</td></tr>'}</tbody></table></div>${pager(Math.floor(offset/pageSize('revenueOrders')),details.total,'orders')}`;
  }
  function pager(index,total,kind){
    const size=pageSize(kind==='packages'?'revenuePackages':'revenueOrders');
    return `<div class="pager rev-pager"><span>第 ${index+1} / ${Math.max(1,Math.ceil(total/size))} 页 · ${total} 条</span><button class="btn small" data-revenue-page="-1" data-kind="${kind}" ${index<=0?'disabled':''}>上一页</button><button class="btn small" data-revenue-page="1" data-kind="${kind}" ${(index+1)*size>=total?'disabled':''}>下一页</button></div>`;
  }
  function render(){
    chartObserver?.disconnect();
    const header='<div class="page-head"><div><span class="eyebrow">REVENUE & COST</span><h1>营收</h1><p>累计实收与积分池实际消耗 · 收益不含服务器、支付手续费等其他费用</p></div><button class="btn" data-revenue-refresh>刷新数据</button></div>';
    if(!data){root.innerHTML=header+'<section class="panel" data-revenue-view><p id="revenueStatus" role="status">正在读取到账记录与优云积分包…</p></section>';return;}
    const {totals,pool,period}=data;
    const controls=[['today','今天'],['yesterday','昨天'],['7','7天'],['30','30天'],['custom','自定义']].map(([value,label])=>`<button class="btn small ${range===value?'primary':'ghost'}" data-revenue-range="${value}">${label}</button>`).join('');
    preserveForm(root,()=>{root.innerHTML=`${header}<section class="rev-dashboard" data-revenue-view>
      <div class="grid four rev-metrics">
        ${metric('累计充值总金额',money(totals.recharge_cents),`${fmt(totals.order_count)} 笔已核对到账`, 'rev-income')}
        ${metric('累计消耗总金额',money(pool.consumed_cost_cents),'按每个积分包实付成本折算')}
        ${metric('累计收益金额',money(totals.profit_cents),'实收充值 − 全池消耗成本',totals.profit_cents<0?'rev-loss':'rev-profit')}
        ${metric('云端实际扣除积分',pool.available?fmt(pool.consumed_points):'待核对','初始额度 − 剩余额度，预占不计消耗')}
      </div>
      <div class="rev-strip"><span>用户充值获积分 <b>${fmt(totals.recharge_points)}</b></span><span>用户已消耗 <b>${fmt(totals.user_consumed_points)}</b></span><span>赠送积分 <b>${fmt(totals.gift_points)}</b></span><span>云端采购总额 <b>${money(pool.purchase_cents)}</b></span><span>现金结余 <b>${money(totals.cash_net_cents)}</b></span></div>
      <div class="rev-content"><div class="rev-charts">
        <section class="panel rev-trend"><div class="rev-panel-head"><div><h2>充值收入趋势</h2><small>${data.trend.start_date} 至 ${data.trend.end_date} · 最少显示一周</small></div><div class="button-row rev-ranges">${controls}</div></div>
          ${range==='custom'?`<form id="revenueDates" class="button-row rev-custom"><input type="date" name="start" aria-label="开始日期" value="${esc(start)}" required><span>至</span><input type="date" name="end" aria-label="结束日期" value="${esc(end)}" required><button class="btn small primary">应用</button></form>`:''}${chart()}</section>
        <section class="panel rev-pool"><div class="rev-panel-head"><h2>优云积分池</h2><span class="badge ${pool.mock?'warn':'success'}">${pool.mock?'模拟数据':'API 自动查询'}</span></div>${poolView()}</section>
      </div>
      <section class="panel rev-details"><div class="rev-panel-head"><div class="button-row"><button class="btn small ${tab==='orders'?'primary':'ghost'}" data-revenue-tab="orders">用户充值明细</button><button class="btn small ${tab==='packages'?'primary':'ghost'}" data-revenue-tab="packages">积分包成本明细</button></div>${tab==='orders'?`<form id="revenueSearch" class="button-row"><input aria-label="搜索营收用户或订单" name="query" placeholder="用户名 / 邮箱 / 订单号" maxlength="100" value="${esc(query)}"><button class="btn small">搜索</button></form>`:'<small>全部已激活积分包 · 不受日期筛选影响</small>'}</div>
      ${tab==='orders'?`<small class="rev-period">明细日期 ${period.start_date} 至 ${period.end_date} · 到账 ${money(period.recharge_cents)} · 获得 ${fmt(period.recharge_points)} 积分</small>`:''}${detailView()}</section></div>
      <p id="revenueStatus" class="rev-footnote" role="status">${!pool.available?esc(pool.error):pool.missing_price_count?`${pool.missing_price_count} 个积分包缺少实付金额，成本与收益待核对。`:'优云积分包由同组织全部任务共享；免费包成本为零，待核对充值不计收入。'} 累计指标不受日期筛选影响 · 积分包缓存 30 秒 · ${esc(date(data.as_of))}</p>
    </section>`;});
    const svg=root.querySelector('.rev-chart');
    chartObserver=new ResizeObserver(()=>{
      if(!isActive()||!svg.isConnected)return;
      const {width,height}=svg.getBoundingClientRect(),w=Math.round(width),h=Math.round(height);
      if(w<150||h<50||svg.getAttribute('viewBox')===`0 0 ${w} ${h}`)return;
      const template=document.createElement('template');template.innerHTML=chart(w,h);
      svg.setAttribute('viewBox',`0 0 ${w} ${h}`);svg.innerHTML=template.content.firstElementChild.innerHTML;
    });
    chartObserver.observe(svg);
  }
  root.addEventListener('click',event=>{
    if(!isActive())return;
    const button=event.target.closest('button');if(!button)return;
    if(button.hasAttribute('data-revenue-refresh')){void load();return;}
    if(button.dataset.revenueRange){
      range=button.dataset.revenueRange;offset=0;
      if(range==='custom'){const selected=dates();start=selected.start||day(-6);end=selected.end||day(0);render();}
      else void load();
    }
    if(button.dataset.revenueTab){tab=button.dataset.revenueTab;packagePage=0;render();}
    if(button.dataset.revenuePage){
      const step=Number(button.dataset.revenuePage);
      if(button.dataset.kind==='packages'){packagePage+=step;render();}
      else{offset+=step*pageSize('revenueOrders');void load();}
    }
  });
  root.addEventListener('submit',event=>{
    if(!isActive())return;
    if(event.target.id==='revenueDates'){
      event.preventDefault();const fields=new FormData(event.target);start=String(fields.get('start'));end=String(fields.get('end'));offset=0;void load();
    }
    if(event.target.id==='revenueSearch'){
      event.preventDefault();query=String(new FormData(event.target).get('query')||'').trim();offset=0;void load();
    }
  });
  function resize(key,before,after){
    if(!data||!isActive())return;
    if(key==='revenuePackages'){packagePage=Math.floor(packagePage*before/after);render()}
    else{offset=Math.floor(offset/after)*after;void load()}
  }
  return {mount,reset,resize};
}
