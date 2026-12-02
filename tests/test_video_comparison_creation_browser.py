"""视频创作真实卡片对比、无原片回退及实际导出。"""
import base64
import json
import re
import shutil
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect

from app import config
from app.browser_workbench import install_routes
from scripts.segment_workbench_preview import PreviewHandler
from tests.test_batch_versions_browser import ROOT
from tests.test_shared_browser_workbench import install

pytest_plugins=('tests.test_image_studio_viewer_browser',)


def test_video_card_comparison_and_export(tmp_path, monkeypatch):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('FFmpeg unavailable')
    output=tmp_path/'outputs';output.mkdir()
    fixture=output/'result.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=24','-t','2','-c:v','libx264',str(fixture)],check=True)
    upscaled=output/'result-dlss5-4x.mp4'
    subprocess.run(['ffmpeg','-v','error','-i',str(fixture),'-vf','scale=iw*2:ih*2','-c:v','libx264',str(upscaled)],check=True)
    monkeypatch.setattr(config,'WEB_OUTPUT_DIR',output)
    app=FastAPI();install_routes(app,root=tmp_path)
    with TestClient(app) as api:
        job={'id':'video-297','status':'done','output':'/outputs/result.mp4','mode':'references','prompt':'测试','reference_videos':['h3_refs/source.mp4'],'duration':1,'created_at':1}
        exports=[]
        class Handler(PreviewHandler):
            def do_GET(self):
                if self.path=='/_segment-demo/bridge.js':return self.send_data((ROOT/'scripts/segment-workbench-preview-bridge.js').read_text(encoding='utf-8').replace('window.MinimaxSegmentDemo = true','window.MinimaxSegmentDemo = false').encode(),'text/javascript')
                if self.path.startswith('/api/job-history') or self.path=='/api/jobs':return self.send_data({'items':[job]})
                if self.path=='/api/jobs/video-297':return self.send_data(job)
                if self.path==f'/outputs/{upscaled.name}':return self.file(upscaled)
                if self.path.startswith('/outputs/') or self.path.startswith('/api/reference-input/'):return self.file(fixture)
                return super().do_GET()
            def do_POST(self):
                if '/comparison' in self.path:
                    body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                    exports.append({key:value for key,value in body.items() if key!='sourceDataUrl'})
                    response=api.post(self.path,json=body)
                    return self.send_data(response.content,response.headers.get('content-type','application/json'),response.status_code)
                return super().do_POST()
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport={'width':1440,'height':900});errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/?page=clone')
                expect(page.locator('.page[data-page=workbench]')).to_have_class('page active')
                expect(page.locator('[data-target=clone],.page[data-page=clone]')).to_have_count(0)
                card=page.locator('.task-card[data-job-id=video-297]');expect(card).to_be_visible(timeout=15000);card.dblclick()
                dialog=page.locator('#videoCompareDialog');expect(dialog).to_be_visible()
                page.wait_for_function('document.querySelector("#videoCompareSource").videoWidth>0&&document.querySelector("#videoCompareResult").videoWidth>0')
                expect(page.locator('#videoCompareSources option')).to_have_text('source.mp4')
                pair=page.get_by_role('combobox',name='对比组合')
                expect(pair).to_have_value('source-generated')
                expect(page.locator('#videoCompareSourceLabel')).to_have_text('源视频')
                expect(page.locator('#videoCompareResultLabel')).to_have_text('生成视频')
                page.locator('#videoComparePlay').click();page.wait_for_timeout(180);assert page.locator('#videoCompareResult').evaluate('v=>!v.paused')
                page.locator('[data-compare-mode=wipe]').click();expect(page.locator('#videoCompareStage')).to_have_class('video-compare-stage wipe')
                page.locator('#videoCompareWipe').evaluate("el=>{el.value=70;el.dispatchEvent(new Event('input'))}")
                assert '70%' in page.locator('#videoCompareStage').get_attribute('style')
                page.locator('#videoCompareStage').hover();page.mouse.wheel(0,-200);expect(page.locator('#videoCompareStage')).to_have_class('video-compare-stage wipe is-zoomed')
                page.locator('#videoCompareSeek').evaluate("el=>{el.value=400;el.dispatchEvent(new Event('input'));el.dispatchEvent(new Event('change'))}")
                with page.expect_download() as download:page.locator('#exportVideoCompare').click()
                saved=tmp_path/'comparison.mp4';download.value.save_as(saved);assert saved.stat().st_size>1000
                streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(saved)]))['streams'];video=next(v for v in streams if v['codec_type']=='video')
                original=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(fixture)]))['streams'][0];assert video['width']==original['width']*2
                page.locator('#closeVideoCompare').click();expect(dialog).not_to_be_visible();assert page.locator('#videoCompareResult').get_attribute('src') is None
                # 任务没有参考视频时仍然能看成片，并可手动选择比较原片。
                job['reference_videos']=[];page.reload();card.dblclick();expect(page.locator('.video-compare-empty')).to_be_visible();expect(page.locator('#exportVideoCompare')).to_be_disabled()
                expect(page.locator('#videoCompareSources')).to_be_hidden()
                page.locator('#videoCompareFile').set_input_files(str(fixture));expect(page.locator('#exportVideoCompare')).to_be_enabled()
                page.keyboard.press('Escape');expect(dialog).not_to_be_visible()

                page.evaluate('(record)=>localStorage.setItem("minimax-upscale-records",JSON.stringify([record]))',
                    {'sourceId':job['id'],'status':'done','name':upscaled.name,'output':f'/outputs/{upscaled.name}'})
                page.locator('.refresh-tasks').click()
                expect(card.get_by_role('button',name='DLSS 5 4× 超分')).to_be_visible()
                card.dblclick();expect(dialog).to_be_visible()
                expect(page.locator('.video-compare-pane.source span')).to_have_text('原片 · 未超分')
                expect(page.locator('#videoCompareResultLabel')).to_have_text('生成视频 · 超分 · DLSS 5')
                expect(page.locator('#videoCompareSource')).to_have_attribute('src',re.compile(r'/outputs/result\.mp4$'))
                expect(page.locator('#videoCompareResult')).to_have_attribute('src',re.compile(r'/outputs/result-dlss5-4x\.mp4$'))
                expect(pair.locator('option')).to_have_text(['生成视频 / 超分视频'])
                expect(page.locator('#videoCompareSources')).to_be_hidden()
                page.wait_for_function('document.querySelector("#videoCompareResult").videoWidth===2*document.querySelector("#videoCompareSource").videoWidth && document.querySelector("#videoCompareSource").videoWidth>0')
                zoom=page.get_by_role('combobox',name='缩放倍率')
                expect(zoom.locator('option:not([hidden])')).to_have_text(['1×','2×','4×','6×','8×'])
                zoom.select_option('8')
                for selector in ('#videoCompareSource','#videoCompareResult'):
                    assert 'scale(8)' in page.locator(selector).get_attribute('style')
                with page.expect_download() as download:page.locator('#exportVideoCompare').click()
                download.value.save_as(tmp_path/'upscale-comparison.mp4')
                assert (tmp_path/'upscale-comparison.mp4').stat().st_size>1000
                assert exports[-1]['comparisonView']['scale']==8
                assert exports[-1]['upscaleOnly'] and exports[-1]['upscaleScheme']=='dlss5'
                page.locator('#videoCompareFile').set_input_files(str(fixture))
                expect(pair.locator('option')).to_have_text(['源视频 / 生成视频','生成视频 / 超分视频','源视频 / 超分视频'])
                expect(pair).to_have_value('source-upscaled')
                expect(page.locator('#videoCompareSourceLabel')).to_have_text('源视频')
                expect(page.locator('#videoCompareResultLabel')).to_have_text('生成视频 · 超分 · DLSS 5')
                with page.expect_download():page.locator('#exportVideoCompare').click()
                assert not exports[-1]['upscaleOnly'] and exports[-1]['upscaled']
                pair.select_option('source-generated')
                expect(page.locator('#videoCompareResultLabel')).to_have_text('生成视频')
                expect(zoom).to_have_value('8')
                with page.expect_download():page.locator('#exportVideoCompare').click()
                assert not exports[-1]['upscaled'] and exports[-1]['resultVideo']=='/outputs/result.mp4'
                pair.select_option('generated-upscaled')
                expect(page.locator('#videoCompareSourceLabel')).to_have_text('原片 · 未超分')
                page.set_viewport_size({'width':640,'height':720});assert dialog.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
                page.screenshot(path=str(tmp_path/'upscale-comparison-mobile.png'));page.set_viewport_size({'width':1440,'height':900});page.screenshot(path=str(tmp_path/'upscale-comparison.png'))
                page.keyboard.press('Escape');expect(dialog).not_to_be_visible();assert not errors,errors
                browser.close()
        finally:server.shutdown()
    assert not list((tmp_path/'outputs/runtime/browser-exports').iterdir())
    with TestClient(app) as api:
        args={'sourceDataUrl':'data:video/mp4;base64,'+base64.b64encode(fixture.read_bytes()).decode(),'resultVideo':'/outputs/../secret.mp4'}
        assert api.post('/api/workbench/video/video-297/comparison',json=args).status_code==400
        args['resultVideo']='https://example.com/video.mp4';assert api.post('/api/workbench/video/video-297/comparison',json=args).status_code==400


