"""在桌面与 Web 入口验证生成任务栏的三种视图。"""
import re
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import time
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from tests.test_cloud_h3_browser import Handler, ROOT, sync_playwright


class WebHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'web'), **kwargs)

    def translate_path(self, path):
        return super().translate_path(path.removeprefix('/assets'))

    def log_message(self, *_args):
        pass


@pytest.mark.parametrize('handler', [Handler, WebHandler], ids=['desktop', 'web'])
def test_video_task_views_keep_preview_and_cleanup(handler):
    rows = [
        {'id': 'done', 'status': 'done', 'created_at': 20, 'output': '/outputs/sample.mp4',
         'duration': 5, 'steps': 20, 'resolution': '864x480', 'elapsed_seconds': 78},
        {'id': 'file:imported.mp4', 'status': 'done', 'created_at': 15, 'output': '/outputs/imported.mp4'},
        {'id': 'running', 'status': 'running', 'created_at': 30, 'running_at': time() - 5},
        {'id': 'queued', 'status': 'queued', 'created_at': 40},
        {'id': 'failed', 'status': 'failed', 'created_at': 10, 'error': '样例生成失败'},
    ]
    cleanup_calls = []

    def api(route):
        path = urlsplit(route.request.url).path
        if path == '/api/workbench/bootstrap':
            route.fulfill(json={'settings': {}, 'providers': [], 'version': 'test'})
        elif path == '/api/status':
            route.fulfill(json={'ready': True, 'h3_nodes': {'ok': True}, 'queue': {}})
        elif path == '/api/job-history/failed' and route.request.method == 'DELETE':
            cleanup_calls.append(path)
            rows[:] = [row for row in rows if row['id'] != 'failed']
            route.fulfill(json={'deleted_ids': ['failed']})
        elif path == '/api/job-history':
            route.fulfill(json={'items': rows, 'total': len(rows)})
        elif path == '/api/jobs':
            route.fulfill(json={'items': [row for row in rows if row['status'] in ('queued', 'running')]})
        elif path.startswith('/api/work-thumbnail/'):
            route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="128" height="72"><rect width="128" height="72" fill="#66afa5"/></svg>')
        else:
            route.fulfill(json={'items': [], 'total': 0})

    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    Thread(target=server.serve_forever, daemon=True).start()
    origin = f'http://127.0.0.1:{server.server_port}'
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.emulate_media(reduced_motion='reduce')
            page.route('**/api/**', api)
            page.route('**/outputs/sample.mp4', lambda route: route.fulfill(
                path=ROOT / 'tests/fixtures/mock-upstream-video.mp4', content_type='video/mp4'))
            if handler is Handler:
                page.route(origin + '/', lambda route: route.fulfill(
                    response=(response := route.fetch()), body=response.text().replace('</head>', '''
                    <script>
                    const invoke = window.__TAURI__.core.invoke;
                    window.__TAURI__.core.invoke = (command, args) =>
                      ['service_endpoint','service_status'].includes(command)
                        ? Promise.resolve({running:true,web_url:location.origin}) : invoke(command, args);
                    </script></head>''', 1)))
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(origin)
            entry = page.locator('.dock [data-target="workbench"]')
            expect(page.locator('.start-service')).to_have_text('运行中', timeout=15000)
            entry.click()
            rail = page.locator('.video-task-rail')
            trigger = rail.get_by_role('button', name='任务视图', exact=True)
            cleanup = rail.get_by_role('button', name='清理失败任务', exact=True)
            done = rail.locator('[data-job-id="done"]')
            running = rail.locator('[data-job-id="running"]')
            queued = rail.locator('[data-job-id="queued"]')
            expect(rail.locator('.task-card')).to_have_count(5)
            expect(rail).to_have_attribute('data-task-view', 'metadata')
            expect(done.locator('.task-meta')).to_be_visible()
            expect(done.locator('.task-menu-trigger')).to_be_visible()
            expect(cleanup.locator('svg')).to_be_visible()
            assert cleanup.evaluate('el => el.previousElementSibling.textContent') == '生成任务'

            def switch(name):
                trigger.click()
                rail.get_by_role('button', name=name, exact=True).click()
                expect(rail.locator('.task-view-options')).to_be_hidden()

            switch('缩略图视图')
            expect(rail).to_have_attribute('data-task-view', 'thumbnails')
            image = done.locator('.task-thumbnail img')
            expect(image).to_be_visible()
            page.wait_for_function('document.querySelector("[data-job-id=done] img").naturalWidth > 0')
            thumbnail_size = image.bounding_box()
            assert abs(thumbnail_size['width'] / thumbnail_size['height'] - 16 / 9) < 0.04
            badge = done.locator('.task-elapsed')
            expect(badge).to_have_text('耗时 1 分 18 秒')
            expect(badge).to_be_visible()
            badge_bounds = badge.bounding_box()
            assert 0 < thumbnail_size['x'] + thumbnail_size['width'] - badge_bounds['x'] - badge_bounds['width'] <= 8
            assert 0 < thumbnail_size['y'] + thumbnail_size['height'] - badge_bounds['y'] - badge_bounds['height'] <= 8
            imported = rail.locator('[data-job-id="file:imported.mp4"] .task-elapsed')
            expect(imported).to_have_text('耗时 --')
            expect(imported).to_be_visible()
            expect(queued.locator('.task-elapsed')).to_be_hidden()
            expect(rail.locator('[data-job-id="failed"] .task-elapsed')).to_be_hidden()
            expect(done.locator('strong')).to_be_hidden()
            expect(done.locator('.task-meta')).to_be_hidden()
            expect(done.locator('.task-menu-trigger')).to_be_hidden()
            expect(running.locator('.task-thumbnail-label')).to_be_hidden()
            expect(rail.locator('.task-history-note')).to_be_hidden()
            done.click()
            expect(done).to_have_class(re.compile(r'\bselected\b'))
            elapsed = running.locator('.task-elapsed')
            expect(elapsed).to_have_text(re.compile('已用'))
            first_value = elapsed.inner_text()
            expect(elapsed).not_to_have_text(first_value)

            switch('列表视图')
            expect(done.locator('.task-elapsed')).to_have_text('耗时 1 分 18 秒')
            expect(done.locator('.task-elapsed')).to_be_visible()
            expect(done.locator('strong')).to_be_hidden()
            expect(done.locator('.task-meta')).to_be_hidden()
            assert image.bounding_box()['width'] < thumbnail_size['width']
            expect(queued.locator('.task-elapsed')).to_be_visible()
            expect(elapsed).to_be_visible()

            page.reload()
            expect(rail).to_have_attribute('data-task-view', 'list')
            entry.click()
            trigger.click()
            expect(rail.get_by_role('button', name='列表视图', exact=True)).to_have_attribute('aria-pressed', 'true')
            page.keyboard.press('Escape')
            expect(rail.locator('.task-view-options')).to_be_hidden()
            rail.locator('.task-rail-toggle').click()
            expect(trigger).to_be_hidden()
            rail.locator('.task-rail-toggle').click()
            expect(trigger).to_be_visible()
            cleanup.click()
            expect(rail.locator('.task-cleanup-status')).to_contain_text('已清理 1 条异常任务')
            expect(rail.locator('[data-job-id="failed"]')).to_have_count(0)
            assert len(cleanup_calls) == 1
            switch('元数据视图')
            expect(done.locator('.task-meta')).to_be_visible()
            expect(done.locator('.task-menu-trigger')).to_be_visible()
            page.set_viewport_size({'width': 390, 'height': 844})
            trigger.evaluate("el => el.scrollIntoView({block:'end'})")
            trigger.press('Enter')
            menu = rail.locator('.task-view-options')
            expect(menu).to_be_visible()
            bounds = menu.bounding_box()
            assert 0 <= bounds['x'] and bounds['x'] + bounds['width'] <= 390
            assert 0 <= bounds['y'] and bounds['y'] + bounds['height'] <= 844
            rail.get_by_role('button', name='缩略图视图', exact=True).click()
            expect(image).to_be_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
