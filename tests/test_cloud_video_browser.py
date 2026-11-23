"""真实WebCodecs/Worker：PCM音轨、选区、刷新隔离、取消与无原片上传。"""
import base64
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import threading

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT/'desktop-workbench/src'), **kwargs)

    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path == '/test.html':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(b'<input id="source" type="file">')
        else:
            super().do_GET()


@pytest.fixture
def browser_page():
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/test.html')
            page.evaluate("window.MinimaxCloudPortal=true;sessionStorage.setItem('minimax-platform-user-id','owner-one')")
            yield page
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope='module')
def pcm_video(tmp_path_factory):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('需要FFmpeg制作和验证隔离样片')
    path = tmp_path_factory.mktemp('cloud-video')/'source.mov'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30:duration=6',
                    '-f', 'lavfi', '-i', 'sine=frequency=750:sample_rate=48000:duration=6',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'pcm_s24le', str(path)], check=True)
    return path


def test_worker_preserves_audio_range_and_browser_only_original(browser_page, pcm_video, tmp_path):
    page = browser_page
    requests, errors = [], []
    page.on('request', lambda request: requests.append(request))
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.locator('#source').set_input_files(pcm_video)
    result = page.evaluate('''async()=>{
      const {saveNativeMaterial}=await import('/clone-center/native-materials.js');
      const {prepareCloudReferenceVideo}=await import('/clone-center/cloud-video.js');
      const asset=await saveNativeMaterial(document.querySelector('#source').files[0],'video');
      localStorage.setItem('test-asset',asset.id);
      let ticks=0;const progress=[];const timer=setInterval(()=>ticks++,10);
      try{
        const file=await prepareCloudReferenceVideo(asset.id,1.25,4.25,{progress:value=>progress.push(value)});
        const data=await new Promise(resolve=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.readAsDataURL(file)});
        return {data,ticks,progress};
      }finally{clearInterval(timer)}
    }''')
    output = tmp_path/'clip.mp4'
    output.write_bytes(base64.b64decode(result['data'].split(',', 1)[1]))
    probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(output)], text=True))
    assert abs(float(probe['format']['duration']) - 3) < .15
    assert {stream['codec_type'] for stream in probe['streams']} == {'video', 'audio'}
    video = next(stream for stream in probe['streams'] if stream['codec_type'] == 'video')
    assert (video['width'], video['height']) == (1280, 720)
    assert result['ticks'] > 0 and result['progress'][-1] == 100
    assert output.stat().st_size < pcm_video.stat().st_size
    assert not [request for request in requests if request.method == 'POST' or '/portal/' in request.url]
    assert not errors
    page.reload()
    saved = page.evaluate('''async()=>{
      window.MinimaxCloudPortal=true;
      const {readNativeMaterial}=await import('/clone-center/native-materials.js');
      const asset=await readNativeMaterial(localStorage.getItem('test-asset'),'video');
      sessionStorage.setItem('minimax-platform-user-id','owner-two');
      try{await readNativeMaterial(asset.id,'video');return {size:asset.file.size,denied:false};}
      catch{return {size:asset.file.size,denied:true};}
    }''')
    assert saved == {'size': pcm_video.stat().st_size, 'denied': True}


def test_cancelled_or_unsupported_browser_does_not_upload(browser_page, pcm_video):
    page = browser_page
    page.locator('#source').set_input_files(pcm_video)
    result = page.evaluate('''async()=>{
      const {transcodeCloudVideo}=await import('/clone-center/cloud-video.js');
      const file=document.querySelector('#source').files[0],controller=new AbortController();
      let abort='';try{await transcodeCloudVideo(file,{start:1,end:4,signal:controller.signal,progress:value=>{if(value>0)controller.abort();}});}catch(error){abort=error.name;}
      Object.defineProperty(window,'VideoEncoder',{configurable:true,value:undefined});
      try{await transcodeCloudVideo(file,{start:1,end:4});return {abort,error:''};}
      catch(error){return {abort,error:error.message};}
    }''')
    assert result['abort'] == 'AbortError'
    assert '浏览器不支持' in result['error']


def test_existing_clip_callers_keep_webm_output(browser_page, pcm_video):
    page = browser_page
    page.locator('#source').set_input_files(pcm_video)
    result = page.evaluate('''async()=>{
      const {clipVideo}=await import('/clone-center/browser-clip.js');
      const file=await clipVideo(document.querySelector('#source').files[0],1,3);
      return {name:file.name,type:file.type,size:file.size};
    }''')
    assert result['type'] == 'video/webm' and result['name'].endswith('.webm')
    assert result['size'] > 1000
