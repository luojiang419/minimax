"""覆盖工作台作品和任务入口的删除路由，媒体与原生调用均使用测试数据。"""
from http.server import ThreadingHTTPServer
from threading import Thread

from tests.test_cloud_h3_browser import Handler, sync_playwright
from playwright.sync_api import expect


def test_local_works_and_tasks_can_delete_without_the_web_service():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            errors, dialogs, remote_deletes = [], [], []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def accept(dialog):
                if dialog.type == 'alert':
                    dialogs.append(dialog.message)
                dialog.accept()

            page.on('dialog', accept)
            page.route('**/api/**', lambda route: route.fulfill(json={'items': [], 'total': 0}))
            page.route('**/api/works/file*', lambda route: (remote_deletes.append(route.request.url), route.abort()))
            # 记录在界面原有启动脚本执行前注入，仍由真实任务和作品页面加载。
            page.route(f'http://127.0.0.1:{server.server_port}/', lambda route: route.fulfill(
                response=(response := route.fetch()), body=response.text().replace('</head>', """
                <script>
                const fixtureInvoke = window.__TAURI__.core.invoke;
                const work = (id, filename) => ({id, filename, media_type:'video',
                  output:'/outputs/' + filename, localPath:'C:/fixture/' + filename, offline:true});
                window.__fixtureWorks = [work('task-video','任务成片.mov'), work('plain','普通片段 %20.webm'),
                  {...work('variant','超分-2x.mp4'),isUpscaleVariant:true}];
                window.__deletes = [];
                window.__TAURI__.core.invoke = async (command,args) => {
                  if(command === 'list_local_works') return {items:window.__fixtureWorks,total:window.__fixtureWorks.length};
                  if(command === 'service_status') return {running:window.__serviceRunning,web_url:location.origin};
                  if(command === 'delete_local_video_work') {
                    window.__deletes.push(args.filename);
                    if(window.__busy) throw new Error('视频被占用');
                    window.__fixtureWorks = window.__fixtureWorks.filter(row=>row.filename!==args.filename);
                    return;
                  }
                  return fixtureInvoke(command,args);
                };
                </script></head>""", 1)
            ))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="workbench"]').click()
            task = page.locator('.task-card[data-job-id="task-video"]')
            expect(task).to_be_visible()
            task.locator('.task-menu-trigger').click()
            page.get_by_role('menuitem', name='删除视频').click()
            expect(task).to_have_count(0)

            page.locator('.dock [data-target="works"]').click()
            work = page.locator('.work-card[data-work-id="plain"]')
            expect(work).to_be_visible()
            page.evaluate('window.__busy = true')
            work.get_by_role('button', name='删除').click()
            expect(page.locator('.works-status')).to_contain_text('视频被占用')
            expect(work).to_be_visible()
            page.evaluate('window.__busy = false')
            work.get_by_role('button', name='删除').click()
            expect(work).to_have_count(0)
            variant = page.locator('.work-card[data-work-id="variant"]')
            variant.click()
            page.locator('[data-inspector-action="delete"]').click()
            expect(variant).to_have_count(0)
            expect(page.locator('.inspector-title')).to_have_text('未选择作品')
            assert page.evaluate('window.__deletes') == ['任务成片.mov', '普通片段 %20.webm', '普通片段 %20.webm', '超分-2x.mp4']
            assert not remote_deletes and not dialogs and not errors

            # 服务器状态与删除请求之间断线时，界面要求先确认状态，不重复请求。
            page.evaluate("""window.__serviceRunning = true;
                window.__fixtureWorks = [work('retry','响应丢失.mp4')];""")
            page.route('**/api/works/page?**', lambda route: route.fulfill(json={
                'items': [{'id': 'retry', 'filename': '响应丢失.mp4', 'output': '/outputs/retry.mp4'}],
                'total': 1,
            }))
            page.locator('.refresh-works').click()
            retry = page.locator('.work-card[data-work-id="retry"]')
            retry.get_by_role('button', name='删除').click()
            expect(page.locator('.works-status')).to_contain_text('请先刷新作品列表确认状态')
            expect(retry).to_be_visible()
            assert len(remote_deletes) == 1
            assert len(page.evaluate('window.__deletes')) == 4
            assert not dialogs and not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
