import mimetypes
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect,sync_playwright
from tests.test_cloud_h3_browser import BRIDGE

ROOT=Path(__file__).resolve().parents[1]
ORIGIN='http://tauri.localhost'
NODES=['https://node-one.example:8443','https://node-two.example:8443']
EXTENSION='''<script>
const fixtureInvoke=window.__TAURI__.core.invoke;
window.__TAURI__.event={listen:async()=>()=>{}};
window.__TAURI__.core.invoke=async(command,args={})=>{
  if(command==='set_compute_nodes'){localStorage.setItem('fixture-native-nodes',JSON.stringify(args.nodes));return {...await fixtureInvoke('get_panel_settings'),compute_nodes:args.nodes};}
  if(command==='get_panel_settings'||command==='set_generation_engine'){
    const result=await fixtureInvoke(command,args);
    if(command==='set_generation_engine'){localStorage.setItem('fixture-node-mode',String(args.nodeEnabled));if(args.nodeAddress)localStorage.setItem('fixture-primary',args.nodeAddress);}
    return {...result,compute_nodes:JSON.parse(localStorage.getItem('fixture-native-nodes')||'[]'),compute_nodes_configured:localStorage.getItem('fixture-native-nodes')!=null,compute_node_enabled:localStorage.getItem('fixture-node-mode')==='true',compute_node_address:localStorage.getItem('fixture-primary')||'',preflight_enabled:false};
  }
  if(command==='get_assistant_settings')return {enabled:false};
  if(command==='get_assistant_providers')return {providers:[]};
  return fixtureInvoke(command,args);
};
</script>'''


