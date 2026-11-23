"""关闭演示开关，使用真实工作台提交/回拼协议；生成端以受控视频替代，不调用模型。"""
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,unquote

from playwright.sync_api import expect,sync_playwright

from scripts.segment_workbench_preview import PreviewHandler,ROOT
from tests.test_interval_batches import runtime  # noqa: F401


def test_production_mode_submits_and_restores_completed_video(runtime):  # noqa: F811 - pytest fixture injection
    manager,client,source,output,calls=runtime
    source_id=source(20)
    asset=manager.asset(source_id)
    input_path=manager.folder(source_id)/asset['file']
    submissions=[]

    class Handler(PreviewHandler):
        def do_GET(self):
            path=unquote(urlsplit(self.path).path)
            if path=='/_segment-demo/bridge.js':
                bridge=(ROOT/'scripts/segment-workbench-preview-bridge.js').read_text(encoding='utf-8')
                assert 'window.MinimaxSegmentDemo = true;' in bridge
                return self.send_data(bridge.replace('window.MinimaxSegmentDemo = true;','window.MinimaxSegmentDemo = false;').encode(),'text/javascript; charset=utf-8')
            if path.startswith('/outputs/'):
                return self.file(output/Path(path).name)
            return super().do_GET()

        def interval_api(self):
            length=int(self.headers.get('Content-Length','0'))
            body=self.rfile.read(length) if length else None
            if self.command=='POST' and self.path=='/api/clone/interval-batches':
                import json
                submissions.append(json.loads(body))
            response=client.request(self.command,self.path,content=body,headers={name:self.headers[name] for name in ('Content-Type','Range') if self.headers.get(name)})
            return self.send_data(response.content,response.headers.get('content-type','application/json'),response.status_code,
                                  {key:value for key,value in response.headers.items() if key.lower() in ('content-range','accept-ranges')})

    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            for scope in ('video','clone'):
                page=browser.new_page(viewport={'width':1280,'height':900})
                errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.locator(f'.dock [data-target={"clone" if scope=="clone" else "workbench"}]').click()
                view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
                mode=page.locator(f'.editor-mode-slot [data-ie-scope="{scope}"]')
                expect(mode.locator('[data-ie-mode=segments]')).to_be_visible()
                if scope=='clone':
                    with page.expect_file_chooser() as choosing:view.locator('#uploadVideo').click()
                else:
                    with page.expect_file_chooser() as choosing:page.locator('.add-asset').click()
                choosing.value.set_files(input_path)
                expect(view.locator('.ie-subtitle')).to_contain_text('20.00 秒')
                mode.locator('[data-ie-mode=segments]').click()
                view.locator('[data-ie-start]').fill('1')
                view.locator('[data-ie-end]').fill('3')
                view.locator('.ie-prompt-label .reference-editor').fill('保持 <Video 1> 的动作与场景，按本段要求生成。')
                view.locator('[data-ie-add]').click()
                view.locator('[data-ie-start]').fill('4');view.locator('[data-ie-end]').fill('6')
                view.locator('.ie-prompt-label .reference-editor').fill('仅在本区间改变服装，保持 <Video 1> 的镜头。')
                view.locator('[data-ie-add]').click()
                view.locator('[data-ie-start]').fill('17');view.locator('[data-ie-end]').fill('20')
                view.locator('.ie-prompt-label .reference-editor').fill('第三段保留 <Video 1> 的动作。')
                # 手动选择时间但未填写调整要求：保留该区间，不进入任何子任务。
                view.locator('[data-ie-add]').click()
                view.locator('[data-ie-start]').fill('10');view.locator('[data-ie-end]').fill('12')
                expect(view.locator('[data-ie-instruction]')).to_have_value('')
                expect(view.locator('.ie-list [data-ie-editing=false]')).to_have_count(1)
                view.locator('[data-ie-plan]').click()
                expect(view.locator('.ie-execution-plan > ol > li')).to_have_count(2)
                expect(view.locator('[data-ie-window="0"] [data-ie-window-edit]')).to_have_count(2)
                expect(view.locator('[data-ie-window="1"]')).to_contain_text('请求内 0.00–3.00s')
                expect(view.locator('.ie-start-batch')).to_have_text('开始分段生成')
                plan_out=ROOT/'.tmp/interval-app';plan_out.mkdir(parents=True,exist_ok=True)
                view.locator('.ie-generation-dialog').evaluate('el=>{el.scrollTop=el.scrollHeight;}')
                view.locator('.ie-generation-dialog').screenshot(path=str(plan_out/f'{scope}-window-plan.png'))
                view.locator('.ie-start-batch').click()
                expect(view.locator('.ie-batch-status')).to_contain_text('分段生成与回拼完成',timeout=60000)
                expect(view.locator('.ie-batch-result')).to_be_visible()
                media=view.locator('.ie-batch-result')
                media.element_handle().owner_frame().wait_for_function("document.querySelector('.ie-batch-result')?.readyState>=1",timeout=15000)
                duration=view.locator('.ie-batch-result').evaluate('el=>el.duration')
                assert abs(duration-20)<.1
                assert submissions[-1]['prepare_only'] is False
                assert len(submissions[-1]['segments'])==3
                assert len(calls)==2*(1 if scope=='video' else 2)
                assert [row['request']['end'] for row in calls[-2:]]==[5,3]
                assert '包含 2 个独立编辑区间' in calls[-2]['request']['prompt']
                assert '0.000000–2.000000 秒' in calls[-2]['request']['prompt']
                assert '3.000000–5.000000 秒' in calls[-2]['request']['prompt']
                view.locator('.interval-plan-dialog [data-ie-close]').last.click()
                before=len(submissions)
                page.reload()
                page.locator(f'.dock [data-target={"clone" if scope=="clone" else "workbench"}]').click()
                expect(mode.locator('.ie-recent-batch')).to_be_visible()
                mode.locator('.ie-recent-batch').click()
                expect(view.locator('.ie-batch-result')).to_be_visible(timeout=15000)
                assert len(submissions)==before
                assert not errors,errors
                out=ROOT/'.tmp/interval-app';out.mkdir(parents=True,exist_ok=True)
                page.screenshot(path=str(out/f'{scope}-production-result.png'))
                page.close()
            browser.close()
    finally:
        server.shutdown()
