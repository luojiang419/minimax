"""桌面队列按助手类型调度：本地助手不在本机生成期间优化；算力节点模式由空闲节点上的助手优化。"""
import json
import mimetypes
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from tests.test_cloud_h3_browser import BRIDGE

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'http://tauri.localhost'
NODES = ['https://node-one.example:8443', 'https://node-two.example:8443']
LOCAL = 'http://127.0.0.1:7860'
PROVIDERS = [{'id': 'local-assistant', 'name': '本地助手', 'baseUrl': 'local://assistant', 'defaultModel': 'qwen', 'enabled': True}]


def extension(providers):
    return '''<script>
localStorage.setItem('minimax-assistant-providers', %s);
const fixtureInvoke=window.__TAURI__.core.invoke;
window.__TAURI__.event={listen:async()=>()=>{}};
window.__serviceRunning=true;
window.__TAURI__.core.invoke=async(command,args={})=>{
  if(command==='set_compute_nodes'){localStorage.setItem('fixture-native-nodes',JSON.stringify(args.nodes));return {...await fixtureInvoke('get_panel_settings'),compute_nodes:args.nodes};}
  if(command==='get_panel_settings'||command==='set_generation_engine'){
    const result=await fixtureInvoke(command,args);
    if(command==='set_generation_engine'){localStorage.setItem('fixture-node-mode',String(args.nodeEnabled));if(args.nodeAddress)localStorage.setItem('fixture-primary',args.nodeAddress);}
    return {...result,compute_nodes:JSON.parse(localStorage.getItem('fixture-native-nodes')||'[]'),compute_nodes_configured:localStorage.getItem('fixture-native-nodes')!=null,compute_node_enabled:localStorage.getItem('fixture-node-mode')==='true',compute_node_address:localStorage.getItem('fixture-primary')||'',preflight_enabled:false};
  }
  if(command==='get_assistant_settings')return {enabled:true};
  if(command==='get_assistant_providers')return {providers:%s};
  if(command==='unprotect_assistant_key')return 'fixture-key';
  if(command==='optimize_assistant_prompt'){
    window.__api=window.__api||{calls:[],active:0,peak:0};const api=window.__api;
    api.calls.push(args.request.prompt);api.active++;api.peak=Math.max(api.peak,api.active);
    await new Promise(resolve=>setTimeout(resolve,1500));api.active--;
    return {prompt:'API '+args.request.prompt,plan:{}};
  }
  if(command==='service_status')return {running:true,web_url:'%s'};
  if(command==='service_endpoint')return {running:true,web_url:'%s'};
  return fixtureInvoke(command,args);
};
</script>''' % (json.dumps(json.dumps(providers)), json.dumps(providers), LOCAL, LOCAL)


