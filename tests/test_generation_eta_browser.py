"""在正式三入口运行隔离 API 快照，检查刷新、倒计时和浮层布局。"""
import copy
import json
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from tests.test_cloud_h3_browser import BRIDGE
from playwright.sync_api import expect, sync_playwright

OUT = ROOT / '.tmp/sampling-eta-production'
PROFILE = '0.2MP 16:9 - 608x352'


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *_):
        pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith('/assets/'):
            self.path = '/web/' + path.removeprefix('/assets/')
        if path == '/desktop-workbench/src/index.html':
            html = (ROOT / path.lstrip('/')).read_text(encoding='utf-8')
            data = html.replace('<head>', '<head>' + BRIDGE.replace('window.__serviceRunning=false', 'window.__serviceRunning=true'), 1).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


def job_for(state):
    timing = {'stage':'sample', 'completed_steps':4, 'total_steps':8,
              'first_step_seconds':38, 'average_step_seconds':19,
              'estimated_completion_at':time.time()+120, 'tail_source':'reserve'}
    job = {'id':'0123456789abcdef0123456789abcdef', 'status':'running', 'created_at':time.time()-200,
           'started_at':time.time()-150, 'run_seconds':150, 'mode':'references', 'steps':8,
           'resolution':PROFILE, 'duration':4, 'prompt':'A person walks.', 'message':'H3当前阶段 4/8',
           'progress':50, 'sampling_timing':timing}
    if state == 'first':
        timing.update(completed_steps=0, total_steps=0, first_step_seconds=None, average_step_seconds=None, estimated_completion_at=None)
        job.update(message='H3正在处理节点 14', progress=0)
    elif state == 'one':
        timing.update(completed_steps=1, average_step_seconds=None, estimated_completion_at=time.time()+301)
        job.update(message='H3当前阶段 1/8', progress=13)
    elif state in ['decode', 'save']:
        timing.update(stage=state, completed_steps=8, estimated_completion_at=time.time()+30)
        job.update(message='H3正在处理节点 ' + ('10' if state == 'decode' else '92'), progress=0)
    elif state == 'overrun':
        timing['estimated_completion_at'] = time.time()-20
    elif state in ['error', 'canceled', 'queued']:
        job.update(status=state)
    return job


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    origin = f'http://127.0.0.1:{server.server_port}'
    current = [job_for('four')]

    def route_api(route):
        path = urlparse(route.request.url).path
        normal = copy.deepcopy(current[0])
        clone = {**normal, 'kind':'generate', 'phase':'h3', 'percent':normal['progress'],
                 'request':{'source_name':'参考视频.mp4', 'resolution':PROFILE, 'people':[], 'upscale':False}}
        if path == '/api/clone/config':
            result = {'resolutions':[PROFILE], 'settings':{'resolution':PROFILE,'steps':8,'upscale':False,'seed':''}, 'models':{}, 'depth_models':[]}
        elif path == '/api/clone/tasks':
            result = {'items':[clone], 'paused':False}
        elif path.startswith('/api/clone/tasks/'):
            result = clone
        elif path == '/api/config':
            result = {'resolutions':[PROFILE], 'defaults':{'resolution':PROFILE,'duration':4,'steps':8}, 'acceleration_mode':'standard'}
        elif path == '/api/status':
            result = {'ready':True,'h3_nodes':{'ok':True},'service_running':True}
        elif path in ['/api/jobs','/api/job-history']:
            result = {'items':[normal], 'total':1}
        elif path.startswith('/api/jobs/'):
            result = normal
        elif path.startswith('/api/works'):
            result = {'items':[], 'total':0, 'has_more':False}
        else:
            result = {}
        route.fulfill(json=result)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='msedge',headless=True)
            for entry in ['desktop','web','clone']:
                current[0] = job_for('four')
                page = browser.new_page(viewport={'width':1280,'height':850})
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.route('**/api/**', route_api)
                url = origin + {'desktop':'/desktop-workbench/src/index.html', 'web':'/web/index.html', 'clone':'/web/clone-center/index.html'}[entry]

                def select_task():
                    if entry == 'desktop':
                        page.locator('.dock [data-target=workbench]').click()
                        page.locator('.task-card.can-preview').first.click()
                    elif entry == 'clone':
                        page.locator('#queue .job.can-preview').first.click()
                    else:
                        # Web 原有跟随生成任务的入口：使用正式轮询，不绕过渲染函数。
                        page.evaluate('(id) => { followedJobId = id; startJobPolling(id); }', current[0]['id'])
                        page.evaluate('(data) => { showWaitingState(data); updateJobTimer(data); }', current[0])

                page.goto(url)
                select_task()
                eta = page.locator('.generation-eta')
                expect(eta).to_be_visible()
                expect(eta.locator('[data-eta-remaining]')).to_contain_text('2 分钟')
                page.reload()
                select_task()
                expect(eta.locator('[data-eta-remaining]')).to_contain_text('2 分钟')
                for state, text in [('first','正在估算'),('one','5 分钟'),('four','2 分钟'),('decode','30 秒'),('save','30 秒'),('overrun','用时比预期稍长')]:
                    current[0] = job_for(state)
                    if entry == 'desktop':
                        page.locator('.refresh-tasks').click()
                    if entry == 'web':
                        page.evaluate('(data) => showWaitingState(data)', current[0])
                    try:
                        expect(eta.locator('[data-eta-remaining]')).to_contain_text(text, timeout=20000)
                    except AssertionError:
                        print(json.dumps({'entry':entry,'state':state,'errors':errors,'status':page.locator('.preflight-state').all_text_contents(),'commands':page.evaluate('window.__commands || []')},ensure_ascii=False))
                        page.screenshot(path=str(OUT/f'{entry}-failure.png'), full_page=True)
                        raise
                    assert '生成完成' not in eta.inner_text()
                    if entry in ['desktop','clone']:
                        active_stage = page.locator('.preview-generation-stages .is-active' if entry == 'desktop' else '.pipeline .is-active')
                        expect(active_stage).to_have_count(1)
                        expect(active_stage).to_contain_text('解码保存' if entry == 'desktop' and state in ['decode','save'] else '视频生成')
                current[0] = job_for('four')
                if entry == 'desktop':
                    page.locator('.refresh-tasks').click()
                if entry == 'web':
                    page.evaluate('(data) => showWaitingState(data)', current[0])
                expect(eta.locator('[data-eta-remaining]')).to_contain_text('2 分钟',timeout=12000)
                if entry == 'web':
                    expect(page.locator('#generationPhaseText')).to_contain_text('生成视频')
                page.screenshot(path=str(OUT/f'{entry}-desktop.png'),full_page=True)
                if entry in ['desktop','clone']:
                    popup = page.locator('.preview-copy' if entry == 'desktop' else '.processing')
                    assert 'H3' not in popup.inner_text(), popup.inner_text()
                    assert popup.inner_text().count('预计') == 1, popup.inner_text()
                    assert '当前阶段 4/8' in popup.inner_text(), popup.inner_text()
                    expect(popup.locator('[data-pipeline-step="2"]')).to_have_attribute('aria-current','step')
                    remaining_box = eta.locator('[data-eta-remaining]').bounding_box()
                    clock_box = eta.locator('[data-eta-clock]').bounding_box()
                    assert abs(remaining_box['y'] - clock_box['y']) < 5
                    popup.screenshot(path=str(OUT/f'{entry}-progress.png'))
                for width in ([1280,1000,560] if entry == 'desktop' else [736,390,320]):
                    page.set_viewport_size({'width':width,'height':950})
                    if entry == 'clone' and width <= 700:
                        page.locator('[data-clone-mobile-target=workspace]').click()
                        page.wait_for_timeout(1200)
                    if entry == 'web' and width <= 760:
                        page.locator('[data-mobile-target=output]').click()
                    page.wait_for_timeout(150)
                    if entry == 'desktop':
                        eta.scroll_into_view_if_needed()
                    box = eta.bounding_box()
                    assert box and box['x'] >= -1 and box['x']+box['width'] <= width+1, (entry,width,box)
                    for child in eta.locator('[data-eta-remaining], [data-eta-clock], [data-eta-evidence]').all():
                        if not child.is_visible():
                            continue
                        child_box = child.bounding_box()
                        assert child_box and child_box['x'] >= box['x']-1 and child_box['x']+child_box['width'] <= box['x']+box['width']+1, (entry,width,child_box)
                page.screenshot(path=str(OUT/f'{entry}-compact.png'),full_page=True)
                if entry == 'desktop':
                    page.set_viewport_size({'width':1280,'height':850})
                for state in ['canceled','error']:
                    current[0] = job_for(state)
                    if entry == 'desktop':
                        page.locator('.refresh-tasks').click()
                    if entry == 'web':
                        page.evaluate('(data) => showWaitingState(data)', current[0])
                    if entry == 'clone':
                        expect(page.locator('.processing')).to_be_hidden(timeout=12000)
                    else:
                        expect(eta).to_be_hidden(timeout=12000)
                assert not errors, (entry,errors)
                page.close()
                print(f'{entry}: 首步、滚动修正、刷新、解码、保存、超时、取消/失败及布局通过')
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()