def test_actual_desktop_mode_persists_nodes_balances_ten_uploads_and_skips_offline(tmp_path):
    jobs={node:[] for node in NODES};offline=set();requests=[];errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome',headless=True)
        page=browser.new_page(viewport={'width':1280,'height':860})
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('dialog',lambda dialog:dialog.dismiss())
        def static(route):
            path=urlsplit(route.request.url).path.lstrip('/') or 'index.html'
            file=ROOT/'desktop-workbench/src'/path
            if not file.is_file():return route.fulfill(status=404,body='missing')
            data=file.read_bytes()
            if path=='index.html':data=data.decode('utf-8').replace('<head>','<head>'+BRIDGE+EXTENSION,1).encode()
            route.fulfill(body=data,content_type=mimetypes.guess_type(path)[0] or 'application/octet-stream')
        def node(route):
            u=urlsplit(route.request.url);base=u.scheme+'://'+u.netloc
            if base in offline:return route.abort()
            headers={'Access-Control-Allow-Origin':ORIGIN,'Access-Control-Allow-Headers':'*','Access-Control-Allow-Methods':'*'}
            if route.request.method=='OPTIONS':return route.fulfill(status=204,headers=headers)
            if u.path=='/api/node-info':data={'api':'minimax-compute-node','version':1}
            elif u.path=='/api/status':data={'ready':True,'queue':{'running_count':0,'queued_count':len(jobs[base])},'h3_nodes':{'ok':True},'backend':{'ready':True},'backend_start':{'state':'ready'}}
            elif u.path=='/api/config':data={'resolutions':['0.2MP 16:9 - 608x352'],'defaults':{'resolution':'0.2MP 16:9 - 608x352','duration':2,'steps':4},'acceleration_mode':'standard'}
            elif u.path in ['/api/jobs','/api/job-history']:data={'items':jobs[base],'total':len(jobs[base])}
            elif u.path=='/api/generate-upload':
                content=route.request.post_data_buffer.decode('utf-8',errors='replace')
                identifier=re.search(r'name="request_id"\r\n\r\n([^\r]+)',content)
                assert identifier,content[:1200]
                job={'id':identifier[1],'status':'queued','mode':'keyframes','prompt':'test','created_at':time.time(),'duration':2,'steps':4,'resolution':'0.2MP 16:9 - 608x352'}
                jobs[base].append(job);requests.append((base,job['id']));data=job
            elif u.path=='/api/workflows':data={'workflows':[],'defaults':{'视频':'','图片':''}}
            elif u.path=='/api/image-studio/images':data={'images':[]}
            elif u.path=='/api/image-studio/jobs':data={'jobs':[]}
            elif u.path=='/api/job-stats':data={'completed':0}
            elif u.path=='/api/preflight':data={'level':'safe','reasons':[]}
            elif '/jobs/' in u.path:
                data=next((j for j in jobs[base] if j['id']==u.path.rsplit('/',1)[-1]),{})
            else:data={'items':[]}
            route.fulfill(json=data,headers=headers)
        page.route(ORIGIN+'/**',static)
        for base in NODES:page.route(base+'/**',node)
        page.goto(ORIGIN+'/',wait_until='domcontentloaded')
        expect(page.locator('[data-run-mode="node"]').first).to_be_enabled()
        page.locator('[data-run-mode="node"]').first.click()
        dialog=page.locator('.compute-node-dialog')
        expect(dialog).to_be_visible()
        dialog.get_by_role('textbox',name='算力节点地址',exact=True).fill('\n'.join(NODES))
        dialog.get_by_role('button',name='添加',exact=True).click()
        expect(dialog.locator('.compute-pool-row')).to_have_count(2)
        try:expect(dialog.locator('.compute-pool-health').first).to_have_text('在线',timeout=15000)
        except AssertionError:
            print('NODE_ERRORS',dialog.locator('.compute-pool-health').evaluate_all('(nodes)=>nodes.map(n=>({state:n.textContent,error:n.title}))'))
            raise
        # 概览添加后，设置菜单直接展示同一份本机列表；不依赖集群 API。
        dialog.get_by_role('button',name='关闭',exact=True).click()
        page.locator('.dock [data-target="settings"]').click()
        page.locator('[data-setting="cluster"]').click()
        pane=page.locator('[data-setting-pane="cluster"]')
        expect(dialog).not_to_be_visible()
        expect(pane.locator('.cluster-server-row')).to_have_count(2)
        first=pane.locator('.cluster-server-row').first
        first.get_by_role('button',name='编辑',exact=True).click()
        settings_editor=page.locator('[data-cluster-editor]')
        settings_editor.get_by_label('服务器名称',exact=True).fill('GPU One')
        settings_editor.get_by_label('接收任务',exact=True).uncheck()
        settings_editor.get_by_role('button',name='保存',exact=True).click()
        expect(first).to_contain_text('已停用')
        expect(settings_editor).not_to_be_visible()
        page.locator('.dock [data-target="overview"]').click()
        page.locator('[data-run-mode="node"]').first.click()
        expect(dialog.locator('.compute-pool-row').first).to_contain_text('GPU One')
        expect(dialog.locator('.compute-pool-health').first).to_have_text('已停用')
        dialog.get_by_role('button',name='关闭',exact=True).click()
        page.locator('.dock [data-target="settings"]').click()
        page.locator('[data-setting="cluster"]').click()
        first.get_by_role('button',name='编辑',exact=True).click()
        settings_editor.get_by_label('接收任务',exact=True).check()
        settings_editor.get_by_role('button',name='保存',exact=True).click()
        pane.locator('.cluster-server-row').nth(1).get_by_role('button',name='删除',exact=True).click()
        removal=page.locator('[data-cluster-removal]')
        removal.get_by_role('button',name='删除',exact=True).click()
        expect(pane.locator('.cluster-server-row')).to_have_count(1)
        pane.get_by_role('button',name='批量添加',exact=True).click()
        batch=page.locator('[data-cluster-batch]')
        batch.get_by_role('textbox').fill(NODES[1])
        batch.get_by_role('button',name='添加',exact=True).click()
        expect(pane.locator('.cluster-server-row')).to_have_count(2)
        expect(batch).not_to_be_visible()
        page.screenshot(path=str(tmp_path/'desktop-cluster-settings.png'),animations='disabled')
        page.reload(wait_until='domcontentloaded')
        page.locator('.dock [data-target="settings"]').click()
        page.locator('[data-setting="cluster"]').click()
        expect(dialog).not_to_be_visible()
        expect(pane.locator('.cluster-server-row').first).to_contain_text('GPU One')
        assert page.locator('.performance-vram-reserve').count()==0
        page.locator('.dock [data-target="overview"]').click()
        page.locator('[data-run-mode="node"]').first.click()
        expect(dialog.locator('.compute-pool-row')).to_have_count(2)
        dialog.get_by_role('button',name='连接并使用',exact=True).click()
        expect(dialog).not_to_be_visible(timeout=20000)
        page.locator('.dock [data-target="workbench"]').click()
        for index in range(10):
            page.locator('[data-page="workbench"] .reference-editor').first.fill('小木船在水面缓慢漂动 '+str(index))
            page.locator('.duration-input').fill('2');page.locator('.steps-input').fill('4')
            page.locator('.generate').click()
            deadline=time.monotonic()+15
            while len(requests)<index+1 and time.monotonic()<deadline:page.wait_for_timeout(100)
            assert len(requests)==index+1,(index,errors,page.locator('.workbench-subtitle').inner_text())
        assert [len(jobs[node]) for node in NODES]==[5,5]
        assert len({identifier for base,identifier in requests})==10
        page.screenshot(path=str(tmp_path/'desktop-balanced-tasks.png'),animations='disabled')
        page.reload(wait_until='domcontentloaded')
        page.locator('[data-run-mode="node"]').first.click()
        expect(dialog.locator('.compute-pool-row')).to_have_count(2)
        expect(dialog).to_have_css('opacity','1')
        page.screenshot(path=str(tmp_path/'desktop-compute-list.png'),animations='disabled')
        offline.add(NODES[0]);dialog.get_by_role('button',name='刷新',exact=True).click()
        expect(dialog.locator('.compute-pool-row').first.locator('.compute-pool-health')).to_have_text('离线',timeout=15000)
        dialog.get_by_role('button',name='连接并使用',exact=True).click()
        expect(dialog).not_to_be_visible(timeout=20000)
        page.locator('.dock [data-target="workbench"]').click()
        page.locator('[data-page="workbench"] .reference-editor').first.fill('离线后仍生成');page.locator('.generate').click()
        deadline=time.monotonic()+15
        while len(requests)<11 and time.monotonic()<deadline:page.wait_for_timeout(100)
        assert requests[-1][0]==NODES[1] and len(requests)==11
        page.locator('[data-run-mode="node"]').first.click()
        second=dialog.locator('.compute-pool-row').nth(1)
        second.get_by_role('button',name='编辑',exact=True).click()
        editor=page.locator('[data-compute-editor]')
        editor.get_by_label('名称',exact=True).fill('GPU Two')
        editor.get_by_role('button',name='保存',exact=True).click()
        expect(second).to_contain_text('GPU Two')
        dialog.locator('.compute-pool-row').first.get_by_role('button',name='删除',exact=True).click()
        expect(dialog.locator('.compute-pool-row')).to_have_count(1)
        assert page.evaluate('JSON.parse(localStorage.getItem("fixture-native-nodes"))[0].name')=='GPU Two'
        assert not errors,errors
        browser.close()