class Fixture:
    def __init__(self):
        self.jobs = {base: [] for base in [*NODES, LOCAL]}
        self.running = {base: 0 for base in [*NODES, LOCAL]}
        self.optimized, self.uploads, self.errors = [], [], []

    def handle(self, route):
        u = urlsplit(route.request.url)
        base = u.scheme + '://' + u.netloc
        headers = {'Access-Control-Allow-Origin': ORIGIN, 'Access-Control-Allow-Headers': '*', 'Access-Control-Allow-Methods': '*'}
        if route.request.method == 'OPTIONS':
            return route.fulfill(status=204, headers=headers)
        active = [job for job in self.jobs[base] if job['status'] in {'queued', 'running'}]
        if u.path == '/api/node-info':
            data = {'api': 'minimax-compute-node', 'version': 1}
        elif u.path == '/api/status':
            data = {'ready': True, 'queue': {'running_count': self.running[base], 'queued_count': len(active)},
                    'h3_nodes': {'ok': True}, 'backend': {'ready': True}, 'backend_start': {'state': 'ready'}}
        elif u.path == '/api/config':
            data = {'resolutions': ['0.2MP 16:9 - 608x352'], 'defaults': {'resolution': '0.2MP 16:9 - 608x352', 'duration': 2, 'steps': 4}, 'acceleration_mode': 'standard'}
        elif u.path == '/api/jobs':
            data = {'items': active + ([{'id': 'busy', 'status': 'running'}] if self.running[base] else [])}
        elif u.path == '/api/job-history':
            data = {'items': self.jobs[base], 'total': len(self.jobs[base])}
        elif u.path == '/api/workbench/command/optimize_server_prompt':
            request = json.loads(route.request.post_data)['request']
            self.optimized.append((base, request['prompt'], request.get('providerId')))
            data = {'prompt': f'{base} optimized {request["prompt"]}', 'plan': {'source': base}, 'optimizer': {'source': 'assistant'}}
        elif u.path == '/api/generate-upload':
            content = route.request.post_data_buffer.decode('utf-8', errors='replace')
            def field(name):
                return re.search(rf'name="{name}"\r\n\r\n([^\r]*)', content)[1]
            job = {'id': field('request_id'), 'status': 'queued', 'mode': 'keyframes', 'prompt': field('prompt'), 'created_at': time.time(),
                   'duration': 2, 'steps': 4, 'resolution': '0.2MP 16:9 - 608x352'}
            self.jobs[base].append(job)
            self.uploads.append((base, field('prompt'), field('assistant_prepared')))
            data = job
        elif u.path == '/api/workflows':
            data = {'workflows': [], 'defaults': {'视频': '', '图片': ''}}
        elif u.path == '/api/image-studio/images':
            data = {'images': []}
        elif u.path == '/api/image-studio/jobs':
            data = {'jobs': []}
        elif u.path == '/api/job-stats':
            data = {'completed': 0}
        elif u.path == '/api/preflight':
            data = {'level': 'safe', 'reasons': []}
        elif '/jobs/' in u.path:
            data = next((job for job in self.jobs[base] if job['id'] == u.path.rsplit('/', 1)[-1]), {})
        else:
            data = {'items': []}
        route.fulfill(json=data, headers=headers)

    def finish(self, base):
        for job in self.jobs[base]:
            job['status'] = 'done'
        self.running[base] = 0


def open_workbench(p, fixture, providers=PROVIDERS):
    browser = p.chromium.launch(channel='chrome', headless=True)
    page = browser.new_page(viewport={'width': 1280, 'height': 860})
    page.on('pageerror', lambda error: fixture.errors.append(str(error)))
    page.on('dialog', lambda dialog: dialog.dismiss())

    def static(route):
        path = urlsplit(route.request.url).path.lstrip('/') or 'index.html'
        file = ROOT / 'desktop-workbench/src' / path
        if not file.is_file():
            return route.fulfill(status=404, body='missing')
        data = file.read_bytes()
        if path == 'index.html':
            data = data.decode('utf-8').replace('<head>', '<head>' + BRIDGE + extension(providers), 1).encode()
        route.fulfill(body=data, content_type=mimetypes.guess_type(path)[0] or 'application/octet-stream')

    page.route(ORIGIN + '/**', static)
    for base in [*NODES, LOCAL]:
        page.route(base + '/**', fixture.handle)
    page.goto(ORIGIN + '/', wait_until='domcontentloaded')
    return browser, page


def submit(page, text):
    page.locator('[data-page="workbench"] .reference-editor').first.fill(text)
    page.locator('.duration-input').fill('2')
    page.locator('.steps-input').fill('4')
    page.locator('.generate').click()


def wait_until(page, condition, seconds=15):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        page.wait_for_timeout(100)
    assert condition()


