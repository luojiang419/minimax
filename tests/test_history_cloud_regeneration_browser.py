"""隔离验收本地历史任务跨云引擎重新提交，不请求真实生成接口。"""
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_cloud_h3_browser import BRIDGE, Handler, sync_playwright  # noqa: E402

PROMPT = """subject_definitions: <Subject 1> is the person from <Picture 1>.
<Subject 2> is the environment from <Picture 2>.
summary: [reference generation] <Subject 1> walks in <Subject 2>.
retention_analysis: <Subject 1> (appears in [Shot 1]): fully_preserved - keep appearance.
<Subject 2> (appears in [Shot 1]): fully_preserved - keep the environment.
detailed_description: [Shot 1] The person walks as the camera tracks right.
overall_soundscape: Footsteps.
non_diegetic_music: N/A"""
IMAGE = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000b49444154789c636000020000050001a5f645400000000049454e44ae426082')


def test_history_cloud_regeneration():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    work = {'id': 'local-history-inline', 'status': 'done', 'created_at': 1,
            'mode': 'references', 'prompt': PROMPT, 'user_brief': '',
            'resolution': '0.3MP 16:9 - 736x416', 'duration': 6, 'steps': 20,
            'reference_images': ['history/person.png', 'history/scene.png'],
            'output': '/outputs/history.mp4', 'output_available': True}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            for engine, cold_cloud in [('compshare_h3', False), ('platform_h3', False), ('platform_h3', True)]:
                page = browser.new_page(viewport={'width': 1280, 'height': 820})
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                override = """<script>
const originalInvoke = window.__TAURI__.core.invoke;
window.__engine = INITIAL_ENGINE;
sessionStorage.setItem('minimax-platform-access', 'isolated-test-token');
sessionStorage.setItem('minimax-platform-user-id', 'isolated-user');
window.__TAURI__.core.invoke = async (command, args = {}) => {
  if (command === 'list_local_works') return {items:[HISTORY_WORK],total:1};
  if (command === 'platform_service_config') return {base_url:'https://isolated.invalid'};
  if (command === 'platform_http') {
    if (args.path === '/jobs' && args.method === 'POST') {
      window.__submitted = JSON.parse(args.body).payload;
      return {status:200,body:{id:'platform-history-123'}};
    }
    if (args.path === '/jobs') return {status:200,body:[]};
    if (args.path.startsWith('/jobs/')) return {status:200,body:{id:'platform-history-123',status:'queued'}};
    if (args.path === '/wallet') return {status:200,body:{available:850,reserved:0}};
    if (args.path === '/pricing') return {status:200,body:{rates_per_second:{'480P':1}}};
    return {status:200,body:{}};
  }
  return originalInvoke(command,args);
};
</script>""".replace('INITIAL_ENGINE', json.dumps(engine if cold_cloud else 'local')).replace('HISTORY_WORK', json.dumps(work))
                html = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
                page.route(f'http://127.0.0.1:{server.server_port}/', lambda route: route.fulfill(
                    body=html.replace('<head>', '<head>' + BRIDGE + override, 1), content_type='text/html'))

                def local_api(route):
                    url = route.request.url
                    if '/reference-input/' in url or '/reference-thumbnail' in url:
                        route.fulfill(body=IMAGE, content_type='image/png')
                    elif '/config' in url:
                        route.fulfill(json={'resolutions':[work['resolution']], 'acceleration_mode':'standard',
                                            'defaults':{'resolution':work['resolution'],'duration':6,'steps':20}})
                    elif '/jobs' in url or '/job-history' in url:
                        route.fulfill(json={'items':[work]})
                    else:
                        route.fulfill(json={})

                page.route('http://127.0.0.1:7860/api/**', local_api)
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.locator('.dock [data-target="workbench"]').click()
                if not cold_cloud:
                    page.wait_for_function("document.querySelector('.resolution-select').value.includes('736x416')")
                    if engine == 'platform_h3':
                        page.locator('[data-run-mode="cloud"]').click()
                    else:
                        page.locator('.dock [data-target="settings"]').click()
                        page.locator('[data-setting="generation"]').click()
                        page.locator('.performance-engine').select_option(engine)
                page.wait_for_function(f"window.__engine === '{engine}' && document.querySelector('.resolution-select').value.includes('|')")
                page.locator('.dock [data-target="workbench"]').click()
                page.locator('.task-menu-trigger').first.click()
                page.get_by_role('menuitem', name='重新编辑').click()
                page.wait_for_function("document.querySelector('.work-prompt').value.startsWith('subject_definitions:')")
                assert page.locator('.resolution-select').input_value() == '480P|16:9'
                assert page.locator('.duration-input').input_value() == '6'
                assert page.locator('.asset-summary').inner_text().find('图片 2/9') >= 0
                page.locator('.generate').click()
                page.wait_for_function('window.__submitted !== null')
                payload = page.evaluate('window.__submitted')
                assert payload['duration'] == 6
                assert payload['resolution'] == '480P' and payload['ratio'] == '16:9'
                assert payload['content'][0] == {'type':'text','text':PROMPT}
                assert len(payload['content']) == 3
                assert all(item['image_url']['url'].startswith('data:image/png;base64,') for item in payload['content'][1:])
                assert not errors, errors
                page.screenshot(path=str(ROOT / f'.tmp/history-cloud-regeneration-{engine}-{cold_cloud}.png'))
                page.close()
            browser.close()
    finally:
        server.shutdown()


if __name__ == '__main__':
    test_history_cloud_regeneration()
