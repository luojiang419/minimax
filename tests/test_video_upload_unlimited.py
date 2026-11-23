"""隔离加载真实上传路由，验证大视频不触发GPU或正式任务数据库初始化。"""
from __future__ import annotations

import ast
import asyncio
import json
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.testclient import TestClient

from app.h3_workflow import sanitize_request

ROOT = Path(__file__).resolve().parents[1]
FUNCTIONS = {
    'generate_upload', '_save_reference_video', '_save_reference_video_bytes',
    '_next_reference_video_target', '_is_supported_video_suffix', '_prepare_reference_video',
    '_probe_reference_video', '_parse_frame_rate', '_transcode_reference_video_to_24fps',
}


@dataclass
class Receipt:
    id: str
    reference_videos: tuple[str, ...]


@pytest.fixture
def isolated(tmp_path):
    # 复用源码中的完整函数体和FastAPI装饰器，不import app.server构造正式管理器。
    tree = ast.parse((ROOT/'app/server.py').read_text(encoding='utf-8'))
    tree.body = [ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)] + [
        node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in FUNCTIONS
    ]
    requests = []

    def create(payload):
        request = sanitize_request(payload)
        requests.append(payload)
        return Receipt('isolated-no-gpu', request.reference_videos)

    namespace = {
        'app':FastAPI(), 'asyncio':asyncio, 'json':json, 'shutil':shutil, 'subprocess':subprocess,
        'Path':Path, 'uuid4':uuid4, 'File':File, 'Form':Form, 'HTTPException':HTTPException,
        'UploadFile':UploadFile, 'asdict':asdict, 'jobs':SimpleNamespace(create=create),
        'REFERENCE_INPUT_DIR':tmp_path, 'REFERENCE_VIDEO_MIN_SECONDS':2.0, 'REFERENCE_VIDEO_MAX_SECONDS':15.0,
        'NO_WINDOW':0,
    }
    exec(compile(ast.fix_missing_locations(tree), str(ROOT/'app/server.py'), 'exec'), namespace)  # noqa: S102 - 仅加载本仓库指定函数
    return namespace, requests


@pytest.fixture(scope='module')
def large_video(tmp_path_factory):
    source = tmp_path_factory.mktemp('large-reference')/'over-50mib.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=24:duration=3',
                    '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',str(source)],check=True)
    with source.open('ab') as output:
        output.truncate(51*1024*1024+173)
    return source


def test_multipart_accepts_video_larger_than_50mib(isolated,large_video):
    module, submitted = isolated
    with TestClient(module['app']) as client, large_video.open('rb') as source:
        response=client.post('/api/generate-upload',data={
            'mode':'references','prompt':'large reference upload','duration':'3','steps':'8',
        },files={'reference_videos':('large.mp4',source,'video/mp4')})
    assert response.status_code==200,response.text
    assert len(submitted)==1
    saved=module['REFERENCE_INPUT_DIR']/Path(response.json()['reference_videos'][0]).name
    assert saved.stat().st_size==large_video.stat().st_size>50*1024*1024
    assert module['_probe_reference_video'](saved)['duration']==3


def test_json_video_bytes_accept_more_than_50mib(isolated,large_video):
    module,_=isolated
    result=module['_save_reference_video_bytes'](large_video.read_bytes(),'large.mov','video')
    assert (module['REFERENCE_INPUT_DIR']/Path(result).name).stat().st_size==large_video.stat().st_size


def test_large_upload_reaches_job_validation_without_starting_generation(isolated,large_video):
    module,submitted=isolated
    with TestClient(module['app']) as client, large_video.open('rb') as source:
        response=client.post('/api/generate-upload',data={
            'mode':'references','prompt':'controlled upload only','duration':'0','steps':'8',
        },files={'reference_videos':('large.mp4',source,'video/mp4')})
    assert response.status_code==400 and '时长' in response.json()['detail']
    assert not submitted
    assert next(module['REFERENCE_INPUT_DIR'].iterdir()).stat().st_size>50*1024*1024


def test_streaming_upload_reads_bounded_chunks_and_cleans_partial_failure(isolated):
    module,_=isolated

    class InterruptedUpload:
        filename='partial.mp4'

        def __init__(self):
            self.reads=[]

        async def read(self,size):
            self.reads.append(size)
            if len(self.reads)>1:
                raise OSError('disconnected')
            return b'x'*size

    upload=InterruptedUpload()
    with pytest.raises(OSError,match='disconnected'):
        asyncio.run(module['_save_reference_video'](upload,'video'))
    assert upload.reads==[1024*1024,1024*1024]
    assert not list(module['REFERENCE_INPUT_DIR'].iterdir())


def test_normalized_video_above_50mib_is_accepted(isolated,large_video):
    module,_=isolated
    source=module['REFERENCE_INPUT_DIR']/'input.mov';source.write_bytes(b'source')

    def transcode(command,**_kwargs):
        shutil.copyfile(large_video,command[-1])

    with patch.object(subprocess,'run',side_effect=transcode), patch.dict(
        module,{'_probe_reference_video':lambda _:{'duration':3,'fps':24}}
    ):
        output=module['_transcode_reference_video_to_24fps'](source)
    assert output.stat().st_size>50*1024*1024
    assert not source.exists()


def test_format_duration_and_count_limits_still_apply(isolated):
    module,submitted=isolated
    with TestClient(module['app']) as client:
        invalid_format=client.post('/api/generate-upload',data={'prompt':'test','mode':'references'},
                                  files={'reference_videos':('bad.webm',b'bad','video/webm')})
        assert invalid_format.status_code==400 and 'mp4' in invalid_format.json()['detail']
        with patch.dict(module,{'_probe_reference_video':lambda _:{'duration':16,'fps':24}}):
            too_long=client.post('/api/generate-upload',data={'prompt':'test','mode':'references'},
                                 files={'reference_videos':('long.mp4',b'video','video/mp4')})
            assert too_long.status_code==400 and '2 到 15 秒' in too_long.json()['detail']
        with patch.dict(module,{'_probe_reference_video':lambda _:{'duration':3,'fps':24}}):
            too_many=client.post('/api/generate-upload',data={'prompt':'test','mode':'references'},
                                 files=[('reference_videos',(f'{i}.mp4',b'video','video/mp4')) for i in range(4)])
            assert too_many.status_code==400 and '3' in too_many.json()['detail']
    assert not submitted