def test_node_mode_uses_idle_node_assistant_and_waits_for_free_node():
    fixture = Fixture()
    fixture.running[NODES[0]] = 1
    with sync_playwright() as p:
        browser, page = open_workbench(p, fixture)
        page.locator('[data-run-mode="node"]').first.click()
        dialog = page.locator('.compute-node-dialog')
        dialog.get_by_role('textbox', name='算力节点地址', exact=True).fill('\n'.join(NODES))
        dialog.get_by_role('button', name='添加', exact=True).click()
        expect(dialog.locator('.compute-pool-health').first).to_have_text('在线', timeout=15000)
        dialog.get_by_role('button', name='连接并使用', exact=True).click()
        expect(dialog).not_to_be_visible(timeout=20000)
        page.locator('.dock [data-target="workbench"]').click()
        submit(page, '小木船 一')
        wait_until(page, lambda: len(fixture.uploads) == 1)
        # 节点一正在生成：分配给空闲的节点二，由节点二上的助手优化后直接提交。
        assert fixture.optimized == [(NODES[1], '小木船 一', None)]
        assert fixture.uploads == [(NODES[1], f'{NODES[1]} optimized 小木船 一', 'true')]
        submit(page, '小木船 二')
        page.wait_for_timeout(4000)
        # 两台节点都在忙：任务留在本机队列等待，不在忙碌节点上优化，也不调用本机助手。
        assert len(fixture.uploads) == 1 and len(fixture.optimized) == 1
        expect(page.get_by_text('等待空闲资源').first).to_be_visible(timeout=5000)
        fixture.finish(NODES[0])
        wait_until(page, lambda: len(fixture.uploads) == 2, seconds=20)
        assert fixture.optimized[1] == (NODES[0], '小木船 二', None)
        assert fixture.uploads[1] == (NODES[0], f'{NODES[0]} optimized 小木船 二', 'true')
        assert not fixture.errors, fixture.errors
        browser.close()


def test_local_assistant_waits_for_previous_local_generation():
    fixture = Fixture()
    fixture.running[LOCAL] = 1
    with sync_playwright() as p:
        browser, page = open_workbench(p, fixture)
        page.locator('.dock [data-target="workbench"]').click()
        submit(page, '湖面 一')
        page.wait_for_timeout(3000)
        # 本机仍在生成上一条：不开始本地助手优化。
        assert fixture.optimized == [] and fixture.uploads == []
        fixture.finish(LOCAL)
        wait_until(page, lambda: len(fixture.uploads) == 1, seconds=20)
        assert [row[0] for row in fixture.optimized] == [LOCAL]
        submit(page, '湖面 二')
        page.wait_for_timeout(3000)
        # 第一条已提交并在本机排队：第二条等它生成完毕再优化。
        assert len(fixture.optimized) == 1
        fixture.finish(LOCAL)
        wait_until(page, lambda: len(fixture.uploads) == 2, seconds=20)
        assert len(fixture.optimized) == 2 and fixture.uploads[1][2] == 'true'
        assert not fixture.errors, fixture.errors
        browser.close()


def test_api_assistant_prepares_tasks_concurrently_while_local_gpu_generates():
    fixture = Fixture()
    fixture.running[LOCAL] = 1
    api = [{'id': 'api', 'name': 'API 助手', 'baseUrl': 'https://api.example/v1', 'defaultModel': 'gpt',
            'apiType': 'OpenAI Chat Completions API', 'encryptedKey': 'sealed', 'enabled': True}]
    with sync_playwright() as p:
        browser, page = open_workbench(p, fixture, api)
        page.locator('.dock [data-target="workbench"]').click()
        for index in range(3):
            submit(page, f'雨夜 {index}')
            page.wait_for_timeout(150)
        wait_until(page, lambda: len(fixture.uploads) == 3, seconds=20)
        state = page.evaluate('window.__api')
        # API 不占本机 GPU：本机生成期间仍并发准备，按添加顺序进入本机生成队列，不再重复优化。
        assert sorted(state['calls']) == ['雨夜 0', '雨夜 1', '雨夜 2'] and state['peak'] >= 2
        assert [row[1:] for row in fixture.uploads] == [(f'API 雨夜 {index}', 'true') for index in range(3)]
        assert fixture.optimized == []
        assert not fixture.errors, fixture.errors
        browser.close()