"""两个真实Rust客户机与三个隔离Python节点联调；执行器只复制CPU样片。"""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.lan_config import LanConfig
from app.lan_storage import CollaborationStore
from tests.test_lan_collaboration import free_port, wait_for

ROOT=Path(__file__).resolve().parents[1]
TARGET=Path(os.environ.get('CARGO_TARGET_DIR',str(ROOT.parent/'native-target')))


@pytest.fixture(autouse=True)
def direct_lan_http(monkeypatch):
    monkeypatch.setenv('NO_PROXY','*');monkeypatch.setenv('no_proxy','*')


@pytest.fixture
def native_devices(tmp_path):
    executables=list((TARGET/'debug/deps').glob('minimax_h3_workbench-*.exe'))
    assert executables, '先以隔离CARGO_TARGET_DIR运行cargo test --no-run'
    executable=max(executables,key=lambda path:path.stat().st_mtime)
    processes=[];nodes=[];clients=[]
    port=free_port(socket.SOCK_DGRAM)
    video=tmp_path/'sample.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=0x315641:s=64x64:r=4','-t','2',
                    '-c:v','mpeg4','-pix_fmt','yuv420p','-y',str(video)],check=True,capture_output=True)
    try:
        for name in ['server','worker-b','worker-c']:
            root=tmp_path/name;cfg=LanConfig(root)
            cfg.save({'device_name':name,'user_name':name+'-user','access_code':'0007',
                      'server_enabled':name=='server','compute_enabled':name!='server'})
            (root/'config/assistant-providers.json').write_text(json.dumps([{'id':name,'name':name,
                'baseUrl':'local://assistant','defaultModel':name,'enabled':True}]),encoding='utf-8')
            web=free_port();url=f'http://127.0.0.1:{web}'
            log=(tmp_path/(name+'.log')).open('w',encoding='utf-8')
            process=subprocess.Popen([sys.executable,str(ROOT/'tests/lan_fixture_server.py'),str(root),str(web)],
                env={**os.environ,'MINIMAX_LAN_PORT':'0','MINIMAX_LAN_DISCOVERY_PORT':str(port),
                     'MINIMAX_LAN_TEST_VIDEO':str(video)},stdout=log,stderr=log)
            processes.append((process,log));wait_for(lambda:httpx.get(url+'/api/lan/info').status_code==200)
            nodes.append({'root':root,'url':url,'name':name})
        for name in ['native-a','native-d']:
            root=tmp_path/name;(root/'outputs/runtime').mkdir(parents=True)
            (root/'outputs/runtime/service-endpoints.json').write_text(json.dumps({'web_port':free_port()}))
            spec=tmp_path/(name+'.json');spec.write_text(json.dumps({'root':str(root),'discovery_port':port}))
            log=(tmp_path/(name+'.log')).open('w',encoding='utf-8')
            process=subprocess.Popen([str(executable),'--ignored','--exact','lan_client::tests::isolated_client_fixture','--test-threads=1'],
                env={**os.environ,'MINIMAX_NATIVE_LAN_SPEC':str(spec)},stdout=log,stderr=log)
            processes.append((process,log))
            ready=wait_for(lambda:json.loads((root/'native-ready.json').read_text()) if (root/'native-ready.json').exists() else None)
            client={'root':root,'url':ready['base_url'],'name':name};clients.append(client)
            httpx.post(client['url']+'/api/lan/local/settings',json={'device_name':name,'user_name':name+'-user'}).raise_for_status()
        yield nodes,clients
    finally:
        for client in clients:(client['root']/'native-stop').touch()
        for process,log in processes:
            if Path(log.name).name.startswith('native-'):
                process.wait(timeout=10)
            elif process.poll() is None:process.terminate()
            process.wait(timeout=10);log.close()


