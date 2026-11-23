"""Check fixed operator pages and pagination with representative full lists."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT/'cloud-operator/src'),**kwargs)
    def log_message(self,*_args): pass

orders=[{'id':f'order-{i:03d}-1234567890','user_name':f'用户{i}','amount_yuan':1,'points':2,'method':'wechat','created_at':'2026-09-25T12:00:00Z','status':'pending_review'} for i in range(12)]
tickets=[{'id':f'ticket-{i}','user_name':f'用户{i}','subject':'客服问题与截图','status':'open','created_at':'2026-09-25T12:00:00Z'} for i in range(12)]
jobs=[{'id':f'job-{i}','user_name':f'用户{i}','resolution':'480P','ratio':'16:9','duration':4,'quoted_points':2,'error':'上游返回异常，请核对实际状态','upstream_id':'','updated_at':'2026-09-25T12:00:00Z'} for i in range(12)]
resets=[{'user_id':f'user-{i}','username':f'用户{i}','email':f'user{i}@example.com','requested_at':'2026-09-25T12:00:00Z'} for i in range(12)]
messages=[{'id':f'message-{i}','sender_id':'customer','text':f'客服消息 {i}：生成时遇到问题，请检查。','has_image':False,'created_at':'2026-09-25T12:00:00Z'} for i in range(10)]
users=[{'id':f'user-{i}','name':f'用户{i}','email':f'user{i}@example.com','active':True,'managed_account':True,'password_available':True,'available':101,'reserved':40,'generated_count':i*1234,'created_at':'2026-09-25T12:00:00Z'} for i in range(12)]
overview={'pending_orders':orders,'upstream':{'total_points':730,'available_points':730,'reserved_points':0,'mock':False},'wallet_available':50,'wallet_reserved':0,'message_count':0}
responses={'/auth/refresh':{'access_token':'access','refresh_token':'refresh'},'/me':{'id':'admin','name':'jiang','role':'admin'},'/admin/overview':overview,'/admin/recharge-orders':orders,'/support/tickets':tickets,'/admin/jobs/needs-review':jobs,'/admin/password-resets':resets}
responses['/pricing']={'max_recharge_yuan':3419,'max_custom_recharge_yuan':500,'points_per_yuan':50,'recharge_packages':[{'amount_cents':990,'points':500}]}
responses['/admin/revenue']={'as_of':'2026-10-20T00:00:00Z','totals':{'recharge_cents':0,'order_count':0,
    'profit_cents':0,'cash_net_cents':0,'recharge_points':0,'user_consumed_points':0,'gift_points':0},
    'pool':{'available':True,'mock':True,'consumed_cost_cents':0,'consumed_points':0,'purchase_cents':0,
            'initial_points':730,'remaining_points':730,'available_points':730,'reserved_points':0,'packages':[]},
    'period':{'start_date':'2026-10-14','end_date':'2026-10-20','recharge_cents':0,'recharge_points':0},
    'trend':{'start_date':'2026-10-14','end_date':'2026-10-20','items':[
        {'date':f'2026-10-{i}','recharge_cents':0,'order_count':0} for i in range(14,21)]},
    'details':{'items':[],'total':0,'offset':0,'limit':3}}
for offset in (0,4,8):
    responses[f'/admin/users?q=&offset={offset}&limit=4']={'items':users[offset:offset+4],'total':len(users)}
for user in users:
    responses[f'/admin/users/{user["id"]}/wallet-entries']=[{'kind':'gift','available_delta':101,'reserved_delta':0,'created_at':'2026-09-25T12:00:00Z','reason':'活动奖励：注册用户首批体验积分赠送','operator_name':'jiang'} for _ in range(60)]
for ticket in tickets:
    responses[f'/support/tickets/{ticket["id"]}/messages']=messages

def dimensions(page):
    return page.evaluate('''() => {
      const main=document.querySelector('#main');
      const shell=document.querySelector('.app-shell');
      const dock=document.querySelector('#dock');
      return {body:document.body.scrollHeight-document.body.clientHeight,
        shell:shell.scrollHeight-shell.clientHeight,
        main:main.scrollHeight-main.clientHeight,
        dockBottom:dock.getBoundingClientRect().bottom,
        viewport:innerHeight};
    }''')

def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            for width,height in [(1220,800),(1000,720)]:
                login_context=browser.new_context(viewport={'width':width,'height':height})
                login=login_context.new_page()
                login.goto(f'http://127.0.0.1:{server.server_port}/')
                login.get_by_role('heading',name='运营与客服登录').wait_for()
                login_size=dimensions(login)
                assert login_size['body']==0 and login_size['main']<=1,(width,height,'login',login_size)
                login_context.close()
                context=browser.new_context(viewport={'width':width,'height':height})
                payload=json.dumps(responses,ensure_ascii=False)
                context.add_init_script(f'''window.__TAURI__={{core:{{invoke:async(name,args={{}})=>{{
                  if(name==='operator_get_close_behavior')return 'tray';
                  if(name==='operator_load_session')return {{base_url:'https://115.231.35.105:8443',refresh_token:'saved'}};
                  if(name==='operator_http'&&args.path.startsWith('/admin/users?')){{
                    const params=new URLSearchParams(args.path.split('?')[1]);
                    const offset=Number(params.get('offset')||0),limit=Number(params.get('limit')||4);
                    const rows={json.dumps(users,ensure_ascii=False)};
                    return {{status:200,body:{{items:rows.slice(offset,offset+limit),total:rows.length}}}};
                  }}
                  if(name==='operator_http')return {{status:200,body:({payload})[args.path]||({payload})[args.path.split('?')[0]]||{{}}}};
                  return null;
                }}}}}};''')
                page=context.new_page()
                errors=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.get_by_role('heading',name='营收',exact=True).wait_for()
                assert page.locator('#dock [data-page=overview]').count()==0
                assert page.locator('#dock .active').get_attribute('data-page')=='revenue'
                page.locator('.rev-metrics').wait_for()
                for name in ['orders','users','review','resets','support','pool','settings']:
                    page.locator(f'#dock [data-page="{name}"]').click()
                    if name=='support':page.locator('#chatBody .bubble').first.wait_for()
                    if name=='users':
                        page.locator('[data-gift-user]').first.wait_for()
                        assert page.locator('thead th').all_text_contents()==['用户 / 邮箱','注册时间','可用积分','预占积分','生成数量','状态','操作']
                        first_count=page.locator('[data-generated-count]').count()
                        assert first_count>4
                        assert page.locator('[data-generated-count]').all_text_contents()==[f'{i*1234:,}' for i in range(first_count)]
                        assert page.locator('th').filter(has_text='生成数量').evaluate('el=>el.scrollWidth<=el.clientWidth')
                        assert all(cell.evaluate('el=>el.scrollWidth<=el.clientWidth') for cell in page.locator('[data-generated-count]').all())
                        (ROOT/'outputs/user-video-count-199').mkdir(parents=True,exist_ok=True)
                        page.screenshot(path=str(ROOT/f'outputs/user-video-count-199/users-{width}.png'))
                    result=dimensions(page)
                    assert result['body']==0 and result['shell']==0 and result['main']<=1 and result['dockBottom']<=height,(width,height,name,result)
                    for panel in page.locator('#main .panel').all():
                        sizes=panel.evaluate('el => ({scroll:el.scrollHeight,client:el.clientHeight})')
                        assert sizes['scroll']<=sizes['client']+3,(width,height,name,sizes)
                    if name in ('orders','users','review','resets','support'):
                        pager=page.locator(f'[data-list-page="{"tickets" if name=="support" else name}"][data-step="1"]')
                        assert pager.count()==1,(width,height,name)
                        pager.click()
                        page.wait_for_function("document.querySelector('.pager')?.textContent.includes('第 2 /')")
                    if name=='users':
                        assert page.locator('[data-generated-count]').all_text_contents()==[f'{i*1234:,}' for i in range(first_count,len(users))]
                        current_name=page.locator('tbody tr strong').first.inner_text()
                        page.locator('[data-manual-recharge-user]').first.click()
                        page.get_by_role('heading',name='人工充值入账').wait_for()
                        assert page.locator('#modalRoot .modal').evaluate('el=>el.scrollHeight<=el.clientHeight+1'),(width,height,'manual clipped')
                        page.locator('[data-close]').first.click()
                        page.locator('[data-gift-user]').first.click()
                        for modal in page.locator('#modalRoot .modal').all():
                            assert modal.evaluate('el => el.scrollHeight <= el.clientHeight + 1'),(width,height,'gift clipped')
                        page.screenshot(path=str(ROOT/f'.tmp/operator-users-gift-{width}.png'))
                        page.locator('[data-close]').first.click()
                        page.locator('[data-user-history]').first.click()
                        page.get_by_role('heading',name=current_name+' · 积分流水').wait_for()
                        assert page.locator('#modalRoot .modal').evaluate('el => el.scrollHeight <= el.clientHeight + 1')
                        page.locator('#modalRoot [data-list-page="userHistory"][data-step="1"]').click()
                        assert '第 2 /' in page.locator('#modalRoot .pager').inner_text()
                        page.locator('[data-close]').first.click()
                    if name=='support':
                        assert page.locator('#chatBody .bubble').count()==len(messages)
                        assert page.locator('#messagePager').count()==0
                        assert page.locator('#chatBody').evaluate('el=>el.scrollHeight>el.clientHeight')
                assert not errors,errors
                if (width,height)==(1220,800):
                    page.locator('#dock [data-page="revenue"]').click()
                    page.screenshot(path=str(ROOT/'.tmp/cloud-operator-layout.png'))
                context.close()
            browser.close()
    finally:
        server.shutdown()

if __name__=='__main__':
    main()
