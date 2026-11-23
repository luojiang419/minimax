"""真实同源营收页面、图表、日期/搜索分页与桌面布局。"""
from pathlib import Path
from datetime import datetime, timezone
import socket
import sys
import threading
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright
import uvicorn
from cloud_service.db import RechargeOrder
from tests.test_cloud_revenue import RevenueTest, packages


def main():
    fixture=RevenueTest();fixture.setUp();user_id=fixture.seed()
    app=fixture.app;app.state.upstream.point_packages=lambda:packages()
    with app.state.sessions() as session:
        for i in range(4):
            at=datetime(2026,10,20,2,i,tzinfo=timezone.utc)
            session.add(RechargeOrder(id=str(uuid4()),user_id=user_id,request_key=str(uuid4()),amount_cents=100,
                points=50,status='confirmed',method='alipay',created_at=at,reviewed_at=at))
        session.commit()
    listener=socket.socket();listener.bind(('127.0.0.1',0));base=f'http://127.0.0.1:{listener.getsockname()[1]}'
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',timeout_graceful_shutdown=2))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
    out=ROOT/'outputs/revenue-198';out.mkdir(parents=True,exist_ok=True)
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.05)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1220,'height':800})
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(base+'/admin/')
            page.locator('[name=username]').fill('运营');page.locator('[name=password]').fill('admin-password-123')
            page.get_by_role('button',name='登录管理端').click()
            page.get_by_role('heading',name='营收',exact=True).wait_for()
            assert page.locator('#dock [data-page=overview]').count()==0
            assert page.locator('#dock .active').get_attribute('data-page')=='revenue'
            page.locator('#dock [data-page=revenue]').click()
            page.locator('.rev-metric strong').first.wait_for()
            assert '¥23.90' in page.locator('.rev-metrics').inner_text()
            assert '¥8.50' in page.locator('.rev-metrics').inner_text()
            assert '¥15.40' in page.locator('.rev-metrics').inner_text()
            assert '1,400' in page.locator('.rev-metrics').inner_text()
            assert page.locator('.rev-chart .rev-bar').count()==7
            page.locator('[data-revenue-range=custom]').click()
            page.locator('#revenueDates [name=start]').fill('2026-10-20')
            page.locator('#revenueDates [name=end]').fill('2026-10-20')
            page.locator('#revenueDates button').click()
            page.wait_for_function("document.querySelector('.rev-period')?.textContent.includes('¥13.90')")
            assert page.locator('.rev-table tbody tr').count()==3
            page.locator('[data-revenue-page="1"][data-kind=orders]').click()
            page.wait_for_function("document.querySelector('.rev-pager')?.textContent.includes('第 2 / 2')")
            assert page.locator('.rev-table tbody tr').count()==2
            page.locator('#revenueSearch input').fill('不存在的用户')
            page.locator('#revenueSearch button').click()
            page.get_by_text('当前日期或搜索范围内暂无到账充值').wait_for()
            assert '¥23.90' in page.locator('.rev-metrics').inner_text()
            page.locator('#revenueSearch input').fill('');page.locator('#revenueSearch button').click()
            page.wait_for_function("document.querySelector('.rev-pager')?.textContent.includes('5 条')")
            measures=[]
            for width,height in [(1220,800),(1000,720)]:
                page.set_viewport_size({'width':width,'height':height})
                for theme in ['night','ivory']:
                    page.evaluate('(theme)=>document.documentElement.dataset.theme=theme',theme)
                    size=page.evaluate('''() => {
                      const elements=['.rev-dashboard','.rev-charts','.rev-details','.rev-chart','#dock'];
                      return {bodyHeight:document.body.scrollHeight,bodyClient:document.body.clientHeight,
                        bodyWidth:document.body.scrollWidth,viewport:innerWidth,
                        elements:elements.map(s=>{const e=document.querySelector(s),r=e.getBoundingClientRect();return {s,bottom:r.bottom,height:r.height,scroll:e.scrollHeight,client:e.clientHeight}})};
                    }''')
                    assert size['bodyHeight']==size['bodyClient'] and size['bodyWidth']<=width,size
                    assert all(e['bottom']<=height and e['height']>0 for e in size['elements']),size
                    detail=page.locator('.rev-table tbody tr').last
                    page.screenshot(path=str(out/f'revenue-{width}-{theme}.png'))
                    size['detail']=page.locator('.rev-details').evaluate('''el=>Array.from(el.querySelectorAll('.rev-panel-head,.rev-period,.table-wrap,.rev-pager,table,th,td')).map(e=>({tag:e.tagName,cls:e.className,height:e.getBoundingClientRect().height,scroll:e.scrollHeight,client:e.clientHeight}))''')
                    assert detail.evaluate('el=>el.getBoundingClientRect().bottom<=el.closest(".table-wrap").getBoundingClientRect().bottom+1'),size
                    measures.append({'width':width,'height':height,'theme':theme,**size})
                    page.screenshot(path=str(out/f'revenue-{width}-{theme}.png'))
            page.locator('[data-revenue-range="30"]').click()
            page.locator('.rev-line').wait_for()
            assert page.locator('.rev-chart .rev-bar').count()==0
            page.locator('[data-revenue-tab=packages]').click()
            page.get_by_text('标准包',exact=True).wait_for()
            assert page.locator('.rev-table tbody tr').count()==3
            assert '未付款' not in page.locator('.rev-table').inner_text()
            page.screenshot(path=str(out/'revenue-packages.png'))
            def offline():raise RuntimeError('offline')
            app.state.upstream.point_packages=offline
            page.locator('[data-revenue-refresh]').click()
            page.wait_for_function("document.querySelector('#revenueStatus')?.textContent.includes('暂时不可用')")
            assert '待核对' in page.locator('.rev-metrics').inner_text()
            assert '¥23.90' in page.locator('.rev-metrics').inner_text()
            app.state.upstream.point_packages=lambda:packages()
            page.locator('[data-revenue-refresh]').click()
            page.wait_for_function("document.querySelector('.rev-metrics')?.textContent.includes('¥8.50')")
            page.locator('#dock [data-page=users]').click()
            page.get_by_role('heading',name='用户管理',exact=True).wait_for()
            page.wait_for_timeout(300)
            assert page.locator('.rev-dashboard').count()==0
            page.locator('#dock [data-page=settings]').click()
            page.get_by_role('button',name='退出当前账号并清除保存的登录').click()
            page.get_by_role('heading',name='运营与客服登录').wait_for()
            page.locator('[name=username]').fill('运营');page.locator('[name=password]').fill('admin-password-123')
            page.get_by_role('button',name='登录管理端').click()
            page.get_by_role('heading',name='营收',exact=True).wait_for()
            assert page.locator('#dock .active').get_attribute('data-page')=='revenue'
            assert not errors,errors
            import json
            (out/'layout.json').write_text(json.dumps(measures,indent=2),encoding='utf-8')
            browser.close()
        print('PASS: real revenue API/UI, amounts, date/search pagination, chart modes, packages, outage recovery, both themes and 1220/1000 layouts')
    finally:
        server.should_exit=True;thread.join(timeout=5);listener.close();fixture.tearDown()


if __name__=='__main__':main()