def test_native_discovery_forwarding_and_collaboration(native_devices):
    nodes,clients=native_devices;head,b,c=nodes;a,d=clients
    discovered=wait_for(lambda:(lambda state:state if len(state['devices'])>=4 else None)(
        httpx.get(a['url']+'/api/lan/local/state').json()))
    assert discovered['native_client'] and not discovered['discovery_error']
    peer=next(peer for peer in discovered['devices'] if peer['device_name']=='server')
    (head['root']/'config/control-panel-settings.json').write_text(json.dumps({'compute_nodes':[
        {'address':node['url'],'name':node['name'],'enabled':True} for node in [b,c]]}),encoding='utf-8')
    httpx.post(head['url']+'/api/lan/local/storage',json={'works_directory':str(head['root']/'shared-works'),
        'shared_directory':'\\\\192.168.1.10\\团队作品'}).raise_for_status()
    for client in clients:
        bad=httpx.post(client['url']+'/api/lan/local/connect',json={'base_url':peer['base_url'],'access_code':'wrong'})
        assert bad.status_code==401
        response=httpx.post(client['url']+'/api/lan/local/connect',json={'base_url':peer['base_url'],'access_code':'0007'})
        response.raise_for_status();assert 'token' not in response.json()['server']
        assert response.json()['assistant']['enabled']
    leaked=httpx.get(a['url']+'/api/test-forward',headers={'Authorization':'Bearer local','Cookie':'local=yes','X-Minimax-Cluster-Key':'local'}).json()
    assert all(value is None for value in leaked.values())
    configs=httpx.post(a['url']+'/api/workbench/command/get_upscale_settings',json={})
    configs.raise_for_status()
    blocked=httpx.post(a['url']+'/api/workbench/command/save_assistant_providers',json={})
    assert blocked.status_code==403
    with httpx.Client(trust_env=False) as assistant_client, ThreadPoolExecutor(6) as pool:
        optimized=list(pool.map(lambda i:assistant_client.post(clients[i%2]['url']+'/api/lan/assistant/optimize',
            json={'prompt':'native-'+str(i),'providerId':'forbidden-local','apiKey':'local-secret'},timeout=20).json(),range(6)))
    models=[item['optimizer']['model'] for item in optimized]
    assert set(models)=={'worker-b','worker-c'} and abs(models.count('worker-b')-models.count('worker-c'))<=1
    ids=[]
    for i in range(5):
        row=httpx.post(clients[i%2]['url']+'/api/generate',json={'prompt':'native-fixture-'+str(i)}).json()
        assert row['device_name']==clients[i%2]['name'];ids.append(row['id'])
    wait_for(lambda:all(httpx.get(a['url']+'/api/jobs/'+identifier).json()['status']=='done' for identifier in ids),seconds=45)
    mine=httpx.get(a['url']+'/api/works/page?media_type=all&mine=true').json()['items']
    assert len(mine)==3
    assert len(httpx.get(d['url']+'/api/works/page?media_type=all&mine=true').json()['items'])==2
    media=httpx.get(a['url']+mine[0]['output'],headers={'Range':'bytes=0-15'})
    assert media.status_code==206 and len(media.content)==16 and media.headers['content-range'].startswith('bytes 0-15/')
    path=httpx.get(a['url']+f"/api/lan/works/{mine[0]['id']}/path").json()['path']
    assert path.startswith('\\\\192.168.1.10\\团队作品\\')
    reference=httpx.post(a['url']+f"/api/lan/works/{mine[0]['id']}/reference",json={}).json()
    assert reference['relative'] and httpx.get(d['url']+'/api/lan/materials/'+reference['sha256']).status_code==200
    content=b'\x89PNG\r\n\x1a\nshared-native';digest=hashlib.sha256(content).hexdigest()
    uploaded=httpx.put(a['url']+'/api/lan/materials/'+digest+'?filename=shared.png',content=content).json()
    assert httpx.get(d['url']+'/api/lan/materials/'+digest).json()['relative']==uploaded['relative']
    assert httpx.get(a['url']+'/api/lan/local/cache').json()['count']==1
    httpx.delete(a['url']+'/api/lan/local/cache').raise_for_status()
    assert httpx.get(d['url']+'/api/lan/materials/'+digest).status_code==200
    store=CollaborationStore(a['root'])
    store.save('works','old',{'id':'old','owner_id':discovered['device_id'],'filename':'before.png',
        'local_path':str(a['root']/'before.png'),'media_type':'image'})
    store.save('works','other',{'id':'other','owner_id':'someone-else','filename':'other.png'})
    old=httpx.get(a['url']+'/api/lan/local/works?media_type=image&query=before').json()
    assert old['items'][0]['localPath'].endswith('before.png') and 'other.png' in old['excluded_filenames']
    from playwright.sync_api import sync_playwright
    report=ROOT/'.tmp/lan363-native-verification';report.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome')
        for i,client in enumerate(clients):
            context=browser.new_context(viewport={'width':1440 if i==0 else 390,'height':1100})
            page=context.new_page();page.goto(client['url']+'/test/layout');page.wait_for_function('window.ready===true')
            assert page.evaluate('window.MinimaxLan.native_client')
            assert len(page.evaluate('window.providers()'))==1
            assert page.locator('#server-toggle').is_disabled()
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.screenshot(path=str(report/(client['name']+'.png')),full_page=True)
            context.close()
        # 正式整页通过真实Rust端点启动；只模拟桌面IPC，所有协作HTTP仍实际发送。
        from tests.test_cloud_h3_browser import BRIDGE
        context=browser.new_context(viewport={'width':1440,'height':1050})
        page=context.new_page();errors=[];api_urls=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('request',lambda request:api_urls.append(request.url) if '/api/' in request.url else None)
        bridge=BRIDGE+'''<script>
        const originalInvoke=window.__TAURI__.core.invoke;
        window.__TAURI__.core.invoke=async(name,args)=>{
          if(name==='lan_client_state')return fetch('/api/lan/local/state').then(r=>r.json());
          if(name==='lan_client_endpoint')return {web_url:location.origin,native_client:true};
          if(name==='lan_device_identity')return (await fetch('/api/lan/info').then(r=>r.json())).device_id;
          return originalInvoke(name,args);
        };
        </script>'''
        html=(ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8').replace('<head>','<head>'+bridge,1)
        page.route('**/ui/index.html',lambda route:route.fulfill(body=html,content_type='text/html; charset=utf-8'))
        page.goto(a['url']+'/ui/index.html')
        page.wait_for_function("document.querySelector('[data-lan-assistant-notice]')?.textContent.includes('仅使用服务器')")
        page.locator('.dock [data-target="settings"]').click()
        page.locator('[data-setting="assistant"]').click()
        assert page.locator('.local-assistant').evaluate('(element)=>element.inert')
        page.locator('.dock [data-target="overview"]').click()
        assert page.locator('.restart-service').is_disabled()
        page.locator('.hero-status').wait_for(state='visible')
        page.wait_for_function("getComputedStyle(document.querySelector('[data-page=overview]')).opacity==='1'")
        assert page.evaluate("!window.__commands.some(name=>['install_service_runtime','install_aux_runtime','start_aux_service','start_service','local_assistant','workflow_center'].includes(name))")
        assert all(url.startswith(a['url']+'/') for url in api_urls),api_urls
        page.screenshot(path=str(report/'native-full-workbench.png'),full_page=True)
        assert not errors,errors
        context.close()
        browser.close()
    for client in clients:
        state=httpx.post(client['url']+'/api/lan/local/disconnect',json={}).json()
        assert state['server'] is None and not state['compute_enabled']
        assert not (client['root']/'.venv').exists() and not (client['root']/'vendor').exists()
    (report/'verification.json').write_text(json.dumps({'rust_clients':2,'server_workers':3,'jobs':5,
        'assistant_models':models,'real_model_generation':False,'local_python':False},ensure_ascii=False,indent=2),encoding='utf-8')
