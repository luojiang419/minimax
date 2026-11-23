"""运行正式对比页面，验证真实视频版本切换及导出消息。"""
import shutil
import subprocess
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        path = self.path.split('?')[0]
        if path.startswith('/.tmp/clone-compare-upscale-validation/') and path.endswith('.mp4'):
            data = (ROOT / path.lstrip('/')).read_bytes()
            start, end = 0, len(data) - 1
            requested = self.headers.get('Range')
            if requested:
                first, last = requested.removeprefix('bytes=').split('-')
                start = int(first or 0)
                end = min(int(last), end) if last else end
            self.send_response(206 if requested else 200)
            self.send_header('Content-Type', 'video/mp4')
            self.send_header('Accept-Ranges', 'bytes')
            self.send_header('Content-Length', str(end - start + 1))
            if requested:
                self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
            self.end_headers()
            self.wfile.write(data[start:end + 1])
            return
        if path == '/compare-host':
            data = b'''<style>body{margin:0}iframe{width:100vw;height:100vh;border:0}</style>
                <iframe></iframe><script>
                window.exports=[];
                window.addEventListener('message',event=>{
                  if(event.data.type!=='clone-export-compare')return;
                  window.exports.push(event.data);
                  event.source.postMessage({type:'clone-export-compare-result',nonce:event.data.nonce,
                    result:{saved:false}},'*');
                });</script>'''
            mime = 'text/html'
        elif path.endswith('/clone-center/app.js'):
            data = ((ROOT / path.lstrip('/')).read_text(encoding='utf-8')
                    + '\nwindow.__compare={openVideoCompare,closeVideoCompare};').encode()
            mime = 'text/javascript'
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)


def test_compare_upscale_browser():
    out = ROOT / '.tmp/clone-compare-upscale-validation'
    out.mkdir(parents=True, exist_ok=True)
    for name, size, color in [('original', '320x180', 'blue'), ('upscaled', '640x360', 'green')]:
        subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                        f'color=c={color}:s={size}:d=4', '-c:v', 'libx264', '-pix_fmt',
                        'yuv420p', str(out / f'{name}.mp4')], check=True)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1280, 'height': 800})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/api/clone/**', lambda route: route.fulfill(json={
                'settings': {'steps': 20}, 'resolutions': ['0.2MP 16:9 - 608x352'],
                'models': {}, 'items': [], 'paused': False}))
            origin = f'http://127.0.0.1:{server.server_port}'
            original = origin + '/.tmp/clone-compare-upscale-validation/original.mp4'
            upscaled = origin + '/.tmp/clone-compare-upscale-validation/upscaled.mp4'
            for surface in ('web', 'desktop-workbench/src'):
                page.goto(origin + '/compare-host')
                page.locator('iframe').evaluate('(el,url)=>el.src=url', f'{origin}/{surface}/clone-center/legacy.html')
                frame = page.frames[1]
                frame.wait_for_function('window.__compare')
                job = {'id': 'compare-browser', 'cloud': True,
                       'request': {'reference_mode': 'prompt_video', 'source_id': 'source', 'start': 0, 'end': 4},
                       'result': {'video': original, 'original_video': original, 'upscaled_video': upscaled}}
                # 原参考片接口使用真实视频；生成片与超分片也由 HTTP 正常解码。
                page.route('**/api/clone/assets/source/clip?*', lambda route: route.fulfill(
                    path=str(out / 'original.mp4'), content_type='video/mp4'))
                frame.evaluate('job=>window.__compare.openVideoCompare(job)', job)
                frame.wait_for_function('document.querySelector("#videoCompareResult").videoWidth===640')
                expect(frame.locator('#videoCompareVariants')).to_be_visible()
                expect(frame.locator('#videoCompareUpscaled')).to_have_attribute('aria-pressed', 'true')
                frame.locator('#exportVideoCompare').click()
                page.wait_for_function('window.exports.length===1')
                assert page.evaluate('window.exports.at(-1).variant') == 'upscaled'
                frame.evaluate('document.querySelector("#videoCompareResult").currentTime=1.2')
                frame.wait_for_function('''()=>{const v=document.querySelector('#videoCompareResult');
                    return !v.seeking && Math.abs(v.currentTime-1.2)<0.15}''', timeout=5000)
                frame.locator('#videoCompareOriginal').click()
                try:
                    frame.wait_for_function('''()=>{const v=document.querySelector('#videoCompareResult');
                        return v.videoWidth===320 && Math.abs(v.currentTime-1.2)<0.15}''', timeout=5000)
                except Exception as error:
                    details = frame.evaluate('''()=>{const v=document.querySelector('#videoCompareResult');
                        return {src:v.src,width:v.videoWidth,time:v.currentTime,duration:v.duration,
                        ready:v.readyState,paused:v.paused,error:v.error?.message};}''')
                    raise AssertionError({'video': details, 'errors': errors}) from error
                expect(frame.locator('#videoCompareOriginal')).to_have_attribute('aria-pressed', 'true')
                frame.locator('#exportVideoCompare').click()
                page.wait_for_function('window.exports.length===2')
                assert page.evaluate('window.exports.at(-1).variant') == 'original'
                frame.locator('#videoComparePlay').click()
                frame.wait_for_function('!document.querySelector("#videoCompareResult").paused')
                frame.locator('#videoCompareUpscaled').click()
                frame.wait_for_function('''()=>{const v=document.querySelector('#videoCompareResult');
                    return v.videoWidth===640 && !v.paused && v.currentTime>1}''')
                frame.locator('#videoComparePlay').click()
                frame.locator('[data-compare-mode="wipe"]').click()
                expect(frame.locator('#videoCompareStage')).to_have_class('video-compare-stage wipe')
                for width in (1280, 640):
                    page.set_viewport_size({'width': width, 'height': 800})
                    assert frame.evaluate('''()=>{
                        const head=document.querySelector('.video-compare-head').getBoundingClientRect();
                        return [...document.querySelectorAll('.video-compare-head button')].every(el=>{
                          const r=el.getBoundingClientRect();return r.left>=head.left && r.right<=head.right;
                        });}''')
                    page.screenshot(path=str(out / f'{surface.split("/")[0]}-{width}.png'))
                # 重开恢复超分；立即打开另一任务也不受旧 close 事件干扰。
                frame.evaluate('job=>window.__compare.openVideoCompare(job)', job)
                frame.wait_for_function('document.querySelector("#videoCompareResult").videoWidth===640')
                del job['result']['upscaled_video']
                frame.evaluate('job=>window.__compare.openVideoCompare(job)', job)
                expect(frame.locator('#videoCompareVariants')).to_be_hidden()
                frame.wait_for_function('document.querySelector("#videoCompareResult").videoWidth===320')
                expect(frame.locator('#videoCompareDialog')).to_be_visible()
                frame.locator('#closeVideoCompare').click()
                expect(frame.locator('#videoCompareDialog')).to_be_hidden()
                page.set_viewport_size({'width': 1280, 'height': 800})
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    test_compare_upscale_browser()
    print('正式 Web/桌面对比页面：超分默认、版本切换、时间与播放状态、导出消息及两种宽度全部通过')
