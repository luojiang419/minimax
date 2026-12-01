"""影视工具箱深度视频布局演示。使用真实工作台前端和本地灰度样片。"""
from __future__ import annotations

import argparse
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from time import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from scripts.segment_workbench_preview import PreviewHandler, SOURCE  # noqa: E402

SAMPLE = ROOT / 'prototypes/clone-center/assets/sample.mp4'
FFMPEG = shutil.which('ffmpeg')
MAX_VIDEO_BYTES = 100 * 1024 * 1024
MAX_SECONDS = 30
DEMO_PATH = '/_depth-preview/'
WORKS_DIR = ROOT / '.tmp/depth-video-works'
PAGES = {'layout.js', 'layout.css'}
TOOL = '<button type="button" data-tool-target="depth-video"><span class="depth-tool-glyph" aria-hidden="true">▤</span>深度视频提取</button>'
BRIDGE = (
    (ROOT / 'scripts/segment-workbench-preview-bridge.js').read_text(encoding='utf-8')
    .replace('window.MinimaxSegmentDemo = true;', "if (!localStorage.getItem('minimax-page')) localStorage.setItem('minimax-page', 'depth-video');")
    .replace('分段编辑 · 隔离预览', '深度视频 · 布局演示')
    .replace('分段编辑隔离预览', '深度视频布局演示')
)


def encode(source: Path, target: Path, video_filter: str, clip: tuple[float, float] | None = None):
    command = [FFMPEG, '-hide_banner', '-loglevel', 'error', '-nostdin']
    if clip:
        command += ['-ss', str(clip[0])]
    command += ['-i', str(source)]
    if clip:
        command += ['-t', str(clip[1] - clip[0])]
    command += ['-an', '-vf', video_filter + ',format=yuv420p', '-c:v', 'libx264',
                '-preset', 'ultrafast', '-crf', '22', '-movflags', '+faststart', str(target)]
    subprocess.run(command, check=True, capture_output=True, timeout=70)


def extract_filter(mode='professional', model='small'):
    contrast = 1.26 if mode == 'professional' else 1.44
    height = 540 if model == 'base' else 480
    return f"scale=-2:trunc(min(ih\\,{height})/2)*2,setsar=1,hue=s=0,eq=contrast={contrast}:brightness=-0.08"


def adjust_filter(params):
    def number(key, default, low, high):
        return min(high, max(low, float(params.get(key, default))))

    far_point = number('far_point', 0, 0, 99) / 100
    near_point = number('near_point', 100, 1, 100) / 100
    spread = max(0.01, near_point - far_point)
    midtone = number('midtone', 0, -100, 100)
    gamma = 2 ** (-midtone / 65)
    contrast = number('contrast', 100, 0, 300) / 100
    brightness = number('brightness', 0, -100, 100) / 100
    value = f'pow(clip((val/255-{far_point})/{spread},0,1),{gamma})'
    effects = [f"lut=y='clip((({value})-0.5)*{contrast}+0.5+{brightness},0,1)*255'"]
    smooth = number('smooth', 0, 0, 50)
    if smooth:
        effects.append(f'gblur=sigma={smooth / 12}')
    if params.get('invert') == 'true':
        effects.append('negate')
    return ','.join(effects)


