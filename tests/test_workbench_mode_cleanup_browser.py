"""运行模式/连接弹窗/缓存清理的浏览器回归；原生磁盘边界由 Rust 测试覆盖。"""
import threading
from http.server import ThreadingHTTPServer

from tests.test_cloud_h3_browser import BRIDGE, Handler, ROOT
from playwright.sync_api import sync_playwright, expect


PERSISTENCE = """<script>
const fixtureInvoke=window.__TAURI__.core.invoke;
window.__TAURI__.core.invoke=async(command,args={})=>{
  const saved=JSON.parse(sessionStorage.getItem('fixture-settings')||'null');
  if(command==='get_panel_settings' && saved) {window.__engine=saved.generation_engine;return saved;}
  if(command==='set_generation_engine') {
    if(window.__failSave)throw Error('测试保存失败');
    const next={...await fixtureInvoke(command,args),compute_node_enabled:args.nodeEnabled||false,
      compute_node_address:args.nodeAddress||saved?.compute_node_address||''};
    sessionStorage.setItem('fixture-settings',JSON.stringify(next));return next;
  }
  if(command==='restore_workbench_state')return {remoteTasks:JSON.parse(sessionStorage.getItem('fixture-remote')||'[]')};
  if(command==='upsert_workbench_task' && args.kind==='remote-tasks') {
    const rows=JSON.parse(sessionStorage.getItem('fixture-remote')||'[]').filter(row=>row.archiveKey!==args.task.archiveKey);
    rows.push(args.task);sessionStorage.setItem('fixture-remote',JSON.stringify(rows));return args.task;
  }
  return fixtureInvoke(command,args);
};
</script>"""


class ModeHandler(Handler):
    def do_GET(self):
        if self.path.split('?')[0] in ('/', '/index.html'):
            data=(ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8')
            data=data.replace('<head>','<head>'+BRIDGE+PERSISTENCE,1).encode()
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(data)
        else:
            super().do_GET()


def test_modes_dialog_and_abnormal_cleanup(tmp_path):
    server=ThreadingHTTPServer(('127.0.0.1',0),ModeHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    node='http://node.test:7890'
    rows=[{'id':identity,'status':status,'sourceBase':node,'remoteNode':True,'kind':'video',
           'archiveKey':f'{node}|video|{identity}','created_at':1,**extra}
          for identity,status,extra in [('broken','done',{}),('unknown','unexpected',{}),
            ('canceled','canceled',{}),('active','running',{}),('valid','done',{'output':'/outputs/valid.mp4','localPath':'C:/saved.mp4'})]]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':960})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            probes=[]
            offline=[False]
            def api(route):
                path=route.request.url
                headers={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Methods':'*','Access-Control-Allow-Headers':'*'}
                if route.request.method=='OPTIONS':return route.fulfill(status=204,headers=headers)
                if '/api/node-info' in path:
                    probes.append(path)
                    return route.fulfill(status=503 if 'bad.test' in path or offline[0] else 200,
                        json={'api':'minimax-compute-node','version':1},headers=headers)
                if '/api/config' in path:
                    data={'resolutions':['0.9MP 16:9 - 1280x736'],'defaults':{'resolution':'0.9MP 16:9 - 1280x736','duration':5,'steps':12},'acceleration_mode':'standard'}
                elif '/api/job-history/failed' in path:data={'deleted_ids':[],'deleted_count':0}
                elif path.startswith(node) and ('/api/job-history' in path or '/api/jobs' in path):data={'items':rows,'total':len(rows)}
                else:data={'items':[],'total':0,'ready':True,'queue':{'running_count':0,'queued_count':0},'h3_nodes':{'ok':True}}
                route.fulfill(json=data,headers=headers)
            page.route('**/api/**',api)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            expect(page.locator('[data-run-mode="local"]')).to_have_attribute('aria-pressed','true')
            page.locator('[data-run-mode="node"]').click()
            expect(page.locator('.compute-node-dialog')).to_be_visible()
            page.locator('.compute-node-dialog-address').fill('bad.test')
            page.locator('.compute-node-dialog-cancel').click()
            assert not probes
            expect(page.locator('[data-run-mode="local"]')).to_have_attribute('aria-pressed','true')
            page.locator('[data-run-mode="node"]').click()
            page.locator('.compute-node-dialog-address').fill('bad.test')
            page.locator('.compute-node-dialog-confirm').click()
            expect(page.locator('.compute-node-dialog-status')).to_contain_text('503')
            expect(page.locator('.compute-node-dialog-address')).to_have_value('bad.test')
            expect(page.locator('[data-run-mode="local"]')).to_have_attribute('aria-pressed','true')
            page.evaluate('window.__failSave=true')
            page.locator('.compute-node-dialog-address').fill(node)
            page.locator('.compute-node-dialog-confirm').click()
            expect(page.locator('.compute-node-dialog-status')).to_contain_text('测试保存失败')
            page.evaluate('window.__failSave=false')
            page.screenshot(path=str(tmp_path/'node-dialog.png'))
            page.locator('.compute-node-dialog-confirm').click()
            expect(page.locator('.compute-node-dialog')).not_to_be_visible()
            expect(page.locator('[data-run-mode="node"]')).to_have_attribute('aria-pressed','true')
            assert sum('bad.test' in path for path in probes)==1
            page.evaluate('rows=>{localStorage.clear();sessionStorage.setItem("fixture-remote",JSON.stringify(rows));}',rows)
            page.reload()
            expect(page.locator('[data-run-mode="node"]')).to_have_attribute('aria-pressed','true')
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator('.task-card')).to_have_count(5)
            page.locator('.clear-failed-tasks').click()
            expect(page.locator('.task-cleanup-status')).to_contain_text('已清理 3 条')
            expect(page.locator('.task-card')).to_have_count(2)
            page.reload()
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator('.task-card')).to_have_count(2)
            page.screenshot(path=str(tmp_path/'tasks-cleaned.png'))
            offline[0]=True
            page.reload()
            expect(page.locator('[data-run-mode="node"]')).to_have_attribute('aria-pressed','true')
            page.wait_for_function("/未连接|读取失败/.test(document.querySelector('.hero-status strong').textContent)")
            expect(page.locator('[data-run-mode="node"]')).to_have_attribute('aria-pressed','true')
            offline[0]=False
            page.locator('[data-run-mode="cloud"]').click()
            expect(page.locator('[data-run-mode="cloud"]')).to_have_attribute('aria-pressed','true')
            page.evaluate('localStorage.clear()');page.reload()
            expect(page.locator('[data-run-mode="cloud"]')).to_have_attribute('aria-pressed','true')
            page.locator('[data-run-mode="local"]').click()
            expect(page.locator('[data-run-mode="local"]')).to_have_attribute('aria-pressed','true')
            page.reload()
            expect(page.locator('[data-run-mode="local"]')).to_have_attribute('aria-pressed','true')
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown();server.server_close()
