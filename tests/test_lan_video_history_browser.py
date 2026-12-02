"""旧服务返回两条历史时，桌面任务栏保留带生成信息的记录。"""
from http.server import ThreadingHTTPServer
from threading import Thread

from playwright.sync_api import expect
from tests.test_cloud_h3_browser import Handler, sync_playwright


def test_legacy_lan_alias_is_hidden_in_workbench():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    name = 'H3-20261202-233210-' + 'd3' * 16 + '.mp4'
    job = dict(id='generated', status='done', created_at=10, lan=True, user_name='Administrator',
               device_name='ikuun', mode='references', resolution='608x352', duration=8, steps=8,
               output='/api/lan/works/' + 'd3' * 16 + '/file', works=[dict(filename=name)])
    def file_row(filename):
        return dict(id='file:' + filename, output='/outputs/' + filename, status='done', created_at=10)

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page()
            page.route('**/api/**', lambda route: route.fulfill(json={'items': [], 'total': 0}))
            page.route('**/api/job-history?**', lambda route: route.fulfill(json={
                'items': [file_row(name), job, file_row('independent.mp4')], 'total': 3}))
            origin = f'http://127.0.0.1:{server.server_port}'
            def enable_service(route):
                response = route.fetch()
                route.fulfill(response=response, body=response.text().replace('</head>', """
                <script>
                const invoke = window.__TAURI__.core.invoke;
                window.__TAURI__.core.invoke = (command, args) => command === 'service_status'
                    ? Promise.resolve({running:true,web_url:location.origin}) : invoke(command,args);
                </script></head>""", 1))
            page.route(origin + '/', enable_service)
            page.goto(origin)
            page.locator('.dock [data-target="workbench"]').click()
            card = page.locator('.task-card[data-job-id="generated"]')
            expect(card).to_contain_text('Administrator')
            expect(card).to_contain_text('608×352')
            expect(page.locator('.task-card')).to_have_count(2)
            expect(page.locator('.task-card[data-job-id="file:independent.mp4"]')).to_have_count(1)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