class DepthPreview(PreviewHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path in {'/', '/index.html'}:
            html = (SOURCE / 'index.html').read_text(encoding='utf-8')
            head = (
                '<link rel="stylesheet" href="/_depth-preview/layout.css">'
                '<script src="/_segment-demo/bridge.js"></script>'
                '<script type="module" src="/_depth-preview/layout.js"></script>'
            )
            html = html.replace('</head>', head + '</head>', 1)
            menu = '<div class="film-toolbox-items" aria-label="影视工具">'
            html = html.replace(menu, menu + TOOL, 1)
            ai_set = '    <section class="page" data-page="ai-set">'
            html = html.replace(ai_set, (HERE / 'layout.html').read_text(encoding='utf-8') + '\n' + ai_set, 1)
            return self.send_data(html.encode('utf-8'), 'text/html; charset=utf-8')
        if path == '/demo-runtime.js':
            runtime = (SOURCE / 'demo-runtime.js').read_text(encoding='utf-8')
            runtime = runtime.replace('!["overview", "workbench", "image", "ai-set"', '!["depth-video", "overview", "workbench", "image", "ai-set"', 1)
            runtime = runtime.replace("['overview','workbench','clone'].includes(name)", "['overview','workbench','clone','depth-video'].includes(name)", 1)
            runtime = runtime.replace('  element.src = mediaUrl(work);', '''  const url = mediaUrl(work);
  if (work.output?.startsWith('/_depth-preview/works/')) {
    fetch(work.output.replace(/[.]mp4$/, '/data')).then(async response => {
      if (!response.ok) throw new Error('无法读取已保存的深度视频');
      const video = await response.arrayBuffer();
      if (!element.isConnected) return;
      element.dataset.depthPreviewPlayback = 'true';
      element.src = URL.createObjectURL(new Blob([video], {type:'video/mp4'}));
    }).catch(notifyError);
  } else {
    element.src = url;
  }''', 1)
            runtime = runtime.replace('  media.removeAttribute("src");', '''  if (media.dataset.depthPreviewPlayback) URL.revokeObjectURL(media.src);
  media.removeAttribute("src");''', 1)
            return self.send_data(runtime.encode('utf-8'), 'text/javascript; charset=utf-8')
        if path == '/_segment-demo/bridge.js':
            return self.send_data(BRIDGE.encode('utf-8'), 'text/javascript; charset=utf-8')
        if path == '/api/works/page':
            return self.list_works(urlsplit(self.path).query)
        if match := re.fullmatch(DEMO_PATH + r'works/([a-f0-9]{32})([.]mp4|/data)', path):
            video = self.server.works_dir / (match[1] + '.mp4')
            if video.is_file():
                if match[2] == '/data':
                    return self.send_data(video.read_bytes(), 'application/octet-stream')
                return self.file(video)
            return self.send_data({'detail': '未找到该预览作品。'}, status=404)
        if path == DEMO_PATH + 'source.mp4':
            return self.file(SAMPLE)
        if path == DEMO_PATH + 'example/data':
            return self.send_data((self.server.preview_dir / 'example.mp4').read_bytes(), 'application/octet-stream')
        if path == DEMO_PATH + 'example.mp4':
            return self.file(self.server.preview_dir / 'example.mp4')
        if path.startswith(DEMO_PATH) and path.removeprefix(DEMO_PATH) in PAGES:
            return self.file(HERE / path.removeprefix(DEMO_PATH))
        return super().do_GET()

    def public_work(self, work):
        output = DEMO_PATH + 'works/' + work['id'] + '.mp4'
        origin = f'http://127.0.0.1:{self.server.server_port}'
        return {**work, 'output': output, 'externalUrl': origin + output}

    def list_works(self, query):
        params = {key: values[0] for key, values in parse_qs(query).items()}
        if params.get('media_type', 'all') not in {'all', 'video'}:
            return self.send_data({'items': [], 'total': 0})
        keyword = params.get('query', '').strip().casefold()
        works = [
            json.loads(path.read_text(encoding='utf-8'))
            for path in self.server.works_dir.glob('*.json')
        ]
        works = [work for work in works if keyword in work['filename'].casefold()]
        works.sort(key=lambda work: work['created_at'], reverse=params.get('order') != 'asc')
        offset = int(params.get('offset', 0))
        limit = int(params.get('limit', 24))
        return self.send_data({
            'items': [self.public_work(work) for work in works[offset:offset + limit]],
            'total': len(works),
        })

    def save_work(self, params, length):
        if not length:
            return self.send_data({'detail': '当前没有可保存的深度视频。'}, status=400)
        filename = params.get('filename') or '深度视频.mp4'
        video = self.rfile.read(length)
        work_id = sha256(filename.encode('utf-8') + b'\0' + video).hexdigest()[:32]
        folder = self.server.works_dir
        metadata = folder / (work_id + '.json')
        with self.server.works_lock:
            if metadata.is_file():
                work = json.loads(metadata.read_text(encoding='utf-8'))
            else:
                work = {
                    'id': work_id,
                    'filename': filename,
                    'media_type': 'video',
                    'duration': float(params.get('duration', 0)),
                    'resolution': params.get('resolution', ''),
                    'created_at': time(),
                }
                with TemporaryDirectory(prefix='save-', dir=folder) as temporary:
                    local = Path(temporary)
                    pending_video = local / 'saved.mp4'
                    pending_metadata = local / 'saved.json'
                    pending_video.write_bytes(video)
                    pending_metadata.write_text(json.dumps(work, ensure_ascii=False), encoding='utf-8')
                    pending_video.replace(folder / (work_id + '.mp4'))
                    pending_metadata.replace(metadata)
        return self.send_data(self.public_work(work))

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path not in {DEMO_PATH + 'extract', DEMO_PATH + 'adjust', DEMO_PATH + 'works'}:
            return self.send_data({'detail': '布局演示只处理预览视频。'}, status=409)
        length = int(self.headers.get('Content-Length', 0))
        if length > MAX_VIDEO_BYTES:
            return self.send_data({'detail': '演示素材超过 100 MB。'}, status=413)
        params = {key: values[0] for key, values in parse_qs(url.query).items()}
        if url.path == DEMO_PATH + 'works':
            return self.save_work(params, length)
        with TemporaryDirectory(prefix='clip-', dir=self.server.preview_dir) as temporary:
            local = Path(temporary)
            source = self.server.preview_dir / 'example.mp4' if url.path.endswith('/adjust') else SAMPLE
            if length:
                source = local / 'source-video'
                source.write_bytes(self.rfile.read(length))
            target = local / (uuid4().hex + '.mp4')
            try:
                if url.path.endswith('/extract'):
                    start, end = float(params['start']), float(params['end'])
                    if not (0 <= start < end <= start + MAX_SECONDS):
                        return self.send_data({'detail': '请选择最长 30 秒的有效区间。'}, status=400)
                    encode(source, target, extract_filter(params.get('mode'), params.get('model')), (start, end))
                else:
                    encode(source, target, adjust_filter(params))
            except (KeyError, ValueError):
                return self.send_data({'detail': '预览参数有误。'}, status=400)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                return self.send_data({'detail': '无法编码预览，请检查视频格式或缩短区间。'}, status=422)
            return self.file(target)


def serve(port, works_dir):
    if not FFMPEG:
        raise SystemExit('布局演示需要 PATH 中的 ffmpeg。')
    works_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='depth-video-preview-') as directory:
        location = Path(directory)
        encode(SAMPLE, location / 'example.mp4', extract_filter(), (0, 6))
        with ThreadingHTTPServer(('127.0.0.1', port), DepthPreview) as server:
            server.preview_dir = location
            server.works_dir = works_dir
            server.works_lock = Lock()
            print(f'http://127.0.0.1:{server.server_port}/', flush=True)
            server.serve_forever()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--works-dir', type=Path, default=WORKS_DIR)
    args = parser.parse_args()
    serve(args.port, args.works_dir)
