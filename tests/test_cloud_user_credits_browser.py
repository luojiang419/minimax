"""Real local API: registration, operator gifts, lost responses and wallet sync."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from uuid import uuid4

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright
from cloud_service.app import create_app
from cloud_service.config import Config
from cloud_service.db import Audit, User, Wallet, WalletEntry
from cloud_service.security import hash_password
from tests.test_cloud_service import FakeUpstream


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *_args):
        pass


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        config = Config(f"sqlite:///{(root / 'test.db').as_posix()}", 'x' * 48, '', 'mock', 10000,
                        root / 'objects', False, ('*',), '', '', 587, '', '', '')
        app = create_app(config, FakeUpstream())
        with app.state.sessions() as db:
            admin_id = str(uuid4())
            db.add(User(id=admin_id, email='admin@example.com', name='rootadmin',
                        password_hash=hash_password('operator-pass-123'), role='admin'))
            db.add(Wallet(user_id=admin_id, available=0, reserved=0))
            db.commit()
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        api_url = f'http://127.0.0.1:{listener.getsockname()[1]}'
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        static = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=static.serve_forever, daemon=True).start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel='msedge', headless=True)
                context = browser.new_context(viewport={'width': 1220, 'height': 800})
                context.add_init_script("""window.__giftCalls=[];
                  window.__TAURI__={core:{invoke:async(name,args={})=>{
                    if(name==='platform_service_config')return {base_url:'API_URL'};
                    if(name==='operator_get_close_behavior')return 'tray';
                    if(name==='operator_http'){
                      const response=await fetch('API_URL'+args.path,{method:args.method,body:args.body,headers:args.headers});
                      const body=await response.json();
                      if(args.path.endsWith('/gift-points')){
                        window.__giftCalls.push(args);
                        if(response.ok&&window.__loseGiftResponse){window.__loseGiftResponse=false;throw new Error('模拟响应中断')}
                      }
                      return {status:response.status,body};
                    }
                  }}};""".replace('API_URL', api_url))
                errors = []
                context.on('page', lambda page: page.on('pageerror', lambda error: errors.append(str(error))))
                url = f'http://127.0.0.1:{static.server_port}'
                client = context.new_page()
                client.goto(url + '/desktop-workbench/src/cloud-mode/index.html')
                client.get_by_role('button', name='注册账号').click()
                client.locator('input[name="username"]').fill('赠送测试用户')
                client.locator('input[name="email"]').fill('gift@example.com')
                client.locator('input[name="password"]').fill('1234')
                client.get_by_role('button', name='创建账号').click()
                client.get_by_role('button', name='忘记密码？').wait_for()
                client.locator('input[name="username"]').fill('赠送测试用户')
                client.locator('input[name="password"]').fill('1234')
                client.get_by_role('button', name='登录云端').click()
                client.get_by_role('heading', name='云端概览').wait_for()
                client.get_by_role('button', name='充值记录', exact=True).click()
                client.get_by_text('暂无充值或赠送记录', exact=True).wait_for()
                layer = client.locator('.modal-backdrop').element_handle()
                user_token = client.evaluate("sessionStorage.getItem('minimax-platform-access')")
                order = httpx.post(api_url + '/recharge-orders', headers={'Authorization':f'Bearer {user_token}',
                                   'Idempotency-Key':'gift-history-recharge'}, json={'amount_yuan':1,'method':'wechat'})
                order.raise_for_status()

                operator = context.new_page()
                operator.goto(url + '/cloud-operator/src/index.html')
                operator.locator('input[name="server"]').fill('https://115.231.35.105:8443')
                operator.locator('input[name="username"]').fill('rootadmin')
                operator.locator('input[name="password"]').fill('operator-pass-123')
                operator.get_by_role('button', name='登录管理端').click()
                operator.get_by_role('heading', name='营收',exact=True).wait_for()
                operator.locator('#dock [data-page="users"]').click()
                operator.locator('[data-gift-user]').wait_for()
                operator.locator('#userSearch').fill('gift@example.com')
                operator.locator('#userSearchForm [type="submit"]').click()
                operator.wait_for_function("document.querySelector('#main').textContent.includes('可分配 20,000')")
                operator.screenshot(path=str(ROOT / '.tmp/operator-users-list.png'))
                operator.locator('[data-gift-user]').click()
                operator.locator('#giftPoints').fill('101')
                operator.locator('#giftReason').fill('注册体验赠送')
                operator.wait_for_timeout(2800)
                assert operator.locator('#giftReason').input_value() == '注册体验赠送'
                operator.evaluate('window.__loseGiftResponse=true')
                operator.get_by_role('button', name='确认赠送', exact=True).click()
                operator.locator('#giftError').get_by_text('模拟响应中断', exact=False).wait_for()
                assert operator.locator('#giftPoints').is_disabled()
                operator.get_by_role('button', name='确认赠送', exact=True).click()
                operator.locator('#giftForm').wait_for(state='detached')
                operator.wait_for_function("document.querySelector('#main').textContent.includes('可分配 19,899')")
                calls = operator.evaluate('window.__giftCalls')
                assert len(calls) == 2
                assert calls[0]['headers']['Idempotency-Key'] == calls[1]['headers']['Idempotency-Key']
                client.wait_for_function("document.querySelector('.balance-card .value')?.textContent.includes('101')")
                client.get_by_text('收到赠送积分 · +101 积分', exact=True).wait_for()
                assert client.locator('.modal-backdrop').evaluate('(el,previous)=>el===previous', layer)
                gift_row = client.locator('.list-modal .list-row').filter(has_text='收到赠送积分')
                assert gift_row.count() == 1
                assert gift_row.get_by_text('已到账', exact=True).is_visible()
                assert gift_row.locator('[data-recheck]').count() == 0
                assert '管理员赠送' in gift_row.inner_text() and '¥' not in gift_row.inner_text()
                assert client.locator('.list-modal .list-row').first.inner_text().startswith('收到赠送积分')
                client.locator(f'[data-credit-source="{order.json()["id"]}"]').get_by_text('待核对', exact=True).wait_for()
                client.evaluate("window.postMessage({type:'platform-sync'},'*')")
                client.wait_for_timeout(500)
                assert client.locator('.list-modal .list-row').count() == 2
                client.screenshot(path=str(ROOT / '.tmp/workbench-recharge-gift.png'))
                client.set_viewport_size({'width':560,'height':720})
                assert client.locator('.list-modal').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
                client.screenshot(path=str(ROOT / '.tmp/workbench-recharge-gift-narrow.png'))
                operator.locator('[data-user-history]').click()
                operator.get_by_text('管理员赠送', exact=True).wait_for()
                operator.get_by_text('注册体验赠送', exact=True).wait_for()
                operator.locator('#userHistoryRows td').filter(has_text='rootadmin').wait_for()
                operator.screenshot(path=str(ROOT / '.tmp/operator-user-gift-integrated.png'))
                operator.locator('[data-close]').click()
                operator.locator('[data-gift-user]').click()
                operator.locator('#giftPoints').fill('20000')
                operator.locator('#giftReason').fill('超额赠送应拒绝')
                operator.get_by_role('button', name='确认赠送', exact=True).click()
                operator.locator('#giftError').get_by_text('上游积分池不足', exact=False).wait_for()
                operator.locator('[data-close]').first.click()
                operator.locator('#userSearch').fill('不存在用户')
                operator.locator('#userSearchForm [type="submit"]').click()
                operator.get_by_text('暂无匹配用户', exact=True).wait_for()
                operator.locator('[data-users-clear]').click()
                operator.locator('[data-gift-user]').wait_for()
                with app.state.sessions() as db:
                    member = db.query(User).filter_by(name='赠送测试用户').one()
                    assert (db.get(Wallet, member.id).available, db.get(Wallet, member.id).reserved) == (101, 0)
                    assert db.query(WalletEntry).filter_by(kind='gift').count() == 1
                    assert db.query(Audit).filter_by(action='gift_points').count() == 1
                operator.locator('[data-manual-recharge-user]').click()
                operator.get_by_role('heading',name='人工充值入账').wait_for()
                operator.locator('#manualAmount').fill('10')
                operator.locator('#manualPaymentReference').fill('WX-MANUAL-BROWSER-001')
                operator.get_by_role('button',name='已核实收款，确认入账').click()
                operator.locator('#manualRechargeForm').wait_for(state='detached')
                client.locator('.list-modal .list-row').filter(has_text='¥10.00').get_by_text('已到账',exact=True).wait_for()
                operator.locator('[data-manual-recharge-user]').click()
                operator.locator('#manualOrder').select_option(order.json()['id'])
                assert operator.locator('#manualAmount').input_value()=='1'
                operator.locator('#manualPaymentReference').fill('WX-MANUAL-BROWSER-002')
                operator.screenshot(path=str(ROOT/'.tmp/operator-manual-recharge.png'))
                operator.get_by_role('button',name='已核实收款，确认入账').click()
                operator.locator('#manualRechargeForm').wait_for(state='detached')
                client.locator(f'[data-credit-source="{order.json()["id"]}"]').get_by_text('已到账',exact=True).wait_for()
                client.wait_for_function("document.querySelector('.balance-card .value')?.textContent.includes('651')")
                assert client.locator('.list-modal .list-row').count()==3
                with app.state.sessions() as db:
                    assert db.get(Wallet,member.id).available==651
                    assert db.query(Audit).filter_by(action='manual_recharge').count()==2
                    assert db.query(WalletEntry).filter_by(kind='gift').count()==1
                client.locator('.list-modal [data-close]').click()
                client.get_by_role('button',name='充值积分',exact=False).first.click()
                client.get_by_role('heading',name='充值积分').wait_for()
                client.locator('[role="dialog"]').wait_for(state='detached')
                assert client.locator('[role="dialog"]').count()==0
                client.locator('#amount').fill('10')
                client.locator('[data-action="show-payment"]').click()
                client.get_by_role('button',name='充值确认',exact=True).wait_for()
                client.screenshot(path=str(ROOT/'.tmp/workbench-fullscreen-payment.png'))
                client.locator('[data-action="submit-order"]').click()
                client.get_by_role('dialog').get_by_role('heading',name='充值中心').wait_for()
                assert not errors, errors
                print('PASS: registration, operator search, gift response loss/retry, pool shortage, ledger, user wallet sync')
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            static.shutdown()
            listener.close()
            app.state.sessions.kw['bind'].dispose()


if __name__ == '__main__':
    main()
