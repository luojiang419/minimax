"""常规环境校验不能在界面上显示成缺失依赖安装。"""
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse
import pytest
from playwright.sync_api import sync_playwright, expect
from tests.test_tray_feedback_browser import TrayHandler
from tests.test_dynamic_endpoints_browser import api_fixture

@pytest.mark.parametrize('state,badge,title',[('checking_dependencies','正在检查环境','正在检查运行环境'),('preparing_dependencies','正在修复环境','正在安装缺失依赖')])
def test_dependency_status_labels(state,badge,title):
    server=ThreadingHTTPServer(('127.0.0.1',0),TrayHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page()
            def response(route):
                if urlparse(route.request.url).path=='/api/status':
                    return route.fulfill(json={'ready':False,'backend_start':{'state':state,'message':'已有依赖不会重复下载'},'h3_nodes':{'ok':True}})
                return api_fixture(route,[],[])
            page.route('**/api/**',response)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="overview"]').click()
            expect(page.locator('.service-panel .badge')).to_have_text(badge,timeout=15000)
            expect(page.locator('.hero-status strong')).to_have_text(title)
            expect(page.locator('.hero-status p')).to_contain_text('不会重复下载')
            browser.close()
    finally:server.shutdown()
