"""核对 Mystic 配套模型魔塔元数据；按显式参数补传缺失文件，禁止覆盖。"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import shutil
import tempfile
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REPO = 'jiangjiang419/minimaxh3'
VERSION = '20261117-mystic-h3-1'
IDS = ('h3-turbo4', 'mystic-fl', 'mystic-ref')
PREFIX = f'https://modelscope.cn/models/{REPO}/resolve/master/workflow-models/{VERSION}/'


def verify_preparation(output):
    """真实执行两项预设的按需准备；基础模型外部引用，三个 LoRA 匿名完整回下载。"""
    import app.config as config
    from app.external_models import atomic_json
    from app.workflow_center import Center, read
    from app.workflow_preparation import prepare_workflow_resources
    source = Center(ROOT)
    resources = source.resources()
    catalog = source.catalog()
    base_ids = ('h3-fl', 'h3-ref', 'h3-enc', 'h3-vae', 'h3-audio')
    # 验证大型基础模型的公开元数据及匿名下载，不重复下载数十 GB 的现有基础模型。
    from publish_qwen21_models import check
    base_checks = [{'id': id, **check({**resources[id], 'size': resources[id]['bytes']})} for id in base_ids]
    if not all(item['available'] for item in base_checks):
        raise ValueError('基础模型魔塔来源未全部通过')
    temp_parent = ROOT / '.tmp'
    temp_parent.mkdir(exist_ok=True)
    previous_comfy = config.COMFY_DIR
    report = {'base_models': base_checks, 'workflows': [], 'downloads': []}
    try:
        with tempfile.TemporaryDirectory(prefix='mystic307-', dir=temp_parent) as folder:
            root = Path(folder)
            config.COMFY_DIR = root/'backend'
            shutil.copytree(ROOT/'app/workflow_resources', root/'app/workflow_resources')
            atomic_json(root/'scripts/workflow-model-catalog.json', catalog)
            center = Center(root)
            for id in base_ids:
                if not resources[id]['ready']:
                    raise ValueError('完整补齐验收要求现有基础模型可引用：' + id)
            center.change(lambda data: data['resources'].update({
                id: {'path': resources[id]['path'], 'external': True} for id in base_ids}))
            # 保留旧镜像来源记录，验证升级后仍优先选择已核实的魔塔。
            center.change(lambda data: data['resources'].update({'mystic-fl': {
                'urls': resources['mystic-fl']['urls'][1:], 'sha256': resources['mystic-fl']['sha256'],
                'bytes': resources['mystic-fl']['bytes']}}))
            # 从魔塔获取非零断点，随后交给正式独立下载进程续传。
            center.start('h3-turbo4', spawn=False)
            task = read(center.task('h3-turbo4'), {})
            with requests.Session() as session:
                session.trust_env = False
                response = session.get(resources['h3-turbo4']['urls'][0],
                                       headers={'Range': 'bytes=0-1048575'}, timeout=(15, 30))
                response.raise_for_status()
                if response.status_code != 206 or len(response.content) != 1048576:
                    raise ValueError('准备断点失败')
                Path(task['target']+'.part').write_bytes(response.content)
            atomic_json(center.task('h3-turbo4'), {**task, 'state': 'interrupted'})
            for id, mode in [('mystic-fl-flow', 'keyframes'), ('mystic-ref-flow', 'references')]:
                resolved = center.resolve(id, '视频', mode=mode, prepare_missing=True)
                pending = resolved['settings'].get('pending_workflow_resources', {})
                expected = {'h3-turbo4', 'mystic-fl'} if mode == 'keyframes' else {'mystic-ref'}
                if set(pending) != expected:
                    raise ValueError('缺失资源快照不符：' + id)
                started = time.monotonic()
                last_message = []

                def emit(percent, message):
                    if not last_message or time.monotonic() - last_message[0] > 20 or percent == 100:
                        print(f'{id}: {percent}% {message}', flush=True)
                        last_message[:] = [time.monotonic()]

                prepare_workflow_resources(root, pending, emit, lambda: False)
                ready = center.resolve(id, '视频', mode=mode)
                report['workflows'].append({'id': id, 'prepared': sorted(pending),
                                            'seconds': round(time.monotonic()-started, 2),
                                            'resolved_after_prepare': ready['id'] == id})
            for id in IDS:
                item = center.resources()[id]
                task = read(center.task(id), {})
                with Path(item['path']).open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                if not item['ready'] or digest != item['sha256'] or task['state'] != 'completed' or task.get('route') != 'direct':
                    raise ValueError('完整回下载及正式登记校验失败：' + id)
                before = center.task(id).read_bytes()
                center.start(id)
                if center.task(id).read_bytes() != before:
                    raise ValueError('已有资源被重复下载：' + id)
                report['downloads'].append({'id': id, 'bytes': item['bytes'], 'sha256': digest,
                                            'state': task['state'], 'route': task['route'], 'reused_without_download': True})
            report['resume_from_bytes'] = 1048576
            report['gpu_inference'] = False
    finally:
        config.COMFY_DIR = previous_comfy
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('两项实际工作流补齐、三份匿名完整回下载、断点续传及资源复用均通过', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish-missing', action='store_true')
    parser.add_argument('--verify-preparation', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    from app.workflow_center import Center
    resources = Center(ROOT).resources()
    results = []
    with requests.Session() as session:
        session.trust_env = False

        def listing():
            response = session.get(f'https://modelscope.cn/api/v1/models/{REPO}/repo/files',
                                   params={'Revision': 'master', 'Recursive': 'True'}, timeout=(15, 45))
            response.raise_for_status()
            data = response.json()
            if not data.get('Success'):
                raise ValueError('魔塔文件列表查询失败')
            return {f['Path']: f for f in data['Data']['Files'] or []}

        remote = listing()
        for id in IDS:
            item = resources[id]
            destination = f'workflow-models/{VERSION}/{item["filename"]}'
            asset = remote.get(destination)
            if asset and (asset.get('Size') != item['bytes'] or asset.get('Sha256') != item['sha256']):
                raise ValueError('魔塔已存在不同文件，禁止覆盖：' + destination)
            if not asset and args.publish_missing:
                source = Path(item['path'])
                with source.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                if source.stat().st_size != item['bytes'] or digest != item['sha256']:
                    raise ValueError('本地文件大小或完整 SHA-256 不符：' + id)
                print(id + ': 本地完整校验通过，补传固定魔塔路径', flush=True)
                subprocess.run(['modelscope', 'upload', REPO, str(source), destination,
                                '--repo-type', 'model', '--endpoint', 'https://modelscope.cn',
                                '--commit-message', 'fix: provide verified Mystic workflow companion resource'], check=True)
                remote = listing()
                asset = remote.get(destination)
            if not asset or asset.get('Size') != item['bytes'] or asset.get('Sha256') != item['sha256']:
                raise ValueError('魔塔资源缺失或内容不符：' + id)
            url = PREFIX + item['filename']
            # 使用独立匿名请求，验证首段与非零续传；完整回下载由自动补齐入口验收。
            for start in (0, 1048576):
                end = start + 1023
                with session.get(url, headers={'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'},
                                 stream=True, timeout=(15, 30)) as response:
                    response.raise_for_status()
                    if response.status_code != 206 or response.headers.get('Content-Range') != f'bytes {start}-{end}/{item["bytes"]}':
                        raise ValueError('魔塔匿名 Range 响应错误：' + id)
                    block = response.content
                if len(block) != 1024:
                    raise ValueError('魔塔匿名 Range 长度错误：' + id)
            result = {'id': id, 'url': url, 'bytes': asset['Size'], 'sha256': asset['Sha256'],
                      'anonymous_range': True, 'anonymous_resume_range': True}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if args.verify_preparation:
        verify_preparation(args.output.with_name('preparation.json'))


if __name__ == '__main__':
    main()
