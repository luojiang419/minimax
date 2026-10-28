"""真实 TransNet ONNX/WASM 在两页推理；权重通过环境指向已校验的测试目录。"""
import json
import os
import subprocess
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer
import pytest
from playwright.sync_api import expect,sync_playwright
from scripts.segment_workbench_preview import PreviewHandler,ROOT


def test_real_model_both_pages_cache_repair_and_timing(tmp_path):
    weights=Path(os.environ.get('SHOT_MODEL_TEST_DIR',ROOT/'.tmp/shot-precision'))
    if not all((weights/name).is_file() for name in ('transnetv2.onnx','ort-wasm-simd-threaded.wasm')):
        pytest.skip('实际模型验证需 SHOT_MODEL_TEST_DIR 下已校验的 ONNX/WASM 文件')
    source=tmp_path/'native25.mp4';args=['ffmpeg','-nostdin','-v','error','-y']
    for color in ('red','blue','green'):args+=['-f','lavfi','-i',f'color={color}:size=160x90:rate=25:duration=2']
    args+=['-filter_complex','[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]','-map','[v]','-c:v','libx264','-pix_fmt','yuv420p',str(source)]
    subprocess.run(args,check=True,capture_output=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler);threading.Thread(target=server.serve_forever,daemon=True).start()
    out=ROOT/'.tmp/shot-precision';out.mkdir(parents=True,exist_ok=True);evidence=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            for scope in ('video','clone'):
                page=browser.new_page(viewport={'width':1280,'height':900});errors=[];writes=[];downloads=[]
                page.on('pageerror',lambda error:errors.append(str(error)))
                page.on('request',lambda req:writes.append(req.url) if req.method not in ('GET','HEAD') else None)
                def serve_asset(route):
                    name='transnetv2.onnx' if 'transnetv2.onnx' in route.request.url else 'ort-wasm-simd-threaded.wasm'
                    downloads.append(name);route.fulfill(path=weights/name,content_type='application/octet-stream',headers={'Access-Control-Allow-Origin':'*'})
                page.route('https://modelscope.cn/**/transnetv2.onnx',serve_asset)
                page.route('https://modelscope.cn/**/ort-wasm-simd-threaded.wasm',serve_asset)
                page.goto(f'http://127.0.0.1:{server.server_port}/'+('?page=clone' if scope=='clone' else ''))
                view=page.frame_locator('.clone-center-frame') if scope=='clone' else page
                expect(view.locator('[data-ie-detect-shots]')).to_be_visible()
                if scope=='clone':view.locator('[data-mixed-files]').set_input_files(source)
                else:
                    with page.expect_file_chooser() as choosing:view.locator('.ie-side-tabs .asset-preview').first.click()
                    choosing.value.set_files(source)
                expect(view.locator('.ie-subtitle')).to_contain_text('6.00 秒')
                while view.locator('.ie-list [data-ie-select]').count():view.locator('[data-ie-delete]').click()
                # 预置损坏缓存，必须校验失败后重新下载，不能尝试加载损坏文件。
                view.locator('[data-ie-shot-mode]').evaluate('''async el=>{
                  const module=await import(new URL('../shot-model.js',location.href).href);
                  const open=indexedDB.open('minimax-shot-models-v1',1);
                  const db=await new Promise((resolve,reject)=>{open.onupgradeneeded=()=>open.result.createObjectStore('assets');open.onsuccess=()=>resolve(open.result);open.onerror=()=>reject(open.error);});
                  const tx=db.transaction('assets','readwrite');tx.objectStore('assets').put(new ArrayBuffer(1),module.SHOT_ASSETS.model.sha256);
                  await new Promise((resolve,reject)=>{tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);});db.close();
                }''')
                view.locator('[data-ie-shot-mode]').select_option('precise');view.locator('[data-ie-detect-shots]').click()
                expect(view.locator('.ie-status')).to_contain_text('已识别',timeout=60000)
                assert 'transnetv2.onnx' in downloads and 'ort-wasm-simd-threaded.wasm' in downloads
                count=view.locator('.ie-list [data-ie-select]').count();assert count==3,(scope,count,view.locator('.ie-status').inner_text())
                expect(view.locator('.ie-status')).to_contain_text('25.000 FPS')
                view.locator('.ie-list [data-ie-select]').nth(1).click()
                expect(view.locator('[data-ie-start]')).to_have_value('2.000000')
                page.screenshot(path=str(out/f'{scope}-precise.png'))
                # 缓存完整时再次探测无需下载，再取消/重新执行也不能串入旧结果。
                before=len(downloads);view.locator('[data-ie-detect-shots]').click()
                expect(view.locator('.ie-shot-dialog')).to_be_visible(timeout=60000)
                assert len(downloads)==before
                view.locator('.ie-shot-dialog [data-shot-close]').last.click()
                view.locator('.ie-list [data-ie-select]').nth(1).click()
                # 源片25p按一帧键盘移动到2.04秒，不再跳到24p网格2.041667。
                edge=view.locator('.ie-block.is-selected [data-ie-edge=start]');edge.focus();page.keyboard.press('ArrowRight')
                expect(view.locator('[data-ie-start]')).to_have_value('2.040000')
                view.locator('.ie-prompt-label .reference-editor').fill('修改本镜头颜色')
                view.locator('[data-ie-plan]').click()
                expect(view.locator('.ie-time-mapping')).to_contain_text('2.040000')
                expect(view.locator('.ie-time-mapping')).to_contain_text('24 FPS')
                view.locator('.ie-generation-dialog [data-ie-close]').last.click()
                # 刷新回填仍保存源时间，不能重新吸附24p。
                page.reload()
                expect(view.locator('[data-ie-detect-shots]')).to_be_visible()
                if scope=='clone':view.locator('[data-mixed-files]').set_input_files(source)
                else:
                    with page.expect_file_chooser() as choosing:view.locator('.ie-side-tabs .asset-preview').first.click()
                    choosing.value.set_files(source)
                expect(view.locator('[data-ie-start]')).to_have_value('2.040000')
                # Worker 推理时可取消，不覆盖刚恢复的源时间和区间。
                before_rows=view.locator('.ie-list [data-ie-select] > span:nth-child(2)').all_text_contents()
                view.locator('[data-ie-detect-shots]').click()
                expect(view.locator('.ie-shot-progress')).to_contain_text('分析',timeout=15000)
                view.locator('[data-ie-detect-shots]').click()
                expect(view.locator('.ie-status')).to_contain_text('已取消镜头探测')
                assert view.locator('.ie-list [data-ie-select] > span:nth-child(2)').all_text_contents()==before_rows
                assert not errors,errors
                assert not writes,writes
                evidence.append({'scope':scope,'model':'TransNet V2 ONNX','shots':count,'source_fps':25,'source_frame_step':2.04,'cache_repair':True,'cache_reused':True,'mapping_shown':True,'writes':writes,'errors':errors})
                page.close()
            browser.close()
        (out/'model-browser.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:server.shutdown()