def test_native_export_preserves_source_and_result_variants():
    fixture=ROOT/'tests/fixtures/mock-upstream-video.mp4'
    media=fixture.read_bytes()
    media_origins=[]
    class Handler(PreviewHandler):
        def do_GET(self):
            if self.path=='/native-test':
                return self.send_data(b'<html><body><main id="minimax-plan"></main><script>window.__TAURI__={core:{}};</script></body></html>','text/html')
            if self.path.startswith('/api/reference-input/'):
                origin=self.headers.get('Origin')
                media_origins.append(origin)
                self.send_response(200)
                self.send_header('Content-Type','video/mp4')
                self.send_header('Content-Length',str(len(media)))
                self.send_header('Cache-Control','max-age=600')
                if origin:
                    self.send_header('Access-Control-Allow-Origin',origin)
                    self.send_header('Vary','Origin')
                self.end_headers()
                return self.wfile.write(media)
            if self.path.startswith('/outputs/'):return self.file(fixture)
            return super().do_GET()

    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page();page.goto(f'http://127.0.0.1:{server.server_port}/native-test')
            page.evaluate('''async sourceBase=>{
              const {bindVideoComparison}=await import('/video-comparison.js');window.calls=[];window.errors=[];
              window.player=bindVideoComparison({root:document.querySelector('main'),getApiBase:()=>location.origin,onError:message=>window.errors.push(message),resultUrl:job=>location.origin+job.output,upscaledWork:job=>({...job,output:'/outputs/upscaled.mp4'}),invoke:async(name,args)=>{window.calls.push({name,args});return name==='archive_node_work'?{localPath:'C:/outputs/archived-upscale.mp4'}:{saved:true}}});
              window.job={id:'native-297',status:'done',output:'/outputs/original.mp4',sourceBase,reference_videos:['h3_refs/one.mp4','h3_refs/two.mp4']};await window.player.open(window.job);
            }''',f'http://localhost:{server.server_port}')
            pair=page.get_by_role('combobox',name='对比组合')
            expect(pair).to_be_visible();page.locator('#videoCompareSources').select_option('1');pair.select_option('source-generated');page.locator('#videoCompareSources').select_option('0');expect(pair).to_have_value('source-generated')
            page.wait_for_function('document.querySelector("#videoCompareSource").videoWidth > 0')
            assert media_origins and all(origin is None for origin in media_origins)
            page.locator('#exportVideoCompare').click();page.wait_for_function('window.calls.length || window.errors.length')
            assert page.evaluate('window.errors')==[]
            assert f'http://127.0.0.1:{server.server_port}' in media_origins
            calls=page.evaluate('window.calls');assert calls[0]['name']=='export_clone_comparison';assert calls[0]['args']['resultVideo']=='/outputs/original.mp4';assert calls[0]['args']['sourceDataUrl'].startswith('data:video/mp4;base64,')
            pair.select_option('source-upscaled');page.locator('#exportVideoCompare').click();page.wait_for_function('window.calls.length===2');assert page.evaluate('window.calls[1].args.resultVideo')=='/outputs/upscaled.mp4'
            page.evaluate('''async()=>{window.player.close();const {saveComparisonSources}=await import('/video-comparison.js');const file=new File([await(await fetch('/outputs/original.mp4')).blob()],'云端原片.mp4',{type:'video/mp4'});await saveComparisonSources(location.origin,'cloud-297',[{video:true,file}]);await window.player.open({id:'cloud-297',cloud:true,status:'done',output:'/outputs/original.mp4'});}''')
            expect(page.locator('#videoCompareSources option')).to_have_text('云端原片.mp4')
            expect(page.locator('#videoCompareSource')).to_have_attribute('src',re.compile(r'^blob:'))
            expect(pair.locator('option')).to_have_count(3)
            expect(page.locator('#exportVideoCompare')).to_be_enabled()
            page.evaluate('''async()=>{window.player.close();await window.player.open({id:'node-297',status:'done',remoteNode:true,archiveKey:'node|video|node-297',output:'/outputs/original.mp4',reference_videos:[]});}''')
            expect(pair).to_have_value('generated-upscaled')
            page.locator('#exportVideoCompare').click()
            page.wait_for_function('window.calls.length===4')
            archived, exported=page.evaluate('window.calls.slice(-2)')
            assert archived['args']['task']['archiveKey']=='node|video|node-297|upscaled'
            assert archived['args']['task']['output']=='/outputs/upscaled.mp4'
            assert exported['args']['resultVideo']=='C:/outputs/archived-upscale.mp4'
            assert page.evaluate('window.errors')==[]
            browser.close()
    finally:server.shutdown()


