"""旧超分历史与原片/超分菜单定位回归；全部使用隔离页面和模拟原生调用。"""
import json
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest

from tests.test_cloud_h3_browser import Handler, ROOT, sync_playwright
from playwright.sync_api import expect


@pytest.mark.parametrize('online', [True, False])
def test_old_upscale_history_and_selected_version_path(online):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    filename = '本地H3-385-LWai-20261125-205225.mp4'
    upscaled = filename.replace('.mp4', '-dlss5-4x.mp4')
    original = {'id': 'original', 'status': 'done', 'created_at': 100, 'mode': 'references',
                'output': '/outputs/' + filename, 'prompt': '测试生成提示词',
                'resolution': '0.41472MP 16:9 - 864x480', 'duration': 4.533333, 'steps': 35,
                'elapsed_seconds': 216}
    phantom = {'id': 'file:' + upscaled, 'status': 'done', 'created_at': 200,
               'output': '/outputs/' + upscaled, 'duration': 0, 'steps': 0}
    pending = {'id': 'pending', 'status': 'queued', 'created_at': 300, 'steps': 20}
    rows = [pending, phantom, original]
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            errors, dialogs = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.accept()))
            page.route('**/api/**', lambda route: route.fulfill(json={'items': [], 'total': 0}))
            page.route('**/api/jobs', lambda route: route.fulfill(json={'items': [pending]}))
            page.route('**/api/job-history?**', lambda route: route.fulfill(json={'items': rows, 'total': 3}))
            page.route(f'http://127.0.0.1:{server.server_port}/', lambda route: route.fulfill(
                response=(response := route.fetch()), body=response.text().replace('</head>', '''
                <script>
                const fixtureInvoke = window.__TAURI__.core.invoke;
                window.__fixtureOnline = ONLINE;
                window.__openedPaths = [];
                window.__TAURI__.core.invoke = async (command,args) => {
                  if(command === 'service_status') return {running:window.__fixtureOnline,web_url:location.origin};
                  if(command === 'list_local_works') return {items:ROWS.filter(row=>row.output),total:2};
                  if(command === 'open_work_video_path') {window.__openedPaths.push(args.sourceFilename);return;}
                  return fixtureInvoke(command,args);
                };
                localStorage.setItem('minimax-upscale-records',JSON.stringify([{
                  sourceId:'original',status:'done',name:UPSCALED,output:'/outputs/'+UPSCALED,
                  path:'C:/fixture/'+UPSCALED
                }]));
                </script></head>'''.replace('ONLINE', json.dumps(online))
                .replace('ROWS', json.dumps(rows)).replace('UPSCALED', json.dumps(upscaled)), 1)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="workbench"]').click()
            card = page.locator('.task-card[data-job-id="original"]')
            expect(card).to_be_visible()
            grid = card.locator('.task-spec-grid')
            expect(grid.locator('dd')).to_have_text(['864×480', '16:9', '4.5 秒', '35', '多参考', '0.4 MP'])
            expect(card.locator('.task-heading .task-status')).to_have_text('已完成')
            expect(card.locator('.task-heading .task-elapsed')).to_have_text('耗时 3 分 36 秒')
            assert grid.locator('> div').evaluate_all("""cells => cells.every((cell, i) => {
                const [label, value] = [...cell.children].map(node => node.getBoundingClientRect());
                return label.top === value.top && value.right <= cell.getBoundingClientRect().right &&
                    (i % 2 === 0 || cell.offsetTop === cells[i - 1].offsetTop);
            })""")
            if online:
                expect(page.locator('.task-card[data-job-id="pending"] .task-elapsed')).to_be_hidden()
            expect(page.locator('.task-card')).to_have_count(2 if online else 1)
            expect(page.locator('.task-card[data-job-id^="file:"]')).to_have_count(0)
            card.locator('.task-menu-trigger').click()
            if online:
                screenshot = ROOT / '.tmp/video-task-history-path/task-menu.png'
                screenshot.parent.mkdir(parents=True, exist_ok=True)
                expect(page.get_by_role('menuitem', name='打开路径', exact=True)).to_be_visible()
                page.screenshot(path=str(screenshot), animations='disabled')
            page.get_by_role('menuitem', name='打开路径', exact=True).click()
            page.wait_for_function('window.__openedPaths.length === 1')
            assert page.evaluate('window.__openedPaths') == [filename]
            card.get_by_role('button', name='DLSS 5 4× 超分', exact=True).click()
            card.locator('.task-menu-trigger').click()
            page.get_by_role('menuitem', name='打开路径', exact=True).click()
            page.wait_for_function('window.__openedPaths.length === 2')
            assert page.evaluate('window.__openedPaths') == [filename, upscaled]
            if online:
                page.locator('.task-card[data-job-id="pending"] .task-menu-trigger').click()
                expect(page.get_by_role('menuitem', name='打开路径', exact=True)).to_be_disabled()
            assert not errors and not dialogs, (errors, dialogs)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_completed_lan_card_uses_work_id_for_thumbnail():
    from io import BytesIO
    from urllib.parse import quote, urlsplit
    from PIL import Image

    old_name = '本地H3-385-LWai-20261125-205225.mp4'
    work_id = '0a1b2c3d4e5f1234567890abcdef1234'
    task_id = '9b1c2d3e4f5a1234567890abcdef5678'
    lan_thumbnail = f'/api/lan/works/{work_id}/thumbnail'
    normal_thumbnail = '/api/work-thumbnail/' + quote(old_name)
    rows = [
        {'id': task_id, 'lan': True, 'status': 'done', 'created_at': 200, 'device_name': 'DESKTOP-SBO76PS',
         'user_name': 'Administrator', 'output': f'/api/lan/works/{work_id}/file', 'acceleration_mode': 'sage_attention'},
        {'id': 'prepare-canceled', 'lan': True, 'status': 'canceled', 'created_at': 250, 'device_name': '主机'},
        {'id': 'old-video', 'status': 'done', 'created_at': 100, 'output': '/outputs/' + quote(old_name)},
    ]
    thumbnail = BytesIO()
    Image.new('RGB', (96, 64), '#65988a').save(thumbnail, 'JPEG')
    requests = []
    def api(route):
        path = urlsplit(route.request.url).path
        if path == '/api/job-history/failed' and route.request.method == 'DELETE':
            rows[:] = [row for row in rows if row['id'] != 'prepare-canceled']
            route.fulfill(json={'deleted_ids': ['prepare-canceled'], 'deleted_count': 1})
        elif path == '/api/job-history':
            route.fulfill(json={'items': rows, 'total': len(rows)})
        elif path.endswith('/thumbnail') or '/api/work-thumbnail/' in path:
            requests.append(path)
            if path in {lan_thumbnail, normal_thumbnail}:
                route.fulfill(body=thumbnail.getvalue(), content_type='image/jpeg')
            else:
                route.fulfill(status=404)
        else:
            route.fulfill(json={'items': [], 'total': 0})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            page.route('**/api/**', api)
            page.route(f'http://127.0.0.1:{server.server_port}/', lambda route: route.fulfill(
                response=(response := route.fetch()),
                body=response.text().replace('</head>', '<script>window.__serviceRunning=true;</script></head>', 1)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('.dock [data-target="workbench"]').click()
            for identifier in (task_id, 'old-video'):
                card = page.locator(f'.task-card[data-job-id="{identifier}"]')
                expect(card).to_be_visible()
                expect(card.locator('.task-thumbnail img')).to_have_js_property('naturalWidth', 96)
                expect(card.locator('.task-thumbnail')).not_to_contain_text('点击查看')
            assert lan_thumbnail in requests and normal_thumbnail in requests
            assert f'/api/lan/works/{task_id}/thumbnail' not in requests
            expect(page.locator(f'.task-card[data-job-id="{task_id}"]')).to_contain_text('SageAttention')
            canceled = page.locator('.task-card[data-job-id="prepare-canceled"]')
            expect(canceled.locator('strong')).to_have_text('已取消 · 主机')
            page.locator('.clear-failed-tasks').click()
            expect(page.locator('.task-cleanup-status')).to_contain_text('已清理 1 条异常任务')
            expect(canceled).to_have_count(0)
            expect(page.locator(f'.task-card[data-job-id="{task_id}"]')).to_be_visible()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize('server_role,delete_while_running', [(True, True), (False, False)])
def test_lan_manual_upscale_resumes_after_reload(server_role, delete_while_running):
    from urllib.parse import urlsplit

    work_id = 'a123456789abcdef123456789abcdef'
    upscale_id = 'upscale-fixture'
    work_path = f'/api/lan/works/{work_id}'
    filename = 'H3-20261201-000001-001.mp4'
    job = {'id': 'source-task', 'status': 'done', 'lan': True, 'name': filename, 'device_name': '算力设备',
           'output': work_path + '/file', 'created_at': 100}
    starts, polls, deletes, alerts = [], [], [], []
    stage = {'status': 'queued'}
    def api(route):
        url = urlsplit(route.request.url)
        path, method = url.path, route.request.method
        if path == '/api/lan/local/state':
            return route.fulfill(json={'server_enabled': server_role, 'compute_enabled': True})
        if path == '/api/status':
            return route.fulfill(json={'ready':True,'backend':{'ready':True},'queue':{'running_count':0,'queued_count':0}})
        if path == '/api/job-history':
            return route.fulfill(json={'items': [] if deletes else [job]})
        if path == '/api/upscale' and method == 'POST':
            starts.append(json.loads(route.request.post_data))
            return route.fulfill(json={'task_id': upscale_id, 'status': 'queued'})
        if path == f'/api/upscale/{upscale_id}':
            polls.append(stage['status'])
            return route.fulfill(json={'status': stage['status'], 'name': 'video-2x.mp4', 'output': '/api/lan/works/678901/file'})
        if path == work_path and method == 'DELETE':
            deletes.append(url.query)
            return route.fulfill(json={'deleted': True})
        return route.fulfill(json={'items': [], 'total': 0})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}/'
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            context = browser.new_context(viewport={'width': 1440, 'height': 960})
            def open_page():
                page = context.new_page()
                def dialog_handler(dialog):
                    if dialog.type == 'alert':
                        alerts.append(dialog.message)
                    dialog.accept()
                page.on('dialog', dialog_handler)
                page.route('**/api/**', api)
                page.route(base, lambda route: route.fulfill(response=(response := route.fetch()),
                    body=response.text().replace('</head>', '<script>window.__serviceRunning=true;</script></head>', 1)))
                page.goto(base)
                page.locator('.dock [data-target="workbench"]').click()
                return page
            page = open_page()
            card = page.locator('.task-card[data-job-id="source-task"]')
            card.get_by_role('button', name='生成超分', exact=True).click()
            page.wait_for_function("JSON.parse(localStorage.getItem('minimax-upscale-records'))?.[0]?.taskId === 'upscale-fixture'")
            expect(card).to_contain_text('超分排队中')
            expect(page.locator('.task-list .task-card')).to_have_count(1)
            assert starts[0]['work_id'] == work_id and starts[0]['filename'] == filename and starts[0]['request_id']
            previous_polls = len(polls)
            page.close()

            stage['status'] = 'running' if delete_while_running else 'done'
            page = open_page()
            resumed = page.locator('.task-card[data-job-id="source-task"]')
            if delete_while_running:
                expect(resumed).to_contain_text('超分中')
            else:
                expect(resumed.get_by_role('button', name='2× 超分', exact=True)).to_be_visible(timeout=12000)
            assert len(starts) == 1 and len(polls) > previous_polls
            resumed.locator('.task-menu-trigger').click()
            page.get_by_role('menuitem', name='删除视频', exact=True).click()
            expect(resumed).to_have_count(0)
            assert deletes == ['include_upscale=true'] and not alerts
            assert page.evaluate("JSON.parse(localStorage.getItem('minimax-upscale-records')).length") == 0
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_lan_video_card_replaces_archived_execution_copy():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    broker = {'id': 'lan-video', 'kind': 'video', 'lan': True, 'status': 'running',
              'device_name': 'Canvas-Device', 'execution_task_id': 'worker-video', 'created_at': 300}
    archived = [
        {'id': identifier, 'archiveKey': f'http://node:7860|video|{identifier}',
         'sourceBase': 'http://node:7860', 'remoteNode': True, 'kind': 'video',
         'status': 'running', 'created_at': 299}
        for identifier in ('worker-video', 'independent-video')
    ]
    broker.update(mode='references', works=[{'filename':'archive.mp4','source_filename':'worker.mp4',
                                              'source_node':'http://node:7860'}])
    archived.append({**archived[0], 'id':'file:worker.mp4','archiveKey':'http://node:7860|video|file:worker.mp4',
                     'mode':'keyframes','status':'done','output_available':False,'output':'/outputs/worker.mp4'})
    origin = f'http://127.0.0.1:{server.server_port}'
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            page.route('**/api/**', lambda route: route.fulfill(json={'items': [], 'total': 0}))
            page.route('**/api/jobs', lambda route: route.fulfill(json={'items': [broker]}))
            page.route('**/api/job-history?**', lambda route: route.fulfill(json={'items': [broker], 'total': 1}))
            page.route(origin + '/', lambda route: route.fulfill(
                response=(response := route.fetch()), body=response.text().replace('</head>', '''
                <script>
                window.__serviceRunning = true;
                localStorage.setItem('minimax-remote-node-tasks-v1', JSON.stringify(ROWS));
                </script></head>'''.replace('ROWS', json.dumps(archived)), 1)))
            page.goto(origin)
            page.locator('.dock [data-target="workbench"]').click()
            primary = page.locator('.task-card[data-job-id="lan-video"]')
            expect(primary).to_contain_text('Canvas-Device')
            expect(page.locator('.task-card[data-job-id="worker-video"]')).to_have_count(0)
            expect(page.locator('.task-card[data-job-id="independent-video"]')).to_be_visible()
            expect(page.locator('.task-card')).to_have_count(2)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()

@pytest.mark.parametrize('route_case', ['idle', 'busy', 'cold', 'offline', 'unreachable', 'resume'])
def test_archived_video_uses_local_bytes_and_shows_saved_result(route_case):
    cold = route_case == 'cold'
    retired_drive = 'Q' if route_case in ('busy','idle') else 'Y'
    remote = route_case in ('idle', 'cold', 'resume')
    from hashlib import sha256
    from urllib.parse import urlsplit

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    origin = f'http://127.0.0.1:{server.server_port}'
    media = (ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes()
    digest = sha256(media).hexdigest()
    archived = {'id':'archived-video','archiveKey':'http://source.invalid|video|archived-video',
                'sourceBase':'http://source.invalid','kind':'video','remoteNode':True,
                'remoteCleaned':True,'localPath':fr'{retired_drive}:\retired\cloud-deleted.mp4','filename':'saved.mp4',
                'output':'/outputs/cloud-deleted.mp4','status':'done','created_at':300}
    requests = []
    probe = {'reject':False}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge',headless=True)
            page = browser.new_page()
            errors = []
            page.on('pageerror',lambda error:errors.append(str(error)))
            def api(route):
                request=route.request
                path=urlsplit(request.url).path
                if path=='/api/lan/upscale/availability':
                    assert route_case != 'resume', '恢复集群任务不能重新选择本机'
                    if route_case=='unreachable': return route.abort('connectionrefused')
                    if probe['reject']:
                        probe['reject']=False
                        return route.abort('connectionrefused')
                    assert 'idle_only=true' in request.url
                    return route.fulfill(json={'idle_only':True,'remote_available':remote})
                if path=='/api/lan/local/state':
                    return route.fulfill(json={'server_enabled':True,'device_id':'server','devices':[],
                                               'assistant':{'enabled':False}})
                if path.startswith('/api/lan/materials/'):
                    assert path.endswith(digest)
                    if request.method=='GET': return route.fulfill(status=404,json={})
                    assert request.post_data_buffer==media
                    requests.append('upload')
                    return route.fulfill(json={'sha256':digest})
                if path=='/api/lan/upscale/local-archive':
                    assert request.post_data_json=={'material_sha256':digest,'request_id':request.post_data_json['request_id']}
                    requests.append('submit')
                    return route.fulfill(json={'task_id':'cluster-upscale','status':'queued'})
                if path=='/api/upscale/cluster-upscale':
                    return route.fulfill(json={'status':'done','name':'saved-2x.mp4',
                      'output':'/api/lan/upscale/results/result.mp4','works':[{'output':'/api/lan/upscale/results/result.mp4'}]})
                if path=='/api/lan/upscale/results/result.mp4':
                    assert request.method=='DELETE'
                    requests.append('ack')
                    return route.fulfill(json={'deleted':True})
                return route.fulfill(json={'items':[],'total':0})
            page.route('**/api/**',api)
            page.route('**/fixture/*.mp4',lambda route: route.fulfill(body=media,content_type='video/mp4'))
            page.route(origin+'/',lambda route: route.fulfill(
                response=(response:=route.fetch()), body=response.text().replace('</head>', '''
                <script>
                window.__serviceRunning=true;
                window.__archiveServiceStarts=0;
                const previousInvoke=window.__TAURI__.core.invoke;
                window.__TAURI__.core.invoke=(name,args)=>{
                  if(name==='start_aux_service') window.__archiveServiceStarts++;
                  if(name==='local_archive_video') {
                    window.__archiveSource=args;
                    return Promise.resolve('C:/fixture/saved.mp4');
                  }
                  if(name==='archive_node_upscale') return Promise.resolve('C:/fixture/saved-2x.mp4');
                  if(name==='get_upscale_settings' && args?.settingsOnly) {
                    window.__executionSettingsRead = true;
                    return Promise.resolve({settings:{engine:'dlss'}});
                  }
                  if(name==='upscale_video') window.__nativeArchiveKey=args.archiveKey;
                  return previousInvoke(name,args);
                };
                window.__TAURI__.core.convertFileSrc=path=>'/fixture/'+path.split('/').pop();
                localStorage.setItem('minimax-remote-node-tasks-v1', JSON.stringify([ROW]));
                </script></head>'''.replace('ROW',json.dumps(archived)),1)))
            if route_case == 'resume':
                page.add_init_script("""if (window === window.top) localStorage.setItem('minimax-upscale-records', JSON.stringify([{
                    sourceId:'archived-video',status:'failed',fromArchive:true,returnToClient:true,nodeBase:location.origin,
                    requestId:'already-submitted',taskId:'cluster-upscale'
                }]))""")
            page.goto(origin)
            page.wait_for_function("!!localStorage.getItem('minimax-page')")
            page.locator('.dock [data-target="workbench"]').click()
            card=page.locator('.task-card[data-job-id="archived-video"]')
            if cold:
                page.evaluate('window.MinimaxLan = undefined')
                probe['reject']=True
            if route_case != 'resume':
                card.get_by_role('button',name='生成超分',exact=True).click()
            expect(card.get_by_role('button',name='2× 超分',exact=True)).to_be_visible(timeout=12000)
            if remote:
                page.wait_for_function("JSON.parse(localStorage.getItem('minimax-upscale-records'))[0].returnedOutput===null")
            assert requests == (['ack'] if route_case=='resume' else ['upload','submit','ack'] if remote else [])
            if remote and route_case!='resume':
                assert page.evaluate('window.__archiveSource.archiveKey') == archived['archiveKey']
            if not remote:
                assert page.evaluate('window.__upscaleSource') == 'saved.mp4'
                assert page.evaluate('window.__nativeArchiveKey') == archived['archiveKey']
                assert page.evaluate('window.__executionSettingsRead') is True
            assert page.evaluate('window.__archiveServiceStarts')==int(cold or route_case=='unreachable')
            saved=page.evaluate("JSON.parse(localStorage.getItem('minimax-upscale-records'))[0]")
            assert saved['path'].endswith('/saved-2x.mp4') and saved['status']=='done'
            expect(page.locator('.task-list .task-card')).to_have_count(1)
            expect(card).to_contain_text('已完成')
            expect(card).to_contain_text('saved.mp4')
            card.get_by_role('button',name='2× 超分',exact=True).click()
            expect(page.locator('.preview-media')).to_have_attribute('src','/fixture/saved-2x.mp4')
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_completed_lan_task_opens_selected_work_path():
    from urllib.parse import urlsplit

    task_id = '9b1c2d3e4f5a1234567890abcdef5678'
    work_id = '0a1b2c3d4e5f1234567890abcdef1234'
    upscale_id = '0a1b2c3d4e5f1234567890abcdef5678'
    job = {'id': task_id, 'lan': True, 'status': 'done', 'created_at': 200,
           'output': f'/api/lan/works/{work_id}/file',
           'upscale': {'status': 'done', 'output': f'/api/lan/works/{upscale_id}/file',
                       'filename': 'lan-video-dlss5-4x.mp4'}}
    work_paths = {f'/api/lan/works/{identifier}/path': f'C:/fixture/{identifier}.mp4'
                  for identifier in (work_id, upscale_id)}

    def api(route):
        path = urlsplit(route.request.url).path
        if path == '/api/job-history':
            route.fulfill(json={'items': [job], 'total': 1})
        elif path in work_paths:
            route.fulfill(json={'path': work_paths[path]})
        elif path.endswith('/path'):
            route.fulfill(status=404, json={'detail': '作品不存在'})
        else:
            route.fulfill(json={'items': [], 'total': 0})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}/'
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 960})
            page.route('**/api/**', api)
            page.route(base, lambda route: route.fulfill(
                response=(response := route.fetch()),
                body=response.text().replace('</head>', '''<script>
                  window.__serviceRunning = true;
                  window.__openedPaths = [];
                  const fixtureInvoke = window.__TAURI__.core.invoke;
                  window.__TAURI__.core.invoke = async (command, args) => {
                    if (command === 'open_collaboration_path') { window.__openedPaths.push(args.path); return; }
                    return fixtureInvoke(command, args);
                  };
                </script></head>''', 1)))
            page.goto(base)
            page.locator('.dock [data-target="workbench"]').click()
            card = page.locator(f'.task-card[data-job-id="{task_id}"]')
            for identifier, label in ((work_id, '原片'), (upscale_id, 'DLSS 5 4× 超分')):
                card.get_by_role('button', name=label, exact=True).click()
                card.locator('.task-menu-trigger').click()
                with page.expect_response(lambda result: '/api/lan/works/' in result.url and result.url.endswith('/path')) as response:
                    page.get_by_role('menuitem', name='打开路径', exact=True).click()
                path = f'/api/lan/works/{identifier}/path'
                assert urlsplit(response.value.url).path == path and response.value.ok
                page.wait_for_function('path => window.__openedPaths.at(-1) === path', arg=work_paths[path])
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
