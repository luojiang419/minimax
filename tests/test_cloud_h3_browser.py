"""无本地服务时的桌面云端生成浏览器验收。"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright

BRIDGE = """<script>
window.__engine = 'local'; window.__referenceType='source'; window.__submitted = null; window.__cloudDone = false; window.__upscaled = false; window.__upscaleSource = null; window.__serviceRunning=false; window.__commands=[]; window.__downloadUrls=[]; window.__downloadBytes=0;
window.__TAURI__ = {core:{invoke:async (command,args={}) => {
  window.__commands.push(command);
  if (command === 'get_panel_settings' || command === 'set_generation_engine' || command === 'set_cloud_clone_reference_type') {
    if (command === 'set_generation_engine') window.__engine=args.engine;
    if (command === 'set_cloud_clone_reference_type') window.__referenceType=args.referenceType;
    return {generation_engine:window.__engine,cloud_clone_reference_type:window.__referenceType,acceleration_mode:'standard',default_steps:12,preflight_enabled:true,vram_reserve_gb:2,nsfw_profile:'aftermidnight'};
  }
  if (command === 'companion_integration') return {providers:[],videoStudio:false,audio:false};
  if (command === 'cloud_h3_identity') return {scope:'fixture-personal-key'};
  if (command === 'cloud_h3_configured') return false;
  if (command === 'cloud_h3_save_key') return true;
  if (command === 'cloud_h3_balance') return {available_points:850,reserved_points:100,total_points:950};
  if (command === 'cloud_h3_submit') { window.__submitted=args.payload; return {task_id:'cloud-123'}; }
  if (command === 'cloud_h3_task') return {task:{id:args.taskId,status:window.__cloudDone ? 'succeeded' : 'moderating',estimated_remaining_seconds:window.__cloudDone ? 0 : 60,content:window.__cloudDone ? {url:'https://example.com/original.mp4'} : {}}};
  if (command === 'cloud_h3_download') {
    window.__downloadUrls.push(args.url);
    if (args.url.endsWith('/direct-upstream-video.mp4')) {
      const response=await fetch(args.url);
      if (!response.ok) throw new Error('模拟上游视频下载失败');
      const bytes=new Uint8Array(await response.arrayBuffer());
      if (new TextDecoder().decode(bytes.slice(4,8))!=='ftyp') throw new Error('模拟上游视频格式错误');
      window.__downloadBytes=bytes.byteLength;
    }
    return 'C:/test/outputs/web/优云H3-000001-LWai-20260923-220001.mp4';
  }
  if (command === 'aux_runtime_available') return true;
  if (command === 'service_runtime_available') return true;
  if (command === 'get_upscale_settings') return {settings:{engine:'realesrgan',topaz_path:'',topaz_model:'prob-4'},topaz:{ready:false,error:'未安装'},models:[],starlight:{message:'未检测到星光 2.6'}};
  if (command === 'upscale_video') { window.__upscaled=true; window.__upscaleSource=args.sourceFilename; const name=args.sourceFilename.replace(/\\.mp4$/,'-2x.mp4'); return {path:'C:/test/outputs/web/'+name,output:'/outputs/'+name,name}; }
  if (command === 'start_aux_service') {window.__serviceRunning=true; return {status:{running:true,message:'辅助 API 已启动'}};}
  if (command === 'service_status') return {running:window.__serviceRunning,message:window.__serviceRunning ? '辅助 API 已启动' : '本地服务未运行'};
  if (command === 'service_endpoint') return {running:window.__serviceRunning,web_url:location.origin};
  if (command === 'lan_client_state') return {native_client:false};
  if (command === 'lan_client_endpoint') return window.__TAURI__.core.invoke('service_endpoint');
  if (command === 'list_local_works') {
    const items = window.__cloudDone ? [{id:'cloud-123',cloud:true,filename:'优云H3-000001-LWai-20260923-220001.mp4',output:'/outputs/优云H3-000001-LWai-20260923-220001.mp4',localPath:'C:/test/outputs/web/优云H3-000001-LWai-20260923-220001.mp4',created_at:1},
      ...(window.__upscaled ? [{id:'cloud-123:2x',cloud:true,isUpscaleVariant:true,sourceId:'cloud-123',filename:'优云H3-000001-LWai-20260923-220001-2x.mp4',output:'/outputs/优云H3-000001-LWai-20260923-220001-2x.mp4',localPath:'C:/test/outputs/web/优云H3-000001-LWai-20260923-220001-2x.mp4',created_at:2}] : [])] : [];
    return {items,total:items.length};
  }
  return {};
}}};
</script>"""


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'desktop-workbench/src'), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path in ('/', '/index.html'):
            html = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
            data = html.replace('<head>', '<head>' + BRIDGE, 1).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def test_cloud_without_local_service():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1280, 'height': 820})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}')
            page.locator('.dock [data-target="settings"]').click()
            page.locator('[data-setting="performance"]').click()
            reference = page.locator('.performance-cloud-clone-reference')
            assert reference.is_enabled()
            reference.select_option('depth')
            page.wait_for_function("window.__referenceType === 'depth' && window.__engine === 'local'")
            reference.select_option('source')
            page.wait_for_function("window.__referenceType === 'source'")
            page.locator('[data-setting="engine"]').click()
            assert page.locator('[data-setting-pane="engine"] .performance-engine').is_visible()
            assert page.locator('[data-setting-pane="engine"] .compute-node-address').is_visible()
            assert page.locator('[data-setting-pane="engine"] .cloud-h3-key').is_visible()
            assert page.locator('[data-setting-pane="assistant"] .cloud-h3-key').count() == 0
            page.locator('[data-setting="assistant"]').click()
            assert page.locator('[data-setting-pane="assistant"] .provider-card').is_visible()
            assert page.locator('.compute-node-address').is_hidden()
            page.locator('[data-setting="engine"]').click()
            page.locator('.cloud-h3-key').fill('sk-ml-test-key')
            page.locator('.cloud-h3-save').click()
            page.wait_for_function("document.querySelector('.cloud-h3-state').textContent.includes('850')")
            (ROOT / '.tmp').mkdir(exist_ok=True)
            page.screenshot(path=str(ROOT / '.tmp/generation-engine-settings.png'))
            assert page.locator('.cloud-points').is_hidden()
            page.locator('.performance-engine').select_option('compshare_h3')
            page.locator('[data-setting="performance"]').click()
            assert page.locator('.performance-cloud-clone-reference').is_enabled()
            assert page.locator('.performance-cloud-clone-reference').input_value() == 'source'
            page.locator('.performance-cloud-clone-reference').select_option('depth')
            page.wait_for_function("window.__referenceType==='depth'")
            page.wait_for_function("document.querySelector('.cloud-h3-state').textContent.includes('850')")
            assert page.locator('.steps-input').is_disabled()
            assert page.locator('.seed-input').is_disabled()
            assert page.locator('.resolution-select option').count() == 30
            assert page.locator('.resolution-select').is_enabled()
            assert page.locator('.duration-input').is_enabled()
            assert page.locator('.cloud-points').is_hidden()
            output = ROOT / '.tmp/cloud-h3-settings.png'
            output.parent.mkdir(exist_ok=True)
            page.screenshot(path=str(output))
            page.locator('.dock [data-target="workbench"]').click()
            page.wait_for_function("!document.querySelector('.cloud-points').hidden && document.querySelector('.cloud-points').textContent.includes('850')")
            page.locator('.aspect-select').select_option('3:4')
            page.locator('.resolution-size-select').select_option('2K|3:4')
            page.locator('.duration-input').fill('7')
            prompt = 'integrated_multimodal_description:\n[Shot 1] A cat runs along the beach.\noverall_soundscape:\nWaves and footsteps.\nnon_diegetic_music:\nN/A'
            page.locator('.reference-editor').fill(prompt)
            page.locator('.generate').click()
            page.wait_for_function('window.__submitted !== null')
            payload = page.evaluate('window.__submitted')
            assert payload['model'] == 'MiniMax-H3'
            assert payload['resolution'] == '2K'
            assert payload['duration'] == 7
            assert payload['ratio'] == '3:4'
            assert payload['content'] == [{'type': 'text', 'text': prompt}]
            page.wait_for_function("document.querySelector('.task-list').textContent.includes('cloud-12')")
            page.wait_for_function("document.querySelector('.task-list').textContent.includes('生成中')")
            page.locator('.task-card').first.click()
            assert page.locator('.preview').get_attribute('class').find('is-loading') >= 0
            page.evaluate('window.__cloudDone = true')
            page.locator('.refresh-tasks').click()
            page.wait_for_function("document.querySelector('.task-variants')?.textContent.includes('原片')")
            page.wait_for_function("document.querySelector('.task-list').innerText.includes('优云H3-000001-LWai-20260923-220001.mp4')")
            assert '优云H3-000001-LWai-20260923-220001.mp4' in page.locator('.task-list').inner_text()
            page.locator('.task-variants button').filter(has_text='生成超分').click()
            page.wait_for_function("window.__upscaled && document.querySelector('.task-variants')?.textContent.includes('2× 超分')")
            page.locator('.dock [data-target="works"]').click()
            page.wait_for_function("document.querySelectorAll('.works-grid .work-card').length === 2")
            page.locator('.dock [data-target="clone"]').click()
            page.wait_for_function("window.__commands.includes('start_aux_service')")
            clone_points = page.frame_locator('.clone-center-frame').locator('#cloudPoints')
            clone_points.wait_for(state='visible')
            clone_parameters = page.frame_locator('.clone-center-frame').locator('#parametersToggle')
            assert clone_parameters.is_enabled()
            clone_parameters.click()
            assert page.frame_locator('.clone-center-frame').locator('#cloudResolution').is_visible()
            assert page.frame_locator('.clone-center-frame').locator('#cloudRatio').is_visible()
            assert page.frame_locator('.clone-center-frame').locator('#cloudDuration').is_visible()
            assert clone_points.inner_text() == '积分 850'
            clone_heading = page.frame_locator('.clone-center-frame').locator('.pagehead h1')
            assert clone_points.bounding_box()['x'] > clone_heading.bounding_box()['x']
            page.locator('.dock [data-target="settings"]').click()
            page.locator('[data-setting="performance"]').click()
            assert page.evaluate("window.__serviceRunning && window.__engine === 'compshare_h3'")
            page.locator('.performance-cloud-clone-reference').select_option('source')
            page.wait_for_function("window.__referenceType === 'source'")
            page.evaluate("new Promise(resolve => setTimeout(resolve, 0))")
            assert page.locator('.performance-settings-state').inner_text() == '云端模式 · 本地推理参数已停用'
            page.locator('[data-setting="engine"]').click()
            page.locator('.performance-engine').select_option('local')
            assert clone_points.is_hidden()
            assert 'request_comfy_start' not in page.evaluate('window.__commands')
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()


def test_clone_context_menu_generates_missing_upscale():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    source_name = '本地H3-000001-LWai-20260924-120000.mp4'
    task = {
        'id': 'local-clone-001', 'kind': 'generate', 'status': 'done', 'created_at': 1790181293,
        'request': {'source_name': '参考视频.mp4', 'people': [{}], 'upscale': False},
        'result': {'video': f'/outputs/{source_name}', 'original_video': f'/outputs/{source_name}'},
    }
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1280, 'height': 820})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def clone_api(route):
                url = route.request.url
                if '/config' in url:
                    route.fulfill(json={
                        'resolutions': ['0.2MP 16:9 - 608x352'],
                        'settings': {'depth_mode': 'portrait', 'depth_model': 'small',
                                     'resolution': '0.2MP 16:9 - 608x352', 'upscale': False,
                                     'steps': 12, 'seed': ''},
                        'models': {}, 'depth_models': [],
                    })
                elif '/tasks/local-clone-001' in url:
                    route.fulfill(json=task)
                else:
                    route.fulfill(json={'items': [task], 'paused': False})

            page.route('http://127.0.0.1:7860/api/clone/**', clone_api)
            page.goto(f'http://127.0.0.1:{server.server_port}')
            page.locator('.dock [data-target="clone"]').click()
            frame = page.frame_locator('.clone-center-frame')
            frame.locator('.job-menu-trigger').click()
            frame.get_by_role('menuitem', name='生成超分视频').click()
            page.wait_for_function(f"window.__upscaleSource === '{source_name}'")
            frame.locator('.job-variants button').filter(has_text='2× 超分').wait_for()
            frame.locator('.job-menu-trigger').click()
            assert frame.get_by_role('menuitem', name='下载超分视频').is_visible()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()


if __name__ == '__main__':
    test_cloud_without_local_service()