def test_task_download_follows_selected_version(studio, tmp_path):
    page,base,data,errors,dialogs=install(studio)
    original='original.mp4'
    enhanced='original-dlss5-4x.mp4'
    video=(ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes()
    media={original:video,enhanced:video+b'\0\0\0\x08free'}
    page.route('**/outputs/*.mp4',lambda route:route.fulfill(body=media[route.request.url.rsplit('/',1)[-1]],content_type='video/mp4'))
    job={'id':'versions-test','status':'done','output':f'/outputs/{original}','filename':original,'resolution':'16:9',
         'created_at':1,'duration':1,'reference_videos':[]}
    data['jobs']=[job]
    page.evaluate('(record)=>localStorage.setItem("minimax-upscale-records",JSON.stringify([record]))',
                  {'sourceId':job['id'],'status':'done','name':enhanced,'output':f'/outputs/{enhanced}','nodeBase':base})
    page.locator('.dock [data-target="workbench"]').click()
    card=page.locator('.task-card[data-job-id="versions-test"]')
    original_button=card.get_by_role('button',name='原片',exact=True)
    enhanced_button=card.get_by_role('button',name='DLSS 5 4× 超分')
    expect(original_button).to_have_attribute('aria-pressed','true')
    enhanced_button.click()
    page.locator('.task-summary').hover()
    expect(enhanced_button).to_have_attribute('aria-pressed','true')
    expect(original_button).to_have_attribute('aria-pressed','false')
    assert enhanced_button.evaluate('el=>getComputedStyle(el).color') != original_button.evaluate('el=>getComputedStyle(el).color')

    job['steps']=12
    page.locator('.refresh-tasks').click()
    expect(card.locator('.task-spec-grid > div').filter(has_text='步数').locator('dd')).to_have_text('12')
    card.locator('strong').click()
    expect(enhanced_button).to_have_attribute('aria-pressed','true')
    expect(page.locator('.preview-media')).to_have_attribute('src',base+f'/outputs/{enhanced}')

    def download_selected(name):
        card.locator('.task-menu-trigger').click()
        with page.expect_download() as download:
            page.get_by_role('menuitem',name='下载视频').click()
        assert download.value.suggested_filename==name
        destination=tmp_path/name
        download.value.save_as(destination)
        assert destination.read_bytes()==media[name]

    download_selected(enhanced)
    expect(enhanced_button).to_have_attribute('aria-pressed','true')
    original_button.click()
    expect(original_button).to_have_attribute('aria-pressed','true')
    expect(page.locator('.preview-media')).to_have_attribute('src',base+f'/outputs/{original}')
    download_selected(original)
    assert not errors and not dialogs
